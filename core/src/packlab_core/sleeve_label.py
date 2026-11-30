"""Shrink-sleeve label model and lay-flat dieline (PL-0497).

A shrink sleeve is a printed film tube slid over the container and shrunk around it. At every
height it ends up on the *convex* outline of the section (film bridges concavities), so the
model works on convex-hull perimeters along the container height:

- sleeve circumference = largest perimeter in the sleeve range x (1 + clearance), so it slides on;
- required shrink at a height = 1 - perimeter / sleeve circumference;
- the film's declared transverse-direction (TD) shrink capacity must cover the largest required
  shrink, with a safety margin; high-shrink bands distort artwork (pre-distortion is not done here).

All values are nominal design values in mm from the Design Model or declared inputs. Film
behaviour, print fit and pre-distortion belong to the sleeve converter, so nothing here is
print-ready or manufacturing-authorised.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from xml.sax.saxutils import escape

import numpy as np

SLEEVE_CONTRACT = "packlab.shrink-sleeve.v1"
SLEEVE_DISCLAIMER = (
    "DESIGN OUTPUT ONLY - nominal mm. Film shrink, artwork pre-distortion and print fit are not "
    "verified; the sleeve converter must confirm the lay-flat and shrink curve before printing."
)
HIGH_SHRINK_FRACTION = 0.30  # above this, artwork in the band distorts noticeably


class SleeveLabelError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SleeveStation:
    """Convex outline perimeter of the container at one height (mm from the base)."""

    height_mm: float
    perimeter_mm: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.height_mm) and self.height_mm >= 0):
            raise SleeveLabelError("station_height_invalid")
        if not (math.isfinite(self.perimeter_mm) and self.perimeter_mm > 0):
            raise SleeveLabelError("station_perimeter_invalid")


@dataclass(frozen=True, slots=True)
class SleeveSpec:
    stations: tuple[SleeveStation, ...]
    bottom_mm: float
    top_mm: float
    film_td_shrink_max_pct: float  # declared by the film supplier
    seam_overlap_mm: float = 8.0
    clearance_pct: float = 3.0
    shrink_margin_pct: float = 5.0  # keep this much of the film's capacity in reserve

    def __post_init__(self) -> None:
        if len(self.stations) < 2:
            raise SleeveLabelError("at_least_two_stations_required")
        heights = [s.height_mm for s in self.stations]
        if heights != sorted(heights) or len(set(heights)) != len(heights):
            raise SleeveLabelError("stations_must_rise_strictly")
        checks = (
            (self.bottom_mm, 0.0, math.inf),
            (self.top_mm, 0.0, math.inf),
            (self.film_td_shrink_max_pct, 1.0, 90.0),
            (self.seam_overlap_mm, 2.0, 30.0),
            (self.clearance_pct, 0.0, 20.0),
            (self.shrink_margin_pct, 0.0, 30.0),
        )
        for value, low, high in checks:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SleeveLabelError("sleeve_value_must_be_a_number")
            if not (math.isfinite(value) and low <= value <= high):
                raise SleeveLabelError("sleeve_value_out_of_range")
        if self.top_mm <= self.bottom_mm:
            raise SleeveLabelError("sleeve_top_must_be_above_bottom")
        if self.bottom_mm < heights[0] or self.top_mm > heights[-1]:
            raise SleeveLabelError("sleeve_range_outside_the_stations")

    def as_dict(self) -> dict[str, object]:
        return {
            "stations": [[float(s.height_mm), float(s.perimeter_mm)] for s in self.stations],
            "bottom_mm": float(self.bottom_mm),
            "top_mm": float(self.top_mm),
            "film_td_shrink_max_pct": float(self.film_td_shrink_max_pct),
            "seam_overlap_mm": float(self.seam_overlap_mm),
            "clearance_pct": float(self.clearance_pct),
            "shrink_margin_pct": float(self.shrink_margin_pct),
        }


@dataclass(frozen=True, slots=True)
class SleeveBand:
    height_mm: float  # from the sleeve's bottom edge
    perimeter_mm: float
    required_shrink_pct: float


@dataclass(frozen=True, slots=True)
class SleeveDesign:
    spec: SleeveSpec
    revision_id: str
    circumference_mm: float
    layflat_width_mm: float
    print_width_mm: float
    height_mm: float
    bands: tuple[SleeveBand, ...]
    max_required_shrink_pct: float
    feasible: bool
    high_distortion_bands: tuple[tuple[float, float], ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "contract": SLEEVE_CONTRACT,
            "revision_id": self.revision_id,
            "spec": self.spec.as_dict(),
            "circumference_mm": self.circumference_mm,
            "layflat_width_mm": self.layflat_width_mm,
            "print_width_mm": self.print_width_mm,
            "height_mm": self.height_mm,
            "max_required_shrink_pct": self.max_required_shrink_pct,
            "film_capacity_with_margin_pct": round(
                self.spec.film_td_shrink_max_pct - self.spec.shrink_margin_pct, 3
            ),
            "feasible": self.feasible,
            "high_distortion_bands_mm": [list(b) for b in self.high_distortion_bands],
            "bands": [
                {
                    "height_mm": b.height_mm,
                    "perimeter_mm": b.perimeter_mm,
                    "required_shrink_pct": b.required_shrink_pct,
                }
                for b in self.bands
            ],
            "coordinate_unit": "mm_design_nominal",
            "artwork_predistortion_applied": False,
            "converter_confirmation_required": True,
            "manufacturing_authorized": False,
            "print_ready": False,
            "disclaimer": SLEEVE_DISCLAIMER,
        }


def perimeter_at(stations: Sequence[SleeveStation], height_mm: float) -> float:
    """Linear interpolation of the outline perimeter between stations."""
    for low, high in zip(stations, stations[1:], strict=False):
        if low.height_mm <= height_mm <= high.height_mm:
            t = (height_mm - low.height_mm) / (high.height_mm - low.height_mm)
            return low.perimeter_mm + t * (high.perimeter_mm - low.perimeter_mm)
    raise SleeveLabelError("height_outside_the_stations")


def design_sleeve(spec: SleeveSpec) -> SleeveDesign:
    inside = [s for s in spec.stations if spec.bottom_mm < s.height_mm < spec.top_mm]
    samples = (
        [SleeveStation(spec.bottom_mm, perimeter_at(spec.stations, spec.bottom_mm))]
        + inside
        + [SleeveStation(spec.top_mm, perimeter_at(spec.stations, spec.top_mm))]
    )
    largest = max(s.perimeter_mm for s in samples)
    circumference = largest * (1 + spec.clearance_pct / 100.0)
    bands = tuple(
        SleeveBand(
            height_mm=round(s.height_mm - spec.bottom_mm, 3),
            perimeter_mm=round(s.perimeter_mm, 3),
            required_shrink_pct=round(100.0 * (1 - s.perimeter_mm / circumference), 2),
        )
        for s in samples
    )
    worst = max(b.required_shrink_pct for b in bands)
    capacity = spec.film_td_shrink_max_pct - spec.shrink_margin_pct
    high = _bands_above(bands, 100.0 * HIGH_SHRINK_FRACTION)
    revision = "shrink-sleeve:" + _digest({"contract": SLEEVE_CONTRACT, "spec": spec.as_dict()})
    return SleeveDesign(
        spec=spec,
        revision_id=revision,
        circumference_mm=round(circumference, 3),
        layflat_width_mm=round(circumference / 2.0, 3),
        print_width_mm=round(circumference + spec.seam_overlap_mm, 3),
        height_mm=round(spec.top_mm - spec.bottom_mm, 3),
        bands=bands,
        max_required_shrink_pct=worst,
        feasible=worst <= capacity,
        high_distortion_bands=high,
    )


def stations_from_points(
    points: Iterable[Sequence[float]], heights: Iterable[float], slab_mm: float = 0.5
) -> tuple[SleeveStation, ...]:
    """Convex-hull perimeters of horizontal slabs of a z-up point set (mm), one per height.

    Heights whose slab holds fewer than three points are skipped."""
    pts = [(float(p[0]), float(p[1]), float(p[2])) for p in points]
    stations: list[SleeveStation] = []
    for z in heights:
        ring = [(x, y) for x, y, pz in pts if abs(pz - z) <= slab_mm]
        hull = _convex_hull(ring)
        if len(hull) >= 3:
            stations.append(SleeveStation(float(z), _closed_length(hull)))
    return tuple(stations)


def stations_from_mesh(
    vertices: Sequence[Sequence[float]] | np.ndarray,
    triangles: Sequence[Sequence[int]] | np.ndarray,
    heights: Iterable[float],
) -> tuple[SleeveStation, ...]:
    """Convex-hull perimeters of exact horizontal sections of a z-up triangle mesh (mm)."""
    verts = np.asarray(vertices, dtype=float)
    tris = np.asarray(triangles, dtype=np.int64)
    if verts.ndim != 2 or verts.shape[1] != 3 or tris.ndim != 2 or tris.shape[1] != 3:
        raise SleeveLabelError("mesh_shape_invalid")
    edges = np.unique(
        np.sort(np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]]), axis=1), axis=0
    )
    a, b = verts[edges[:, 0]], verts[edges[:, 1]]
    stations: list[SleeveStation] = []
    for z in heights:
        za, zb = a[:, 2] - z, b[:, 2] - z
        crossing = (za * zb <= 0) & (a[:, 2] != b[:, 2])
        if not crossing.any():
            continue
        t = (za[crossing] / (za[crossing] - zb[crossing]))[:, None]
        ring = a[crossing, :2] + t * (b[crossing, :2] - a[crossing, :2])
        hull = _convex_hull([(float(x), float(y)) for x, y in ring])
        if len(hull) >= 3:
            stations.append(SleeveStation(float(z), _closed_length(hull)))
    return tuple(stations)


def ellipse_perimeter(width_mm: float, depth_mm: float) -> float:
    """Ramanujan's second approximation; exact for a circle."""
    a, b = width_mm / 2.0, depth_mm / 2.0
    h = ((a - b) / (a + b)) ** 2
    return math.pi * (a + b) * (1 + 3 * h / (10 + math.sqrt(4 - 3 * h)))


