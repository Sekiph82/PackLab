"""Shrink and stretch sleeve label model and lay-flat dieline (PL-0497).

A sleeve is a printed film tube around the container. At every height it ends up on the
*convex* outline of the section (film bridges concavities), so the model works on convex-hull
perimeters along the container height, taken from the exact (not label-snapped) Design Model
geometry:

- shrink sleeve: tube circumference = largest perimeter in the sleeve range x (1 + clearance),
  so it slides on; required shrink at a height = 1 - perimeter / circumference; the film's
  declared transverse-direction (TD) shrink, less a reserve, must cover the largest need; the
  tube must also pass every section on its way on from the top (no wider shoulder or cap above).
- stretch sleeve: tube circumference = smallest perimeter / (1 + hold stretch), so it grips
  everywhere; required stretch = perimeter / circumference - 1; the film's declared elastic
  stretch must cover the largest need.

Not modelled (disclosed in the result as NOT_MODELLED): machine-direction shrink and cut length,
film thickness and fold allowance, shrink-temperature curves, tamper-band/neck sleeves,
perforations, uneven distortion on oval sections, seam placement, artwork pre-distortion, bleed,
and for stretch sleeves applicator over-stretch, elastic recovery and height change. The SVG
carries the label dieline contract's machine-readable markers (mm_unverified, METRIC_UNVERIFIED,
source ids, 10 mm scale mark) and the JSON sidecar names the SVG by its SHA-256. All values are nominal mm_unverified design
geometry; nothing is print-ready or manufacturing-authorised; the converter must confirm.
"""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr

import numpy as np

from .label_dieline_svg import SCALE_MARK_LENGTH_MM_UNVERIFIED

SLEEVE_CONTRACT = "packlab.sleeve-label.v1"
SLEEVE_KINDS = ("shrink", "stretch")
SLEEVE_DISCLAIMER = (
    "DESIGN OUTPUT ONLY - nominal mm_unverified. Film shrink/stretch, artwork pre-distortion and "
    "print fit are not verified; the sleeve converter must confirm the lay-flat and the "
    "shrink/stretch curve before printing. Physical accuracy: DEFERRED_OWNER_VALIDATION."
)
NOT_MODELLED = (
    "machine-direction shrink and cut length",
    "film thickness and fold allowance",
    "shrink-temperature curve",
    "tamper-band and neck sleeves, perforations",
    "uneven distortion on oval sections",
    "seam placement",
    "artwork pre-distortion",
    "bleed (artwork ends at the cut line; the converter adds bleed)",
    "stretch: applicator over-stretch while fitting",
    "stretch: elastic recovery and hold loss over time",
    "stretch: height change of stretched film",
)
MIN_HOLD_STRETCH_PCT = 1.0  # a stretch sleeve with no hold stretch does not grip
HIGH_DISTORTION_PCT = 30.0  # rule of thumb, not calibrated
SVG_BAND_STEP_MM = 10.0


class SleeveLabelError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class SleeveStation:
    """Convex outline perimeter of the container at one height (mm above its base)."""

    height_mm: float
    perimeter_mm: float

    def __post_init__(self) -> None:
        if not (math.isfinite(self.height_mm) and self.height_mm >= 0):
            raise SleeveLabelError("station_height_invalid")
        if not (math.isfinite(self.perimeter_mm) and self.perimeter_mm > 0):
            raise SleeveLabelError("station_perimeter_invalid")


@dataclass(frozen=True, slots=True)
class SleeveSource:
    """The exact Design Model geometry the stations were taken from."""

    design_model_revision_id: str
    design_document_sha256: str
    geometry_revision_id: str

    def __post_init__(self) -> None:
        if not all((self.design_model_revision_id, self.design_document_sha256,
                    self.geometry_revision_id)):  # fmt: skip
            raise SleeveLabelError("sleeve_source_required")


