"""PL-0531: Capture Station page on the simulated station (SYNTHETIC rig, arm and camera)."""

from __future__ import annotations

import ast
from pathlib import Path

import pytest
from PySide6.QtWidgets import QApplication
from tests.studio.test_build_model import FakeBackend, _pump, _window

from packlab_core.station_build import read_station_run
from packlab_core.station_run import RunState, ShotState
from packlab_studio import capture_station_view, i18n
from packlab_studio.capture_station_view import (
    REAL_RIG_OFF,
    REAL_RIG_PROFILE,
    SAFETY_NOTE,
    STATE_TEXT,
    CaptureStationView,
)
from packlab_studio.navigation import NAVIGATION_GROUPS, ROUTE_FACTORIES, ROUTE_TEXT, Route


@pytest.fixture()
def app() -> QApplication:
    from packlab_studio.app import create_application

    return create_application(["packlab-test"])


def _idle(app: QApplication, view: CaptureStationView) -> None:
    _pump(app, lambda: not view._busy(), timeout=60.0)
    app.processEvents()


def _connected(app: QApplication, tmp_path: Path) -> CaptureStationView:
    view = CaptureStationView(tmp_path / "runs")
    view.connect_button.click()
    assert view.rig is not None and view.plan is not None
    assert "All 81 shots are reachable" in view.reach_label.text()
    view.home_button.click()
    _idle(app, view)
    assert view.rig.homed and view.start_button.isEnabled()
    return view


def test_page_sits_between_studio_setup_and_capture_inbox(app: QApplication) -> None:
    group, routes = NAVIGATION_GROUPS[0]
    assert group == "Scan" and routes[:3] == (
        Route.STUDIO_SETUP,
        Route.CAPTURE_STATION,
        Route.CAPTURE_INBOX,
    )
    assert isinstance(ROUTE_FACTORIES[Route.CAPTURE_STATION]({}), CaptureStationView)


def test_a_full_simulated_run_finishes_into_a_package(app: QApplication, tmp_path: Path) -> None:
    view = _connected(app, tmp_path)
    sent: list[str] = []
    view.package_ready.connect(sent.append)
    assert not view.finish_button.isEnabled()
    view.start_button.click()
    _idle(app, view)
    runner = view.runner
    assert runner is not None and runner.state is RunState.COMPLETE and runner.done == 81
    assert all(view.grid.item(*cell).text() == "\N{CHECK MARK}" for cell in view._cell.values())
    assert not view.photo_label.pixmap().isNull()  # the last photo is shown
    assert view.finish_button.isEnabled()
    view.finish_button.click()
    _idle(app, view)
    app.processEvents()
    assert len(sent) == 1 and runner.state is RunState.FINISHED
    run = read_station_run(Path(sent[0]))
    assert run is not None and len(run.shots) == 81 and run.missing_shots == 0
    assert Path(sent[0]).parent == tmp_path / "runs"


def test_dry_run_moves_only_and_cannot_be_finished(app: QApplication, tmp_path: Path) -> None:
    view = _connected(app, tmp_path)
    view.dry_button.click()
    _idle(app, view)
    assert view.runner is not None and view.runner.dry_run
    assert view.runner.state is RunState.COMPLETE
    assert "dry run" in view.state_label.text() and not view.finish_button.isEnabled()


def test_emergency_stop_latches_blocks_start_and_recovers(
    app: QApplication, tmp_path: Path
) -> None:
    view = _connected(app, tmp_path)
    view.estop_button.click()
    assert view.runner is not None and view.runner.state is RunState.ESTOP
    assert not view.start_button.isEnabled() and not view.home_button.isEnabled()
    assert view.recover_button.isEnabled()
    assert "Emergency stop" in view.state_label.text()
    view.recover_button.click()
    _idle(app, view)
    assert view.runner.state is RunState.PAUSED and view.rig is not None and view.rig.homed
    view.resume_button.click()
    _idle(app, view)
    assert view.runner.state is RunState.COMPLETE and view.runner.done == 81


def test_emergency_stop_during_a_run_stops_it(app: QApplication, tmp_path: Path) -> None:
    view = _connected(app, tmp_path)
    view.start_button.click()
    runner = view.runner
    assert runner is not None
    _pump(app, lambda: runner.done >= 2 or not view._busy(), timeout=60.0)
    view.emergency_stop()
    _idle(app, view)
    assert runner.state is RunState.ESTOP and runner.done < 81
    assert any(p.state is ShotState.PENDING for p in runner.shots)