def sleeve_dieline_svg(design: SleeveDesign) -> bytes:
    """Print layout: full sleeve width (circumference + seam) x height, seam band marked,
    one dashed line per band with its required shrink. 1 SVG unit = 1 mm, y down from top."""
    w, h, m = design.print_width_mm, design.height_mm, 10.0
    seam_x = design.circumference_mm
    parts = [
        f'<rect x="{m}" y="{m}" width="{w:.3f}" height="{h:.3f}" fill="none" '
        'stroke="#d00000" stroke-width="0.3"/>',
        f'<rect x="{m + seam_x:.3f}" y="{m}" width="{design.spec.seam_overlap_mm:.3f}" '
        f'height="{h:.3f}" fill="#d0d0d0" stroke="none"><title>seam overlap</title></rect>',
    ]
    for band in design.bands:
        y = m + h - band.height_mm
        colour = "#c06000" if band.required_shrink_pct > 100 * HIGH_SHRINK_FRACTION else "#0050d0"
        parts.append(
            f'<line x1="{m}" y1="{y:.3f}" x2="{m + seam_x:.3f}" y2="{y:.3f}" stroke="{colour}" '
            'stroke-width="0.2" stroke-dasharray="2 2"/>'
            f'<text x="{m + 1}" y="{y - 0.6:.3f}" font-size="2.5" fill="{colour}" '
            f'font-family="sans-serif">{band.required_shrink_pct:.1f}% shrink</text>'
        )
    note = escape(f"{design.revision_id} | {SLEEVE_DISCLAIMER}")
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 2 * m:.3f}mm" '
        f'height="{h + 2 * m + 8:.3f}mm" viewBox="0 0 {w + 2 * m:.3f} {h + 2 * m + 8:.3f}">'
        f"<desc>{note}</desc>{''.join(parts)}"
        f'<text x="{m}" y="{h + 2 * m + 5:.3f}" font-size="3" font-family="sans-serif">{note}</text>'
        "</svg>\n"
    )
    return svg.encode("utf-8")


