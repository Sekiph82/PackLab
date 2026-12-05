"""PL-0491: Delete scan removes the scan and what was made only from it (fake engines)."""

from __future__ import annotations

import hashlib
import json

from PySide6.QtCore import Qt
from tests.studio.test_build_model import FakeBackend, _import, _pump, _window
from tests.studio.test_oval_bottle_family import _bottle_scan_master
from tests.transfer.test_loopback_receiver import _package

from packlab_studio.jobs import JobState

IDENTITY = [float(v) for v in (1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1, 0, 0, 0, 0, 1)]


def _select_scan(builds, digest: str) -> None:
    for row in range(builds.history.count()):
        scan = builds.history.item(row).data(Qt.ItemDataRole.UserRole)
        if scan and scan[1] == digest:
            builds.history.setCurrentRow(row)
            return
    raise AssertionError("scan not listed")


def _built(monkeypatch, tmp_path, repo_root, backend=None):
    package = _package(tmp_path / "scan.packscan", repo_root)
    digest = hashlib.sha256(package.read_bytes()).hexdigest()
    app, window, inbox, builds = _window(monkeypatch, tmp_path, backend or FakeBackend())
    _import(inbox, package)
    return app, window, inbox, builds, digest


def test_delete_scan_removes_inbox_project_copies_builds_and_combines(
    monkeypatch, tmp_path, repo_root
) -> None:
    app, window, inbox, builds, digest = _built(monkeypatch, tmp_path, repo_root)
    try:
        _pump(app, lambda: builds.result is not None)
        manager = window.project_manager
        layout = manager.layout
        workspace = builds.result.workspace_dir
        cloud = workspace / "outputs" / "scene_dense.ply"
        cloud_sha = hashlib.sha256(cloud.read_bytes()).hexdigest()
        # a Combine result made from this scan, and a Scan Master promoted from its cloud
        part = layout.path("derived", "parts/body-0123456789abcdef.ply")
        part.parent.mkdir(parents=True, exist_ok=True)
        part.write_bytes(cloud.read_bytes())
        manager.record_part_merge(
            "body",
            {
                "part": "body",
                "artifact_path": "derived/parts/body-0123456789abcdef.ply",
                "sources": [{"package_sha256": digest, "view": "upright"}],
            },
        )
        manager.set_scan_part_role(digest, "body")
        scan_master = _bottle_scan_master(manager.current.project_id, 30.0, 17.0, 2.0)
        manager.persist_scan_master_revision(
            scan_master,
            expected_revision=manager.current.revision,
            source_frame={"source_cloud_sha256": cloud_sha, "source_to_scan_master": IDENTITY},
        )
        inbox_root = tmp_path / "inbox"
        inbox_files = [
            inbox_root / "raw" / f"{digest}.packscan",
            inbox_root / "reports" / f"{digest}.json",
        ]
        assert all(path.is_file() for path in inbox_files)
        raw_copy = layout.path("raw", f"captures/{digest}.packscan")
        assert raw_copy.is_file()

        asked: list[str] = []
        window.confirm_scan_delete = lambda text: asked.append(text) or True
        window.refresh_builds()
        _select_scan(builds, digest)
        assert builds.delete_selected_button.isEnabled()
        builds.delete_selected_button.click()
        assert asked and "1 build(s)" in asked[0] and "cannot be restored" in asked[0]
        _pump(app, lambda: not window.scan_deleter.busy)

        assert builds.status.text().startswith("Deleted scan"), builds.status.text()
        assert "1 Scan Master revision(s)" in builds.status.text()
        assert not any(path.exists() for path in inbox_files)
        assert all(r.package_sha256 != digest for r in inbox.session.index_records())
        assert not raw_copy.exists() and not workspace.exists() and not part.exists()
        assert manager.part_merges() == {} and digest not in manager.scan_part_roles()
        provenance = json.loads(layout.path("derived", "provenance.json").read_text("utf-8"))
        assert digest not in json.dumps(provenance)
        assert manager.archived_scan_master_revision_ids() == [scan_master.revision_id]
        # the Scan Master's own files stay: the selection is archived, never dangling
        assert manager.selected_scan_master_revision().revision_id == scan_master.revision_id
        assert all(
            builds.history.item(r).data(Qt.ItemDataRole.UserRole) is None
            for r in range(builds.history.count())
        )

        assert manager.undo() is not None  # Edit > Undo un-archives
        assert manager.archived_scan_master_revision_ids() == []
        assert manager.redo() is not None
        assert manager.archived_scan_master_revision_ids() == [scan_master.revision_id]
    finally:
        window.close()
        app.processEvents()


def test_delete_scan_is_refused_while_a_build_runs_and_when_not_confirmed(
    monkeypatch, tmp_path, repo_root
) -> None:
    app, window, inbox, builds, digest = _built(
        monkeypatch, tmp_path, repo_root, FakeBackend(block_at="dense-point-cloud")
    )
    try:
        job_id = window.job_manager.jobs()[0].job_id
        _pump(app, lambda: "dense point cloud" in window.job_manager.get(job_id).message)
        asked: list[str] = []
        window.confirm_scan_delete = lambda text: asked.append(text) or True
        assert not window.delete_scan("ABCDEF12-x", digest)
        assert "wait until the running builds" in builds.status.text() and not asked
        builds.cancel_button.click()
        _pump(app, lambda: window.job_manager.get(job_id).state is JobState.CANCELLED)

        window.confirm_scan_delete = lambda text: asked.append(text) or False
        assert not window.delete_scan("ABCDEF12-x", digest)
        assert asked and not window.scan_deleter.busy
        assert (tmp_path / "inbox" / "raw" / f"{digest}.packscan").is_file()
        layout = window.project_manager.layout
        assert layout.path("raw", f"captures/{digest}.packscan").is_file()
    finally:
        window.close()
        app.processEvents()


def test_forget_scan_dry_run_names_files_and_commits_nothing(monkeypatch, tmp_path) -> None:
    from packlab_studio.project import ProjectManager

    manager = ProjectManager()
    manager.new_project(tmp_path / "p", "Synthetic")
    digest = "a" * 64
    manager.record_part_merge(
        "closure",
        {
            "part": "closure",
            "artifact_path": "derived/parts/closure-0123456789abcdef.ply",
            "sources": [{"package_sha256": digest}],
        },
    )
    revision = manager.current.revision
    going = manager.forget_scan(digest, set(), dry_run=True)
    assert going == {"files": ["derived/parts/closure-0123456789abcdef.ply"], "archived": []}
    assert manager.current.revision == revision and "closure" in manager.part_merges()
    assert manager.forget_scan("b" * 64, set()) == {"files": [], "archived": []}
    assert manager.current.revision == revision  # nothing from another scan: no commit
    manager.close()
