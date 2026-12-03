"""PL-0504: design drafts, checkout and conflicts against a real local PackLab Server."""

from __future__ import annotations

import threading
from collections.abc import Iterator
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import pytest

from packlab_core.design_library import DesignConflict, DesignLibrary
from packlab_core.server_sync import PackLabServerClient, ServerError
from packlab_server.api import PackLabServer
from packlab_server.auth import TokenRegistry
from packlab_server.store import LibraryStore

USERS = {
    "design-token": ("dee", "design"),
    "design2-token": ("dan", "design"),
    "wh-token": ("wally", "warehouse"),
}


@pytest.fixture()
def server(tmp_path: Path) -> Iterator[str]:
    registry = TokenRegistry(
        {TokenRegistry.hash_token(t): {"user": u, "role": r} for t, (u, r) in USERS.items()}
    )
    store = LibraryStore(tmp_path / "server-data")
    httpd = PackLabServer(("127.0.0.1", 0), store, registry)
    thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}"
    finally:
        httpd.shutdown()
        httpd.server_close()
        store.close()


def library(base: str, token: str) -> DesignLibrary:
    return DesignLibrary(PackLabServerClient(base, lambda: token, allow_loopback_http=True))


def test_second_editor_gets_a_conflict_never_an_overwrite(server: str) -> None:
    dee, dan = library(server, "design-token"), library(server, "design2-token")
    item = dee.create("bottle", "Bottle 500 ml", {"note": "v1"})
    seen_by_dan = dan.item(item["id"])
    saved = dee.save(item["id"], item["version"], {"note": "dee"})
    assert saved["version"] == item["version"] + 1
    with pytest.raises(DesignConflict) as conflict:
        dan.save(item["id"], seen_by_dan["version"], {"note": "dan"})
    assert conflict.value.code == "version_conflict"
    assert conflict.value.server_version == saved["version"]
    assert dee.item(item["id"])["revisions"][-1]["payload"] == {"note": "dee"}


def test_checkout_held_by_another_user_is_refused(server: str) -> None:
    dee, dan = library(server, "design-token"), library(server, "design2-token")
    item = dee.create("cap", "Cap 28 mm", {})
    assert dee.checkout(item["id"])["holder"] == "dee"
    with pytest.raises(DesignConflict) as refused:
        dan.checkout(item["id"])
    assert refused.value.holder == "dee"
    with pytest.raises(DesignConflict) as edit:
        dan.save(item["id"], item["version"], {"note": "dan"})
    assert edit.value.holder == "dee"
    dee.checkin(item["id"])
    assert dan.checkout(item["id"])["holder"] == "dan"


class _LosesFirstAnswer(PackLabServerClient):
    """The server applies the first write but its answer never arrives."""

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        super().__init__(*args, **kwargs)
        self.keys: list[str | None] = []
        self.lost = False

    def call(self, method: str, path: str, body: object = None, **kw: Any) -> tuple[int, Any]:
        answer = super().call(method, path, body, **kw)
        if method == "PUT":
            self.keys.append(kw.get("key"))
            if not self.lost:
                self.lost = True
                raise ServerError(0, "unreachable", "answer lost")
        return answer


def test_a_retry_with_the_same_key_is_applied_once(server: str) -> None:
    client = _LosesFirstAnswer(server, lambda: "design-token", allow_loopback_http=True)
    dee = DesignLibrary(client)
    item = dee.create("jar", "Jar", {})
    with pytest.raises(ServerError):
        dee.save(item["id"], item["version"], {"note": "once"})
    again = dee.save(item["id"], item["version"], {"note": "once"})  # the user retries
    assert client.keys[0] == client.keys[1] and client.keys[0]
    assert again["version"] == item["version"] + 1  # not +2
    assert dee.item(item["id"])["version"] == item["version"] + 1
    next_edit = dee.save(item["id"], again["version"], {"note": "twice"})
    assert client.keys[2] != client.keys[0]  # a new edit, a new key
    assert next_edit["version"] == again["version"] + 1


def test_released_revision_is_immutable(server: str) -> None:
    dee = library(server, "design-token")
    item = dee.create("tray", "Tray", {"note": "released"})
    released = dee.release(item["id"], item["version"], "METRIC_UNVERIFIED")
    rev = released["released_revision"]
    after = dee.save(item["id"], released["version"], {"note": "next draft"})
    assert after["head_revision"] == rev + 1 and after["released_revision"] == rev
    first = next(r for r in after["revisions"] if r["revision"] == rev)
    assert first["state"] == "RELEASED" and first["payload"] == {"note": "released"}
    assert first["metric_status"] == "METRIC_UNVERIFIED"
    with pytest.raises(DesignConflict):  # a stale version cannot release over it either
        dee.release(item["id"], released["version"])


def test_observer_role_sees_no_drafts_and_cannot_edit(server: str) -> None:
    dee, wally = library(server, "design-token"), library(server, "wh-token")
    draft = dee.create("label", "Draft label", {})
    item = dee.create("case", "Case", {})
    dee.release(item["id"], item["version"])
    assert [i["name"] for i in wally.items()] == ["Case"]
    with pytest.raises(ServerError) as hidden:
        wally.item(draft["id"])
    assert hidden.value.status == 404
    with pytest.raises(ServerError) as forbidden:
        wally.save(item["id"], 1, {"note": "x"})
    assert forbidden.value.status == 403
    assert {i["name"] for i in dee.items()} == {"Case", "Draft label"}


def test_a_note_save_can_keep_the_draft_files(server: str) -> None:
    dee = library(server, "design-token")
    sha = dee.client.call("POST", "/v1/objects", raw=b"mesh bytes")[1]["sha256"]
    body = {"kind": "bottle", "name": "With mesh", "payload": {}, "assets": [sha]}
    item = dee.client.call("POST", "/v1/items", body, key="create-with-mesh")[1]
    kept = dee.save(item["id"], item["version"], {"note": "n"}, [sha])
    assert kept["revisions"][-1]["assets"] == [sha]


class _SendTogether(PackLabServerClient):
    """Every PUT waits until all eight are about to be sent: they truly overlap."""

    gate = threading.Barrier(8)

    def call(self, method: str, path: str, body: object = None, **kw: Any) -> tuple[int, Any]:
        if method == "PUT":
            self.gate.wait(timeout=10)
        return super().call(method, path, body, **kw)


def test_concurrent_identical_saves_apply_once_without_errors(server: str) -> None:
    dee = DesignLibrary(_SendTogether(server, lambda: "design-token", allow_loopback_http=True))
    item = dee.create("jar", "Jar", {})
    with ThreadPoolExecutor(8) as pool:
        answers = list(
            pool.map(lambda _: dee.save(item["id"], item["version"], {"note": "same"}), range(8))
        )
    assert {a["version"] for a in answers} == {item["version"] + 1}
    assert dee.item(item["id"])["version"] == item["version"] + 1


def test_release_refuses_an_unknown_metric_status_before_sending(server: str) -> None:
    dee = library(server, "design-token")
    item = dee.create("jar", "Jar", {})
    with pytest.raises(ValueError, match="metric_status"):
        dee.release(item["id"], item["version"], "METRIC_VERIFIED")
    assert dee.item(item["id"])["released_revision"] is None