@dataclass(frozen=True, slots=True)
class SleeveSpec:
    stations: tuple[SleeveStation, ...]
    source: SleeveSource
    bottom_mm: float
    top_mm: float
    kind: str = "shrink"
    film_capacity_pct: float = 70.0  # shrink: declared TD shrink; stretch: declared max stretch
    seam_overlap_mm: float = 8.0
    clearance_pct: float = 3.0  # shrink: slide-on clearance; stretch: minimum hold stretch
    reserve_pct: float = 5.0  # percentage points of film capacity kept in reserve

    def __post_init__(self) -> None:
        if self.kind not in SLEEVE_KINDS:
            raise SleeveLabelError("sleeve_kind_invalid")
        if len(self.stations) < 2:
            raise SleeveLabelError("at_least_two_stations_required")
        heights = [s.height_mm for s in self.stations]
        if heights != sorted(heights) or len(set(heights)) != len(heights):
            raise SleeveLabelError("stations_must_rise_strictly")
        checks = (
            (self.bottom_mm, 0.0, math.inf),
            (self.top_mm, 0.0, math.inf),
            (self.film_capacity_pct, 1.0, 90.0),
            (self.seam_overlap_mm, 2.0, 30.0),
            (self.clearance_pct, 0.0, 20.0),
            (self.reserve_pct, 0.0, 30.0),
        )
        for value, low, high in checks:
            if isinstance(value, bool) or not isinstance(value, (int, float)):
                raise SleeveLabelError("sleeve_value_must_be_a_number")
            if not (math.isfinite(value) and low <= value <= high):
                raise SleeveLabelError("sleeve_value_out_of_range")
        if self.top_mm <= self.bottom_mm:
            raise SleeveLabelError("sleeve_top_must_be_above_bottom")
        if self.kind == "stretch" and self.clearance_pct < MIN_HOLD_STRETCH_PCT:
            raise SleeveLabelError("stretch_sleeve_needs_hold_stretch")
        if self.bottom_mm < heights[0] or self.top_mm > heights[-1]:
            raise SleeveLabelError("sleeve_range_outside_the_stations")

    def as_dict(self) -> dict[str, object]:
        return {
            "kind": self.kind,
            "source": {
                "design_model_revision_id": self.source.design_model_revision_id,
                "design_document_sha256": self.source.design_document_sha256,
                "geometry_revision_id": self.source.geometry_revision_id,
            },
            "stations": [[float(s.height_mm), float(s.perimeter_mm)] for s in self.stations],
            "bottom_mm": float(self.bottom_mm),
            "top_mm": float(self.top_mm),
            "film_capacity_pct": float(self.film_capacity_pct),
            "seam_overlap_mm": float(self.seam_overlap_mm),
            "clearance_pct": float(self.clearance_pct),
            "reserve_pct": float(self.reserve_pct),
        }


@dataclass(frozen=True, slots=True)
class SleeveBand:
    height_mm: float  # from the sleeve's bottom edge
    perimeter_mm: float
    required_pct: float  # shrink (shrink sleeve) or stretch (stretch sleeve)


