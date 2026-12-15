"""PL-0530 (first slice): what a model build needs from a capture-station package.

A station package (``capture_mode.mode == "station"``, written by ``station_package``) knows
each photo's height ring and turntable stop from the recipe, so the build takes its rings
from the package instead of guessing them from capture order or ARKit poses: a fixed camera
on a turntable never turns, so pose rings cannot see it.

Two gates come before a station build:

* ``station_run_incomplete``: fewer photos than the recipe's shot count, or a ``run_log``
  entry recording a failed or skipped shot. The operator may accept a partial set explicitly;
  the acceptance is recorded in the build configuration.
* ``station_masks_required``: a fixed camera and a rotating object make the static background
  match itself, so every station photo needs an object mask (``masks/<image stem>.png``,
  payload kind ``mask``). There is no override.

The build hands the masks to COLMAP feature extraction. Pose priors, masks in OpenMVS and
making the masks come in a later slice.
"""

from __future__ import annotations

import hashlib
import json
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any

STATION_MODE = "station"
FAILED_SHOT_EVENTS = frozenset({"shot_failed", "shot_skipped"})


class StationBuildError(RuntimeError):
    """A station package that cannot be built as it is; ``code`` names why."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code, self.detail = code, detail


@dataclass(frozen=True, slots=True)
class StationShot:
    image_path: str
    sequence: int
    ring_index: int
    stop_index: int
    top_down: bool


@dataclass(frozen=True, slots=True)
class StationRun:
    recipe_id: str
    shot_count: int
    stops_per_ring: int
    ring_count: int
    shots: tuple[StationShot, ...]
    failed_shots: tuple[str, ...]
    masked_images: frozenset[str]
    mask_sha256: tuple[tuple[str, str], ...] = ()

    @property
    def has_top_down(self) -> bool:
        return any(shot.top_down for shot in self.shots)

    @property
    def masks_digest(self) -> str:
        """SHA-256 over the sorted (mask path, payload SHA-256) pairs from the manifest."""
        text = "\n".join(f"{path} {digest}" for path, digest in sorted(self.mask_sha256))
        return hashlib.sha256(text.encode("utf-8")).hexdigest()

    @property
    def missing_shots(self) -> int:
        return max(0, self.shot_count - len(self.shots))

    @property
    def unmasked_images(self) -> tuple[str, ...]:
        return tuple(s.image_path for s in self.shots if s.image_path not in self.masked_images)

    def masks(self) -> dict[str, str]:
        """{"images/<file>": "masks/<stem>.png"} for every masked photo."""
        return {image: mask_path(image) for image in sorted(self.masked_images)}

    def rings(self) -> dict[str, tuple[int, int]]:
        """{"images/<file>": (ring, stop)}; the top-down shot is the ring above the last."""
        return {
            s.image_path: (self.ring_count if s.top_down else s.ring_index, s.stop_index)
            for s in self.shots
        }


def mask_path(image_path: str) -> str:
    """The object mask of ``images/<stem>.<ext>``: ``masks/<stem>.png``."""
    return f"masks/{PurePosixPath(image_path).stem}.png"


def _read_json(archive: zipfile.ZipFile, name: str) -> Any:
    return json.loads(archive.read(name).decode("utf-8"))


def read_station_run(package: Path) -> StationRun | None:
    """The station facts of ``package``; ``None`` for any other capture mode.

    Raises ``StationBuildError("station_record_invalid")`` for a station package whose
    record cannot be read: a station build never falls back to guessed rings. A package
    whose manifest cannot be read is not called a station package (``None``); the build's
    own checks report it.
    """
    try:
        with zipfile.ZipFile(package) as archive:
            manifest = _read_json(archive, "manifest.json")
            mode = manifest.get("capture_mode") or {}
    except (OSError, KeyError, ValueError, TypeError, AttributeError, zipfile.BadZipFile):
        return None
    if not isinstance(mode, dict) or mode.get("mode") != STATION_MODE:
        return None
    try:
        with zipfile.ZipFile(package) as archive:
            parameters = mode.get("parameters") or {}
            record = _read_json(archive, str(parameters["station_record"]))
            photos = _read_json(archive, "metadata/photos.json")["photos"]
            masks = {
                str(entry["path"]): str(entry.get("sha256", ""))
                for entry in manifest.get("payloads", ())
                if entry.get("kind") == "mask"
            }
    except StationBuildError:
        raise
    except (OSError, KeyError, ValueError, TypeError, AttributeError, zipfile.BadZipFile) as error:
        raise StationBuildError("station_record_invalid", type(error).__name__) from error
    try:
        image_of = {str(p["photo_id"]): str(p["image_path"]) for p in photos}
        recipe = record["recipe"]
        shots = tuple(
            sorted(
                (
                    StationShot(
                        image_path=image_of[str(item["photo_id"])],
                        sequence=int(item["sequence"]),
                        ring_index=int(item["ring_index"]),
                        stop_index=int(item["stop_index"]),
                        top_down=bool(item["top_down"]),
                    )
                    for item in record["photos"]
                ),
                key=lambda shot: shot.sequence,
            )
        )
        failed = tuple(
            str(entry.get("shot_id") or entry.get("label") or "?")
            for entry in record.get("run_log", ())
            if isinstance(entry, dict) and entry.get("event") in FAILED_SHOT_EVENTS
        )
        run = StationRun(
            recipe_id=str(parameters.get("recipe_id", "")),
            shot_count=int(parameters["shot_count"]),
            stops_per_ring=int(recipe["stops_per_ring"]),
            ring_count=len(recipe["elevations_deg"]),
            shots=shots,
            failed_shots=failed,
            masked_images=frozenset(
                image for image in (s.image_path for s in shots) if mask_path(image) in masks
            ),
            mask_sha256=tuple(sorted(masks.items())),
        )
    except (KeyError, ValueError, TypeError, AttributeError) as error:
        raise StationBuildError("station_record_invalid", type(error).__name__) from error
    if run.stops_per_ring < 1 or run.ring_count < 1:
        raise StationBuildError("station_record_invalid", "empty recipe")
    return run


def check_station_build(run: StationRun, *, accept_partial: bool = False) -> dict[str, object]:
    """Refuse a station build that would be wrong; return the facts to record when allowed."""
    if run.unmasked_images:
        raise StationBuildError(
            "station_masks_required", f"{len(run.unmasked_images)}/{len(run.shots)}"
        )
    partial = bool(run.missing_shots or run.failed_shots)
    if partial and not accept_partial:
        raise StationBuildError(
            "station_run_incomplete",
            f"{run.missing_shots} missing, {len(run.failed_shots)} failed or skipped",
        )
    return {
        "station_recipe_id": run.recipe_id,
        "station_shots": len(run.shots),
        "station_shot_count": run.shot_count,
        "station_partial_accepted": partial,
        "station_masks_sha256": run.masks_digest,
    }


def station_match_pairs(
    rings: list[tuple[int, int]],
    stops_per_ring: int,
    *,
    top_down_ring: int | None = None,
    ring_neighbours: int = 2,
) -> list[tuple[int, int]]:
    """Image index pairs (capture order) for a station run, i < j, sorted.

    ``rings`` holds (ring, stop) per image. Each photo meets the ``ring_neighbours`` nearest
    stops on either side in its ring (wrapping round the platter), the same and the
    neighbouring stop in the ring above, and the top-down shot(s) (``top_down_ring``, the
    ring above the last, from the record's ``top_down`` flag) meet every photo of the ring
    below.
    """
    at: dict[tuple[int, int], list[int]] = {}
    for index, key in enumerate(rings):
        at.setdefault(key, []).append(index)
    pairs: set[tuple[int, int]] = set()

    def link(i: int, key: tuple[int, int]) -> None:
        for j in at.get(key, ()):
            if j != i:
                pairs.add((min(i, j), max(i, j)))

    for i, (ring, stop) in enumerate(rings):
        for offset in range(1, ring_neighbours + 1):
            link(i, (ring, (stop + offset) % stops_per_ring))
        for offset in (-1, 0, 1):
            link(i, (ring + 1, (stop + offset) % stops_per_ring))
        link(i, (ring, stop))  # a retake of the same stop
    if top_down_ring is not None:
        top_down = [i for i, (ring, _stop) in enumerate(rings) if ring == top_down_ring]
        below = [i for i, (ring, _stop) in enumerate(rings) if ring == top_down_ring - 1]
        pairs.update((min(i, j), max(i, j)) for i in top_down for j in below)
    return sorted(pairs)


__all__ = [
    "FAILED_SHOT_EVENTS",
    "STATION_MODE",
    "StationBuildError",
    "StationRun",
    "StationShot",
    "check_station_build",
    "mask_path",
    "read_station_run",
    "station_match_pairs",
]
