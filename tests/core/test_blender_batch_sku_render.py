"""PL-0523 batch SKU x preset renders; Blender is mocked, never required."""

from __future__ import annotations

import hashlib
import json
import re
import zipfile
from pathlib import Path

import pytest

from packlab_core import blender_batch_render as batch
from packlab_core.blender_batch_render import (
    BLENDER_NOT_AVAILABLE,
    SCENE_PRESETS,
    BatchRenderItem,
    create_scene_preset,
    run_batch_renders,
)
from packlab_core.blender_scene_package import (
    BlenderScenePackageError,
    load_blender_scene_package,
)

ARTWORK = b"label-artwork-bytes"


def _canonical(value: object) -> bytes:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode()


def _scene_folder(root: Path, name: str, *, artwork: bool = True) -> Path:
    folder = root / name
    (folder / "assets").mkdir(parents=True, exist_ok=True)
    glb = b"glTF-fake-" + name.encode()
    (folder / "assets" / "model.glb").write_bytes(glb)
    assets = [
        {
            "project_relative_path": "assets/model.glb",
            "sha256": hashlib.sha256(glb).hexdigest(),
            "byte_length": len(glb),
            "roles": ["CAD_GLB"],
        }
    ]
    artworks = []
    if artwork:
        (folder / "assets" / "label-0.png").write_bytes(ARTWORK)
        digest = hashlib.sha256(ARTWORK).hexdigest()
        assets.append(
            {
                "project_relative_path": "assets/label-0.png",
                "sha256": digest,
                "byte_length": len(ARTWORK),
                "roles": ["ARTWORK"],
            }
        )
        artworks.append({"zone_id": "z", "artwork": {"content_sha256": digest}})
    body = {
        "contract": "packlab.blender-scene-package.v2",
        "source": {"design_model_revision_id": f"design-model:{name}"},
        "artworks": artworks,
        "assets": assets,
    }
    manifest = {"body": body, "content_sha256": hashlib.sha256(_canonical(body)).hexdigest()}
    (folder / "blender_scene_manifest.json").write_bytes(_canonical(manifest) + b"\n")
    return folder


class FakeBlender:
    """Writes what the real render stage writes: the PNG and its evidence sidecar."""

    def __init__(self, fail_preset: str | None = None) -> None:
        self.calls: list[str] = []
        self.fail_preset = fail_preset

    def __call__(self, executable, script, root, *, scene_result_relative_path, **_):
        name = Path(scene_result_relative_path).name.removesuffix(".scene.json")
        self.calls.append(f"{root.name}/{name}")
        source = Path(script).read_text("utf-8")
        assert "PACKLAB_BLENDER_RENDER_VALID" in source  # existing render stage reused
        if name == self.fail_preset:
            raise ValueError("blender_render_process_failed")
        manifest = json.loads((root / "blender_scene_manifest.json").read_bytes())
        png = b"\x89PNG\r\n\x1a\n" + f"{root.name}-{name}".encode()
        (root / "renders").mkdir(exist_ok=True)
        (root / "renders" / f"{name}.png").write_bytes(png)
        evidence = {
            "scene_package_sha256": manifest["content_sha256"],
            "render_preset_revision_id": re.search(
                r"blender-scene-preset:[0-9a-f]{64}", source
            ).group(0),
            "output": {"sha256": hashlib.sha256(png).hexdigest(), "width": 256, "height": 256},
            "blender": {"version_string": "5.2.0", "build_hash": "abc123"},
            "settings": {"engine": "BLENDER_EEVEE"},
        }
        (root / "renders" / f"{name}.render.json").write_text(json.dumps(evidence), "utf-8")


@pytest.fixture
def blender_exe(tmp_path: Path) -> Path:
    exe = tmp_path / "blender.exe"
    exe.write_bytes(b"fake blender")
    return exe


def _items(tmp_path: Path) -> list[BatchRenderItem]:
    return [
        BatchRenderItem("sku:povu-500ml", "sku-rev-1", _scene_folder(tmp_path / "in", "a")),
        BatchRenderItem("sku:povu-1l", "sku-rev-2", _scene_folder(tmp_path / "in", "b")),
    ]


def test_without_blender_reports_and_creates_nothing(tmp_path: Path) -> None:
    export = tmp_path / "dam"
    result = run_batch_renders(_items(tmp_path), ["shelf"], export, None)
    assert result["status"] == BLENDER_NOT_AVAILABLE and result["renders"] == []
    assert not export.exists()
    missing = run_batch_renders(_items(tmp_path), ["shelf"], export, tmp_path / "nope.exe")
    assert missing["status"] == BLENDER_NOT_AVAILABLE and not export.exists()


