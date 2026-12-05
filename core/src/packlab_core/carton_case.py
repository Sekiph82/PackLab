"""Parametric corrugated shipping case (FEFCO 0201 regular slotted container) and its dieline.

Design geometry only: every size here is a nominal design value in millimetres derived from
declared inputs (product footprint, count layout, board caliper). Board behaviour, real
scoring allowances, compression strength and print fit belong to the board supplier and to
physical tests, so the result is never manufacturing-authorised or print-ready by itself.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass
from xml.sax.saxutils import escape, quoteattr

from .label_dieline_svg import SCALE_MARK_LENGTH_MM_UNVERIFIED

CARTON_CASE_CONTRACT = "packlab.carton-case-fefco0201.v1"
DESIGN_DISCLAIMER = (
    "DESIGN OUTPUT ONLY - nominal mm from declared inputs. Only the board caliper is "
    "allowed for; flute profile, flute direction, print side and scoring allowances are not "
    "modelled, and compression strength and print fit are not verified; the board supplier "
    "must confirm the die before manufacturing."
)

Point = tuple[float, float]
Segment = tuple[Point, Point]


class CartonCaseError(ValueError):
    """Raised when a case cannot be designed from the declared inputs."""


@dataclass(frozen=True, slots=True)
class CartonCaseSpec:
    """Declared inputs. Product sizes are the packed unit's footprint (length x width x height)."""

    product_length_mm: float
    product_width_mm: float
    product_height_mm: float
    count_length: int
    count_width: int
    count_layers: int = 1
    clearance_mm: float = 2.0
    board_caliper_mm: float = 4.0
    glue_tab_mm: float = 35.0
    board_grammage_gsm: float | None = None
    edge_crush_kn_per_m: float | None = None

    def __post_init__(self) -> None:
        sizes = (self.product_length_mm, self.product_width_mm, self.product_height_mm)
        counts = (self.count_length, self.count_width, self.count_layers)
        if not all(math.isfinite(v) and v > 0.0 for v in sizes):
            raise CartonCaseError("product_size_must_be_positive")
        if not all(type(c) is int and c >= 1 for c in counts):
            raise CartonCaseError("counts_must_be_positive_integers")
        if not (math.isfinite(self.clearance_mm) and self.clearance_mm >= 0.0):
            raise CartonCaseError("clearance_must_be_non_negative")
        if not (math.isfinite(self.board_caliper_mm) and 0.5 <= self.board_caliper_mm <= 20.0):
            raise CartonCaseError("board_caliper_out_of_range")
        tab_ok = 3 * self.board_caliper_mm <= self.glue_tab_mm <= 100.0
        if not (math.isfinite(self.glue_tab_mm) and tab_ok):
            raise CartonCaseError("glue_tab_out_of_range")
        for optional in (self.board_grammage_gsm, self.edge_crush_kn_per_m):
            if optional is not None and not (math.isfinite(optional) and optional > 0.0):
                raise CartonCaseError("declared_board_property_must_be_positive")

    def as_dict(self) -> dict[str, object]:
        return {
            "product_length_mm": float(self.product_length_mm),
            "product_width_mm": float(self.product_width_mm),
            "product_height_mm": float(self.product_height_mm),
            "count_length": self.count_length,
            "count_width": self.count_width,
            "count_layers": self.count_layers,
            "clearance_mm": float(self.clearance_mm),
            "board_caliper_mm": float(self.board_caliper_mm),
            "glue_tab_mm": float(self.glue_tab_mm),
            "board_grammage_gsm": _opt(self.board_grammage_gsm),
            "edge_crush_kn_per_m": _opt(self.edge_crush_kn_per_m),
        }


@dataclass(frozen=True, slots=True)
class CartonCaseDesign:
    spec: CartonCaseSpec
    revision_id: str
    inside_mm: tuple[float, float, float]
    outside_mm: tuple[float, float, float]
    blank_mm: tuple[float, float]
    blank_area_m2: float
    blank_mass_g: float | None
    box_compression_n: float | None
    cut_lines: tuple[Segment, ...]
    crease_lines: tuple[Segment, ...]
    contract: str = CARTON_CASE_CONTRACT

    @property
    def units_per_case(self) -> int:
        return self.spec.count_length * self.spec.count_width * self.spec.count_layers

    def as_dict(self) -> dict[str, object]:
        return {
            "contract": self.contract,
            "style": "FEFCO 0201",
            "revision_id": self.revision_id,
            "spec": self.spec.as_dict(),
            "units_per_case": self.units_per_case,
            "inside_mm": list(self.inside_mm),
            "inside_axes": "length>=width (FEFCO L is the longer side), depth",
            "outside_mm": list(self.outside_mm),
            "blank_mm": list(self.blank_mm),
            "blank_area_m2": self.blank_area_m2,
            "blank_mass_g_estimate": self.blank_mass_g,
            "box_compression_n_mckee_estimate": self.box_compression_n,
            "coordinate_unit": "mm_design_nominal",
            "supplier_confirmation_required": True,
            "manufacturing_authorized": False,
            "print_ready": False,
            "disclaimer": DESIGN_DISCLAIMER,
        }


