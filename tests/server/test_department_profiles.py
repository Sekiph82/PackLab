"""PL-0514: production and QC records on released revisions, and the server's ERP publisher.

ERP here is the local MOCK from tests/core/test_erp_client.py, not the real ERP.
"""

from __future__ import annotations

import email.message
import io
import json
import logging
import threading
import urllib.error
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from packlab_core import erp_client as ec_client
from packlab_core import erp_contract as ec
from packlab_core.erp_client import ClientCredentials, ErpClient
from packlab_server.api import PackLabServer
from packlab_server.auth import TokenRegistry
from packlab_server.erp_publisher import ErpPublisher, from_env
from packlab_server.store import LibraryStore, StoreError
from tests.core.test_erp_client import MockErp, erp  # noqa: F401 - the `erp` fixture
from tests.core.test_erp_contract import COMPANY, _valid
from tests.server.test_server_api import Client

TOKENS = {
    "design-token": ("dee", "design"),
    "prod-token": ("pat", "production"),
    "qc-token": ("quinn", "qc"),
    "wh-token": ("wally", "warehouse"),
}
SUBJECT = "00000000-0000-4000-8000-0000000000aa"  # synthetic IdP subject
SECRET = "s3cret"  # the mock IdP's client secret (test value only)


@pytest.fixture()
def server(tmp_path: Path) -> Iterator[tuple[str, LibraryStore]]:
    registry = TokenRegistry(
        {TokenRegistry.hash_token(t): {"user": u, "role": r} for t, (u, r) in TOKENS.items()}
    )
    store = LibraryStore(tmp_path / "data")
    httpd = PackLabServer(("127.0.0.1", 0), store, registry)
    threading.Thread(target=httpd.serve_forever, daemon=True).start()
    try:
        yield f"http://127.0.0.1:{httpd.server_address[1]}", store
    finally:
        httpd.shutdown()
        httpd.server_close()
        store.close()


def _released_item(base: str) -> str:
    design = Client(base, "design-token")
    _, item = design.call("POST", "/v1/items", {"kind": "case", "name": "C", "payload": {}})
    status, _ = design.call(
        "POST",
        f"/v1/items/{item['id']}/release",
        {"expected_version": 1, "metric_status": "DESIGN_NOMINAL"},
    )
    assert status == 200
    return str(item["id"])


QC_PASS = {"result": "pass", "measurements": [{"name": "wall", "value": 0.42, "unit": "mm"}]}
RUN = {"kind": "production_run", "status": "running", "quantity_pcs": 1200, "line": "L2"}


def test_each_department_writes_only_its_own_records(server: tuple[str, LibraryStore]) -> None:
    base, _ = server
    item_id = _released_item(base)
    calls = {
        "/production": {"revision": 1, "record": RUN},
        "/qc": {"revision": 1, "record": QC_PASS},
    }
    allowed = {"prod-token": "/production", "qc-token": "/qc"}
    for token in TOKENS:
        for route, body in calls.items():
            status, answer = Client(base, token).call("POST", f"/v1/items/{item_id}{route}", body)
            expected = 201 if allowed.get(token) == route else 403
            assert status == expected, (token, route, answer)
    qc = Client(base, "qc-token")
    # design keeps editing and releasing; departments cannot
    assert qc.call("POST", f"/v1/items/{item_id}/release", {"expected_version": 2})[0] == 403
    assert qc.call("PUT", f"/v1/items/{item_id}/draft", {"expected_version": 2})[0] == 403
    status, seen = Client(base, "wh-token").call("GET", f"/v1/items/{item_id}", key=None)
    records = seen["department_records"]
    assert [(r["department"], r["author"]) for r in records] == [
        ("production", "pat"),
        ("qc", "quinn"),
    ]
    assert records[1]["body"]["measurements"] == [{"name": "wall", "value": 0.42, "unit": "mm"}]


