"""Batch SKU x scene-preset renders through the existing Blender render path (PL-0523).

Each render is one separate, sequential Blender process running PackLab's fixed scene runner
and render stage (``blender_render``); no new Blender-API code is added here. Scene presets
are camera and light placements only (no scene assets). The output is a DAM hand-off folder
(optionally zipped) of PNGs plus one JSON manifest per render; nothing is uploaded anywhere.
Renders are visual only, not dimensional truth.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import shutil
import stat
import sys
from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from .blender_capability import BlenderCapabilityStatus, _select_executable, discover_blender
from .blender_render import BlenderRenderRequest, build_blender_render_runner, run_blender_render
from .blender_render_preset import BlenderRenderPreset, create_blender_render_preset
from .blender_scene_package import (
    BLENDER_SCENE_MANIFEST_FILENAME,
    BlenderScenePackage,
    _safe_relative_path,
    load_blender_scene_package,
)

BATCH_RENDER_CONTRACT = "packlab.batch-sku-render.v1"
DAM_HANDOFF_CONTRACT = "packlab.dam-handoff.v1"
SCENE_PRESET_CONTRACT = "packlab.blender-scene-preset.v1"
BLENDER_NOT_AVAILABLE = "BLENDER_NOT_AVAILABLE"
VISUAL_ONLY = "visual only, not dimensional truth"
DAM_MANIFEST_FILENAME = "dam_manifest.json"
_WORK_FOLDER = ".work"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
# The render stage re-frames the camera and scales the lights from the real scene meshes,
# so presets are authored on a nominal unit box; they carry no product dimension.
_UNIT_BOX = ((-0.5, -0.5, -0.5), (0.5, 0.5, 0.5))

# name -> (description, camera direction from the product, lights). A light is
# (name, location relative to the unit box centre, watts at a 3 m scene, size, rgb).
SCENE_PRESETS: dict[str, tuple[str, tuple[float, float, float], tuple[Any, ...]]] = {
    "studio-white": (
        "High-key even studio light, straight-on; transparent background for white packshots.",
        (0.0, -1.0, 0.12),
        (
            ("KEY", (-1.6, -2.0, 2.0), 1100.0, 1.6, (1.0, 1.0, 1.0)),
            ("FILL", (1.8, -1.6, 0.6), 900.0, 1.6, (1.0, 1.0, 1.0)),
            ("TOP", (0.0, 0.0, 2.4), 600.0, 1.4, (1.0, 1.0, 1.0)),
        ),
    ),
    "shelf": (
        "Eye-level retail-shelf angle under overhead store lighting (no shelf geometry).",
        (0.0, -1.0, 0.04),
        (
            ("TOP_FRONT", (0.0, -1.2, 2.6), 1300.0, 2.0, (1.0, 0.98, 0.95)),
            ("TOP_BACK", (0.0, 1.0, 2.6), 700.0, 2.0, (1.0, 0.98, 0.95)),
            ("FILL", (0.0, -2.4, 0.4), 300.0, 1.2, (1.0, 1.0, 1.0)),
        ),
    ),
    "hand-held": (
        "Close three-quarter view from above, as if held in hand; warm side-window key.",
        (0.55, -1.0, 0.55),
        (
            ("KEY", (-2.2, -0.8, 1.2), 1300.0, 1.4, (1.0, 0.94, 0.86)),
            ("FILL", (1.6, -1.6, 0.4), 350.0, 1.2, (1.0, 1.0, 1.0)),
            ("RIM", (0.6, 2.0, 1.6), 700.0, 1.0, (1.0, 1.0, 1.0)),
        ),
    ),
}

_AUTHORITY_LIMITS = {
    "visual_only_not_dimensional_truth": True,
    "derived_presentation_only": True,
    "physical_accuracy_inferred": False,
    "physical_fit_verified": False,
    "material_certified": False,
    "print_ready": False,
    "manufacturing_approval_inferred": False,
}


class BatchRenderError(ValueError):
    """Raised when batch inputs or the export folder are unusable."""


@dataclass(frozen=True, slots=True)
class BatchRenderItem:
    """One SKU: its packaging-library ids and a prepared Blender scene folder.

    ``scene_folder`` holds ``blender_scene_manifest.json`` and the assets it references, as
    written by Labels > Render mockup (``DesignWorkbench.prepare_mockup``).
    """

    sku_id: str
    sku_revision_id: str
    scene_folder: Path


def create_scene_preset(
    name: str, source_revisions: tuple[tuple[str, str], ...]
) -> BlenderRenderPreset:
    """A named camera/light preset in the existing render-preset shape, digest-identified."""
    if name not in SCENE_PRESETS:
        raise BatchRenderError("batch_scene_preset_unknown")
    _description, direction, light_specs = SCENE_PRESETS[name]
    base = create_blender_render_preset(*_UNIT_BOX, "FRONT", source_revisions)
    center = base.camera_target
    distance = math.dist(base.camera_location, center)
    length = math.hypot(*direction)
    camera = tuple(c + d / length * distance for c, d in zip(center, direction, strict=True))
    lights = tuple(
        {
            "name": light,
            "location": [c + r for c, r in zip(center, relative, strict=True)],
            "energy_watts": watts,
            "size": size,
            "color": list(rgb),
            "target": list(center),
        }
        for light, relative, watts, size, rgb in light_specs
    )
    preset = replace(
        base,
        revision_id="",
        contract=SCENE_PRESET_CONTRACT,
        view=name.upper().replace("-", "_"),
        camera_location=(camera[0], camera[1], camera[2]),
        lights=lights,
    )
    identity = preset.as_dict()
    identity.pop("revision_id")
    digest = hashlib.sha256(
        json.dumps(identity, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()
    return replace(preset, revision_id="blender-scene-preset:" + digest)


def find_blender_executable(configured: str | Path | None = None) -> Path | None:
    """Owner-installed Blender 5.x (configured path, PATH, standard folders) or ``None``."""
    if discover_blender(configured).status is not BlenderCapabilityStatus.READY:
        return None
    selected = _select_executable(configured, shutil.which, sys.platform, os.environ)
    return selected[0] if selected is not None else None


def run_batch_renders(
    items: Sequence[BatchRenderItem],
    preset_names: Sequence[str],
    export_folder: str | Path,
    executable: Path | None,
    *,
    width: int = 1024,
    height: int = 1024,
    samples: int = 32,
    timeout_seconds: float = 300.0,
    packlab_commit: str | None = None,
    make_zip: bool = False,
    is_cancelled: Callable[[], bool] = lambda: False,
    render_executor: Callable[..., Any] | None = None,
) -> dict[str, Any]:
    """Render every item x preset sequentially into a DAM hand-off folder.

    Without Blender nothing is created and ``status`` is ``BLENDER_NOT_AVAILABLE``. A failed
    render is recorded and the batch continues; cancelling (``is_cancelled`` or Ctrl+C)
    stops before the next render, removes the partial one and keeps finished renders.
    """
    if executable is None or not Path(executable).is_file():
        return {"contract": DAM_HANDOFF_CONTRACT, "status": BLENDER_NOT_AVAILABLE, "renders": []}
    if not items or not preset_names:
        raise BatchRenderError("batch_empty")
    for name in preset_names:
        if name not in SCENE_PRESETS:
            raise BatchRenderError("batch_scene_preset_unknown")
    folders = [_folder_name(item.sku_id) for item in items]
    if len({folder.casefold() for folder in folders}) != len(folders):  # Windows is case-blind
        raise BatchRenderError("batch_sku_folder_collision")
    request = BlenderRenderRequest(width, height, samples, timeout_seconds)  # validates
    export = Path(export_folder)
    if export.exists() and (not export.is_dir() or any(export.iterdir())):
        raise BatchRenderError("batch_export_folder_not_empty")
    if make_zip and Path(f"{export}.zip").exists():
        raise BatchRenderError("batch_export_zip_exists")
    if render_executor is None:
        render_executor = run_blender_render
    export.mkdir(parents=True, exist_ok=True)
    with Path(executable).open("rb") as handle:
        executable_sha256 = hashlib.file_digest(handle, "sha256").hexdigest()

    renders: list[dict[str, Any]] = []
    status = "COMPLETED"
    work_root = export / _WORK_FOLDER
    try:
        for item, folder in zip(items, folders, strict=True):
            try:
                package, artwork_sha256 = _stage_scene(item, work_root / folder)
            except Exception as error:  # one bad SKU must not abort the batch
                renders.extend(_failed(item, name, error) for name in preset_names)
                continue
            for name in preset_names:
                if is_cancelled():
                    raise KeyboardInterrupt
                try:
                    renders.append(
                        _render_one(
                            item,
                            folder,
                            name,
                            package,
                            artwork_sha256,
                            work_root / folder,
                            export,
                            executable,
                            executable_sha256,
                            request,
                            packlab_commit,
                            render_executor,
                        )
                    )
                except Exception as error:
                    renders.append(_failed(item, name, error))
    except KeyboardInterrupt:
        status = "CANCELLED"
    finally:
        shutil.rmtree(work_root, ignore_errors=True)
    if status == "COMPLETED" and any(render["status"] != "RENDERED" for render in renders):
        status = "COMPLETED_WITH_FAILURES"
    manifest = {
        "contract": DAM_HANDOFF_CONTRACT,
        "status": status,
        "note": VISUAL_ONLY,
        "layout": "<sku folder>/<preset>.png + <sku folder>/<preset>.json, one per render",
        "presets": {name: SCENE_PRESETS[name][0] for name in preset_names},
        "renders": renders,
        "authority_limits": _AUTHORITY_LIMITS,
        "external_upload": False,
        "dam_integration": "OUT_OF_SCOPE_LOCAL_FOLDER_ONLY",
    }
    (export / DAM_MANIFEST_FILENAME).write_text(_json(manifest), encoding="utf-8")
    if make_zip and status == "COMPLETED":
        manifest["zip"] = shutil.make_archive(str(export), "zip", export)
    return manifest


def _stage_scene(item: BatchRenderItem, work: Path) -> tuple[BlenderScenePackage, list[str]]:
    """Copy the manifest and its digest-checked assets so the source folder is never written."""
    if not isinstance(item.sku_revision_id, str) or not item.sku_revision_id:
        raise BatchRenderError("batch_sku_revision_missing")
    source = Path(item.scene_folder).resolve(strict=True)
    manifest_bytes = _read_regular(source, (BLENDER_SCENE_MANIFEST_FILENAME,))
    package = load_blender_scene_package(manifest_bytes)
    body = package.manifest()["body"]
    if (
        not isinstance(body, dict)
        or not isinstance(body.get("source"), dict)
        or not isinstance(body.get("artworks", []), list)
        or not isinstance(body.get("assets", []), list)
        or not all(isinstance(entry, dict) for entry in body.get("assets", []))
    ):
        raise BatchRenderError("batch_scene_manifest_shape_invalid")
    artwork_sha256 = sorted(
        {
            str(artwork["artwork"]["content_sha256"])
            for artwork in body.get("artworks", [])
            if isinstance(artwork, dict) and isinstance(artwork.get("artwork"), dict)
        }
    )
    if not artwork_sha256:
        raise BatchRenderError("batch_sku_label_artwork_missing")
    work.mkdir(parents=True)
    work = work.resolve(strict=True)
    (work / BLENDER_SCENE_MANIFEST_FILENAME).write_bytes(manifest_bytes)
    for asset in body.get("assets", []):
        try:  # same safe-relative rule as the scene package: no '\', ':', '..' or root
            parts = _safe_relative_path(asset.get("project_relative_path"))
        except ValueError as error:
            raise BatchRenderError("batch_scene_asset_path_invalid") from error
        data = _read_regular(source, parts)
        if hashlib.sha256(data).hexdigest() != asset.get("sha256") or len(data) != asset.get(
            "byte_length"
        ):
            raise BatchRenderError("batch_scene_asset_digest_mismatch")
        target = work.joinpath(*parts)
        target.parent.mkdir(parents=True, exist_ok=True)
        if not target.resolve().is_relative_to(work):
            raise BatchRenderError("batch_scene_asset_path_invalid")
        target.write_bytes(data)
    return package, artwork_sha256


def _read_regular(root: Path, parts: tuple[str, ...]) -> bytes:
    """Bytes of a regular, non-symlink file that resolves inside ``root``."""
    path = root.joinpath(*parts)
    if (
        any(root.joinpath(*parts[: index + 1]).is_symlink() for index in range(len(parts)))
        or not stat.S_ISREG(path.lstat().st_mode)
        or not path.resolve(strict=True).is_relative_to(root)
    ):
        raise BatchRenderError("batch_scene_file_not_regular_inside_folder")
    return path.read_bytes()


def _render_one(
    item: BatchRenderItem,
    folder: str,
    name: str,
    package: BlenderScenePackage,
    artwork_sha256: list[str],
    work: Path,
    export: Path,
    executable: Path,
    executable_sha256: str,
    request: BlenderRenderRequest,
    packlab_commit: str | None,
    render_executor: Callable[..., Any],
) -> dict[str, Any]:
    body = package.manifest()["body"]
    assert isinstance(body, dict)
    sources = body["source"]
    revisions = tuple(
        sorted(
            (key.removesuffix("_revision_id"), str(value))
            for key, value in sources.items()
            if key.endswith("_revision_id")
        )
    )
    preset = create_scene_preset(name, revisions)
    request = replace(
        request,
        output_relative_path=f"renders/{name}.png",
        evidence_relative_path=f"renders/{name}.render.json",
    )
    script = work / f"{name}_render_runner.py"
    script.write_bytes(build_blender_render_runner(package, preset, request))
    render_executor(
        executable,
        script,
        work,
        manifest_relative_path=BLENDER_SCENE_MANIFEST_FILENAME,
        scene_result_relative_path=f"renders/{name}.scene.json",
        timeout_seconds=request.timeout_seconds,
    )
    image = (work / request.output_relative_path).read_bytes()
    evidence = json.loads((work / request.evidence_relative_path).read_text("utf-8"))
    output = evidence.get("output") if isinstance(evidence, dict) else None
    if not isinstance(output, dict):
        raise BatchRenderError("batch_render_evidence_invalid")
    image_sha256 = hashlib.sha256(image).hexdigest()
    if (
        evidence.get("scene_package_sha256") != package.manifest()["content_sha256"]
        or evidence.get("render_preset_revision_id") != preset.revision_id
        or output.get("sha256") != image_sha256
        or (output.get("width"), output.get("height")) != (request.width, request.height)
        or not isinstance(evidence.get("blender"), dict)
    ):
        raise BatchRenderError("batch_render_evidence_invalid")
    record = {
        "contract": BATCH_RENDER_CONTRACT,
        "status": "RENDERED",
        "note": VISUAL_ONLY,
        "sku_id": item.sku_id,
        "sku_revision_id": item.sku_revision_id,
        "design_model_revision_id": sources.get("design_model_revision_id"),
        "preset": {
            "name": name,
            "revision_id": preset.revision_id,
            "description": SCENE_PRESETS[name][0],
        },
        "artwork_sha256": artwork_sha256,
        "image": {
            "relative_path": f"{folder}/{name}.png",
            "sha256": image_sha256,
            "byte_length": len(image),
            "width": request.width,
            "height": request.height,
            "media_type": "image/png",
            "transparent_background": True,
        },
        "blender": {**evidence["blender"], "executable_sha256": executable_sha256},
        "render_settings": evidence.get("settings"),
        "scene_package_revision_id": package.revision_id,
        "scene_package_sha256": package.manifest()["content_sha256"],
        "packlab_commit": packlab_commit,
        "authority_limits": _AUTHORITY_LIMITS,
    }
    # JSON first, then PNG; an interrupted pair is removed so no image lacks its manifest.
    (export / folder).mkdir(exist_ok=True)
    pair = (export / folder / f"{name}.json", export / folder / f"{name}.png")
    try:
        pair[0].write_text(_json(record), encoding="utf-8")
        pair[1].write_bytes(image)
    except BaseException:
        for path in pair:
            path.unlink(missing_ok=True)
        raise
    return {
        key: record[key]
        for key in ("status", "sku_id", "sku_revision_id", "preset", "image", "artwork_sha256")
    } | {"manifest_relative_path": f"{folder}/{name}.json"}


def _failed(item: BatchRenderItem, name: str, error: BaseException) -> dict[str, Any]:
    return {
        "status": "FAILED",
        "sku_id": item.sku_id,
        "sku_revision_id": item.sku_revision_id,
        "preset": {"name": name},
        "error": _error_code(error),
    }


def _error_code(error: BaseException) -> str:
    """PackLab refusal codes verbatim; anything else by type only (no local paths or names)."""
    text = str(error)
    if isinstance(error, ValueError) and re.fullmatch(r"[a-z][a-z0-9_]{2,80}", text):
        return text
    return type(error).__name__


def _folder_name(sku_id: str) -> str:
    if not isinstance(sku_id, str) or not sku_id.strip():
        raise BatchRenderError("batch_sku_id_missing")
    folder = re.sub(r"[^A-Za-z0-9_.-]", "_", sku_id.strip())[:100].strip(".")
    if not folder:
        raise BatchRenderError("batch_sku_id_unusable")
    return folder


def _json(value: object) -> str:
    return json.dumps(value, indent=2, sort_keys=True, allow_nan=False) + "\n"


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m packlab_core.blender_batch_render",
        description="Batch SKU x preset Blender renders into a local DAM hand-off folder "
        f"({VISUAL_ONLY}).",
    )
    parser.add_argument(
        "items",
        type=Path,
        help='JSON file: {"items": [{"sku_id", "sku_revision_id", "scene_folder"}]}; a '
        "relative scene_folder is resolved against the JSON file's folder",
    )
    parser.add_argument("export_folder", type=Path, help="new or empty output folder")
    parser.add_argument(
        "--preset", action="append", choices=sorted(SCENE_PRESETS), help="default: all"
    )
    parser.add_argument("--blender", help="Blender executable (default: discover)")
    parser.add_argument("--size", type=int, default=1024)
    parser.add_argument("--samples", type=int, default=32)
    parser.add_argument("--packlab-commit")
    parser.add_argument("--zip", action="store_true")
    args = parser.parse_args(argv)
    document = json.loads(args.items.read_text("utf-8"))
    items = [
        BatchRenderItem(
            str(entry["sku_id"]),
            str(entry["sku_revision_id"]),
            args.items.parent / entry["scene_folder"],
        )
        for entry in document["items"]
    ]
    result = run_batch_renders(
        items,
        args.preset or list(SCENE_PRESETS),
        args.export_folder,
        find_blender_executable(args.blender),
        width=args.size,
        height=args.size,
        samples=args.samples,
        packlab_commit=args.packlab_commit,
        make_zip=args.zip,
    )
    summary = {key: result[key] for key in ("status", "renders") if key in result}
    print(json.dumps(summary | {"zip": result.get("zip")}, indent=2))
    return 0 if result["status"] == "COMPLETED" else 1


if __name__ == "__main__":
    raise SystemExit(main())
