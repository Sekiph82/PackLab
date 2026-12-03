"""PL-0504: the Design library page against a real local PackLab Server (static tokens)."""

# ruff: noqa: F811 - pytest fixture "server" is imported and used as an argument

from __future__ import annotations

import time
from pathlib import Path

import pytest
from tests.core.test_design_library import library, server  # noqa: F401 - fixture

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


def _row(view: DesignLibraryView, name: str) -> int:
    return next(r for r in range(view.table.rowCount()) if view.table.item(r, 0).text() == name)


def test_designers_get_conflicts_not_overwrites(qt_app, server: str, tmp_path: Path) -> None:  # noqa: ANN001
    dan = library(server, "design2-token")
    view = DesignLibraryView(tmp_path)
    view.connect_with(server, lambda: "design-token", "dee", allow_loopback_http=True)
    view.new_kind.setText("bottle")
    view.new_name.setText("Bottle 500 ml")
    view.create_button.click()
    _wait(qt_app, lambda: view.table.rowCount() == 1 and "version 1" in view.message.text())
    item_id = view._editing["id"]  # type: ignore[index]
    assert view.table.item(0, 3).text() == "1" and view.table.item(0, 4).text() == ""

    view.checkout_button.click()
    _wait(qt_app, lambda: view.table.item(0, 5).text() == "dee")
    with pytest.raises(Exception, match="checked_out_by_other"):
        dan.checkout(item_id)

    view.note.setText("thinner neck")
    view.save_button.click()
    _wait(qt_app, lambda: "version 2" in view.message.text())
    view.checkin_button.click()
    _wait(qt_app, lambda: view.table.item(0, 5).text() == "")

    dan.save(item_id, 2, {"note": "dan was first"})  # behind dee's back: version 3
    view.note.setText("dee again")
    view.save_button.click()
    _wait(qt_app, lambda: "someone saved version 3" in view.message.text())
    assert dan.item(item_id)["revisions"][-1]["payload"]["note"] == "dan was first"

    view.reload_button.click()
    _wait(qt_app, lambda: "Loaded version 3" in view.message.text())
    assert view.note.text() == "dan was first" and "dee again" in view.message.text()
    view.release_button.click()
    _wait(qt_app, lambda: "Released revision 1" in view.message.text())
    _wait(qt_app, lambda: view.table.item(0, 4).text() == "1")

    dan.checkout(item_id)
    view.save_button.click()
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