def design_carton_case(spec: CartonCaseSpec) -> CartonCaseDesign:
    t = spec.board_caliper_mm
    inside = (
        spec.count_length * spec.product_length_mm + spec.clearance_mm,
        spec.count_width * spec.product_width_mm + spec.clearance_mm,
        spec.count_layers * spec.product_height_mm + spec.clearance_mm,
    )
    # FEFCO convention: L is the longer side, so the outer flaps on the L panels meet at the
    # middle and the inner flaps on the W panels never collide. Product orientation in the
    # layout does not change the blank, so a wider-than-long layout is swapped.
    length, width = max(inside[0], inside[1]), min(inside[0], inside[1])
    depth = inside[2]
    inside = (length, width, depth)
    # ponytail: one caliper per panel and two per depth is a common nominal allowance;
    # real allowances are flute- and plant-specific, so the supplier confirms the die.
    panel_l, panel_w = length + t, width + t
    body_h = depth + 2 * t
    flap = (width + t) / 2.0
    slot = t
    tab = spec.glue_tab_mm
    if tab > panel_w:
        raise CartonCaseError("glue_tab_wider_than_panel")
    taper = min(tab, body_h / 4.0)
    xs = (tab, tab + panel_l, tab + panel_l + panel_w, tab + 2 * panel_l + panel_w)
    x_end = tab + 2 * panel_l + 2 * panel_w
    y0, y1, y2, y3 = 0.0, flap, flap + body_h, 2 * flap + body_h

    bottom: list[Point] = [(tab, y1), (tab, y0)]
    for x in xs[1:]:
        bottom += [(x - slot / 2, y0), (x - slot / 2, y1), (x + slot / 2, y1), (x + slot / 2, y0)]
    bottom.append((x_end, y0))
    top: list[Point] = [(x_end, y3)]
    for x in reversed(xs[1:]):
        top += [(x + slot / 2, y3), (x + slot / 2, y2), (x - slot / 2, y2), (x - slot / 2, y3)]
    top += [(tab, y3), (tab, y2), (0.0, y2 - taper), (0.0, y1 + taper)]
    outline = bottom + top
    cut = tuple(
        (outline[i], outline[(i + 1) % len(outline)])
        for i in range(len(outline))
        if outline[i] != outline[(i + 1) % len(outline)]
    )

    crease: list[Segment] = [((x, y1), (x, y2)) for x in xs]
    edges = (tab,) + tuple(v for x in xs[1:] for v in (x - slot / 2, x + slot / 2)) + (x_end,)
    for y in (y1, y2):
        crease += [((edges[i], y), (edges[i + 1], y)) for i in range(0, len(edges), 2)]

    area_m2 = _polygon_area(outline) / 1e6
    mass = None if spec.board_grammage_gsm is None else area_m2 * spec.board_grammage_gsm
    outside = (length + 2 * t, width + 2 * t, depth + 4 * t)
    bct = None
    if spec.edge_crush_kn_per_m is not None:
        # McKee (simplified): BCT = 5.874 * ECT * sqrt(caliper * perimeter), SI units.
        perimeter_m = 2 * (outside[0] + outside[1]) / 1000.0
        ect_n_per_m = spec.edge_crush_kn_per_m * 1000.0
        bct = 5.874 * ect_n_per_m * math.sqrt((t / 1000.0) * perimeter_m)

    rounded = tuple(round(v, 3) for v in inside)
    revision = "carton-case:" + _digest(
        {"contract": CARTON_CASE_CONTRACT, "spec": spec.as_dict(), "inside_mm": list(rounded)}
    )
    return CartonCaseDesign(
        spec=spec,
        revision_id=revision,
        inside_mm=(rounded[0], rounded[1], rounded[2]),
        outside_mm=(round(outside[0], 3), round(outside[1], 3), round(outside[2], 3)),
        blank_mm=(round(x_end, 3), round(y3, 3)),
        blank_area_m2=round(area_m2, 6),
        blank_mass_g=None if mass is None else round(mass, 1),
        box_compression_n=None if bct is None else round(bct, 0),
        cut_lines=cut,
        crease_lines=tuple(crease),
    )


