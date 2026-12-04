"""Labels > Batch render SKUs: N SKU scene folders x M scene presets (PL-0523).

Runs ``packlab_core.blender_batch_render.run_batch_renders`` on a worker thread; each
render is a killable Blender process. Renders are visual only, not dimensional truth.
"""

from __future__ import annotations

import subprocess
import threading
from collections import Counter
from collections.abc import Callable
from pathlib import Path
from typing import Any

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import (
    QAbstractItemView,
    QCheckBox,
    QDialog,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QProgressBar,
    QPushButton,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from packlab_core.blender_batch_render import (
    BLENDER_NOT_AVAILABLE,
    SCENE_PRESETS,
    BatchRenderItem,
    run_batch_renders,
)
from packlab_core.blender_render import run_blender_render
from packlab_core.blender_scene_package import BLENDER_SCENE_MANIFEST_FILENAME
from packlab_core.subprocess_runner import NO_WINDOW

from . import design_workbench
from .i18n import tr
from .jobs import JobManager
from .wrap_label import WrapLabel


class BatchRenderDialog(QDialog):
    """Pick scene folders (one per SKU), presets and an empty export folder; then render."""

    _progress = Signal(int, str)
    _finished = Signal(object)  # the dam_manifest dict or the exception

    def __init__(
        self,
        choose_directory: Callable[[str], str],
        *,
        job_manager: JobManager | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        self.setObjectName("packlab.labels.batch-dialog")
        self.setWindowTitle(tr("Batch render SKUs"))
        self.choose_directory = choose_directory
        self.job_manager = job_manager
        self.render_executor: Callable[..., Any] = run_blender_render  # tests inject a fake
        self.export_folder: Path | None = None
        self.batch_result: dict[str, Any] | None = None
        self._thread: threading.Thread | None = None
        self._cancelled = threading.Event()
        self._process: subprocess.Popen[str] | None = None
        self._job_id: str | None = None

        self.table = QTableWidget(0, 3, self)
        self.table.setObjectName("packlab.batch.items")
        self.table.setHorizontalHeaderLabels([tr("Scene folder"), tr("SKU ID"), tr("SKU revision")])
        self.table.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        header = self.table.horizontalHeader()
        header.setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)  # the folder path
        header.resizeSection(1, 200)
        header.resizeSection(2, 200)
        add = self._button("Add scene folder…", "add", self.add_scene_folder)
        remove = self._button("Remove selected", "remove", self.remove_selected)
        self.presets = {}
        preset_row = QHBoxLayout()
        preset_row.addWidget(QLabel(tr("Scene presets"), self))
        for name, (description, _direction, _lights) in SCENE_PRESETS.items():
            box = QCheckBox(name, self)
            box.setObjectName(f"packlab.batch.preset.{name}")
            box.setToolTip(tr(description))
            box.setChecked(True)
            self.presets[name] = box
            preset_row.addWidget(box)
        preset_row.addStretch(1)
        export = self._button("Choose empty export folder…", "export", self.choose_export)
        self.export_label = QLabel(tr("No export folder chosen."), self)
        self.zip = QCheckBox(tr("Also write a .zip (only when every render succeeds)"), self)
        self.zip.setObjectName("packlab.batch.zip")
        self.progress = QProgressBar(self)
        self.progress.setObjectName("packlab.batch.progress")
        self.progress.setValue(0)
        self.status = WrapLabel(tr("Add one prepared scene folder per SKU."), self)
        self.status.setObjectName("packlab.batch.status")
        self.status.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        self.run_button = self._button("Render batch", "run", self.run)
        self.cancel_button = self._button("Cancel batch", "cancel", self.cancel)
        self.cancel_button.setEnabled(False)
        close = self._button("Close", "close", self.reject)

        layout = QVBoxLayout(self)
        layout.addWidget(
            WrapLabel(
                tr(
                    "A scene folder is what Labels > Render mockup writes (it holds "
                    "blender_scene_manifest.json). Renders are visual only, not dimensional "
                    "truth; nothing is uploaded."
                ),
                self,
            )
        )
        layout.addWidget(self.table)
        rows = QHBoxLayout()
        rows.addWidget(add)
        rows.addWidget(remove)
        rows.addStretch(1)
        layout.addLayout(rows)
        layout.addLayout(preset_row)
        out = QHBoxLayout()
        out.addWidget(export)
        out.addWidget(self.export_label, 1)
        layout.addLayout(out)
        layout.addWidget(self.zip)
        layout.addWidget(self.progress)
        layout.addWidget(self.status)
        buttons = QHBoxLayout()
        buttons.addWidget(self.run_button)
        buttons.addWidget(self.cancel_button)
        buttons.addStretch(1)
        buttons.addWidget(close)
        layout.addLayout(buttons)
        self.resize(720, 460)
        self._progress.connect(self._show_progress)
        self._finished.connect(self._done)

    def _button(self, text: str, name: str, slot: Callable[[], object]) -> QPushButton:
        button = QPushButton(tr(text), self)
        button.setObjectName(f"packlab.batch.{name}")
        button.clicked.connect(lambda _checked=False: slot())
        return button

    # ------------------------------------------------------------------ inputs
    def add_scene_folder(self) -> None:
        folder = self.choose_directory(tr("Choose a prepared scene folder (one SKU)"))
        if not folder:
            return
        path = Path(folder)
        if not (path / BLENDER_SCENE_MANIFEST_FILENAME).is_file():
            self.status.setText(
                tr("Not a scene folder: it has no blender_scene_manifest.json. Use the folder ")
                + tr("Render mockup wrote.")
            )
            return
        row = self.table.rowCount()
        self.table.insertRow(row)
        folder_item = QTableWidgetItem(str(path))
        folder_item.setFlags(folder_item.flags() & ~Qt.ItemFlag.ItemIsEditable)
        self.table.setItem(row, 0, folder_item)
        self.table.setItem(row, 1, QTableWidgetItem(path.name))
        self.table.setItem(row, 2, QTableWidgetItem(""))
        self.status.setText(tr("Type the packaging-library SKU ID and SKU revision of each row."))

    def remove_selected(self) -> None:
        for row in sorted({index.row() for index in self.table.selectedIndexes()}, reverse=True):
            self.table.removeRow(row)

    def choose_export(self) -> None:
        folder = self.choose_directory(tr("Choose an empty export folder"))
        if folder:
            self.export_folder = Path(folder)
            self.export_label.setText(folder)

    def items(self) -> list[BatchRenderItem]:
        def cell(row: int, column: int) -> str:
            item = self.table.item(row, column)
            return item.text().strip() if item is not None else ""

        return [
            BatchRenderItem(cell(row, 1), cell(row, 2), Path(cell(row, 0)))
            for row in range(self.table.rowCount())
        ]

    def preset_names(self) -> list[str]:
        return [name for name, box in self.presets.items() if box.isChecked()]

    # ------------------------------------------------------------------ run
    @property
    def running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def run(self) -> None:
        if self.running:
            return
        items, presets = self.items(), self.preset_names()
        if not items or not presets or self.export_folder is None:
            self.status.setText(
                tr("Add at least one scene folder, tick a preset and choose an export folder.")
            )
            return
        if any(not item.sku_id or not item.sku_revision_id for item in items):
            self.status.setText(tr("Every row needs a SKU ID and a SKU revision."))
            return
        executable = design_workbench.find_blender()
        if executable is None:
            self.status.setText(tr(design_workbench.BLENDER_MISSING))
            return
        total = len(items) * len(presets)
        export, make_zip = self.export_folder, self.zip.isChecked()
        commit = design_workbench._build_revision()
        self._cancelled.clear()
        self.batch_result = None
        self.progress.setRange(0, total)
        self.progress.setValue(0)
        self.run_button.setEnabled(False)
        self.cancel_button.setEnabled(True)
        self._job_id = self._job_start()
        done = [0]

        def executor(*args: Any, **kwargs: Any) -> Any:
            preset = Path(kwargs["scene_result_relative_path"]).name.removesuffix(".scene.json")
            self._progress.emit(done[0], f"{Path(args[2]).name} · {preset}")
            done[0] += 1
            return self.render_executor(*args, runner=self._runner, **kwargs)

        def work() -> None:
            try:
                result: object = run_batch_renders(
                    items,
                    presets,
                    export,
                    executable,
                    # Render mockup's size and samples: 1024 px x 32 samples took over
                    # 300 s per render on the PL-0523 evidence machine.
                    width=640,
                    height=640,
                    samples=16,
                    timeout_seconds=600.0,
                    packlab_commit=commit,
                    make_zip=make_zip,
                    is_cancelled=self._cancelled.is_set,
                    render_executor=executor,
                )
            except Exception as error:
                result = error
            self._finished.emit(result)

        self.status.setText(tr("Rendering {total} image(s)…").format(total=total))
        self._thread = threading.Thread(target=work, name="packlab-batch-render", daemon=True)
        self._thread.start()

    def _runner(
        self, command: list[str], *, timeout: float, **_options: object
    ) -> subprocess.CompletedProcess[str]:
        """``subprocess.run`` for ``run_blender_render``, but killed by Cancel; a cancelled
        render ends the batch as CANCELLED (the core keeps finished renders)."""
        if self._cancelled.is_set():
            raise KeyboardInterrupt
        process = subprocess.Popen(
            command,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            shell=False,
            creationflags=NO_WINDOW,
        )
        self._process = process
        if self._cancelled.is_set():  # Cancel landed before the handle was stored
            process.kill()
        try:
            stdout, stderr = process.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            process.kill()
            process.communicate()
            raise
        finally:
            self._process = None
        if self._cancelled.is_set():
            raise KeyboardInterrupt
        return subprocess.CompletedProcess(command, process.returncode, stdout, stderr)

    def cancel(self) -> None:
        if not self.running:
            return
        self._cancelled.set()
        process = self._process
        if process is not None and process.poll() is None:
            process.kill()
        self.status.setText(tr("Cancelling the batch (Blender is stopped)…"))

    def wait(self, timeout: float | None = None) -> None:
        if self._thread is not None:
            self._thread.join(timeout)

    def reject(self) -> None:
        self.cancel()  # closing never leaves Blender running
        super().reject()

    def _job_start(self) -> str | None:
        manager = self.job_manager
        if manager is None:
            return None
        job = manager.create("Batch render SKUs", "blender-batch", cancellable=True)

        def cancel_hook() -> bool:
            self.cancel()
            return False  # CANCELLING until the worker reports back

        manager.register_cancel_hook(job.job_id, cancel_hook)
        manager.start(job.job_id)
        return job.job_id

    def _show_progress(self, index: int, what: str) -> None:
        self.progress.setValue(index)
        text = tr("Rendering {what} ({number} of {total})…").format(
            what=what, number=index + 1, total=self.progress.maximum()
        )
        self.status.setText(text)
        if self.job_manager is not None and self._job_id is not None:
            self.job_manager.update_progress(self._job_id, index / self.progress.maximum(), text)

    def _done(self, result: object) -> None:
        self.run_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self._thread = None
        manager, job_id = self.job_manager, self._job_id
        self._job_id = None
        if isinstance(result, BaseException):
            if manager is not None and job_id is not None:
                manager.fail(job_id, str(result) or type(result).__name__)
            self.status.setText(tr("Not done: ") + (str(result) or type(result).__name__))
            return
        assert isinstance(result, dict)
        self.batch_result = result
        status = str(result["status"])
        if status == BLENDER_NOT_AVAILABLE:
            text = tr(design_workbench.BLENDER_MISSING)
        else:
            renders = result["renders"]
            rendered = sum(render["status"] == "RENDERED" for render in renders)
            text = tr("Batch {status}: {rendered} of {total} rendered into {folder}.").format(
                status=status,
                rendered=rendered,
                total=self.progress.maximum(),
                folder=self.export_folder,
            )
            failures = Counter(render["error"] for render in renders if "error" in render)
            if failures:
                text += " " + tr("Failures by error code: ")
                text += ", ".join(f"{code} ×{count}" for code, count in sorted(failures.items()))
            if result.get("zip"):
                text += " " + tr("Zip: ") + str(result["zip"])
            if status == "CANCELLED":
                text += " " + tr("Finished renders were kept.")
            self.progress.setValue(rendered)
        if manager is not None and job_id is not None:
            if status == "CANCELLED":
                manager.finish_cancel(job_id)
            elif status == "COMPLETED":
                manager.succeed(job_id, "batch rendered")
            else:
                manager.fail(job_id, status)
        self.status.setText(text)