def test_records_only_on_the_current_released_revision(server: tuple[str, LibraryStore]) -> None:
    base, _ = server
    design, qc = Client(base, "design-token"), Client(base, "qc-token")
    _, item = design.call("POST", "/v1/items", {"kind": "case", "name": "D", "payload": {}})
    route = f"/v1/items/{item['id']}/qc"
    status, answer = qc.call("POST", route, {"revision": 1, "record": QC_PASS})
    assert status == 404  # a draft-only item does not exist for departments
    design.call(
        "POST",
        f"/v1/items/{item['id']}/release",
        {"expected_version": 1, "metric_status": "DESIGN_NOMINAL"},
    )
    design.call("PUT", f"/v1/items/{item['id']}/draft", {"expected_version": 2, "payload": {}})
    status, answer = qc.call("POST", route, {"revision": 2, "record": QC_PASS})  # the draft
    assert status == 409 and answer["error"]["code"] == "revision_not_the_released_one"
    design.call(
        "POST",
        f"/v1/items/{item['id']}/release",
        {"expected_version": 3, "metric_status": "DESIGN_NOMINAL"},
    )
    status, answer = qc.call("POST", route, {"revision": 1, "record": QC_PASS})  # superseded
    assert status == 409
    assert qc.call("POST", route, {"revision": 2, "record": QC_PASS})[0] == 201


def test_feed_idempotency_and_validation(server: tuple[str, LibraryStore]) -> None:
    base, store = server
    item_id = _released_item(base)
    qc = Client(base, "qc-token")
    hold = {"revision": 1, "record": {"result": "hold", "note": "short shot on 2 of 50"}}
    first = qc.call("POST", f"/v1/items/{item_id}/qc", hold, key="k1")
    again = qc.call("POST", f"/v1/items/{item_id}/qc", hold, key="k1")
    assert first == again and first[0] == 201  # replayed, not a second record
    events = Client(base, "wh-token").call("GET", "/v1/feed", key=None)[1]["events"]
    added = [e for e in events if e["event"] == "department_record.added"]
    assert len(added) == 1 and added[0]["body"]["result"] == "hold"
    assert added[0]["body"]["department"] == "qc"
    assert qc.call("POST", f"/v1/items/{item_id}/qc", hold, key=None)[0] == 400  # no key

    bad: list[tuple[str, dict[str, Any]]] = [
        ("qc", {"result": "fail"}),  # a fail says why
        ("qc", {"result": "ok"}),
        ("qc", {"result": "pass", "extra": 1}),
        ("qc", {"result": "pass", "measurements": [{"name": "w", "value": 1, "unit": "inch"}]}),
        ("qc", {"result": "pass", "measurements": [{"name": "w", "value": True, "unit": "mm"}]}),
        ("qc", {"result": "pass", "measurements": [{"name": "W!", "value": 1, "unit": "mm"}]}),
        ("qc", {"result": "pass", "note": "x" * 2001}),
        ("production", {"kind": "production_run", "status": "running", "quantity_pcs": -1}),
        ("production", {"kind": "production_run", "status": "running", "quantity_pcs": 1.5}),
        ("production", {"kind": "shift", "status": "running"}),
    ]
    for department, body in bad:
        with pytest.raises(StoreError) as refused:
            store.add_department_record("u", department, item_id, 1, body)
        assert refused.value.status == 400, body
    inf = {"result": "pass", "measurements": [{"name": "w", "value": float("inf"), "unit": "mm"}]}
    with pytest.raises(StoreError, match="measurements_invalid"):
        store.add_department_record("u", "qc", item_id, 1, inf)


# --- ERP publisher ----------------------------------------------------------------------------
def _spec(sha: str, **dims: float) -> dict[str, Any]:
    """Design-nominal geometry with tolerances and a dieline: what a design release may send."""
    return ec.spec_content(
        company_id=COMPANY,
        packaging_item={"id": "00000000-0000-4000-8000-000000000004", "code": "PK-CASE-24"},
        asset_id="placeholder",  # the server sets source itself
        revision_id="placeholder",
        packlab_family="CARTON",
        dimensions=[
            ec.SpecDimension(name, value, "designed", "not_applicable", 0.5, 0.5)
            for name, value in (dims or {"inside_length": 248.0}).items()
        ],
        artifacts=[
            {
                "artifact_id": "00000000-0000-4000-8000-0000000000ff",
                "media_type": "image/svg+xml",
                "byte_size": 6,
                "content_sha256": sha,
                "file_name": "case.svg",
                "kind": "dieline",
            }
        ],
    )


