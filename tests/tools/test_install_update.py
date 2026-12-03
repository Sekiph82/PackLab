"""PL-0516: side-by-side stage, atomic activate, one-step rollback, hash refusal (temp dirs only)."""

from __future__ import annotations

from pathlib import Path

import pytest
from tools.release import install_update as iu


def _payload(tmp: Path, version: str, body: str) -> Path:
    payload = tmp / f"payload-{version}"
    (payload / "app").mkdir(parents=True)
    (payload / "app" / "PackLab.exe").write_text(body, encoding="utf-8")
    (payload / "README.txt").write_text(version, encoding="utf-8")
    iu.write_manifest(payload, version)
    return payload


def test_update_then_rollback_keeps_one_previous(tmp_path: Path) -> None:
    root = tmp_path / "install"
    for n, version in enumerate(["1.0.0", "1.1.0", "1.2.0"]):
        assert iu.stage(root, _payload(tmp_path, version, f"build {n}")) == version
        assert iu.activate(root, version) == []
    assert iu.read_state(root) == {"current": "1.2.0", "previous": "1.1.0"}
    assert sorted(p.name for p in (root / "releases").iterdir()) == ["1.1.0", "1.2.0"]
    assert iu.rollback(root) == "1.1.0"
    assert iu.read_state(root) == {"current": "1.1.0", "previous": "1.2.0"}
    current = root / "releases" / iu.read_state(root)["current"]  # type: ignore[operator]
    assert (current / "app" / "PackLab.exe").read_text(encoding="utf-8") == "build 1"


def test_tampered_payload_and_staged_release_are_refused(tmp_path: Path) -> None:
    root = tmp_path / "install"
    payload = _payload(tmp_path, "2.0.0", "good")
    (payload / "app" / "PackLab.exe").write_text("evil", encoding="utf-8")
    with pytest.raises(iu.VerificationError, match="content differs"):
        iu.stage(root, payload)
    assert not (root / "releases" / "2.0.0").exists()

    iu.stage(root, _payload(tmp_path, "2.0.1", "good"))
    iu.activate(root, "2.0.1")
    iu.stage(root, _payload(tmp_path, "2.0.2", "good too"))
    (root / "releases" / "2.0.2" / "extra.dll").write_bytes(b"x")
    with pytest.raises(iu.VerificationError, match="unlisted file"):
        iu.activate(root, "2.0.2")
    assert iu.read_state(root)["current"] == "2.0.1"  # state untouched


def test_expected_manifest_digest_and_refusals(tmp_path: Path) -> None:
    root = tmp_path / "install"
    payload = _payload(tmp_path, "3.0.0", "x")
    digest = iu.write_manifest(payload, "3.0.0")
    with pytest.raises(iu.VerificationError, match="expected value"):
        iu.stage(root, payload, expect_manifest_sha256="0" * 64)
    iu.stage(root, payload, expect_manifest_sha256=digest)
    with pytest.raises(iu.InstallError, match="already staged"):
        iu.stage(root, payload)
    with pytest.raises(iu.InstallError, match="no previous"):
        iu.rollback(root)
    with pytest.raises(iu.InstallError, match="unsafe version"):
        iu.activate(root, "..")
    assert iu.main(["status", str(root)]) == 0
    assert iu.main(["activate", str(root), "9.9.9"]) == 2


def test_links_in_payload_are_refused(tmp_path: Path) -> None:
    from tests.ci.test_library_backup import _link

    payload = _payload(tmp_path, "4.0.0", "x")
    (tmp_path / "elsewhere").mkdir()
    _link(payload / "linked", tmp_path / "elsewhere")
    with pytest.raises(iu.InstallError, match="link"):
        iu.stage(tmp_path / "install", payload)
    assert iu.main(["stage", str(tmp_path / "install"), str(payload)]) == 2


def test_payload_root_that_is_a_link_is_refused(tmp_path: Path) -> None:
    from tests.ci.test_library_backup import _link

    real = _payload(tmp_path, "4.1.0", "x")  # valid on its own
    _link(tmp_path / "linked-payload", real)
    with pytest.raises(iu.InstallError, match="link"):
        iu.stage(tmp_path / "install", tmp_path / "linked-payload")
    assert not (tmp_path / "install" / "releases" / "4.1.0").exists()


def test_stage_fails_closed_when_the_copy_is_bad(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    root = tmp_path / "install"
    real_copytree = iu.shutil.copytree

    def corrupting_copytree(src: Path, dst: Path, **kwargs: bool) -> object:
        monkeypatch.undo()  # copytree recurses through the module global
        result = real_copytree(src, dst, **kwargs)
        Path(dst, "app", "PackLab.exe").write_text("bad", encoding="utf-8")
        return result

    monkeypatch.setattr(iu.shutil, "copytree", corrupting_copytree)
    with pytest.raises(iu.VerificationError, match="content differs"):
        iu.stage(root, _payload(tmp_path, "5.0.0", "good"))
    assert list((root / "releases").iterdir()) == []  # nothing staged, no temp left


def test_corrupt_state_and_renamed_release_are_refused(tmp_path: Path) -> None:
    import shutil

    root = tmp_path / "install"
    iu.stage(root, _payload(tmp_path, "6.0.0", "x"))
    iu.activate(root, "6.0.0")
    shutil.copytree(root / "releases" / "6.0.0", root / "releases" / "6.0.1")
    with pytest.raises(iu.VerificationError, match="differs from directory"):
        iu.activate(root, "6.0.1")
    assert iu.read_state(root)["current"] == "6.0.0"
    for corrupt in (
        "{not json",
        "[1]",
        '{"current": "../evil"}',
        '{"current": "6.0.0", "previous": 7}',
    ):
        (root / iu.STATE).write_text(corrupt, encoding="utf-8")
        with pytest.raises(iu.InstallError, match="corrupt"):
            iu.read_state(root)
        assert iu.main(["status", str(root)]) == 2
        assert iu.main(["rollback", str(root)]) == 2
