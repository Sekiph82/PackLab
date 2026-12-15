"""PL-0529: write one PackScan package per capture station run.

Additive PackScan revision (schema 1.0.0 stays the version: every earlier package stays valid
and the iPhone keeps writing ``platform: iOS``):

* ``device.platform`` is ``iOS`` or ``camera``; a camera names its ``make`` (and optionally
  ``lens``/``firmware``) instead of an ``os_version``.
* ``capture_mode`` may be ``station`` (recipe contract v2 + recipe id + shot count) and points
  at ``metadata/station.json``, the per-photo station record.

``metadata/station.json`` holds, per photo: ring, stop, planned elevation, commanded and
reported platter angle, commanded and reported rig joints, the turntable ``capture_mode``
parameters from ``turntable_sync`` and a camera pose PRIOR in the object frame (kinematics
pose turned with ``turntable_sync.virtual_camera_to_world``). Priors are planning output on
unverified geometry (``mm_unverified``), never ground truth or Scan Master authority.

Photo metadata: pixel size is read from the image header (PNG, JPEG); focal length, exposure,
ISO and white balance are ``not_recorded`` unless the capture settings supply them and the
operator confirmed they were set on the camera (``operator_confirmed: true``; then ``operator``). EXIF reading is not implemented yet. photos.json is checked against its schema
before writing; non-finite numbers are refused. Turntable ``frame_index``/``frame_count`` run
across all ring photos of the run (not per ring); a per-ring turntable mode is derived from
``ring_index``/``stop_index``, not copied from these fields.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import struct
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import cast

from packlab_core.camera_backend import CapturedPhoto
from packlab_core.packscan.container import (
    PackScanError,
    _validate_against_schema,
    write_packscan,
)
from packlab_core.rig_kinematics import PlannedPose
from packlab_core.station_recipe import STATION_RECIPE_CONTRACT, StationRecipe, StationShot
from packlab_core.turntable_sync import (
    TurntableAngleEvent,
    synchronize_turntable_angles,
    virtual_camera_to_world,
)

STATION_RECORD_CONTRACT = "packlab.station-run-record.v1"
STATION_RECORD_PATH = "metadata/station.json"
_MEDIA = {
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".png": "image/png",
}  # HEIC: no size reader yet
_CAPTURE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
_RECIPE_KEYS = frozenset(
    {"contract", "recipe_id", "elevations_deg", "stops_per_ring", "top_down", "angle_convention",
     "start_platter_deg", "platter_step_deg", "shot_count"}
)  # fmt: skip


def _is_grayscale_png(data: bytes) -> bool:
    """8-bit, colour type 0 (grayscale, no alpha, no palette) per the IHDR chunk."""
    return (
        data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR" and data[24:26] == b"\x08\x00"
    )


class StationPackageError(ValueError):
    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code


@dataclass(frozen=True, slots=True)
class StationDevice:
    platform: str  # "camera" or "iOS"
    model: str
    make: str | None = None
    lens: str | None = None
    firmware: str | None = None
    os_version: str | None = None

    def as_manifest(self) -> dict[str, str]:
        if self.platform == "camera":
            if not self.make:
                raise StationPackageError("camera_make_required")
            body = {"platform": "camera", "model": self.model, "make": self.make}
            body.update({k: v for k, v in (("lens", self.lens), ("firmware", self.firmware)) if v})
            return body
        if self.platform == "iOS":
            if not self.os_version:
                raise StationPackageError("ios_version_required")
            body = {"platform": "iOS", "model": self.model, "os_version": self.os_version}
            if self.lens:
                body["lens"] = self.lens
            return body
        raise StationPackageError("platform_invalid", self.platform)


@dataclass(frozen=True, slots=True)
class StationPhotoRecord:
    shot: StationShot
    photo: CapturedPhoto
    platter_reported_deg: float | None = None
    joints_reported: Mapping[str, float] = field(default_factory=dict)
    pose: PlannedPose | None = None  # PL-0526 planned pose of this shot, for the prior


def image_size(data: bytes) -> tuple[int, int] | None:
    """(width, height) from a PNG or baseline/progressive JPEG header; None if unknown."""
    if data[:8] == b"\x89PNG\r\n\x1a\n" and data[12:16] == b"IHDR":
        width, height = struct.unpack(">II", data[16:24])
        return width, height
    if data[:2] == b"\xff\xd8":
        index = 2
        while index + 9 < len(data):
            if data[index] != 0xFF:
                return None
            marker = data[index + 1]
            if marker in (0xD8, 0x01) or 0xD0 <= marker <= 0xD7:
                index += 2
                continue
            length = struct.unpack(">H", data[index + 2 : index + 4])[0]
            if marker in (
                0xC0,
                0xC1,
                0xC2,
                0xC3,
                0xC5,
                0xC6,
                0xC7,
                0xC9,
                0xCA,
                0xCB,
                0xCD,
                0xCE,
                0xCF,
            ):
                height, width = struct.unpack(">HH", data[index + 5 : index + 9])
                return width, height
            index += 2 + length
    return None


def _measurement(settings: Mapping[str, object], key: str, unit: str) -> dict[str, object]:
    value = settings.get(key)
    if value is None:
        return {"status": "not_recorded"}
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise StationPackageError("capture_setting_invalid", key)
    if value <= 0 or (unit in {"iso", "K"} and value != int(value)):
        raise StationPackageError("capture_setting_invalid", key)
    number: float | int = int(value) if unit in {"iso", "K"} else float(value)
    if settings.get("operator_confirmed") is not True:
        # Defaults or commanded values nobody confirmed on the camera: not a recorded value.
        return {"status": "not_recorded"}
    return {"status": "available", "value": number, "unit": unit, "source": "operator"}


def _look_at_pose(camera: Sequence[float], target: Sequence[float]) -> tuple[float, ...]:
    """Row-major 4x4 camera_to_world, OpenCV axes (x right, y down, z forward), z-up world."""
    forward = [t - c for t, c in zip(target, camera, strict=True)]
    norm = math.sqrt(sum(v * v for v in forward))
    z = [v / norm for v in forward]
    up = (0.0, 0.0, 1.0) if abs(z[2]) < 0.999 else (1.0, 0.0, 0.0)  # top-down: any heading
    x = [z[1] * up[2] - z[2] * up[1], z[2] * up[0] - z[0] * up[2], z[0] * up[1] - z[1] * up[0]]
    xn = math.sqrt(sum(v * v for v in x))
    x = [v / xn for v in x]
    y = [z[1] * x[2] - z[2] * x[1], z[2] * x[0] - z[0] * x[2], z[0] * x[1] - z[1] * x[0]]
    return (
        x[0], y[0], z[0], camera[0],
        x[1], y[1], z[1], camera[1],
        x[2], y[2], z[2], camera[2],
        0.0, 0.0, 0.0, 1.0,
    )  # fmt: skip


def _utc(timestamp: float) -> str:
    return datetime.fromtimestamp(timestamp, UTC).strftime("%Y-%m-%dT%H:%M:%SZ")


def _json(value: object) -> bytes:
    try:
        text = json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False)
    except ValueError as error:  # NaN or infinity: strict JSON readers (Swift) refuse them
        raise StationPackageError("non_finite_value") from error
    return (text + "\n").encode("utf-8")


def write_station_package(
    destination: Path,
    *,
    capture_id: str,
    recipe: StationRecipe,
    device: StationDevice,
    records: Sequence[StationPhotoRecord],
    settings: Mapping[str, object] | None = None,
    target_height_mm: float | None = None,
    rig: Mapping[str, object] | None = None,
    run_log: Sequence[Mapping[str, object]] = (),
    masks: Mapping[str, bytes] | None = None,
    allow_gaps: bool = False,
) -> Path:
    """Write the run as one PackScan package; refuses incomplete or out-of-order runs.

    ``allow_gaps`` (the operator accepted a partial run, PL-0531) lets shots be missing when
    the ``run_log`` records each one as ``shot_failed`` or ``shot_skipped``; the records stay
    in recipe order and the PL-0530 build asks again before building.

    ``masks`` ({shot_id: PNG}) are object masks (8-bit grayscale, 255 object, 0 background,
    the photo's pixel size), written as derived payloads ``masks/<image stem>.png``; a
    station build needs one per photo (PL-0530).
    """
    settings = dict(settings or {})
    masks = dict(masks or {})
    unknown = sorted(set(masks) - {r.shot.shot_id for r in records})
    if unknown:
        raise StationPackageError("mask_for_unknown_shot", unknown[0])
    if not _CAPTURE_ID.fullmatch(capture_id):
        raise StationPackageError("capture_id_invalid")
    planned = recipe.shots()
    taken = [r.shot.shot_id for r in records]
    if allow_gaps:
        order = [s.shot_id for s in planned if s.shot_id in set(taken)]
        if taken != order or len(set(taken)) != len(taken) or not taken:
            raise StationPackageError("records_out_of_recipe_order")
        logged = {
            str(entry.get("shot_id"))
            for entry in run_log
            if entry.get("event") in {"shot_failed", "shot_skipped"}
        }
        unexplained = [s.shot_id for s in planned if s.shot_id not in set(taken) | logged]
        if unexplained:
            raise StationPackageError("run_incomplete", f"{unexplained[0]} is not in the run log")
    else:
        if taken != [s.shot_id for s in planned[: len(records)]]:
            raise StationPackageError("records_out_of_recipe_order")
        if len(records) != len(planned):
            raise StationPackageError("run_incomplete", f"{len(records)} of {len(planned)} shots")
    payloads: dict[str, bytes] = {}
    entries: list[dict[str, object]] = []
    photos: list[dict[str, object]] = []
    station: list[dict[str, object]] = []
    events: list[TurntableAngleEvent] = []
    synthetic = False
    for sequence, record in enumerate(records):
        photo = record.photo
        if photo.shot_id != record.shot.shot_id:
            raise StationPackageError("photo_does_not_match_shot", record.shot.label)
        if photo.path is None or not photo.path.is_file():
            raise StationPackageError("photo_file_missing", record.shot.label)
        data = photo.path.read_bytes()
        if photo.sha256 is not None and hashlib.sha256(data).hexdigest() != photo.sha256:
            raise StationPackageError("photo_changed_since_capture", record.shot.label)
        suffix = photo.path.suffix.lower()
        if suffix not in _MEDIA:
            raise StationPackageError("image_format_unsupported", suffix)
        size = image_size(data)
        if size is None:
            raise StationPackageError("pixel_dimensions_unknown", record.shot.label)
        synthetic = synthetic or photo.synthetic
        photo_id = f"p{sequence:04d}-{record.shot.label}"
        image_path = f"images/{sequence:04d}_{record.shot.label}{suffix}"
        payloads[image_path] = data
        entries.append(
            {
                "path": image_path,
                "kind": "image",
                "required": True,
                "authority": "source",
                "size_bytes": len(data),
                "sha256": hashlib.sha256(data).hexdigest(),
                "media_type": _MEDIA[suffix],
            }
        )
        width, height = size
        mask = masks.get(record.shot.shot_id)
        if mask is not None:
            if not _is_grayscale_png(mask) or image_size(mask) != size:
                raise StationPackageError("mask_invalid", record.shot.label)
            mask_path = f"masks/{sequence:04d}_{record.shot.label}.png"
            payloads[mask_path] = mask
            entries.append(
                {
                    "path": mask_path,
                    "kind": "mask",
                    "required": False,
                    "authority": "derived",
                    "size_bytes": len(mask),
                    "sha256": hashlib.sha256(mask).hexdigest(),
                    "media_type": "image/png",
                }
            )
        shape = "landscape" if width > height else "portrait" if height > width else "square"
        photos.append(
            {
                "photo_id": photo_id,
                "image_path": image_path,
                "sequence": sequence,
                "original_filename": str(photo.detail.get("source_file", photo.path.name))[:255],
                "pixel_dimensions": {"width": width, "height": height},
                "orientation": {"value": shape, "source": "derived"},
                "focal_length_mm": _measurement(settings, "focal_length_mm", "mm"),
                "exposure": _measurement(settings, "exposure_s", "s"),
                "iso": _measurement(settings, "iso", "iso"),
                "white_balance_kelvin": _measurement(settings, "white_balance_k", "K"),
            }
        )
        reported = record.platter_reported_deg
        if reported is not None:
            if (
                isinstance(reported, bool)
                or not isinstance(reported, (int, float))
                or not math.isfinite(reported)
            ):
                raise StationPackageError("platter_angle_invalid", record.shot.label)
            reported = float(reported) % 360.0
            if reported >= 360.0:  # -1e-17 % 360.0 == 360.0
                reported = 0.0
        if not record.shot.top_down:
            events.append(
                TurntableAngleEvent(
                    sequence,
                    record.shot.platter_deg,
                    reported,
                    "station-turntable",
                )
            )
        prior = None
        if record.pose is not None and target_height_mm is not None:
            if record.pose.shot.shot_id != record.shot.shot_id:
                raise StationPackageError("pose_does_not_match_shot", record.shot.label)
            station_pose = _look_at_pose(record.pose.camera_mm, (0.0, 0.0, target_height_mm))
            angle = reported if reported is not None else record.shot.platter_deg
            prior = {
                "camera_to_object": list(virtual_camera_to_world(station_pose, angle % 360.0)),
                "matrix": "row_major_4x4",
                "camera_axes": "opencv_x_right_y_down_z_forward",
                "frame": "object_z_up_origin_on_platter_axis",
                "units": "mm_unverified",
                "authority": "PRIOR_FROM_PLANNED_KINEMATICS",
            }
        station.append(
            {
                "photo_id": photo_id,
                "sequence": sequence,
                "shot_id": record.shot.shot_id,
                "label": record.shot.label,
                "ring_index": record.shot.ring_index,
                "stop_index": record.shot.stop_index,
                "top_down": record.shot.top_down,
                "planned_elevation_deg": record.shot.elevation_deg,
                "platter_commanded_deg": record.shot.platter_deg,
                "platter_reported_deg": reported,
                "joints_commanded": record.pose.joints.as_dict() if record.pose else None,
                "joints_reported": dict(record.joints_reported) or None,
                "camera_pose_prior": prior,
                "camera_backend": photo.backend,
                "raw_file_kept_outside_package": photo.raw_path.name if photo.raw_path else None,
            }
        )
    sync = synchronize_turntable_angles(
        [
            (cast(str, item["photo_id"]), cast(int, item["sequence"]))
            for item in station
            if not item["top_down"]
        ],
        events,
    )
    if sync["status"] != "COMPLETE":  # a platter angle off target: no package
        raise StationPackageError("turntable_sync_incomplete", str(sync["unbound_photos"]))
    bindings = cast(list[dict[str, object]], sync["bound_photos"])
    bound = {binding["photo_id"]: binding for binding in bindings}
    for item in station:
        binding = bound.get(item["photo_id"])
        item["turntable_mode_parameters"] = (
            binding.get("capture_mode_parameters") if binding else None
        )
    record_body = {
        "contract": STATION_RECORD_CONTRACT,
        "recipe": {k: v for k, v in recipe.as_dict().items() if k in _RECIPE_KEYS},
        "capture_settings": settings,
        "rig": dict(rig or {}),
        "synthetic": synthetic,
        "photos": station,
        "turntable_sync": {k: v for k, v in sync.items() if k != "bound_photos"},
        "run_log": list(run_log),
        "authority_class": "STATION_RUN_RECORD",
        "scan_master_replaced": False,
    }
    photo_metadata = {"schema_version": "1.0.0", "photos": photos}
    try:  # write_packscan checks only the manifest; the build reads photos.json later
        _validate_against_schema(
            photo_metadata, "photo-metadata.schema.json", "metadata/photos.json", "invalid"
        )
    except PackScanError as error:
        raise StationPackageError("photo_metadata_invalid", str(error)) from error
    payloads["metadata/photos.json"] = _json(photo_metadata)
    payloads[STATION_RECORD_PATH] = _json(record_body)
    for path, kind in (("metadata/photos.json", "photo_metadata"), (STATION_RECORD_PATH, "other")):
        entries.append(
            {
                "path": path,
                "kind": kind,
                "required": True,
                "authority": "source",
                "size_bytes": len(payloads[path]),
                "sha256": hashlib.sha256(payloads[path]).hexdigest(),
                "media_type": "application/json",
            }
        )
    times = [r.photo.captured_at for r in records]
    manifest = {
        "schema_version": "1.0.0",
        "capture_id": capture_id,
        "created_at": _utc(max(times)),
        "started_at": _utc(min(times)),
        "ended_at": _utc(max(times)),
        "device": device.as_manifest(),
        "capture_mode": {
            "mode": "station",
            "version": 1,
            "parameters": {
                "recipe_contract": STATION_RECIPE_CONTRACT,
                "recipe_id": recipe.recipe_id,
                "shot_count": recipe.shot_count,
                "angle_unit": "deg",
                "angle_convention": "clockwise_from_reference",
                "station_record": STATION_RECORD_PATH,
            },
        },
        "payloads": entries,
        "source_evidence": {
            "immutable": True,
            "authority": "original_capture",
            "provenance": "synthetic-station-run" if synthetic else "packlab-capture-station",
        },
        "checksums": {
            "algorithm": "sha256",
            "canonicalization": "sha256_32_bytes_lowercase_hex_64_chars_v1",
        },
    }
    return write_packscan(destination, manifest, payloads)


__all__ = [
    "STATION_RECORD_CONTRACT",
    "STATION_RECORD_PATH",
    "StationDevice",
    "StationPackageError",
    "StationPhotoRecord",
    "image_size",
    "write_station_package",
]