def _bands_above(bands: Sequence[SleeveBand], limit_pct: float) -> tuple[tuple[float, float], ...]:
    spans: list[tuple[float, float]] = []
    start: float | None = None
    for band in bands:
        if band.required_shrink_pct > limit_pct and start is None:
            start = band.height_mm
        elif band.required_shrink_pct <= limit_pct and start is not None:
            spans.append((start, band.height_mm))
            start = None
    if start is not None:
        spans.append((start, bands[-1].height_mm))
    return tuple(spans)


def _convex_hull(points: list[tuple[float, float]]) -> list[tuple[float, float]]:
    pts = sorted(set(points))
    if len(pts) < 3:
        return pts

    def cross(o: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[tuple[float, float]] = []
    for p in pts:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], p) <= 0:
            lower.pop()
        lower.append(p)
    upper: list[tuple[float, float]] = []
    for p in reversed(pts):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], p) <= 0:
            upper.pop()
        upper.append(p)
    return lower[:-1] + upper[:-1]


def _closed_length(points: list[tuple[float, float]]) -> float:
    return sum(math.dist(points[i], points[(i + 1) % len(points)]) for i in range(len(points)))


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    ).hexdigest()


__all__ = [
    "HIGH_SHRINK_FRACTION",
    "SLEEVE_CONTRACT",
    "SLEEVE_DISCLAIMER",
    "SleeveBand",
    "SleeveDesign",
    "SleeveLabelError",
    "SleeveSpec",
    "SleeveStation",
    "design_sleeve",
    "ellipse_perimeter",
    "perimeter_at",
    "sleeve_dieline_svg",
    "stations_from_mesh",
    "stations_from_points",
]