def test_batch_renders_every_sku_and_preset_into_dam_layout(tmp_path, blender_exe) -> None:
    fake = FakeBlender()
    export = tmp_path / "dam"
    items = _items(tmp_path)
    before = {p: p.read_bytes() for p in (tmp_path / "in").rglob("*") if p.is_file()}
    result = run_batch_renders(
        items,
        list(SCENE_PRESETS),
        export,
        blender_exe,
        width=256,
        height=256,
        packlab_commit="c" * 40,
        make_zip=True,
        render_executor=fake,
    )
    assert result["status"] == "COMPLETED"
    assert fake.calls == [
        f"{f}/{p}" for f in ("sku_povu-500ml", "sku_povu-1l") for p in SCENE_PRESETS
    ]
    assert {p: p.read_bytes() for p in (tmp_path / "in").rglob("*") if p.is_file()} == before
    assert not (export / ".work").exists()
    files = sorted(p.relative_to(export).as_posix() for p in export.rglob("*") if p.is_file())
    assert files == sorted(
        ["dam_manifest.json"]
        + [
            f"{f}/{p}.{x}"
            for f in ("sku_povu-500ml", "sku_povu-1l")
            for p in SCENE_PRESETS
            for x in ("png", "json")
        ]
    )
    record = json.loads((export / "sku_povu-1l" / "hand-held.json").read_text("utf-8"))
    png = (export / "sku_povu-1l" / "hand-held.png").read_bytes()
    assert record["sku_id"] == "sku:povu-1l" and record["sku_revision_id"] == "sku-rev-2"
    assert record["design_model_revision_id"] == "design-model:b"
    assert record["preset"]["name"] == "hand-held"
    assert record["artwork_sha256"] == [hashlib.sha256(ARTWORK).hexdigest()]
    assert record["image"]["sha256"] == hashlib.sha256(png).hexdigest()
    assert record["blender"]["version_string"] == "5.2.0"
    assert record["blender"]["build_hash"] == "abc123"
    assert record["blender"]["executable_sha256"] == hashlib.sha256(b"fake blender").hexdigest()
    assert record["note"] == "visual only, not dimensional truth"
    assert record["authority_limits"]["physical_accuracy_inferred"] is False
    dam = json.loads((export / "dam_manifest.json").read_text("utf-8"))
    assert dam["external_upload"] is False and len(dam["renders"]) == 6
    with zipfile.ZipFile(result["zip"]) as archive:
        assert "dam_manifest.json" in archive.namelist()
        assert "sku_povu-500ml/studio-white.png" in archive.namelist()


def test_failed_render_and_unlabelled_sku_are_recorded_and_batch_continues(
    tmp_path, blender_exe
) -> None:
    items = [
        BatchRenderItem("no-label", "r1", _scene_folder(tmp_path / "in", "x", artwork=False)),
        BatchRenderItem("ok", "r2", _scene_folder(tmp_path / "in", "y")),
    ]
    fake = FakeBlender(fail_preset="shelf")
    result = run_batch_renders(
        items,
        ["shelf", "studio-white"],
        tmp_path / "dam",
        blender_exe,
        width=256,
        height=256,
        render_executor=fake,
    )
    assert result["status"] == "COMPLETED_WITH_FAILURES"
    states = [(r["sku_id"], r["preset"]["name"], r["status"]) for r in result["renders"]]
    assert states == [
        ("no-label", "shelf", "FAILED"),
        ("no-label", "studio-white", "FAILED"),
        ("ok", "shelf", "FAILED"),
        ("ok", "studio-white", "RENDERED"),
    ]
    assert result["renders"][0]["error"] == "batch_sku_label_artwork_missing"
    assert not (tmp_path / "dam" / "ok" / "shelf.png").exists()


def test_cancel_stops_before_next_render_and_keeps_finished(tmp_path, blender_exe) -> None:
    fake = FakeBlender()
    result = run_batch_renders(
        _items(tmp_path),
        list(SCENE_PRESETS),
        tmp_path / "dam",
        blender_exe,
        width=256,
        height=256,
        make_zip=True,
        render_executor=fake,
        is_cancelled=lambda: len(fake.calls) >= 2,
    )
    assert result["status"] == "CANCELLED" and len(fake.calls) == 2
    assert [r["status"] for r in result["renders"]] == ["RENDERED", "RENDERED"]
    assert "zip" not in result and not (tmp_path / "dam" / ".work").exists()


def test_refuses_non_empty_export_and_unknown_preset(tmp_path, blender_exe) -> None:
    export = tmp_path / "dam"
    export.mkdir()
    (export / "keep.txt").write_text("owner file")
    with pytest.raises(batch.BatchRenderError, match="not_empty"):
        run_batch_renders(_items(tmp_path), ["shelf"], export, blender_exe)
    with pytest.raises(batch.BatchRenderError, match="preset_unknown"):
        run_batch_renders(_items(tmp_path), ["beach"], tmp_path / "x", blender_exe)


def test_tampered_scene_asset_or_manifest_is_refused(tmp_path, blender_exe) -> None:
    folder = _scene_folder(tmp_path / "in", "t")
    (folder / "assets" / "label-0.png").write_bytes(b"swapped artwork")
    result = run_batch_renders(
        [BatchRenderItem("t", "r", folder)],
        ["shelf"],
        tmp_path / "dam",
        blender_exe,
        render_executor=FakeBlender(),
    )
    assert result["renders"][0]["error"] == "batch_scene_asset_digest_mismatch"
    manifest = (folder / "blender_scene_manifest.json").read_bytes()
    with pytest.raises(BlenderScenePackageError):
        load_blender_scene_package(manifest.replace(b"design-model:t", b"design-model:u"))


def test_presets_are_distinct_camera_light_only_and_deterministic() -> None:
    revisions = (("design_model", "design-model:a"),)
    presets = [create_scene_preset(name, revisions) for name in SCENE_PRESETS]
    assert len({p.revision_id for p in presets}) == len(presets)
    assert len({p.camera_location for p in presets}) == len(presets)
    assert create_scene_preset("shelf", revisions) == presets[1]
    for preset in presets:
        assert preset.as_dict()["physical_measurement_inference"] is False
        assert all(light["energy_watts"] > 0 for light in preset.lights)


def test_cli_without_blender_exits_nonzero(tmp_path, monkeypatch, capsys) -> None:
    _scene_folder(tmp_path, "c")
    spec = tmp_path / "items.json"
    spec.write_text(
        json.dumps({"items": [{"sku_id": "c", "sku_revision_id": "r", "scene_folder": "c"}]})
    )
    monkeypatch.setattr(batch, "find_blender_executable", lambda _configured: None)
    assert batch.main([str(spec), str(tmp_path / "dam")]) == 1
    assert BLENDER_NOT_AVAILABLE in capsys.readouterr().out
    assert not (tmp_path / "dam").exists()