class Network:
    """An opener that can drop the connection, like ERP or the link being down, or answer
    with a given HTTP error for the token request or for one release."""

    def __init__(self) -> None:
        self.down = False
        self.token_error: tuple[int, dict[str, Any]] | None = None
        self.refuse_release: tuple[str, int, dict[str, Any]] | None = None
        self.release_ids: list[str] = []
        self.lose_release_answer = False

    def __call__(self, request: Any, timeout: float) -> Any:
        if self.down:
            raise urllib.error.URLError("connection refused")
        url = request.full_url
        if url.endswith("/token") and self.token_error:
            self._fail(url, *self.token_error)
        if url.endswith(ec_client.RELEASES_PATH):
            release_id = json.loads(request.data)["release_id"]
            self.release_ids.append(release_id)
            if self.refuse_release and self.refuse_release[0] == release_id:
                self._fail(url, *self.refuse_release[1:])
            if self.lose_release_answer:  # ERP stores it, the answer is lost on the way back
                self.lose_release_answer = False
                ec_client._NO_REDIRECT_OPENER(request, timeout=timeout).close()
                raise urllib.error.URLError("connection reset")
        return ec_client._NO_REDIRECT_OPENER(request, timeout=timeout)

    @staticmethod
    def _fail(url: str, status: int, body: dict[str, Any]) -> None:
        raise urllib.error.HTTPError(
            url, status, "refused", email.message.Message(), io.BytesIO(json.dumps(body).encode())
        )


def _publisher(
    store: LibraryStore, mock: MockErp, net: Network, clock: list[float], secret: str = SECRET
) -> ErpPublisher:
    token = ClientCredentials(
        mock.base + "/token", "packlab-server", secret, allow_loopback_http=True, opener=net
    )
    client = ErpClient(mock.base, token, allow_loopback_http=True, opener=net, timeout_s=5)
    return ErpPublisher(store, client, clock=lambda: clock[0])


def _release(store: LibraryStore, spec: dict[str, Any], user: str = f"idp:{SUBJECT}") -> str:
    sha = store.put_object(b"<svg/>")
    item = store.create_item(user, "case", "Case", {"erp_spec": spec}, [sha])
    store.release(user, item["id"], 1, "DESIGN_NOMINAL", "Packaging engineer (synthetic)")
    return str(item["id"])


