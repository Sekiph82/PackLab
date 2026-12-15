"""Capture Station route (PL-0531): drive the automatic photo station and send the run to Capture Inbox.

Three panels:

* Devices: the rig (the simulated station, or the edelkrone rig once its measured station
  profile exists, PL-0533) and the camera (simulated, or a real camera through
  digiCamControl's photo folder); one Connect button.
* Setup: product size, station profile, the 81-shot recipe as a 5 x 16 grid plus the top-down
  cell, and a reachability check (``plan_station_run``).
* Run: Home, Dry run, Start, Pause, Resume, Stop, a large Emergency stop (also Esc and Space),
  per-shot state in the grid, the last photo, Retry of a failed shot and Finish, which writes
  the package and hands it to Capture Inbox.

The run itself (``packlab_core.station_run``) works on a background thread; the page never
blocks. The software emergency stop is not the primary safety: the rig's power switch is.
"""

from __future__ import annotations

import threading
import time
from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QColor, QKeySequence, QPixmap, QShortcut
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QFormLayout,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from packlab_core.camera_backend import (
    CameraBackend,
    CameraRefusal,
    FakeCamera,
    HotFolderCamera,
    digicamcontrol_trigger,
)
from packlab_core.config import ConfigError
from packlab_core.rig_backend import RigError, RigState, StationRig, capture_station_enabled
from packlab_core.rig_kinematics import (
    KinematicPlan,
    ProductEnvelope,
    RigKinematicsError,
    plan_station_run,
)
from packlab_core.station_package import StationDevice, StationPackageError
from packlab_core.station_recipe import owner_recipe
from packlab_core.station_run import (
    SIMULATED_GEOMETRY,
    RunState,
    ShotState,
    StationRunError,
    StationRunner,
    simulated_rig,
)

from .i18n import tr
from .wrap_label import WrapLabel

SAFETY_NOTE = (
    "The Emergency stop button (or Esc / Space on this page, Pause on any page) is a software "
    "stop: the units "
    "stop within about 1.3 s. The power switch of the rig is the real emergency stop; keep "
    "it within reach."
)
REAL_RIG_OFF = (
    "Real devices are off. They are switched on with PACKLAB_CAPTURE_STATION_ENABLED=true "
    "once the station is bought."
)
REAL_RIG_PROFILE = (
    "The real rig needs its measured station profile (jib and head geometry, platter centre), "
    "made on the rig in PL-0533. Until then only the simulated station runs."
)
# PL-0532: what to do after a fault, by code (prefix for turntable_ and sdk_ codes).
FAULT_HELP = {
    "not_connected": "A unit's Bluetooth link was lost or the unit is off. Check its power and "
    "distance; Recover connects it again.",
    "sdk_not_found": "A unit was not found. Check that it is on and near the PC; Recover "
    "connects it again.",
    "sdk_timed_out": "A unit did not answer in time. Check its power and distance; Recover "
    "connects it again.",
    "sdk_already_connected": "Another program (the edelkrone app) holds a unit. Close it, then "
    "Recover.",
    "sdk_": "The edelkrone link reported an error. Check the units' power and distance, then "
    "Recover.",
    "position_not_trusted": "A unit no longer trusts its position (moved by hand or restarted). "
    "Home it in the edelkrone app, close the app, then Recover.",
    "arm_position_unknown": "The arm's position cannot be read. Check the jib and head are on "
    "and connected, then Recover.",
    "settle_timeout": "A unit did not finish its move in time. Check that nothing blocks it.",
    "position_error": "A unit stopped away from its target (blocked or slipping). Check the "
    "station.",
    "layout_lost": "The units no longer form the expected set. Recover connects them again.",
    "layout_refused": "The units no longer form the expected set. Recover connects them again.",
    "battery_low": "A unit's battery is low. Change or charge it, or use the mains adapter, "
    "then Recover.",
    "turntable_": "The turntable stopped with a fault. Check the platter and the load, then "
    "Recover.",
    "transit_": "The arm is too far from its planned position to move back safely. Move it by "
    "hand near the planned position (or park), then Recover.",
}


def fault_help(code: str) -> str:
    """The operator's next step for a fault code: an exact entry first, then a prefix."""
    if code in FAULT_HELP:
        return FAULT_HELP[code]
    for key, text in FAULT_HELP.items():
        if key.endswith("_") and code.startswith(key):
            return text
    return ""