def carton_dieline_svg(design: CartonCaseDesign) -> bytes:
    """Cut lines solid, crease lines dashed; 1 SVG user unit = 1 mm.

    The root carries the revision, print_ready="false" and METRIC_UNVERIFIED machine-readably,
    and a known 10 mm mark sits under the blank so a printed proof's scale can be checked.
    """
    w, h = design.blank_mm
    m = 10.0

    def lines(segments: tuple[Segment, ...], style: str) -> str:
        return "".join(
            f'<line x1="{a[0] + m:.3f}" y1="{h - a[1] + m:.3f}" '
            f'x2="{b[0] + m:.3f}" y2="{h - b[1] + m:.3f}" {style}/>'
            for a, b in segments
        )

    note = escape(f"{design.revision_id} | {DESIGN_DISCLAIMER}")
    mark_y, mark_end = h + m + 4.0, m + SCALE_MARK_LENGTH_MM_UNVERIFIED
    scale_mark = (
        '<g id="scale-verification-layer" data-layer="SCALE_VERIFICATION" '
        'data-coordinate-unit="mm_unverified" '
        f'data-known-spacing-mm-unverified="{SCALE_MARK_LENGTH_MM_UNVERIFIED:g}">'
        '<path id="known-10mm-scale-mark" fill="none" stroke="black" stroke-width="0.2" '
        f'd="M {m} {mark_y - 1:.3f} L {m} {mark_y + 1:.3f} M {m} {mark_y:.3f} '
        f'L {mark_end} {mark_y:.3f} M {mark_end} {mark_y - 1:.3f} L {mark_end} {mark_y + 1:.3f}"/>'
        "</g>"
    )
    svg = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{w + 2 * m:.3f}mm" '
        f'height="{h + 2 * m + 8:.3f}mm" viewBox="0 0 {w + 2 * m:.3f} {h + 2 * m + 8:.3f}" '
        'data-coordinate-unit="mm_design_nominal" data-scale-state="METRIC_UNVERIFIED" '
        'data-print-ready="false" '
        f"data-carton-revision-id={quoteattr(design.revision_id)}>"
        f"<desc>{note}</desc>"
        f'<g id="cut">{lines(design.cut_lines, chr(32).join(_CUT))}</g>'
        f'<g id="crease">{lines(design.crease_lines, chr(32).join(_CREASE))}</g>'
        f"{scale_mark}"
        f'<text x="{m:.3f}" y="{h + 2 * m + 5:.3f}" font-size="3.5" '
        f'font-family="sans-serif">{note}</text></svg>\n'
    )
    return svg.encode("utf-8")


def carton_dieline_dxf(design: CartonCaseDesign) -> bytes:
    """Minimal ASCII DXF: LINE entities on layers CUT and CREASE, units mm ($INSUNITS 4)."""
    rows = ["999", f"{design.revision_id} | {DESIGN_DISCLAIMER}"]
    rows += ["999", "print_ready=false scale_state=METRIC_UNVERIFIED"]
    rows += ["0", "SECTION", "2", "HEADER", "9", "$INSUNITS", "70", "4", "0", "ENDSEC"]
    rows += ["0", "SECTION", "2", "ENTITIES"]
    for layer, segments in (("CUT", design.cut_lines), ("CREASE", design.crease_lines)):
        for a, b in segments:
            rows += ["0", "LINE", "8", layer, "10", f"{a[0]:.3f}", "20", f"{a[1]:.3f}"]
            rows += ["30", "0.0", "11", f"{b[0]:.3f}", "21", f"{b[1]:.3f}", "31", "0.0"]
    rows += ["0", "ENDSEC", "0", "EOF"]
    return ("\r\n".join(rows) + "\r\n").encode("ascii")


_CUT = ('stroke="#d00000"', 'stroke-width="0.3"', 'fill="none"')
_CREASE = ('stroke="#0050d0"', 'stroke-width="0.3"', 'stroke-dasharray="3 2"', 'fill="none"')


def _opt(value: float | None) -> float | None:
    return None if value is None else float(value)


def _polygon_area(points: list[Point]) -> float:
    total = 0.0
    for i, (x0, y0) in enumerate(points):
        x1, y1 = points[(i + 1) % len(points)]
        total += x0 * y1 - x1 * y0
    return abs(total) / 2.0


def _digest(value: dict[str, object]) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()


__all__ = [
    "CARTON_CASE_CONTRACT",
    "DESIGN_DISCLAIMER",
    "CartonCaseDesign",
    "CartonCaseError",
    "CartonCaseSpec",
    "carton_dieline_dxf",
    "carton_dieline_svg",
    "design_carton_case",
]
