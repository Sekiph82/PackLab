"""PL-0491: Delete scan removes the scan and what was made only from it (fake engines)."""

from __future__ import annotations

import hashlib
import json

import pytest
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
        part.write_bytes(cloud.read_bytes() + b"combined result")  # its own digest
        part_sha = hashlib.sha256(part.read_bytes()).hexdigest()
        other = layout.path("derived", "parts/closure-fedcba9876543210.ply")
        other.write_bytes(b"another scan's Combine result")
        manager.record_part_merge(  # from another scan: must survive untouched
            "closure",
            {
                "part": "closure",
                "artifact_path": "derived/parts/closure-fedcba9876543210.ply",
                "sources": [{"package_sha256": "b" * 64, "view": "upright"}],
            },
        )
        manager.set_scan_part_role("b" * 64, "closure")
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
        from_combine = _bottle_scan_master(manager.current.project_id, 31.0, 17.0, 2.0)
        manager.persist_scan_master_revision(
            from_combine,
            expected_revision=manager.current.revision,
            source_frame={"source_cloud_sha256": part_sha, "source_to_scan_master": IDENTITY},
        )
        inbox_root = tmp_path / "inbox"
        inbox_files = [
            inbox_root / "raw" / f"{digest}.packscan",
            inbox_root / "reports" / f"{digest}.json",
        ]
        assert all(path.is_file() for path in inbox_files)
        raw_copy = layout.path("raw", f"captures/{digest}.packscan")
        assert raw_copy.is_file()
        # PL-0530: corrected station masks of this scan go with it; another scan's stay
        masks = layout.path("derived", f"station-masks/{digest}")
        masks.mkdir(parents=True)
        (masks / "corrections.json").write_text("{}", "utf-8")
        kept = layout.path("derived", f"station-masks/{'b' * 64}")
        kept.mkdir(parents=True)

        asked: list[str] = []
        window.confirm_scan_delete = lambda text: asked.append(text) or True
        window.refresh_builds()
        _select_scan(builds, digest)
        assert builds.delete_selected_button.isEnabled()
        builds.delete_selected_button.click()
        assert asked and "1 build(s)" in asked[0] and "cannot be restored" in asked[0]
        _pump(app, lambda: not window.scan_deleter.busy)

        assert builds.status.text().startswith("Deleted scan"), builds.status.text()
        assert "2 Scan Master revision(s)" in builds.status.text()
        assert not any(path.exists() for path in inbox_files)
        assert all(r.package_sha256 != digest for r in inbox.session.index_records())
        assert not raw_copy.exists() and not workspace.exists() and not part.exists()
        assert not masks.exists() and kept.is_dir()
        assert list(manager.part_merges()) == ["closure"] and other.is_file()
        assert manager.scan_part_roles() == {"b" * 64: "closure"}
        provenance = json.loads(layout.path("derived", "provenance.json").read_text("utf-8"))
        assert digest not in json.dumps(provenance)
        archived = [scan_master.revision_id, from_combine.revision_id]
        assert manager.archived_scan_master_revision_ids() == archived
        # the Scan Master's own files stay: the selection is archived, never dangling
        assert manager.selected_scan_master_revision().revision_id == from_combine.revision_id
        assert all(
            builds.history.item(r).data(Qt.ItemDataRole.UserRole) is None
            for r in range(builds.history.count())
        )

        assert manager.undo() is not None  # Edit > Undo un-archives
        assert manager.archived_scan_master_revision_ids() == []
        assert manager.redo() is not None
        assert manager.archived_scan_master_revision_ids() == archived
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


def test_a_tampered_project_file_never_steers_a_deletion_outside_the_project(tmp_path) -> None:
    from packlab_studio.project import ProjectManager
    from packlab_studio.scan_delete import _remove

    manager = ProjectManager()
    manager.new_project(tmp_path / "p", "Synthetic")
    outside = tmp_path / "outside.txt"
    outside.write_text("owner file")
    _, state = manager._read_authority(manager.layout)
    tampered = dict(state)
    tampered["part_merges"] = {
        "body": {
            "part": "body",
            "artifact_path": "../../outside.txt",
            "mesh_artifact_path": str(outside),
            "sources": [{"package_sha256": "a" * 64}],
        }
    }
    manager.commit_edit(tampered, expected_revision=manager.current.revision)
    assert manager.forget_scan("a" * 64, set())["files"] == []
    assert manager.part_merges() == {}  # the record still goes
    root = manager.layout.root
    with pytest.raises(OSError, match="outside the project"):
        _remove(root / "../outside.txt", (root,))
    with pytest.raises(OSError, match="outside the project"):
        _remove(root, (root,))  # never the project folder itself
    assert outside.read_text() == "owner file"
    manager.close()


def test_a_project_switch_while_hashing_deletes_nothing(monkeypatch, tmp_path, repo_root) -> None:
    app, window, inbox, builds, digest = _built(monkeypatch, tmp_path, repo_root)
    try:
        _pump(app, lambda: builds.result is not None)
        raw = tmp_path / "inbox" / "raw" / f"{digest}.packscan"
        window.confirm_scan_delete = lambda _text: True
        deleter = window.scan_deleter
        hashed = deleter._bridge.hashed
        hashed.disconnect(deleter._forget)  # hold the result until the project changed
        held: list[object] = []
        hashed.connect(held.append)
        assert window.delete_scan("ABCDEF12-x", digest)
        _pump(app, lambda: bool(held))
        window.new_project(tmp_path / "other", "Another project")
        deleter._forget(held[0])
        assert "project changed meanwhile" in builds.status.text() and not deleter.busy
        assert raw.is_file()
        assert any(r.package_sha256 == digest for r in inbox.session.index_records())
        _pump(app, lambda: not window.job_manager.active_jobs())  # the new project builds it
    finally:
        window.close()
        app.processEvents()


def test_the_guard_is_lexical_and_refuses_links(tmp_path, monkeypatch) -> None:
    """App-container launches resolve AppData files elsewhere: deleting must not depend on it."""
    import pathlib

    from packlab_studio.scan_delete import _remove

    root = tmp_path / "inbox"
    (root / "raw").mkdir(parents=True)
    inside = root / "raw" / "x.json"
    inside.write_text("{}")
    monkeypatch.setattr(pathlib.Path, "resolve", lambda self, strict=False: tmp_path / "elsewhere")
    _remove(inside, (root,))
    assert not inside.exists()
    monkeypatch.undo()
    outside = tmp_path / "outside"
    (outside / "keep.txt").parent.mkdir()
    (outside / "keep.txt").write_text("owner file")
    link = root / "raw" / "link"
    try:
        link.symlink_to(outside, target_is_directory=True)
    except OSError:  # no symlink right: a junction needs none (Windows)
        _winapi = pytest.importorskip("_winapi")
        _winapi.CreateJunction(str(outside), str(link))
    with pytest.raises(OSError, match="a link"):
        _remove(link, (root,))
    assert (outside / "keep.txt").read_text() == "owner file"
