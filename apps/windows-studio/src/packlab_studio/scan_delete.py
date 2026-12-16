"""Delete one received scan and everything made only from it (PL-0491).

Order: the worker hashes the clouds the scan's builds and Combine results hold, the UI thread
then drops every project/inbox record that points at them (Scan Masters promoted from those
clouds are archived, undoable), and only then the worker deletes the files, so no record
ever points at a deleted file. Other projects keep their own copy of the scan.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import stat
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any, cast

from PySide6.QtCore import QObject, Signal

from .i18n import tr

# Jobs that read a scan's files; deleting while one runs could pull files from under it.
BUSY_JOB_TYPES = frozenset({"reconstruction", "part-merge", "part-placement", "interior-merge"})


def scan_builds(project_root: Path, package_sha256: str) -> list[Path]:
    """Build workspaces of this project made from the scan (manifest ``source_digest``)."""
    root = project_root / "working" / "reconstruction"
    found = []
    for manifest in sorted(root.glob("*/manifest.json")) if root.is_dir() else []:
        try:
            value = json.loads(manifest.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(value, dict) and value.get("source_digest") == package_sha256:
            found.append(manifest.parent)
    return found


def cloud_digests(paths: list[Path]) -> set[str]:
    """SHA-256 of every .ply under ``paths`` (what a Scan Master records as its source)."""
    digests = set()
    for path in paths:
        files = [path] if path.is_file() else sorted(path.rglob("*.ply")) if path.is_dir() else []
        for file in files:
            digest = hashlib.sha256()
            with file.open("rb") as handle:
                for chunk in iter(lambda: handle.read(1 << 20), b""):
                    digest.update(chunk)
            digests.add(digest.hexdigest())
    return digests


def _remove(path: Path, roots: tuple[Path, ...]) -> None:
    """Delete a file or folder, read-only files included (the raw store is chmod 0o444).

    Only ever inside ``roots`` (the project and the inbox): anything else is refused. The
    check is lexical: resolve() is not, because an app-container launch (MSIX file
    virtualization) resolves files under AppData to another folder than their parent."""

    def norm(value: Path) -> str:
        return os.path.normcase(os.path.abspath(value))

    target = norm(path)
    if not any(target.startswith(norm(root) + os.sep) for root in roots):
        raise OSError(f"outside the project and inbox folders: {path}")
    if path.is_symlink() or getattr(path, "is_junction", lambda: False)():
        raise OSError(f"a link, not deleted: {path}")

    def writable(function: Callable[..., Any], target: str, _error: object) -> None:
        os.chmod(target, stat.S_IWRITE)
        function(target)

    if path.is_dir():
        shutil.rmtree(path, onexc=writable)
    elif path.exists():
        os.chmod(path, stat.S_IWRITE)
        path.unlink()


def inbox_files(data_root: Path, package_sha256: str) -> list[Path]:
    """The scan's files in the per-user inbox: raw package + metadata, report, transfers."""
    # metadata first: a raw package without its metadata is simply gone, metadata without its
    # package would make the index rebuild refuse the whole inbox
    files = [
        data_root / "raw" / f"{package_sha256}.json",
        data_root / "raw" / f"{package_sha256}.packscan",
        data_root / "reports" / f"{package_sha256}.json",
    ]
    for transfer in sorted((data_root / "transfers").glob("*.json")):
        try:
            value = json.loads(transfer.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if isinstance(value, dict) and value.get("package_sha256") == package_sha256:
            files += [transfer, data_root / "capture_inbox" / f"{transfer.stem}.packscan"]
    return [path for path in files if path.exists()]


class _Bridge(QObject):
    hashed = Signal(object)
    removed = Signal(object)


class ScanDeleter(QObject):
    """Runs one deletion at a time; ``finished`` carries the owner-facing status text."""

    finished = Signal(str, str)  # status text, package sha256

    def __init__(self, projects: Any, session: Callable[[], Any], parent: QObject | None = None):
        super().__init__(parent)
        self.projects = projects
        self.session = session  # the inbox session may be created after the window
        self.busy = False
        self._bridge = _Bridge(self)
        self._bridge.hashed.connect(self._forget)
        self._bridge.removed.connect(self._done)
        self._scan: tuple[str, str] | None = None
        self._root: Path | None = None  # the project the owner confirmed the delete in

    def start(self, capture_id: str, package_sha256: str) -> None:
        if self.busy:
            raise RuntimeError(tr("a scan is still being deleted"))
        layout = self.projects.layout
        root = None if layout is None else layout.root
        clouds: list[Path] = []
        if root is not None:
            going = self.projects.forget_scan(package_sha256, set(), dry_run=True)["files"]
            clouds = [*scan_builds(root, package_sha256), *(root / item for item in going)]
        self.busy, self._scan, self._root = True, (capture_id, package_sha256), root

        def work() -> None:
            try:
                result: object = cloud_digests(clouds)
            except Exception as error:  # shown, never lost on the worker
                result = error
            self._bridge.hashed.emit(result)

        threading.Thread(target=work, name="packlab-scan-delete", daemon=True).start()

    def _forget(self, digests: object) -> None:
        assert self._scan is not None
        capture_id, sha = self._scan
        if isinstance(digests, Exception):
            self._finish(tr("Delete scan failed: {error}").format(error=digests))
            return
        files: list[Path] = []
        archived: list[str] = []
        layout = self.projects.layout
        jobs = getattr(self.projects, "job_manager", None)
        if (None if layout is None else layout.root) != self._root:
            self._finish(
                tr("Delete scan: nothing deleted - the project changed meanwhile. Press again.")
            )
            return
        if jobs is not None and any(j.job_type in BUSY_JOB_TYPES for j in jobs.active_jobs()):
            self._finish(tr("Delete scan: nothing deleted - a build or Combine started meanwhile."))
            return
        roots: tuple[Path, ...] = ()
        try:
            if layout is not None:
                roots += (layout.root,)
                builds = scan_builds(layout.root, sha)
                forgotten = self.projects.forget_scan(sha, cast(set[str], digests))
                archived = forgotten["archived"]
                raw_copy = f"raw/captures/{sha}.packscan"
                from .provenance import ProvenanceManager

                ProvenanceManager(layout).forget_input(raw_copy)
                files += [layout.root / item for item in forgotten["files"]]
                files += [*builds, layout.root / raw_copy]
                masks = layout.root / "derived" / "station-masks" / sha  # PL-0530 corrections
                if masks.is_dir():
                    files.append(masks)
            session = self.session()
            if session is not None:
                index = session.receiver.ingest.index
                if index is not None:
                    index.remove(sha)
                session._summaries.pop(sha, None)
                roots += (Path(session.data_root),)
                files += inbox_files(Path(session.data_root), sha)
        except Exception as error:  # records may be partly dropped; files are all still there
            self._finish(
                tr(
                    "Delete scan stopped: {error}. No files were deleted; press Delete scan again."
                ).format(error=error)
            )
            return
        count = len(archived)

        def work() -> None:
            left = []
            for path in files:
                try:
                    _remove(path, roots)
                except OSError as error:
                    left.append(f"{path.name} ({error.strerror or error})")
            self._bridge.removed.emit((capture_id, count, left))

        threading.Thread(target=work, name="packlab-scan-delete", daemon=True).start()

    def _done(self, result: object) -> None:
        capture_id, archived, left = cast(tuple[str, int, list[str]], result)
        text = tr("Deleted scan {scan}.").format(scan=str(capture_id)[:8])
        if archived:
            text += " " + tr(
                "{count} Scan Master revision(s) made from it archived (Edit > Undo restores)."
            ).format(count=archived)
        if left:
            text += " " + tr("Could not delete: {files}").format(files=", ".join(left))
        self._finish(text)

    def _finish(self, text: str) -> None:
        sha = "" if self._scan is None else self._scan[1]
        self.busy, self._scan, self._root = False, None, None
        self.finished.emit(text, sha)