def test_stop_then_finish_asks_about_gaps(app: QApplication, tmp_path: Path) -> None:
    view = _connected(app, tmp_path)
    runner_holder: list = []

    def stop_after_three() -> None:
        runner = view.runner
        if runner is not None and runner.done == 3 and not runner_holder:
            runner_holder.append(runner)
            runner.stop()

    view.start_button.click()
    assert view.runner is not None
    view.runner.on_change = lambda: (stop_after_three(), view._changed.emit())
    _idle(app, view)
    runner = view.runner
    assert runner.state is RunState.STOPPED and runner.done >= 3
    asked: list[str] = []
    view.confirm_gaps = lambda text: asked.append(text) or False
    view.finish_button.click()
    assert len(asked) == 1 and "missing or failed" in asked[0]
    assert runner.state is RunState.STOPPED  # no package without a yes
    sent: list[str] = []
    view.package_ready.connect(sent.append)
    view.confirm_gaps = lambda text: True
    view.finish_button.click()
    _idle(app, view)
    app.processEvents()
    assert len(sent) == 1
    run = read_station_run(Path(sent[0]))
    assert run is not None and run.missing_shots == 81 - runner.done


def test_the_real_rig_is_not_connected_without_its_profile(app: QApplication, tmp_path) -> None:
    view = CaptureStationView(tmp_path / "runs")
    view.rig_choice.setCurrentIndex(1)
    assert "PL-0533" in view.profile_label.text()
    view.connect_button.click()
    assert view.rig is None and "measured station profile" in view.device_status.text()
    view.camera_choice.setCurrentIndex(1)
    assert view.folder_edit.isEnabled()
    view.rig_choice.setCurrentIndex(0)
    view.connect_button.click()
    assert view.rig is None and "photo folder" in view.device_status.text()


def test_a_finished_run_is_imported_into_capture_inbox(monkeypatch, tmp_path: Path) -> None:
    from tests.studio.test_build_station import station_package

    package = station_package(tmp_path / "pkg", name="station-run")
    app, window, inbox, builds = _window(monkeypatch, tmp_path, FakeBackend())
    try:
        station = window.route_stack.views[Route.CAPTURE_STATION]
        assert isinstance(station, CaptureStationView)
        station.package_ready.emit(str(package))
        app.processEvents()
        # the import auto-builds and follows to Build 3D Model, as for a file import
        assert window.navigation.current_route in (Route.CAPTURE_INBOX, Route.RECONSTRUCTION)
        assert [e.capture_mode for e in inbox.session.entries()] == ["station"]
        _pump(app, lambda: builds.result is not None)  # let the auto-build end before closing
    finally:
        window.close()
        app.processEvents()


def test_every_page_string_has_a_turkish_entry() -> None:
    source = Path(capture_station_view.__file__).read_text("utf-8")
    calls = {"tr", "QPushButton", "QLabel", "QGroupBox", "addItem", "addRow", "WrapLabel"}
    calls |= {"setPlaceholderText"}
    texts = {
        node.args[0].value
        for node in ast.walk(ast.parse(source))
        if isinstance(node, ast.Call)
        and (getattr(node.func, "id", None) or getattr(node.func, "attr", None)) in calls
        and node.args
        and isinstance(node.args[0], ast.Constant)
        and isinstance(node.args[0].value, str)
        and node.args[0].value
    }
    texts |= set(STATE_TEXT.values()) | {SAFETY_NOTE, REAL_RIG_OFF, REAL_RIG_PROFILE}
    texts |= set(capture_station_view.FAULT_HELP.values())
    texts |= {"Stop station", "Emergency stop of the capture station (Pause key on any page)."}
    texts |= set(ROUTE_TEXT[Route.CAPTURE_STATION][:2])
    assert texts - set(i18n.TURKISH) == set()


def test_connect_does_not_wipe_a_latched_stop(app: QApplication, tmp_path: Path) -> None:
    view = _connected(app, tmp_path)
    view.estop_button.click()
    rig = view.rig
    view.connect_button.click()
    assert view.rig is rig and "Recover first" in view.device_status.text()
    assert not view.home_button.isEnabled() and view.recover_button.isEnabled()


