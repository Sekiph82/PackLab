"""PL-0516: server backup/verify/restore round trip and refusals."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from packlab_server import backup
from packlab_server.store import LibraryStore


def _seed(root: Path) -> LibraryStore:
    """A live store with a released item, a draft, an observation and two objects."""
    store = LibraryStore(root)
    mesh = store.put_object(b"synthetic mesh bytes")
    label = store.put_object(b"synthetic label bytes")
    item = store.create_item("ann", "bottle", "HDPE 1L", {"height_mm": 240.0}, [mesh])
    store.release("ann", item["id"], item["version"], "DESIGN_NOMINAL")
    store.add_observation("wes", "warehouse", item["id"], 1, "fit", "fits carton 12x")
    store.create_item("ann", "label", "Front label", {"width_mm": 80.0}, [label])
    return store


def _snapshot(store: LibraryStore) -> dict[str, Any]:
    return {
        "items": store.list_items(include_drafts=True),
        "feed": store.feed(0, limit=1000),
        "objects": {
            sha: store.object_path(sha).read_bytes()
            for item in store.list_items(include_drafts=True)
            for rev in item["revisions"]
            for sha in rev["assets"]
        },
    }


def test_round_trip_restores_items_revisions_feed_and_objects(tmp_path: Path) -> None:
    live = _seed(tmp_path / "live")
    try:  # backup taken while the store is open (online)
        digest = backup.create(tmp_path / "live", tmp_path / "bk")
        expected = _snapshot(live)
    finally:
        live.close()
    summary = backup.verify(tmp_path / "bk", expect_manifest_sha256=digest)
    assert summary == {"items": 2, "feed_high_watermark": 4, "objects": 2}
    backup.restore(tmp_path / "bk", tmp_path / "restored", expect_manifest_sha256=digest)
    restored = LibraryStore(tmp_path / "restored")
    try:
        assert _snapshot(restored) == expected
        assert len(expected["objects"]) == 2
    finally:
        restored.close()


def test_tampered_object_is_refused_and_nothing_is_restored(tmp_path: Path) -> None:
    _seed(tmp_path / "live").close()
    backup.create(tmp_path / "live", tmp_path / "bk")
    obj = next(p for p in (tmp_path / "bk" / "objects").rglob("*") if p.is_file())
    obj.write_bytes(b"tampered")
    with pytest.raises(backup.VerificationError, match="content differs"):
        backup.restore(tmp_path / "bk", tmp_path / "restored")
    assert {p.name for p in tmp_path.iterdir()} == {"bk", "live"}  # no target, no temp left


def test_rewritten_manifest_is_caught_only_by_the_off_band_digest(tmp_path: Path) -> None:
    _seed(tmp_path / "live").close()
    digest = backup.create(tmp_path / "live", tmp_path / "bk")
    manifest_path = tmp_path / "bk" / backup.MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["created_at"] = 0.0
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    backup.verify(tmp_path / "bk")  # still self-consistent
    with pytest.raises(backup.VerificationError, match="expected value"):
        backup.verify(tmp_path / "bk", expect_manifest_sha256=digest)


def test_unlisted_file_and_unsafe_manifest_path_are_refused(tmp_path: Path) -> None:
    _seed(tmp_path / "live").close()
    backup.create(tmp_path / "live", tmp_path / "bk")
    (tmp_path / "bk" / "extra.bin").write_bytes(b"x")
    with pytest.raises(backup.VerificationError, match="unlisted file"):
        backup.verify(tmp_path / "bk")
    (tmp_path / "bk" / "extra.bin").unlink()
    manifest_path = tmp_path / "bk" / backup.MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    manifest["files"]["../escape"] = {"sha256": "0" * 64, "size": 0}
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(backup.VerificationError, match="disallowed path"):
        backup.verify(tmp_path / "bk")


def test_restore_refuses_a_live_data_dir_and_create_refuses_existing_dest(tmp_path: Path) -> None:
    _seed(tmp_path / "live").close()
    backup.create(tmp_path / "live", tmp_path / "bk")
    before = (tmp_path / "live" / "library.sqlite3").read_bytes()
    with pytest.raises(backup.BackupError, match="not an empty directory"):
        backup.restore(tmp_path / "bk", tmp_path / "live")
    assert (tmp_path / "live" / "library.sqlite3").read_bytes() == before
    with pytest.raises(backup.BackupError, match="already exists"):
        backup.create(tmp_path / "live", tmp_path / "bk")
    (tmp_path / "empty").mkdir()
    backup.restore(tmp_path / "bk", tmp_path / "empty")  # an empty directory is fine
    assert (tmp_path / "empty" / "library.sqlite3").is_file()


def test_cli_exit_codes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    _seed(tmp_path / "live").close()
    assert backup.main(["create", str(tmp_path / "live"), str(tmp_path / "bk")]) == 0
    digest = capsys.readouterr().out.strip().split("manifest_sha256=")[1]
    assert backup.main(["verify", str(tmp_path / "bk"), "--expect-manifest-sha256", digest]) == 0
    assert backup.main(["verify", str(tmp_path / "bk"), "--expect-manifest-sha256", "0" * 64]) == 1
    assert backup.main(["restore", str(tmp_path / "bk"), str(tmp_path / "live")]) == 2
    assert backup.main(["restore", str(tmp_path / "bk"), str(tmp_path / "new")]) == 0


def test_link_or_junction_anywhere_in_the_backup_is_refused(tmp_path: Path) -> None:
    from tests.ci.test_library_backup import _link

    _seed(tmp_path / "live").close()
    backup.create(tmp_path / "live", tmp_path / "bk")
    (tmp_path / "elsewhere").mkdir()
    _link(tmp_path / "bk" / "objects" / "zz", tmp_path / "elsewhere")  # an (empty) linked dir
    with pytest.raises(backup.VerificationError, match="link or junction"):
        backup.verify(tmp_path / "bk")
    with pytest.raises(backup.VerificationError, match="link or junction"):
        backup.restore(tmp_path / "bk", tmp_path / "restored")
    assert not (tmp_path / "restored").exists()


def test_revision_referencing_a_missing_object_is_refused(tmp_path: Path) -> None:
    _seed(tmp_path / "live").close()
    backup.create(tmp_path / "live", tmp_path / "bk")
    manifest_path = tmp_path / "bk" / backup.MANIFEST
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    rel = next(r for r in manifest["files"] if r.startswith("objects/"))
    del manifest["files"][rel]
    (tmp_path / "bk" / rel).unlink()
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    with pytest.raises(backup.VerificationError, match="reference missing objects"):
        backup.verify(tmp_path / "bk")


def test_restore_fails_closed_when_the_staged_copy_is_bad(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    import shutil

    _seed(tmp_path / "live").close()
    backup.create(tmp_path / "live", tmp_path / "bk")
    real_copytree = shutil.copytree

    def corrupting_copytree(src: Path, dst: Path) -> object:
        monkeypatch.undo()  # copytree recurses through the module global
        result = real_copytree(src, dst)
        next(p for p in Path(dst, "objects").rglob("*") if p.is_file()).write_bytes(b"bad")
        return result

    monkeypatch.setattr(shutil, "copytree", corrupting_copytree)
    with pytest.raises(backup.VerificationError, match="content differs"):
        backup.restore(tmp_path / "bk", tmp_path / "restored")
    assert {p.name for p in tmp_path.iterdir()} == {"bk", "live"}  # no target, no temp left
