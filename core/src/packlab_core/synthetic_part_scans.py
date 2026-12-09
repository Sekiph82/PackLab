"""PL-0486: SYNTHETIC proxy scans of one jar with known transforms (no real-accuracy claim).

One consistent jar, in mm: a body (r 40 wall to 65 mm, off-centre 20 x 30 x 4 mm side boss
that fixes yaw, r 35 neck to 80 mm) and a screw-lid proxy flush with the wall (r 40, 15 mm tall,
4 mm wall, 13 mm deep recess, 6.5 x 12 mm pull tab) that seats with its skirt bottom at 67 mm, so the assembled jar is 82 mm tall and the
neck is engaged 13 mm. Six captures, as the iPhone guide takes them: body, closure and
assembled, each upright and upside down. Every capture sees only the faces not resting on
the A4 mat, stands at a seeded yaw/offset on a 296 x 210 mm mat plane, gets 0.15 mm noise and
is then expressed in arbitrary reconstruction units through a seeded similarity, like an
unscaled photogrammetry cloud. The exact object -> scan transform and mm per unit are kept.

Nothing here is photographed or measured; it exercises alignment (PL-0483), closure placement
(PL-0484) and the Studio parts view (PL-0485) against a known answer. Generated, not stored:
the repository keeps no binary point clouds; ``write_fixture_set`` writes a folder of PLY files
plus a manifest (licence CC0-1.0, SYNTHETIC_PROXY) for the real app when one is needed.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import numpy as np

VERSION = 1
PROVENANCE = "SYNTHETIC_PROXY"
LICENSE = "CC0-1.0"
BODY_HEIGHT = 80.0
CLOSURE_HEIGHT = 15.0
SEAT = 67.0  # skirt bottom of the seated lid, body frame
ASSEMBLED_HEIGHT = SEAT + CLOSURE_HEIGHT
ENGAGED_DEPTH = BODY_HEIGHT + CLOSURE_HEIGHT - ASSEMBLED_HEIGHT
NOISE_MM = 0.15
MAT_MM = (296.0, 210.0)
SCANS = (
    "body",
    "body_flipped",
    "closure",
    "closure_flipped",
    "assembled",
    "assembled_flipped",
)
Faces = dict[str, np.ndarray]


@dataclass(frozen=True)
class SyntheticScan:
    name: str  # Studio scan role: part, or part + "_flipped"
    part: str  # body / closure / assembled
    flipped: bool
    points: np.ndarray  # (N, 3) reconstruction units
    colors: np.ndarray  # (N, 3) in [0, 1]
    object_points: int  # the first rows are the object, the rest the mat
    mm_per_unit: float
    object_to_mat: np.ndarray  # 4x4 rigid: part frame mm (z up, foot at 0) -> mat frame mm
    mat_to_scan: np.ndarray  # 4x4 similarity: mat frame mm -> reconstruction units

    @property
    def object_to_scan(self) -> np.ndarray:
        return self.mat_to_scan @ self.object_to_mat

    def scan_input(self):  # -> packlab_core.multiscan_alignment.ScanInput
        from .multiscan_alignment import ScanInput

        return ScanInput(
            self.name, self.points, self.colors, mm_per_unit=self.mm_per_unit, flipped=self.flipped
        )


def _sampler(rng: np.random.Generator, density: float) -> Callable[..., np.ndarray]:
    def cyl(r: float, z0: float, z1: float) -> np.ndarray:
        n = int(density * r * 2 * np.pi * (z1 - z0))
        a, z = rng.uniform(0, 2 * np.pi, n), rng.uniform(z0, z1, n)
        return np.c_[r * np.cos(a), r * np.sin(a), z]

    def disc(r0: float, r1: float, z: float) -> np.ndarray:
        n = int(density * np.pi * (r1**2 - r0**2))
        a, r = rng.uniform(0, 2 * np.pi, n), np.sqrt(rng.uniform(r0**2, r1**2, n))
        return np.c_[r * np.cos(a), r * np.sin(a), np.full(n, z)]

    def box(x0: float, x1: float, y0: float, y1: float, z0: float, z1: float) -> np.ndarray:
        def face(axis: int, value: float, ranges: list[tuple[float, float]]) -> np.ndarray:
            n = int(density * (ranges[0][1] - ranges[0][0]) * (ranges[1][1] - ranges[1][0]))
            cols = [rng.uniform(*ranges[0], n), rng.uniform(*ranges[1], n)]
            cols.insert(axis, np.full(n, value))
            return np.c_[cols[0], cols[1], cols[2]]

        return np.concatenate(
            [
                face(0, x1, [(y0, y1), (z0, z1)]),
                face(1, y0, [(x0, x1), (z0, z1)]),
                face(1, y1, [(x0, x1), (z0, z1)]),
                face(2, z0, [(x0, x1), (y0, y1)]),
                face(2, z1, [(x0, x1), (y0, y1)]),
            ]
        )

    def sample(kind: str, *args: float) -> np.ndarray:
        shapes: dict[str, Callable[..., np.ndarray]] = {"cyl": cyl, "disc": disc, "box": box}
        return shapes[kind](*args)

    return sample


def _body(s: Callable[..., np.ndarray], *, under_lid: bool = False) -> Faces:
    faces = {
        "wall": s("cyl", 40, 0, 65),
        "boss": s("box", 38.7, 44, -10, 10, 15, 45),
        "bottom": s("disc", 0, 40, 0),
    }
    if under_lid:  # neck up to the lid skirt; the 2 mm shoulder ring under the lid is left out (mostly shadowed)
        faces["neck"] = s("cyl", 35, 65, SEAT)
    else:
        faces["shoulder"] = s("disc", 35, 40, 65)
        faces["neck"] = s("cyl", 35, 65, BODY_HEIGHT)
        faces["top"] = s("disc", 0, 35, BODY_HEIGHT)
    return faces


def _closure(s: Callable[..., np.ndarray]) -> Faces:
    inner = 36.0
    return {
        "skirt": s("cyl", 40, 0, CLOSURE_HEIGHT),
        "tab": s("box", 39.5, 46, -6, 6, 2, 13),  # pull tab: fixes the lid's yaw
        "top": s("disc", 0, 40, CLOSURE_HEIGHT),
        "bottom": s("disc", inner, 40, 0),  # the rim it stands on, upright
        "inside": np.r_[s("cyl", inner, 0, 13), s("disc", 0, inner, 13)],
    }


def _assembled(s: Callable[..., np.ndarray]) -> Faces:
    lid = _closure(s)
    return {
        **_body(s, under_lid=True),
        "skirt": lid["skirt"] + [0, 0, SEAT],
        "tab": lid["tab"] + [0, 0, SEAT],
        "top": lid["top"] + [0, 0, SEAT],
    }


def _hidden(part: str, flipped: bool) -> set[str]:
    if part == "closure":  # upright it stands on its rim, the recess faces the mat
        return {"top"} if flipped else {"bottom", "inside"}
    return {"top"} if flipped else {"bottom"}


def _rotation(axis: np.ndarray, angle: float) -> np.ndarray:
    axis = axis / np.linalg.norm(axis)
    k = np.array([[0, -axis[2], axis[1]], [axis[2], 0, -axis[0]], [-axis[1], axis[0], 0]])
    return np.eye(3) + np.sin(angle) * k + (1 - np.cos(angle)) * k @ k


def _hom(rotation: np.ndarray, translation, scale: float = 1.0) -> np.ndarray:
    m = np.eye(4)
    m[:3, :3], m[:3, 3] = scale * rotation, translation
    return m


def _apply(m: np.ndarray, p: np.ndarray) -> np.ndarray:
    return p @ m[:3, :3].T + m[:3, 3]


def synthetic_part_scan(name: str, seed: int = 0, density: float = 0.5) -> SyntheticScan:
    """One capture; ``density`` in points per mm^2 of surface (0.5 is the tests' default)."""
    if name not in SCANS:
        raise ValueError(f"unknown synthetic scan {name!r}; one of {', '.join(SCANS)}")
    if not 0.01 <= density <= 2.0:
        raise ValueError("density must be 0.01-2 points per mm^2")
    rng = np.random.default_rng([seed, SCANS.index(name)])
    part, flipped = name.removesuffix("_flipped"), name.endswith("_flipped")
    s = _sampler(rng, density)
    faces = {"body": _body, "closure": _closure, "assembled": _assembled}[part](s)
    height = {"body": BODY_HEIGHT, "closure": CLOSURE_HEIGHT, "assembled": ASSEMBLED_HEIGHT}[part]
    hidden = _hidden(part, flipped)
    obj = np.concatenate([p for face, p in faces.items() if face not in hidden])
    place = _hom(
        _rotation(np.array([0, 0, 1.0]), rng.uniform(0, 2 * np.pi)), [*rng.uniform(-30, 30, 2), 0]
    )
    if flipped:
        place = place @ _hom(_rotation(np.array([1.0, 0, 0]), np.pi), [0, 0, height])
    count = int(18000 * density / 0.5)
    mat = np.c_[
        rng.uniform(-MAT_MM[0] / 2, MAT_MM[0] / 2, count),
        rng.uniform(-MAT_MM[1] / 2, MAT_MM[1] / 2, count),
        np.zeros(count),
    ]
    in_mat = np.r_[_apply(place, obj), mat] + rng.normal(0, NOISE_MM, (len(obj) + count, 3))
    tone = {"body": (0.55, 0.62, 0.7), "closure": (0.85, 0.3, 0.2), "assembled": (0.55, 0.62, 0.7)}
    colors = np.r_[np.tile(tone[part], (len(obj), 1)), np.tile((0.93, 0.93, 0.9), (count, 1))]
    scale = rng.uniform(0.01, 0.05)  # reconstruction units per mm
    mat_to_scan = _hom(
        _rotation(rng.normal(size=3), rng.uniform(0, np.pi)), rng.normal(size=3), scale
    )
    return SyntheticScan(
        name,
        part,
        flipped,
        _apply(mat_to_scan, in_mat),
        colors,
        len(obj),
        1 / scale,
        place,
        mat_to_scan,
    )


def synthetic_part_scans(seed: int = 0, density: float = 0.5) -> dict[str, SyntheticScan]:
    return {name: synthetic_part_scan(name, seed, density) for name in SCANS}


def _ply(points: np.ndarray, colors: np.ndarray) -> bytes:
    header = (
        "ply\nformat binary_little_endian 1.0\ncomment PackLab SYNTHETIC_PROXY (PL-0486)\n"
        f"element vertex {len(points)}\nproperty float x\nproperty float y\nproperty float z\n"
        "property uchar red\nproperty uchar green\nproperty uchar blue\nend_header\n"
    )
    rows = np.zeros(len(points), dtype=[("x", "<f4"), ("y", "<f4"), ("z", "<f4"), ("rgb", "u1", 3)])
    rows["x"], rows["y"], rows["z"] = points.T
    rows["rgb"] = np.round(np.clip(colors, 0, 1) * 255).astype("u1")
    return header.encode("ascii") + rows.tobytes()


def write_fixture_set(directory: Path, seed: int = 0, density: float = 0.5) -> dict:
    """Write the six captures as binary PLY plus ``manifest.json`` with the known transforms."""
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    scans = []
    for name, scan in synthetic_part_scans(seed, density).items():
        data = _ply(scan.points, scan.colors)
        (directory / f"{name}.ply").write_bytes(data)
        scans.append(
            {
                "name": name,
                "part": scan.part,
                "flipped": scan.flipped,
                "file": f"{name}.ply",
                "sha256": hashlib.sha256(data).hexdigest(),
                "points": len(scan.points),
                "object_points": scan.object_points,
                "mm_per_unit": scan.mm_per_unit,
                "object_to_mat": scan.object_to_mat.ravel().tolist(),
                "mat_to_scan": scan.mat_to_scan.ravel().tolist(),
            }
        )
    manifest = {
        "provenance": PROVENANCE,
        "license": LICENSE,
        "generator": "packlab_core.synthetic_part_scans",
        "version": VERSION,
        "seed": seed,
        "density_points_per_mm2": density,
        "noise_mm": NOISE_MM,
        "units": "scan files are in reconstruction units; mm = units * mm_per_unit",
        "matrices": "row-major 4x4; object_to_mat is rigid in mm, mat_to_scan a similarity",
        "truth_mm": {
            "body_height": BODY_HEIGHT,
            "closure_height": CLOSURE_HEIGHT,
            "assembled_height": ASSEMBLED_HEIGHT,
            "seat": SEAT,
            "engaged_depth": ENGAGED_DEPTH,
            "body_wall_radius": 40.0,
            "neck_radius": 35.0,
            "closure_radius": 40.0,
        },
        "not_for": "physical accuracy, calibration or factory release: synthetic geometry only",
        "scans": scans,
    }
    (directory / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    return manifest


if __name__ == "__main__":  # python -m packlab_core.synthetic_part_scans OUT_DIR [SEED]
    import sys

    out = write_fixture_set(Path(sys.argv[1]), int(sys.argv[2]) if len(sys.argv) > 2 else 0)
    print(f"{len(out['scans'])} SYNTHETIC scans written to {sys.argv[1]}")