def test_emergency_stop_without_a_reachable_setup_latches(app: QApplication, tmp_path) -> None:
    view = CaptureStationView(tmp_path / "runs")
    view.connect_button.click()
    view.radius_spin.setValue(300.0)
    view.height_spin.setValue(1000.0)
    assert not view.check_setup() and view.plan is None
    view.estop_button.click()  # no run, no plan: the rig still latches and the page says so
    assert view.rig is not None and view.rig.state.value == "ESTOP_LATCHED"
    assert "Emergency stop" in view.state_label.text() and view.recover_button.isEnabled()
    view.recover_button.click()
    _idle(app, view)
    assert view.rig.state.value == "IDLE" and "Emergency stop" not in view.state_label.text()


def test_package_records_the_devices_as_connected(app: QApplication, tmp_path: Path) -> None:
    view = _connected(app, tmp_path)
    view.start_button.click()
    _idle(app, view)
    view.rig_choice.setCurrentIndex(1)  # changed after connecting: not what ran
    view.model_edit.setText("Some other camera")
    sent: list[str] = []
    view.package_ready.connect(sent.append)
    view.finish_button.click()
    _idle(app, view)
    app.processEvents()
    import zipfile

    with zipfile.ZipFile(sent[0]) as archive:
        text = " ".join(
            archive.read(name).decode("utf-8", "replace")
            for name in archive.namelist()
            if name.endswith(".json")
        )
    assert "edelkrone" not in text and "Some other camera" not in text
    assert "Simulated camera (SYNTHETIC)" in text


def test_emergency_stop_is_at_the_top_of_the_page(app: QApplication, tmp_path: Path) -> None:
    view = CaptureStationView(tmp_path / "runs")
    layout = view.layout()
    assert layout.itemAt(1).widget() is view.estop_button  # right under the safety note


def test_a_fault_shows_what_to_do(app: QApplication, tmp_path: Path) -> None:
    from packlab_core.rig_backend import SimulatedArmFaults

    view = _connected(app, tmp_path)
    view.rig.arm._faults = SimulatedArmFaults(low_battery_from_move=1)
    view.start_button.click()
    _idle(app, view)
    assert view.runner is not None and view.runner.state is RunState.FAULT
    assert "battery is low" in view.state_label.text() and view.recover_button.isEnabled()


def test_station_stop_is_on_every_page_once_connected(monkeypatch, tmp_path: Path) -> None:
    from PySide6.QtCore import Qt
    from PySide6.QtTest import QTest

    app, window, _inbox, _builds = _window(monkeypatch, tmp_path, FakeBackend())
    try:
        station = window.route_stack.views[Route.CAPTURE_STATION]
        stop = window.station_stop_button
        window.show()
        assert stop.isHidden()
        station.connect_button.click()
        app.processEvents()
        window.navigation.navigate(Route.MODEL_VIEWER)  # another page
        app.processEvents()
        assert stop.isVisible()
        QTest.keyClick(window, Qt.Key.Key_Pause)
        app.processEvents()
        assert station.rig.state.value == "ESTOP_LATCHED"
        assert station.recover_button.isEnabled()
        station.recover()
        _idle(app, station)
        assert station.rig.state.value == "IDLE"
        station.home()  # a run is set up: the operator's stop goes to its audit log
        _idle(app, station)
        runner = station.runner
        assert runner is not None and runner.audit_path is not None
        stop.click()  # the status-bar button, from another page, nothing running
        app.processEvents()
        assert station.rig.state.value == "ESTOP_LATCHED" and runner.state.value == "estop"
        audit = runner.audit_path.read_text("utf-8")
        assert '"event": "emergency_stop"' in audit  # V01 F3
    finally:
        window.close()
        app.processEvents()


def test_station_runs_go_to_the_app_data_folder_not_the_working_folder(tmp_path: Path) -> None:
    from packlab_studio.shell import _station_runs_root

    data = tmp_path / "PackLab Studio"
    assert _station_runs_root(None, data / "projects/default") == data / "station-runs"
    assert _station_runs_root(tmp_path / "diag", None) == tmp_path / "station-runs"
    assert _station_runs_root(None, None) is None  # bare test windows only
