"""PL-0530: operator corrections of capture-station object masks, kept in the project.

A station photo whose mask cannot be made by keying out the backdrop (or whose package or
made mask is wrong) is corrected by the operator on the Mask Correction page. The corrected
mask is saved next to the project's copy of the scan, never inside the package:

    <project>/derived/station-masks/<package sha256>/<image stem>.png
    <project>/derived/station-masks/<package sha256>/corrections.json

The manifest records, per photo, the mask's SHA-256 and size, what it was corrected from
(``package``, ``made`` or ``blank``) with that mask's SHA-256, the editor label and the time.
A build uses a correction before the package's mask and before a made one; a mask file that
no longer matches its recorded SHA-256 stops the build instead of being used.

Masks are 8-bit grayscale, 255 object, 0 background, the photo's stored (unturned) size.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import uuid
from dataclasses import asdict, dataclass
from pathlib import Path, PurePosixPath

import cv2
import numpy as np

from .manual_mask_correction import _editor_id, _timestamp
from .station_masks import StationMaskError

SCHEMA = "packlab.station-mask-corrections.v1"
MANIFEST = "corrections.json"
BASES = ("package", "made", "blank")
MIN_OBJECT = 0.001  # of the photo: a corrected mask must keep some object
_IMAGE = re.compile(r"^images/[^/\\:]{1,200}$")  # no NTFS streams
_SHA256 = re.compile(r"^[0-9a-f]{64}$")


@dataclass(frozen=True, slots=True)
class MaskCorrection:
    image_path: str  # the photo's package path, "images/<file>"
    mask_file: str  # "<image stem>.png" in the corrections folder
    mask_sha256: str
    width: int
    height: int
    base: str  # what was corrected: package | made | blank
    base_sha256: str | None
    editor_id: str
    created_at: str


def corrections_dir(derived_root: Path, package_sha256: str) -> Path:
    """The corrections folder of one scan inside the project's ``derived`` area."""
    if not _SHA256.fullmatch(package_sha256):
        raise StationMaskError("the scan digest is invalid")
    return derived_root / "station-masks" / package_sha256


def mask_file_name(image_path: str) -> str:
    if not _IMAGE.fullmatch(image_path) or image_path.endswith((".", " ")):
        raise StationMaskError("the photo path is not a package photo")
    return f"{PurePosixPath(image_path).stem}.png"