@dataclass(frozen=True, slots=True)
class SleeveDesign:
    spec: SleeveSpec
    revision_id: str
    circumference_mm: float
    layflat_width_mm: float
    print_width_mm: float
    height_mm: float
    bands: tuple[SleeveBand, ...]
    max_required_pct: float
    film_capacity_with_reserve_pct: float
    feasible: bool
    obstructions_mm: tuple[float, ...]  # heights above the top the tube cannot pass
    high_distortion_bands: tuple[tuple[float, float], ...]

    @property
    def usable(self) -> bool:
        return self.feasible and not self.obstructions_mm

    def as_dict(self) -> dict[str, object]:
        return {
            "contract": SLEEVE_CONTRACT,
            "revision_id": self.revision_id,
            "spec": self.spec.as_dict(),
            "circumference_mm": self.circumference_mm,
            "layflat_width_mm": self.layflat_width_mm,
            "print_width_mm": self.print_width_mm,
            "height_mm": self.height_mm,
            "max_required_pct": self.max_required_pct,
            "film_capacity_with_reserve_pct": self.film_capacity_with_reserve_pct,
            "feasible": self.feasible,
            "slide_on_obstructions_mm": list(self.obstructions_mm),
            "high_distortion_bands_mm": [list(b) for b in self.high_distortion_bands],
            "high_distortion_threshold_pct_uncalibrated": HIGH_DISTORTION_PCT,
            "bands": [
                {
                    "height_mm": b.height_mm,
                    "perimeter_mm": b.perimeter_mm,
                    "required_pct": b.required_pct,
                }
                for b in self.bands
            ],  # fmt: skip
            "not_modelled": list(NOT_MODELLED),
            "coordinate_unit": "mm_unverified",
            "physical_accuracy_validation_status": "DEFERRED_OWNER_VALIDATION",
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
    perimeters = [s.perimeter_mm for s in samples]
    if spec.kind == "shrink":
        circumference = max(perimeters) * (1 + spec.clearance_pct / 100.0)
        required = [100.0 * (1 - p / circumference) for p in perimeters]
        # the tube goes on from the top: every section above the sleeve must fit through it
        obstructions = tuple(
            round(s.height_mm, 3)
            for s in spec.stations
            if s.height_mm > spec.top_mm and s.perimeter_mm >= circumference
        )
    else:
        circumference = min(perimeters) / (1 + spec.clearance_pct / 100.0)
        required = [100.0 * (p / circumference - 1) for p in perimeters]
        # the tube is pulled on from the top: it must stretch over every wider part above
        limit = spec.film_capacity_pct - spec.reserve_pct
        obstructions = tuple(
            round(s.height_mm, 3)
            for s in spec.stations
            if s.height_mm > spec.top_mm and 100.0 * (s.perimeter_mm / circumference - 1) > limit
        )
    bands = tuple(
        SleeveBand(round(s.height_mm - spec.bottom_mm, 3), round(s.perimeter_mm, 3), round(r, 2))
        for s, r in zip(samples, required, strict=True)
    )
    worst = max(b.required_pct for b in bands)
    capacity = spec.film_capacity_pct - spec.reserve_pct
    revision = "sleeve-label:" + _digest({"contract": SLEEVE_CONTRACT, "spec": spec.as_dict()})
    return SleeveDesign(
        spec=spec,
        revision_id=revision,
        circumference_mm=round(circumference, 3),
        layflat_width_mm=round(circumference / 2.0, 3),
        print_width_mm=round(circumference + spec.seam_overlap_mm, 3),
        height_mm=round(spec.top_mm - spec.bottom_mm, 3),
        bands=bands,
        max_required_pct=worst,
        film_capacity_with_reserve_pct=round(capacity, 3),
        feasible=worst <= capacity,
        obstructions_mm=obstructions,
        high_distortion_bands=_bands_above(bands, HIGH_DISTORTION_PCT),
    )


def stations_from_mesh(
    vertices: Sequence[Sequence[float]] | np.ndarray,
    triangles: Sequence[Sequence[int]] | np.ndarray,
    heights: Iterable[float],
) -> tuple[SleeveStation, ...]:
    """Convex-hull perimeters of exact horizontal sections of a z-up triangle mesh (mm).
    Heights are absolute z values of the mesh; returned stations keep them."""
    verts = np.asarray(vertices, dtype=float)
    tris = np.asarray(triangles, dtype=np.int64)
    if verts.ndim != 2 or verts.shape[1] != 3 or tris.ndim != 2 or tris.shape[1] != 3:
        raise SleeveLabelError("mesh_shape_invalid")
    if tris.size and (tris.min() < 0 or tris.max() >= len(verts)):
        raise SleeveLabelError("mesh_triangle_index_invalid")
    pairs = np.concatenate([tris[:, [0, 1]], tris[:, [1, 2]], tris[:, [2, 0]]])
    edges = np.unique(np.sort(pairs, axis=1), axis=0)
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


def stations_from_points(
    points: Iterable[Sequence[float]], heights: Iterable[float], slab_mm: float = 0.5
) -> tuple[SleeveStation, ...]:
    """Convex-hull perimeters of horizontal slabs of a z-up point set (mm), one per height.
    Heights whose slab holds fewer than three points are skipped."""
    pts = [(float(p[0]), float(p[1]), float(p[2])) for p in points]
    stations: list[SleeveStation] = []
    for z in heights:
        hull = _convex_hull([(x, y) for x, y, pz in pts if abs(pz - z) <= slab_mm])
        if len(hull) >= 3:
            stations.append(SleeveStation(float(z), _closed_length(hull)))
    return tuple(stations)


def ellipse_perimeter(width_mm: float, depth_mm: float) -> float:
    """Ramanujan's second approximation; exact for a circle."""
    a, b = width_mm / 2.0, depth_mm / 2.0
    h = ((a - b) / (a + b)) ** 2
    return math.pi * (a + b) * (1 + 3 * h / (10 + math.sqrt(4 - 3 * h)))


def sleeve_dieline_svg(design: SleeveDesign) -> bytes:
    """Print layout: full width (circumference + seam) x height, seam band, strong-distortion
    bands shaded, one dashed line with its shrink/stretch every 10 mm. 1 unit = 1 mm."""
    w, h, m = design.print_width_mm, design.height_mm, 10.0
    seam_x = design.circumference_mm
    word = "shrink" if design.spec.kind == "shrink" else "stretch"
    parts = [
        f'<rect x="{m}" y="{m}" width="{w:.3f}" height="{h:.3f}" fill="none" '
        'stroke="#d00000" stroke-width="0.3"><title>cut outline</title></rect>',
        f'<rect x="{m + seam_x:.3f}" y="{m}" width="{design.spec.seam_overlap_mm:.3f}" '
        f'height="{h:.3f}" fill="#d0d0d0" stroke="none"><title>seam overlap</title></rect>',
    ]
    for start, end in design.high_distortion_bands:
        parts.append(
            f'<rect x="{m}" y="{m + h - end:.3f}" width="{seam_x:.3f}" height="{end - start:.3f}" '
            f'fill="#ffd8b0" fill-opacity="0.5" stroke="none"><title>over {HIGH_DISTORTION_PCT:.0f}'
            f"% {word}: artwork distorts</title></rect>"
        )
    next_mark = 0.0
    for band in design.bands:
        if band.height_mm + 1e-9 < next_mark and band is not design.bands[-1]:
            continue
        next_mark = band.height_mm + SVG_BAND_STEP_MM
        y = m + h - band.height_mm
        parts.append(
            f'<line x1="{m}" y1="{y:.3f}" x2="{m + seam_x:.3f}" y2="{y:.3f}" stroke="#0050d0" '
            'stroke-width="0.2" stroke-dasharray="2 2"/>'
            f'<text x="{m + 1}" y="{y - 0.6:.3f}" font-size="2.5" fill="#0050d0" '
            f'font-family="sans-serif">{band.height_mm:.0f} mm: {band.required_pct:.1f}% '
            f"{word}</text>"
        )
    source = design.spec.source
    note = escape(
        f"{design.revision_id} | Design Model {source.design_model_revision_id} | geometry "
        f"{source.geometry_revision_id} | {SLEEVE_DISCLAIMER}"
    )
    # the label dieline contract's known 10 mm mark, to check the print scale
    mark_y, mark_end = m + h + 3.0, m + SCALE_MARK_LENGTH_MM_UNVERIFIED
    parts.append(
        '<g id="scale-verification-layer" data-layer="SCALE_VERIFICATION" '
        'data-coordinate-unit="mm_unverified" '
        f'data-known-spacing-mm-unverified="{SCALE_MARK_LENGTH_MM_UNVERIFIED:g}">'
        '<path id="known-10mm-scale-mark" fill="none" stroke="black" stroke-width="0.2" '
        f'd="M {m} {mark_y - 1:.3f} L {m} {mark_y + 1:.3f} M {m} {mark_y:.3f} '
        f'L {mark_end} {mark_y:.3f} M {mark_end} {mark_y - 1:.3f} L {mark_end} {mark_y + 1:.3f}"/>'
        "</g>"
    )
    markers = (
        'data-coordinate-unit="mm_unverified" data-scale-state="METRIC_UNVERIFIED" '
        f"data-sleeve-revision-id={quoteattr(design.revision_id)} "
        f"data-source-design-model-revision-id={quoteattr(source.design_model_revision_id)} "
        f"data-source-design-document-sha256={quoteattr(source.design_document_sha256)} "
        f"data-source-geometry-revision-id={quoteattr(source.geometry_revision_id)}"
    )
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 2 * m:.3f}mm" '
        f'height="{h + 2 * m + 8:.3f}mm" viewBox="0 0 {w + 2 * m:.3f} {h + 2 * m + 8:.3f}" '
        f"{markers}>"
        f"<desc>{note}</desc>{''.join(parts)}"
        f'<text x="{m}" y="{h + 2 * m + 5:.3f}" font-size="2" font-family="sans-serif">{note}'
        "</text></svg>\n"
    )
    return svg.encode("utf-8")


