"""PL-0504: the Design library page against a real local PackLab Server (static tokens)."""

# ruff: noqa: F811 - pytest fixture "server" is imported and used as an argument

from __future__ import annotations

import time
from pathlib import Path

import pytest
from tests.core.test_design_library import (  # noqa: F401 - fixture
    _LosesFirstAnswer,
    library,
    server,
)

from packlab_core.design_library import DesignLibrary
from packlab_studio.app import create_application
from packlab_studio.design_library_view import DesignLibraryView


@pytest.fixture()
def qt_app(monkeypatch):  # noqa: ANN201
    monkeypatch.setenv("QT_QPA_PLATFORM", "offscreen")
    return create_application(["packlab-design-library-test"])


def _wait(app, condition, seconds: float = 15.0) -> None:  # noqa: ANN001
    deadline = time.monotonic() + seconds
    while not condition() and time.monotonic() < deadline:
        app.processEvents()
        time.sleep(0.02)
    assert condition()


def _click(app, button) -> None:  # noqa: ANN001
    _wait(app, button.isEnabled)  # the page runs one request at a time
    button.click()
    assert not button.isEnabled()  # busy: a second click cannot send a second write


def _row(view: DesignLibraryView, name: str) -> int:
    return next(r for r in range(view.table.rowCount()) if view.table.item(r, 0).text() == name)


def test_designers_get_conflicts_not_overwrites(qt_app, server: str, tmp_path: Path) -> None:  # noqa: ANN001
    dan = library(server, "design2-token")
    view = DesignLibraryView(tmp_path)
    view.connect_with(server, lambda: "design-token", "dee", allow_loopback_http=True)
    view.new_kind.setText("bottle")
    view.new_name.setText("Bottle 500 ml")
    _click(qt_app, view.create_button)
    _wait(qt_app, lambda: view.table.rowCount() == 1 and "version 1" in view.message.text())
    item_id = view._editing["id"]  # type: ignore[index]
    assert view.table.item(0, 3).text() == "1" and view.table.item(0, 4).text() == ""

    _click(qt_app, view.checkout_button)
    _wait(qt_app, lambda: view.table.item(0, 5).text() == "dee")
    with pytest.raises(Exception, match="checked_out_by_other"):
        dan.checkout(item_id)

    view.note.setText("thinner neck")
    _click(qt_app, view.save_button)
    _wait(qt_app, lambda: "version 2" in view.message.text())
    _click(qt_app, view.checkin_button)
    _wait(qt_app, lambda: view.table.item(0, 5).text() == "")

    dan.save(item_id, 2, {"note": "dan was first"})  # behind dee's back: version 3
    view.note.setText("dee again")
    _click(qt_app, view.save_button)
    _wait(qt_app, lambda: "someone saved version 3" in view.message.text())
    assert dan.item(item_id)["revisions"][-1]["payload"]["note"] == "dan was first"

    _click(qt_app, view.reload_button)
    _wait(qt_app, lambda: "Loaded version 3" in view.message.text())
    assert view.note.text() == "dan was first" and "dee again" in view.message.text()
    _click(qt_app, view.release_button)
    _wait(qt_app, lambda: "Released revision 1" in view.message.text())
    _wait(qt_app, lambda: view.table.item(0, 4).text() == "1")

    dan.checkout(item_id)
    _click(qt_app, view.save_button)
    _wait(qt_app, lambda: "dan has this item checked out" in view.message.text())


def test_observer_sees_released_items_only(qt_app, server: str, tmp_path: Path) -> None:  # noqa: ANN001
    dee = library(server, "design-token")
    dee.create("label", "Draft label", {})
    item = dee.create("case", "Case", {})
    dee.release(item["id"], item["version"])
    view = DesignLibraryView(tmp_path)
    view.connect_with(server, lambda: "wh-token", "wally", allow_loopback_http=True)
    _wait(qt_app, lambda: view.table.rowCount() == 1)
    assert view.table.item(_row(view, "Case"), 0).text() == "Case"
    view.table.selectRow(0)
    view.note.setText("x")
    _wait(qt_app, view.save_button.isEnabled)
    view.save_button.click()
    assert "only read released items" in view.message.text()  # the server also says 403


def test_actions_need_a_connection_and_an_item(qt_app, tmp_path: Path) -> None:  # noqa: ANN001
    view = DesignLibraryView(tmp_path)
    assert not view.save_button.isEnabled()
    view.save()
    assert "Choose an item" in view.message.text()
    view.server_url.setText("")
    view.start_sign_in()
    assert "Enter the server address" in view.status_label.text()


def test_a_note_save_keeps_the_draft_files(qt_app, server: str, tmp_path: Path) -> None:  # noqa: ANN001
    dee = library(server, "design-token")
    sha = dee.client.call("POST", "/v1/objects", raw=b"mesh bytes")[1]["sha256"]
    body = {"kind": "bottle", "name": "With mesh", "payload": {}, "assets": [sha]}
    item = dee.client.call("POST", "/v1/items", body, key="create-with-mesh")[1]
    view = DesignLibraryView(tmp_path)
    view.connect_with(server, lambda: "design-token", "dee", allow_loopback_http=True)
    _wait(qt_app, lambda: view.table.rowCount() == 1)
    view.table.selectRow(0)
    view.note.setText("note only")
    _click(qt_app, view.save_button)
    _wait(qt_app, lambda: "version 2" in view.message.text())
    head = dee.item(item["id"])["revisions"][-1]
    assert head["payload"] == {"note": "note only"} and head["assets"] == [sha]


def test_a_lost_answer_is_retried_once_from_the_page(
    qt_app,
    server: str,
    tmp_path: Path,  # noqa: ANN001
) -> None:
    dee = library(server, "design-token")
    item = dee.create("jar", "Jar", {})
    view = DesignLibraryView(tmp_path)
    view.connect_with(server, lambda: "design-token", "dee", allow_loopback_http=True)
    _wait(qt_app, lambda: view.table.rowCount() == 1 and view.save_button.isEnabled())
    client = _LosesFirstAnswer(server, lambda: "design-token", allow_loopback_http=True)
    view.library = DesignLibrary(client)
    view.table.selectRow(0)
    view.note.setText("once")
    _click(qt_app, view.save_button)
    _wait(qt_app, lambda: "did not answer" in view.message.text())
    _click(qt_app, view.save_button)  # the same edit again
    _wait(qt_app, lambda: "version 2" in view.message.text())
    assert client.keys[0] == client.keys[1]
    assert dee.item(item["id"])["version"] == 2  # applied once