STATE_TEXT = {
    RunState.READY: "Ready: connect, check the setup, then Home.",
    RunState.RUNNING: "Running",
    RunState.PAUSED: "Paused",
    RunState.STOPPED: "Stopped",
    RunState.FAULT: "Fault: the units are stopped ({code}). Fix the cause, then Recover.",
    RunState.ESTOP: "Emergency stop: the units are stopped. Check the station, then Recover.",
    RunState.COMPLETE: "All moves done",
    RunState.FINISHED: "Finished: the scan is in Capture Inbox.",
}
CELL_COLOURS = {
    ShotState.DONE: QColor(76, 175, 80),
    ShotState.FAILED: QColor(229, 57, 53),
}
CURRENT_COLOUR = QColor(255, 193, 7)


class CaptureStationView(QWidget):
    package_ready = Signal(str)
    station_connected = Signal(bool)  # the shell shows its station stop button on every page
    _changed = Signal()

    def __init__(self, runs_root: Path | None = None) -> None:
        super().__init__()
        self.setObjectName("packlab.capture_station")
        self.runs_root = runs_root
        self.rig: StationRig | None = None
        self.camera: CameraBackend | None = None
        self.runner: StationRunner | None = None
        self.plan: KinematicPlan | None = None
        self._worker: threading.Thread | None = None
        self._working = False  # cleared by the worker before its last repaint signal
        self._estop_pending = False  # pressed while a capture, home or finish was running
        self._device: StationDevice | None = None  # as connected, recorded in the package
        self._message = ""
        # replaced in tests
        self.confirm_gaps: Callable[[str], bool] = lambda text: (
            QMessageBox.question(self, tr("Finish with missing shots"), text)
            == QMessageBox.StandardButton.Yes
        )
        self.choose_folder: Callable[[], str] = lambda: QFileDialog.getExistingDirectory(
            self, tr("Photo folder of the camera")
        )
        self._changed.connect(self._refresh)

        layout = QVBoxLayout(self)
        layout.addWidget(WrapLabel(SAFETY_NOTE))
        top = QVBoxLayout()  # stacked: the page must fit 1280 x 720 (TR texts are longer)
        layout.addLayout(top)

        devices = QGroupBox("Devices")
        form = QFormLayout(devices)
        self.rig_choice = QComboBox()
        self.rig_choice.addItem("Simulated station (SYNTHETIC, no device moves)", "simulated")
        self.rig_choice.addItem("edelkrone rig (JibPLUS v2, HeadPLUS v3, HeadONE)", "edelkrone")
        self.rig_choice.currentIndexChanged.connect(lambda _i: self._refresh())
        form.addRow("Rig", self.rig_choice)
        self.camera_choice = QComboBox()
        self.camera_choice.addItem("Simulated camera (SYNTHETIC pictures)", "simulated")
        self.camera_choice.addItem("Camera through digiCamControl (photo folder)", "hot-folder")
        self.camera_choice.currentIndexChanged.connect(lambda _i: self._refresh())
        for combo in (self.rig_choice, self.camera_choice):
            combo.setSizeAdjustPolicy(
                QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon
            )
            combo.setMinimumContentsLength(24)
        form.addRow("Camera", self.camera_choice)
        folder_row = QHBoxLayout()
        self.folder_edit = QLineEdit()
        self.folder_button = QPushButton("Choose...")
        self.folder_button.clicked.connect(self._choose_folder)
        folder_row.addWidget(self.folder_edit)
        folder_row.addWidget(self.folder_button)
        form.addRow("Photo folder", folder_row)
        self.remote_edit = QLineEdit()
        self.remote_edit.setPlaceholderText("CameraControlRemoteCmd.exe (optional)")
        form.addRow("digiCamControl", self.remote_edit)
        self.make_edit = QLineEdit("PackLab")
        self.model_edit = QLineEdit("Simulated camera")
        form.addRow("Camera make", self.make_edit)
        form.addRow("Camera model", self.model_edit)
        self.connect_button = QPushButton("Connect")
        self.connect_button.clicked.connect(self.connect_devices)
        form.addRow(self.connect_button)
        self.device_status = WrapLabel("")
        form.addRow(self.device_status)
        top.addWidget(devices, 1)

        setup = QGroupBox("Setup")
        setup_form = QFormLayout(setup)
        self.height_spin = QDoubleSpinBox()
        self.height_spin.setRange(20.0, 1000.0)
        self.height_spin.setValue(400.0)
        self.height_spin.setSuffix(" mm")
        self.radius_spin = QDoubleSpinBox()
        self.radius_spin.setRange(5.0, 300.0)
        self.radius_spin.setValue(80.0)
        self.radius_spin.setSuffix(" mm")
        setup_form.addRow("Product height (approximate)", self.height_spin)
        setup_form.addRow("Product radius (approximate)", self.radius_spin)
        self.profile_label = WrapLabel("")
        setup_form.addRow("Station profile", self.profile_label)
        recipe = owner_recipe()
        self.recipe = recipe
        setup_form.addRow(
            "Recipe",
            WrapLabel(
                f"{len(recipe.elevations_deg)} x {recipe.stops_per_ring} + 1 = "
                f"{recipe.shot_count} {tr('shots')}"
            ),
        )
        self.check_button = QPushButton("Check reachability")
        self.check_button.clicked.connect(self.check_setup)
        setup_form.addRow(self.check_button)
        self.reach_label = WrapLabel("")
        setup_form.addRow(self.reach_label)
        top.addWidget(setup, 1)

        run = QGroupBox("Run")
        run_layout = QVBoxLayout(run)
        buttons = QGridLayout()  # three rows of three
        self.home_button = QPushButton("Home")
        self.dry_button = QPushButton("Dry run")
        self.start_button = QPushButton("Start")
        self.pause_button = QPushButton("Pause")
        self.resume_button = QPushButton("Resume")
        self.stop_button = QPushButton("Stop")
        self.recover_button = QPushButton("Recover")
        self.retry_button = QPushButton("Retry failed shot")
        self.finish_button = QPushButton("Finish to Capture Inbox")
        for index, (button, handler) in enumerate(
            (
                (self.home_button, self.home),
                (self.dry_button, lambda: self.start(dry_run=True)),
                (self.start_button, lambda: self.start(dry_run=False)),
                (self.pause_button, self.pause),
                (self.resume_button, self.resume),
                (self.stop_button, self.stop),
                (self.recover_button, self.recover),
                (self.retry_button, self.retry),
                (self.finish_button, self.finish),
            )
        ):
            button.clicked.connect(handler)
            buttons.addWidget(button, index // 3, index % 3)
        run_layout.addLayout(buttons)
        self.estop_button = QPushButton("EMERGENCY STOP")
        self.estop_button.setObjectName("packlab.capture_station.estop")
        self.estop_button.setMinimumHeight(56)
        self.estop_button.setStyleSheet(
            "QPushButton { background: #c62828; color: white; font-size: 18px; font-weight: bold; }"
        )
        self.estop_button.clicked.connect(self.emergency_stop)
        layout.insertWidget(1, self.estop_button)  # top of the page: seen without scrolling
        for key in (Qt.Key.Key_Escape, Qt.Key.Key_Space):
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
            shortcut.activated.connect(self.emergency_stop)
        self.state_label = WrapLabel("")
        run_layout.addWidget(self.state_label)
        body = QHBoxLayout()
        rings = len(recipe.elevations_deg)
        self.grid = QTableWidget(rings + 1, recipe.stops_per_ring)
        self.grid.setVerticalHeaderLabels(
            [f"{e:g}\N{DEGREE SIGN}" for e in recipe.elevations_deg] + [tr("Top")]
        )
        self.grid.setHorizontalHeaderLabels([str(n + 1) for n in range(recipe.stops_per_ring)])
        self.grid.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.grid.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.grid.setSelectionMode(QTableWidget.SelectionMode.SingleSelection)
        self._cell: dict[str, tuple[int, int]] = {}
        for shot in recipe.shots():
            row = rings if shot.top_down else shot.ring_index
            column = 0 if shot.top_down else shot.stop_index
            self._cell[shot.shot_id] = (row, column)
            item = QTableWidgetItem("")
            item.setData(Qt.ItemDataRole.UserRole, shot.shot_id)
            item.setToolTip(shot.label)
            self.grid.setItem(row, column, item)
        for column in range(1, recipe.stops_per_ring):
            blank = QTableWidgetItem("")
            blank.setFlags(Qt.ItemFlag.NoItemFlags)
            self.grid.setItem(rings, column, blank)
        body.addWidget(self.grid, 3)
        self.photo_label = QLabel("")
        self.photo_label.setMinimumSize(240, 180)
        self.photo_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        body.addWidget(self.photo_label, 1)
        run_layout.addLayout(body)
        layout.addWidget(run, 1)
        self._refresh()

    # -- devices and setup -------------------------------------------------------------
    def _choose_folder(self) -> None:
        chosen = self.choose_folder()
        if chosen:
            self.folder_edit.setText(chosen)

    def _latched(self) -> bool:
        runner_latched = self.runner is not None and self.runner.state in {
            RunState.FAULT,
            RunState.ESTOP,
        }
        rig_latched = self.rig is not None and self.rig.state in {
            RigState.FAULT,
            RigState.ESTOP_LATCHED,
        }
        return runner_latched or rig_latched

    def connect_devices(self) -> None:
        if self._busy():
            return
        if self._latched():  # a new connection must not wipe a stop nobody acknowledged
            self.device_status.setText(tr("The station is stopped: Recover first, then connect."))
            return
        if self.rig_choice.currentData() != "simulated":
            self.device_status.setText(tr(REAL_RIG_PROFILE))
            return
        camera: CameraBackend
        if self.camera_choice.currentData() == "simulated":
            camera = FakeCamera(seed=int(time.time()) % 1000, size=(640, 480))
            device = StationDevice("camera", "Simulated camera (SYNTHETIC)", make="PackLab")
        else:
            folder = Path(self.folder_edit.text().strip())
            if not self.folder_edit.text().strip() or not folder.is_dir():
                self.device_status.setText(tr("Choose the camera's photo folder first."))
                return
            trigger = None
            remote = self.remote_edit.text().strip()
            try:
                if remote:
                    trigger = digicamcontrol_trigger(Path(remote))
            except CameraRefusal as error:
                self.device_status.setText(
                    tr("The camera cannot be used: {code}").format(code=error.code)
                )
                return
            camera = HotFolderCamera(folder, trigger=trigger)
            make = self.make_edit.text().strip() or None
            device = StationDevice("camera", self.model_edit.text().strip() or "camera", make=make)
        self.rig, self.camera, self._device = simulated_rig(), camera, device
        self.runner = None
        self.device_status.setText(
            tr("Connected: simulated arm and turntable, {camera}.").format(
                camera=self.camera_choice.currentText()
            )
        )
        self.station_connected.emit(True)
        self.check_setup()

    def check_setup(self) -> bool:
        product = ProductEnvelope(
            radius_mm=self.radius_spin.value(), height_mm=self.height_spin.value()
        )
        try:
            self.plan = plan_station_run(self.recipe, SIMULATED_GEOMETRY, product)
        except RigKinematicsError as error:
            self.plan = None
            self.reach_label.setText(
                tr("Not reachable: {code} {shot}").format(code=error.code, shot=error.shot).strip()
            )
            self._refresh()
            return False
        lowest = min(pose.clearance_mm for pose in self.plan.poses)
        self.reach_label.setText(
            tr(
                "All {count} shots are reachable; the closest pass is {mm} mm from the product."
            ).format(count=len(self.plan.poses), mm=round(lowest))
        )
        self._refresh()
        return True

    # -- run control -----------------------------------------------------------------
    def _busy(self) -> bool:
        return self._working

    def _background(self, work: Callable[[], object]) -> None:
        def body() -> None:
            try:
                work()
            except RigKinematicsError as error:
                self._message = tr("Refused: {code}").format(
                    code=f"{error.code} {error.shot}".strip()
                )
            except (StationRunError, RigError, CameraRefusal, StationPackageError) as error:
                self._message = tr("Refused: {code}").format(code=getattr(error, "code", error))
            except Exception as error:  # noqa: BLE001 - shown, never swallowed silently
                self._message = tr("Failed: {error}").format(error=type(error).__name__)
            self._working = False
            self._changed.emit()

        self._message = ""
        self._working = True
        self._worker = threading.Thread(target=body, name="capture-station", daemon=True)
        self._worker.start()
        self._refresh()

    def _runs_root(self) -> Path:
        root = self.runs_root or Path.cwd() / "station-runs"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def _new_runner(self, dry_run: bool) -> StationRunner | None:
        if self.rig is None or self.plan is None:
            return None
        if self.runner is not None and self.runner.state in {RunState.FAULT, RunState.ESTOP}:
            return None
        run_dir = self._runs_root() / time.strftime("run-%Y%m%d-%H%M%S")
        self.runner = StationRunner(
            self.rig,
            None if dry_run else self.camera,
            self.plan,
            run_dir,
            dry_run=dry_run,
            on_change=self._changed.emit,
        )
        return self.runner

    def home(self) -> None:
        if self._busy() or self.rig is None or self.plan is None:
            return
        if self.runner is None or self.runner.state in {
            RunState.FINISHED,
            RunState.COMPLETE,
            RunState.STOPPED,
        }:
            self._new_runner(dry_run=False)
        runner = self.runner
        assert runner is not None
        self._background(runner.home)

    def start(self, *, dry_run: bool) -> None:
        if self._busy() or self.rig is None or not self.rig.homed:
            return
        runner = self.runner
        if runner is None or runner.dry_run != dry_run or runner.state is not RunState.READY:
            runner = self._new_runner(dry_run)
        if runner is None:
            return
        self._background(runner.run)

    def pause(self) -> None:
        if self.runner is not None:
            self.runner.pause()

    def resume(self) -> None:
        if not self._busy() and self.runner is not None and self.runner.state is RunState.PAUSED:
            self._background(self.runner.run)

    def stop(self) -> None:
        if self.runner is None:
            return
        self.runner.stop()
        if not self._busy() and self.runner.state is RunState.PAUSED:
            self._background(self.runner.run)  # returns STOPPED at once

    def emergency_stop(self) -> None:
        """Latch the software e-stop now: a running step stops at its next poll."""
        if self.rig is None:
            return
        if self._busy():
            if self.runner is not None:
                self.runner.request_emergency_stop()
            else:
                self.rig.request_emergency_stop()
            self._estop_pending = True  # latched for sure when the work returns
            self._refresh()
            return
        self._estop_pending = False
        self.rig.emergency_stop()  # idle: latch at once so nothing can start
        runner = self.runner
        if runner is not None:
            runner.record_emergency_stop()  # logged and audited like any stop
        self._refresh()

    def recover(self) -> None:
        runner, rig = self.runner, self.rig
        if self._busy() or rig is None or not self._latched():
            return
        if runner is not None and runner.state in {RunState.FAULT, RunState.ESTOP}:
            self._background(lambda: runner.recover("studio-operator"))
            return

        def rig_only() -> None:  # no run in progress: reset and home at park (checked)
            rig.reset(rig.acknowledge("studio-operator"))
            rig.home({"jib_tilt_deg": SIMULATED_GEOMETRY.park_jib_tilt_deg})

        self._background(rig_only)

    def retry(self) -> None:
        runner = self.runner
        item = self.grid.currentItem()
        if self._busy() or runner is None or item is None:
            return
        shot_id = item.data(Qt.ItemDataRole.UserRole)
        if shot_id in runner.failed:
            self._background(lambda: runner.retry(shot_id))

    def finish(self) -> None:
        runner = self.runner
        if self._busy() or runner is None or runner.dry_run:
            return
        if runner.state not in {RunState.COMPLETE, RunState.STOPPED}:
            return
        missing = len(runner.shots) - runner.done
        accept = False
        if missing:
            text = tr(
                "{missing} of {total} shots are missing or failed. Finish anyway? The build "
                "will ask again before building a partial set."
            ).format(missing=missing, total=len(runner.shots))
            if not self.confirm_gaps(text):
                return
            accept = True
        capture_id = time.strftime("station-%Y%m%d-%H%M%S")
        destination = self._runs_root() / f"{capture_id}.packscan"
        device = self._device
        assert device is not None
        # only the simulated station connects (PL-0533), whatever the list shows now
        rig_info = {"rig": "simulated", "profile": SIMULATED_GEOMETRY.source}

        def work() -> None:
            package = runner.finish(
                destination,
                capture_id=capture_id,
                device=device,
                rig_info=rig_info,
                accept_gaps=accept,
            )
            self.package_ready.emit(str(package))

        self._background(work)

    # -- display -----------------------------------------------------------------------
    def _refresh(self) -> None:
        real = self.rig_choice.currentData() != "simulated"
        folder = self.camera_choice.currentData() == "hot-folder"
        for widget in (self.folder_edit, self.folder_button, self.remote_edit):
            widget.setEnabled(folder)
        self.profile_label.setText(
            tr("not measured yet (PL-0533)")
            if real
            else tr("{source}: a made-up rig, not the real one").format(
                source=SIMULATED_GEOMETRY.source
            )
        )
        if real and not self.device_status.text():
            try:
                enabled = capture_station_enabled()
            except ConfigError:
                enabled = False
            self.device_status.setText(tr(REAL_RIG_PROFILE if enabled else REAL_RIG_OFF))
        busy = self._busy()
        if not busy and self._estop_pending:
            self.emergency_stop()  # pressed during work that ended without a move: latch now
            return
        runner = self.runner
        state = runner.state if runner is not None else RunState.READY
        homed = self.rig is not None and self.rig.homed
        connected = self.rig is not None
        latched = self._latched()
        if latched and state not in {RunState.FAULT, RunState.ESTOP}:
            state = RunState.ESTOP  # the rig is latched with no run in progress
        self.connect_button.setEnabled(not busy)
        self.check_button.setEnabled(not busy)
        self.home_button.setEnabled(
            connected
            and self.plan is not None
            and not busy
            and state in {RunState.READY, RunState.COMPLETE, RunState.FINISHED, RunState.STOPPED}
        )
        can_start = connected and homed and self.plan is not None and not busy and not latched
        can_start = can_start and state in {RunState.READY, RunState.COMPLETE, RunState.FINISHED}
        self.dry_button.setEnabled(can_start)
        self.start_button.setEnabled(can_start and self.camera is not None)
        self.pause_button.setEnabled(busy and state is RunState.RUNNING)
        self.resume_button.setEnabled(not busy and state is RunState.PAUSED)
        self.stop_button.setEnabled(state in {RunState.RUNNING, RunState.PAUSED})
        self.recover_button.setEnabled(not busy and latched)
        failed = runner is not None and bool(runner.failed)
        self.retry_button.setEnabled(
            not busy and failed and state in {RunState.COMPLETE, RunState.STOPPED}
        )
        self.finish_button.setEnabled(
            not busy
            and runner is not None
            and not runner.dry_run
            and runner.done > 0
            and state in {RunState.COMPLETE, RunState.STOPPED}
        )
        code = runner.fault_code if runner else ""
        if latched and not code and self.rig is not None:
            code = self.rig.fault_code or ""
        text = tr(STATE_TEXT[state]).format(code=code)
        if latched and fault_help(code):
            text += "\n" + tr(fault_help(code))
        if runner is not None:
            text += " - " + tr("{done} of {total} shots").format(
                done=runner.done, total=len(runner.shots)
            )
            if runner.dry_run:
                text += " " + tr("(dry run, no photos)")
        if busy and self._estop_pending:
            text += "\n" + tr("Emergency stop requested: waiting for the current step to end.")
        if runner is not None and runner.audit_error:
            text += "\n" + tr("The audit log cannot be written ({error}); the run goes on.").format(
                error=runner.audit_error
            )
        if self._message:
            text += "\n" + self._message
        self.state_label.setText(text)
        self._paint_grid()

    def _paint_grid(self) -> None:
        runner = self.runner
        progress = {p.shot.shot_id: p for p in runner.shots} if runner else {}
        current = None
        if runner is not None and runner.state is RunState.RUNNING:
            current = next(
                (p.shot.shot_id for p in runner.shots if p.state is ShotState.PENDING), None
            )
        last_photo = None
        for shot_id, (row, column) in self._cell.items():
            item = self.grid.item(row, column)
            if item is None:
                continue
            entry = progress.get(shot_id)
            state = entry.state if entry else ShotState.PENDING
            colour = CURRENT_COLOUR if shot_id == current else CELL_COLOURS.get(state)
            item.setBackground(colour if colour is not None else QColor(0, 0, 0, 0))
            item.setText(
                {ShotState.DONE: "\N{CHECK MARK}", ShotState.FAILED: "\N{MULTIPLICATION X}"}.get(
                    state, ""
                )
            )
            if entry is not None and entry.error:
                item.setToolTip(f"{entry.shot.label}: {entry.error}")
            if entry is not None and entry.photo is not None and entry.photo.path is not None:
                last_photo = entry.photo
        if last_photo is not None and last_photo.path is not None:
            pixmap = QPixmap(str(last_photo.path))
            if not pixmap.isNull():
                self.photo_label.setPixmap(
                    pixmap.scaled(
                        self.photo_label.size(),
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation,
                    )
                )

    def shutdown(self) -> None:
        """Stop the units when Studio closes; a running run is stopped, not left moving."""
        if self.runner is not None and self._busy():
            self.runner.request_emergency_stop()
            assert self._worker is not None
            self._worker.join(5.0)
        if self.rig is not None:
            self.rig.stop()


__all__ = ["CaptureStationView", "REAL_RIG_OFF", "REAL_RIG_PROFILE", "SAFETY_NOTE", "STATE_TEXT"]