def sleeve_record_json(design: SleeveDesign) -> bytes:
    """Machine-readable sidecar with every flag, written next to the SVG it names by digest."""
    record = {
        **design.as_dict(),
        "scale_state": "METRIC_UNVERIFIED",
        "svg_sha256": hashlib.sha256(sleeve_dieline_svg(design)).hexdigest(),
    }
    return (json.dumps(record, indent=2, sort_keys=True) + "\n").encode("utf-8")


def _bands_above(bands: Sequence[SleeveBand], limit_pct: float) -> tuple[tuple[float, float], ...]:
    spans: list[tuple[float, float]] = []
    start: float | None = None
    previous: float | None = None
    for band in bands:
        if band.required_pct > limit_pct and start is None:
            start = band.height_mm if previous is None else previous
        elif band.required_pct <= limit_pct and start is not None:
            spans.append((start, band.height_mm))
            start = None
        previous = band.height_mm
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
    "HIGH_DISTORTION_PCT",
    "MIN_HOLD_STRETCH_PCT",
    "NOT_MODELLED",
    "SLEEVE_CONTRACT",
    "SLEEVE_DISCLAIMER",
    "SLEEVE_KINDS",
    "SleeveBand",
    "SleeveDesign",
    "SleeveLabelError",
    "SleeveSource",
    "SleeveSpec",
    "SleeveStation",
    "design_sleeve",
    "ellipse_perimeter",
    "perimeter_at",
    "sleeve_dieline_svg",
    "sleeve_record_json",
    "stations_from_mesh",
    "stations_from_points",
]