def _write_atomic(target: Path, data: bytes) -> None:
    staging = target.with_name(f".{target.name}.{uuid.uuid4().hex}.tmp")
    try:
        with staging.open("wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(staging, target)
    finally:
        staging.unlink(missing_ok=True)


def load_corrections(folder: Path) -> dict[str, MaskCorrection]:
    """{image path: correction} of a scan; empty when nothing was corrected."""
    manifest = folder / MANIFEST
    if not manifest.is_file():
        return {}
    try:
        data = json.loads(manifest.read_text("utf-8"))
        if data.get("schema") != SCHEMA or not isinstance(data.get("masks"), list):
            raise ValueError("unknown schema")
        corrections: dict[str, MaskCorrection] = {}
        for entry in data["masks"]:
            item = MaskCorrection(**entry)
            if (
                mask_file_name(item.image_path) != item.mask_file
                or not _SHA256.fullmatch(item.mask_sha256)
                or item.base not in BASES
                or (item.base_sha256 is not None and not _SHA256.fullmatch(item.base_sha256))
                or not isinstance(item.width, int)
                or not isinstance(item.height, int)
                or item.width < 1
                or item.height < 1
                or item.image_path in corrections
            ):
                raise ValueError(f"invalid entry for {item.image_path!r}")
            corrections[item.image_path] = item
    except (OSError, ValueError, TypeError, AttributeError) as error:
        raise StationMaskError(f"the saved mask corrections cannot be read ({error})") from error
    return corrections


def manifest_sha256(folder: Path) -> str | None:
    manifest = folder / MANIFEST
    return hashlib.sha256(manifest.read_bytes()).hexdigest() if manifest.is_file() else None


def read_corrected_mask(folder: Path, correction: MaskCorrection) -> bytes:
    """The saved mask's PNG bytes, refused when the file changed since it was saved."""
    try:
        data = (folder / correction.mask_file).read_bytes()
    except OSError as error:
        raise StationMaskError("the corrected mask is missing") from error
    if hashlib.sha256(data).hexdigest() != correction.mask_sha256:
        raise StationMaskError("the corrected mask changed since it was saved")
    return data


def _save_manifest(folder: Path, corrections: dict[str, MaskCorrection]) -> None:
    body = {
        "schema": SCHEMA,
        "masks": [asdict(corrections[key]) for key in sorted(corrections)],
    }
    text = json.dumps(body, indent=2, sort_keys=True) + "\n"
    _write_atomic(folder / MANIFEST, text.encode("utf-8"))


def save_correction(
    folder: Path,
    *,
    image_path: str,
    mask: np.ndarray,
    base: str,
    base_sha256: str | None,
    editor_id: str,
    created_at: str,
) -> MaskCorrection:
    """Save the operator's mask for one photo (replacing an earlier correction)."""
    name = mask_file_name(image_path)
    if base not in BASES:
        raise StationMaskError("unknown mask origin")
    if base_sha256 is not None and not _SHA256.fullmatch(base_sha256):
        raise StationMaskError("the origin mask digest is invalid")
    editor = _editor_id(editor_id)
    when = _timestamp(created_at)
    if mask.ndim != 2 or mask.dtype != np.uint8 or min(mask.shape) < 1:
        raise StationMaskError("the mask must be one 8-bit channel")
    binary = np.where(mask >= 128, np.uint8(255), np.uint8(0))
    if float((binary > 0).mean()) < MIN_OBJECT:
        raise StationMaskError("the corrected mask has no object left")
    ok, encoded = cv2.imencode(".png", binary)
    if not ok:
        raise StationMaskError("the mask cannot be encoded")
    data = encoded.tobytes()
    folder.mkdir(parents=True, exist_ok=True)
    corrections = load_corrections(folder)
    _write_atomic(folder / name, data)
    correction = MaskCorrection(
        image_path=image_path,
        mask_file=name,
        mask_sha256=hashlib.sha256(data).hexdigest(),
        width=int(binary.shape[1]),
        height=int(binary.shape[0]),
        base=base,
        base_sha256=base_sha256,
        editor_id=editor,
        created_at=when,
    )
    corrections[image_path] = correction
    _save_manifest(folder, corrections)
    return correction


def remove_correction(folder: Path, image_path: str) -> bool:
    """Drop one photo's correction (the build goes back to the package or made mask)."""
    corrections = load_corrections(folder)
    correction = corrections.pop(image_path, None)
    if correction is None:
        return False
    _save_manifest(folder, corrections)
    (folder / correction.mask_file).unlink(missing_ok=True)
    return True


def reset_corrections(folder: Path) -> int:
    """Drop every correction of a scan, also a damaged manifest; returns files removed."""
    removed = 0
    if folder.is_dir():
        for path in folder.iterdir():
            if path.is_file() and (path.name == MANIFEST or path.suffix == ".png"):
                path.unlink()
                removed += 1
    return removed


def brush(
    mask: np.ndarray, start: tuple[int, int], end: tuple[int, int], radius: int, paint: bool
) -> None:
    """Paint (object) or erase (background) a round brush stroke from ``start`` to ``end``."""
    if radius < 1:
        raise StationMaskError("the brush must be at least one pixel")
    value = 255 if paint else 0
    cv2.line(mask, start, end, value, thickness=2 * radius + 1, lineType=cv2.LINE_8)
    cv2.circle(mask, start, radius, value, thickness=-1)
    cv2.circle(mask, end, radius, value, thickness=-1)