def test_outbox_delivers_once_after_erp_comes_back(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    net, clock = Network(), [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    publisher = _publisher(store, erp, net, clock)
    sha = store.put_object(b"<svg/>")
    item_id = _release(store, _spec(sha))
    [queued] = store.outbox()
    assert queued["status"] == "pending"

    net.down = True  # ERP unreachable: the release waits, nothing is lost
    assert publisher.run_once() == {"delivered": 0, "failed": 0, "retry": 1}
    [waiting] = store.outbox()
    assert waiting["status"] == "pending" and waiting["next_at"] == 1_030.0
    net.down = False
    assert publisher.run_once()["delivered"] == 0  # backing off, not due yet
    clock[0] = 1_031.0
    net.lose_release_answer = True  # ERP imports it, but the answer never arrives
    assert publisher.run_once()["retry"] == 1
    assert list(erp.releases) == [queued["release_id"]]
    clock[0] = 1_100.0
    # the same release_id again: ERP answers 200 for the repeat, no second release
    assert publisher.run_once()["delivered"] == 1
    assert list(erp.releases) == [queued["release_id"]]
    assert net.release_ids == [queued["release_id"]] * 2
    message = erp.releases[queued["release_id"]]
    assert _valid("packaging_spec_release", message)
    assert message["source"] == {
        "system": "packlab",
        "asset_id": item_id,
        "revision_id": f"{item_id}:1",
    }
    assert message["approval"]["approver"] == {
        "user_id": SUBJECT,
        "display_name": "Packaging engineer (synthetic)",
    }
    stored = next(iter(erp.artifacts.values()))
    assert stored["stored"] == b"<svg/>"  # uploaded from the server's object store
    assert message["artifacts"][0]["artifact_id"] == stored["id"]
    assert message["artifacts"][0]["file_name"] == "case.svg"
    # announced under the revision's name, not the store's digest name (ERP checks the extension)
    assert stored["doc"]["file_name"] == "case.svg"

    assert publisher.run_once()["delivered"] == 0  # delivered stays delivered
    store.outbox_mark(queued["release_id"], "pending")  # only a pending entry changes
    assert store.outbox()[0]["status"] == "delivered"
    assert len(erp.releases) == 1

    # the next revision supersedes the delivered one
    design = f"idp:{SUBJECT}"
    store.update_draft(design, item_id, 2, {"erp_spec": _spec(sha, inside_length=250.0)}, [sha])
    store.release(design, item_id, 3, "DESIGN_NOMINAL")
    clock[0] += 1
    assert publisher.run_once()["delivered"] == 1
    second = store.outbox()[1]
    assert (
        erp.releases[second["release_id"]]["source"]["supersedes_release_id"]
        == (queued["release_id"])
    )
    assert erp.releases[second["release_id"]]["approval"]["approver"]["display_name"] == SUBJECT
    assert SECRET not in caplog.text and SECRET not in json.dumps(store.outbox())
    assert SECRET not in repr(publisher.client._token)
    store.close()


def test_refusals_are_kept_and_the_secret_is_never_logged(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    clock = [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    sha = store.put_object(b"<svg/>")
    wrong = "wrong-secret-value"
    _release(store, _spec(sha))
    publisher = _publisher(store, erp, Network(), clock, secret=wrong)
    assert publisher.run_once()["retry"] == 1  # 401 invalid_client: fixable setup, kept
    [entry] = store.outbox()
    assert entry["status"] == "pending" and "invalid_client" in entry["last_error"]
    assert wrong not in caplog.text and wrong not in json.dumps(store.outbox())

    # a static-token user has no IdP identity: ERP gate E3, refused, never invented
    _release(store, _spec(sha), user="dee")
    clock[0] = 10_000.0
    publisher = _publisher(store, erp, Network(), clock)
    assert publisher.run_once() == {"delivered": 1, "failed": 1, "retry": 0}
    failed = store.outbox()[1]
    assert failed["status"] == "failed" and "gate E3" in failed["last_error"]
    assert len(erp.releases) == 1
    assert store.outbox_requeue_failed() == 1
    assert store.outbox()[1]["status"] == "pending"
    store.close()


def test_release_never_claims_more_than_the_revision(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path / "data")
    measured = {
        "name": "inside_length",
        "nominal": {"value": "248", "unit": "mm"},
        "evidence": {"provenance": "measured", "scale_state": "metric_verified"},
    }
    user = f"idp:{SUBJECT}"
    item = store.create_item(user, "case", "M", {"erp_spec": {"dimensions": [measured]}}, [])
    with pytest.raises(StoreError) as refused:
        store.release(user, item["id"], 1, "METRIC_UNVERIFIED")
    assert refused.value.status == 409 and refused.value.code == "erp_spec_claims_metric_verified"
    other = store.create_item(user, "case", "N", {"erp_spec": "x"}, [])
    with pytest.raises(StoreError, match="erp_spec_invalid"):
        store.release(user, other["id"], 1, "DESIGN_NOMINAL")
    plain = store.create_item(user, "case", "P", {}, [])
    store.release(user, plain["id"], 1, "DESIGN_NOMINAL")
    assert store.outbox() == []  # nothing for ERP without an erp_spec
    store.close()


def test_from_env_reads_the_secret_from_the_environment_only(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path / "data")
    assert from_env(store, {}) is None
    publisher = from_env(
        store,
        {
            "PACKLAB_ERP_BASE_URL": "https://erp.example.com",
            "PACKLAB_ERP_TOKEN_URL": "https://idp.example.com/token",
            "PACKLAB_ERP_CLIENT_ID": "packlab-server",
            "PACKLAB_ERP_CLIENT_SECRET": "env-only-secret",
        },
    )
    assert publisher is not None and "env-only-secret" not in repr(publisher.client._token)
    store.close()


# --- review V01 findings ------------------------------------------------------------------------
IDP = f"idp:{SUBJECT}"


def _new_revision(store: LibraryStore, item_id: str, sha: str, user: str = IDP) -> None:
    version = store.get_item(item_id, include_drafts=True)["version"]
    spec = _spec(sha, inside_length=250.0 + version)
    store.update_draft(user, item_id, version, {"erp_spec": spec}, [sha])
    store.release(user, item_id, version + 1, "DESIGN_NOMINAL")


def test_h1_a_later_revision_waits_for_an_earlier_one_backing_off(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
) -> None:
    net, clock = Network(), [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    publisher = _publisher(store, erp, net, clock)
    sha = store.put_object(b"<svg/>")
    item_id = _release(store, _spec(sha))
    net.down = True
    assert publisher.run_once()["retry"] == 1  # rev 1 backs off until 1030
    net.down = False
    _new_revision(store, item_id, sha)  # rev 2 is due at once
    clock[0] = 1_010.0
    assert publisher.run_once() == {"delivered": 0, "failed": 0, "retry": 0}  # waits for rev 1
    clock[0] = 1_031.0
    publisher.run_once()
    publisher.run_once()
    first, second = store.outbox()
    assert [e["status"] for e in (first, second)] == ["delivered", "delivered"]
    assert net.release_ids == [first["release_id"], second["release_id"]]  # in order
    supersedes = erp.releases[second["release_id"]]["source"]["supersedes_release_id"]
    assert supersedes == first["release_id"]
    store.close()


def test_h1_a_failed_older_revision_is_superseded_never_resent(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
) -> None:
    clock = [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    net = Network()
    publisher = _publisher(store, erp, net, clock)
    sha = store.put_object(b"<svg/>")
    item_id = _release(store, _spec(sha), user="dee")  # no IdP subject: rev 1 fails
    assert publisher.run_once()["failed"] == 1
    _new_revision(store, item_id, sha)
    assert publisher.run_once()["delivered"] == 1  # a failed one does not block
    first, second = store.outbox()
    assert (first["status"], second["status"]) == ("superseded", "delivered")
    assert store.outbox_requeue_failed() == 0  # an older revision can never come back later
    assert publisher.run_once()["delivered"] == 0
    assert net.release_ids == [second["release_id"]]
    assert "supersedes_release_id" not in erp.releases[second["release_id"]]["source"]
    store.close()


def test_m1_a_token_endpoint_400_retries_and_stops_the_pass(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
) -> None:
    clock = [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    net = Network()
    net.token_error = (400, {"error": "invalid_client"})  # RFC 6749 section 5.2
    publisher = _publisher(store, erp, net, clock)
    sha = store.put_object(b"<svg/>")
    _release(store, _spec(sha))
    _release(store, _spec(sha))
    assert publisher.run_once() == {"delivered": 0, "failed": 0, "retry": 1}
    assert [e["status"] for e in store.outbox()] == ["pending", "pending"]
    assert "invalid_client" in store.outbox()[0]["last_error"]
    net.token_error = None
    clock[0] = 2_000.0
    assert publisher.run_once()["delivered"] == 2
    store.close()


def test_m1_an_erp_refusal_marked_not_retryable_fails_only_that_release(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
) -> None:
    clock = [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    net = Network()
    publisher = _publisher(store, erp, net, clock)
    sha = store.put_object(b"<svg/>")
    _release(store, _spec(sha))
    _release(store, _spec(sha))
    refused = store.outbox()[0]["release_id"]
    detail = {"code": "packaging_item_locked", "message": "x", "retryable": False}
    net.refuse_release = (refused, 403, {"detail": detail})
    assert publisher.run_once() == {"delivered": 1, "failed": 1, "retry": 0}
    first, second = store.outbox()
    assert first["status"] == "failed" and "packaging_item_locked" in first["last_error"]
    assert second["status"] == "delivered"
    clock[0] = 100_000.0
    assert publisher.run_once() == {"delivered": 0, "failed": 0, "retry": 0}  # not retried
    store.close()


def test_m2_a_claimed_entry_is_sent_by_one_publisher_only(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
) -> None:
    clock = [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    sha = store.put_object(b"<svg/>")
    _release(store, _spec(sha))
    [entry] = store.outbox()
    server_side = _publisher(store, erp, Network(), clock)
    command_line = _publisher(store, erp, Network(), clock)
    assert store.outbox_due(clock[0])
    assert store.outbox_claim(entry["release_id"], clock[0], 600.0)  # the server thread has it
    assert not store.outbox_claim(entry["release_id"], clock[0], 600.0)
    assert command_line.run_once() == {"delivered": 0, "failed": 0, "retry": 0}
    assert erp.artifacts == {} and store.outbox()[0]["attempts"] == 0  # nothing sent twice
    clock[0] += 601.0  # the claimer died mid-send: its lease runs out, the entry is not lost
    assert server_side.run_once()["delivered"] == 1
    assert store.outbox()[0]["attempts"] == 1 and len(erp.releases) == 1
    store.close()


def test_m2_a_pass_skips_an_entry_claimed_between_listing_and_sending(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
) -> None:
    clock = [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    sha = store.put_object(b"<svg/>")
    _release(store, _spec(sha))
    publisher = _publisher(store, erp, Network(), clock)
    listed = store.outbox_due(clock[0])
    store.outbox_claim(listed[0]["release_id"], clock[0], 600.0)  # the other publisher won
    store.outbox_due = lambda now, limit=20: listed  # type: ignore[method-assign]
    assert publisher.run_once() == {"delivered": 0, "failed": 0, "retry": 0}
    assert erp.artifacts == {} and erp.releases == {}
    store.close()


def test_l2_from_env_names_missing_settings_and_bounds_the_interval(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path / "data")
    env = {"PACKLAB_ERP_BASE_URL": "https://erp.example.com", "PACKLAB_ERP_CLIENT_SECRET": "x1"}
    with pytest.raises(ValueError, match="PACKLAB_ERP_TOKEN_URL, PACKLAB_ERP_CLIENT_ID") as e:
        from_env(store, env)
    assert "x1" not in str(e.value)
    env |= {"PACKLAB_ERP_TOKEN_URL": "https://idp.example.com/t", "PACKLAB_ERP_CLIENT_ID": "c"}
    for bad in ("1", "nan", "soon"):
        with pytest.raises(ValueError, match="PACKLAB_ERP_INTERVAL_S"):
            from_env(store, env | {"PACKLAB_ERP_INTERVAL_S": bad})
    publisher = from_env(store, env | {"PACKLAB_ERP_INTERVAL_S": "5"})
    assert publisher is not None and publisher.interval_s == 5.0
    store.close()


def test_l1_stop_waits_for_the_pass_before_the_store_closes(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path / "data")
    started, release = threading.Event(), threading.Event()
    publisher = ErpPublisher(store, ErpClient("https://erp.example.com", lambda: "t"))
    finished: list[bool] = []

    def slow_pass() -> dict[str, int]:
        started.set()
        release.wait(5)
        store.outbox()  # still open: stop() has not returned yet
        finished.append(True)
        return {}

    publisher.run_once = slow_pass  # type: ignore[method-assign]
    publisher.start()
    assert started.wait(5)
    threading.Timer(0.2, release.set).start()
    publisher.stop()
    assert finished == [True]
    store.close()


def test_v02_m1_a_superseded_revision_never_comes_back(
    tmp_path: Path,
    erp: MockErp,  # noqa: F811
) -> None:
    """Review V02 M1: rev 1 failed, rev 2 pending and claimed by the server publisher, then an
    operator --retry-failed; the command line must never send rev 1 after rev 2."""
    clock = [1_000.0]
    store = LibraryStore(tmp_path / "data", clock=lambda: clock[0])
    net = Network()
    server_side = _publisher(store, erp, net, clock)
    sha = store.put_object(b"<svg/>")
    item_id = _release(store, _spec(sha), user="dee")
    assert server_side.run_once()["failed"] == 1  # 1. rev 1 failed
    _new_revision(store, item_id, sha)  # rev 2 pending
    rev1, rev2 = (e["release_id"] for e in store.outbox())
    assert store.outbox_claim(rev2, clock[0], 600.0)  # 2. the server publisher has rev 2
    assert store.outbox_requeue_failed() == 0  # 3. --retry-failed leaves rev 1 failed
    assert [e["status"] for e in store.outbox()] == ["failed", "pending"]

    # 4.-6. the same race as before the fix (rev 1 already pending again and claimed by the
    # command line): rev 2 delivered supersedes it, and the command line's 503 cannot undo that
    with store._tx() as db:
        db.execute("UPDATE erp_outbox SET status='pending', next_at=0 WHERE release_id=?", (rev1,))
    assert store.outbox_claim(rev1, clock[0], 600.0)
    store.outbox_mark(rev2, "delivered", erp_answer={"spec_id": "spec-2"})
    assert store.outbox()[0]["status"] == "superseded"
    store.outbox_mark(rev1, "pending", next_at=clock[0] + 30, error="erp_503_unavailable")
    store.outbox_mark(rev1, "delivered")
    store.outbox_mark(rev1, "failed")
    assert [e["status"] for e in store.outbox()] == ["superseded", "delivered"]
    assert store.outbox_requeue_failed() == 0
    clock[0] += 10_000.0
    assert server_side.run_once() == {"delivered": 0, "failed": 0, "retry": 0}
    assert rev1 not in net.release_ids and rev1 not in erp.releases
    store.close()


def test_v02_l3_a_non_released_revision_is_409_before_the_body_is_checked(
    tmp_path: Path,
) -> None:
    store = LibraryStore(tmp_path / "data")
    item = store.create_item("dee", "case", "C", {}, [])
    store.release("dee", item["id"], 1, "DESIGN_NOMINAL")
    store.update_draft("dee", item["id"], 2, {}, [])  # rev 2 is a draft
    for revision in (2, 3):
        with pytest.raises(StoreError) as refused:
            store.add_department_record("u", "qc", item["id"], revision, {"bad": 1})
        assert (refused.value.status, refused.value.code) == (409, "revision_not_the_released_one")
    store.close()


def test_v02_l4_erp_settings_are_checked_before_the_socket_binds(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import packlab_server.__main__ as server_main

    def never(*_args: object) -> None:
        raise AssertionError("the server socket was bound before the ERP settings were checked")

    monkeypatch.setattr(server_main, "PackLabServer", never)
    monkeypatch.setenv("PACKLAB_ERP_BASE_URL", "https://erp.example.com")
    for name in ("TOKEN_URL", "CLIENT_ID", "CLIENT_SECRET"):
        monkeypatch.delenv(f"PACKLAB_ERP_{name}", raising=False)
    tokens = tmp_path / "tokens.json"
    tokens.write_text("{}", encoding="utf-8")
    with pytest.raises(SystemExit) as stopped:
        server_main.main(["--data", str(tmp_path / "data"), "--tokens", str(tokens)])
    assert stopped.value.code == 2


def test_l4_an_unknown_item_is_404_before_the_body_is_checked(tmp_path: Path) -> None:
    store = LibraryStore(tmp_path / "data")
    with pytest.raises(StoreError) as missing:
        store.add_department_record("u", "qc", "00000000-0000-4000-8000-000000000999", 1, {})
    assert missing.value.status == 404
    store.close()
