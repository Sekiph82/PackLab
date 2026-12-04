"""GS1 symbol from the ERP projection, placed on a Design Model label panel (PL-0518).

1. GTIN and symbology source: the active ERP ``product_barcode`` record of the product
   (contract 1.5.0, ERP 56b9aba2) in the local ERP projection (``erp_sync``); ERP owns both
   (the owner's GS1 allocation). By default the GTIN is ``data.gtin`` and the symbol its
   recorded ``barcode_type`` ("symbology of that GTIN"); ``packaging_level`` only says which
   level that GTIN is and is reported. Asking for CARTON or PALLET reads ``carton_gtin`` /
   ``pallet_gtin`` (GTIN-14) with ``carton_barcode_type`` / ``pallet_barcode_type`` (1.5.0)
   when that type is set; if it is unset (null or absent, e.g. a 1.4.x record) only the
   record's own ``packaging_level`` can be asked for, any other level is refused. The GTIN
   length is only a consistency check. A missing product or barcode record, an unsupported
   type, a missing GTIN, a non-digit value, a wrong length, an all-zero GTIN or a wrong GS1
   mod-10 check digit is refused; no GTIN or symbology is ever invented, defaulted or taken
   from ``product.data.barcode``.
2. Symbol: ERP EAN13 -> EAN-13, UPC_A -> UPC-A, ITF14 -> ITF-14 (with a bearer frame).
   Module pattern and size at a magnification (see ``SYMBOLOGIES``; EAN-8 has no ERP type
   and is only reachable for a raw GTIN with an explicit symbology).
3. Placement on the lay-flat panel of a label dieline (``print_fit.panel_from_label_dieline``):
   the bar area becomes a ``print_fit`` BARCODE element so the PL-0519 checks run unchanged,
   plus symbology-exact GS1 checks (per-side quiet zone, X range, wrap arc, ITF-14 frame).
4. Curvature: on a cylinder wrap, PICKET_FENCE (bars parallel to the axis, the symbol width
   around the circumference) or LADDER (bars around the circumference, the symbol width along
   the axis); a symbol arc over ``max_barcode_wrap_angle_deg`` is reported.

Geometry only: no GS1 verification or grading, no print or scan verification, no HRI text.
"""

from __future__ import annotations

import json
import math
import sys
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from .erp_contract import FeedProjection
from .erp_sync import load_projection, records_of
from .label_metric_surface_binding import LabelDielineRevision
from .print_fit import (
    LAY_FLAT,
    PROJECTED,
    PrintElement,
    PrintFitCheck,
    PrintFitReport,
    PrintFitRules,
    _edge_gaps,
    _gaps,
    _project,
    check_print_fit,
    load_effective_print_fit_rules,
    panel_from_label_dieline,
)

GS1_PLACEMENT_CONTRACT = "packlab.gs1-placement.v1"
BARCODE_ENTITY = "product_barcode"  # contract 1.4.0 (carton/pallet types 1.5.0)
BARCODE_TYPE_SOURCE = "erp_projection:product_barcode.data.barcode_type"
# ERP barcode_type -> PackLab symbology; the other contract types are refused (not drawn here).
ERP_BARCODE_TYPES = {"EAN13": "EAN-13", "UPC_A": "UPC-A", "ITF14": "ITF-14"}
ERP_UNSUPPORTED_BARCODE_TYPES = frozenset({"GS1_128", "GS1_DATAMATRIX", "CODE128", "QR_CODE"})
# Contract 1.4.0 packaging_level: which trade-item level the record's own data.gtin is.
PACKAGING_LEVELS = frozenset({"UNIT", "INNER_PACK", "CARTON", "PALLET"})
# Contract 1.5.0: level -> (its GTIN-14 field, that GTIN's symbology field) in the record data.
LEVEL_FIELDS = {
    "CARTON": ("carton_gtin", "carton_barcode_type"),
    "PALLET": ("pallet_gtin", "pallet_barcode_type"),
}
GTIN_SOURCE_FIELD = f"erp_projection:{BARCODE_ENTITY}.data.gtin"
Orientation = Literal["PICKET_FENCE", "LADDER"]


class Gs1Error(ValueError):
    """Refusal with a stable code (the exception message)."""


@dataclass(frozen=True, slots=True)
class Symbology:
    name: str
    gtin_length: int
    nominal_x_mm: float  # X at 100 % magnification
    min_x_mm: float
    max_x_mm: float
    quiet_left_x: float  # quiet zones in modules (X)
    quiet_right_x: float
    bar_height_100_mm: float
    height_scales: bool  # bar height follows magnification (EAN/UPC) or is a fixed minimum


# GS1 General Specifications, symbol specification tables (verify against the current
# edition before release): EAN/UPC X 0.330 mm at 100 %, general retail POS range 80-200 %
# (0.264-0.660 mm); EAN-13 95 modules, quiet zones 11X left / 7X right, bar height 22.85 mm at
# 100 %; UPC-A 95 modules, 9X / 9X, 22.85 mm; EAN-8 67 modules, 7X / 7X, 18.23 mm; ITF-14
# X 0.495-1.016 mm, minimum bar height 31.75 mm, quiet zones 10X, bearer bar 4.83 mm at
# X 1.016 mm (100 %: 152.4 x 41.4 mm overall with frame).
SYMBOLOGIES = {
    "EAN-13": Symbology("EAN-13", 13, 0.330, 0.264, 0.660, 11, 7, 22.85, True),
    "UPC-A": Symbology("UPC-A", 12, 0.330, 0.264, 0.660, 9, 9, 22.85, True),
    "EAN-8": Symbology("EAN-8", 8, 0.330, 0.264, 0.660, 7, 7, 18.23, True),
    "ITF-14": Symbology("ITF-14", 14, 1.016, 0.495, 1.016, 10, 10, 31.75, False),
}
_GTIN_LENGTHS = frozenset(s.gtin_length for s in SYMBOLOGIES.values())
ITF14_WIDE_RATIO = 2.5  # PackLab choice inside GS1's 2.25-3.0 wide:narrow range
ITF14_BEARER_100_MM = 4.83  # scaled with X (PackLab choice)

_L = ("0001101", "0011001", "0010011", "0111101", "0100011",
      "0110001", "0101111", "0111011", "0110111", "0001011")  # fmt: skip
_R = tuple(code.translate(str.maketrans("01", "10")) for code in _L)
_G = tuple(code[::-1] for code in _R)
_EAN13_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
                 "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")  # fmt: skip
_ITF = ("nnwwn", "wnnnw", "nwnnw", "wwnnn", "nnwnw",
        "wnwnn", "nwwnn", "nnnww", "wnnwn", "nwnwn")  # fmt: skip


# --- 1. GTIN source ---------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Gtin:
    """A GTIN with its symbology, both read from one ERP ``product_barcode`` record."""

    value: str
    symbology_name: str  # key of SYMBOLOGIES
    product_record_id: str
    product_version: int
    barcode_record_id: str
    barcode_record_version: int
    barcode_type: str  # the ERP value, e.g. EAN13
    packaging_level: str
    source: str = GTIN_SOURCE_FIELD
    barcode_type_source: str = BARCODE_TYPE_SOURCE

    @property
    def symbology(self) -> Symbology:
        return SYMBOLOGIES[self.symbology_name]


def gs1_check_digit(body: str) -> int:
    """GS1 mod-10 check digit of the digits before it (weights 3,1,3,... from the right)."""
    total = sum(int(d) * (3 if i % 2 == 0 else 1) for i, d in enumerate(reversed(body)))
    return (10 - total % 10) % 10


def validate_gtin(value: object) -> str:
    if value is None or value == "":
        raise Gs1Error("gtin_missing_in_erp_projection")
    if not isinstance(value, str) or not value.isascii() or not value.isdigit():
        raise Gs1Error("gtin_characters_invalid")  # an int would have lost leading zeros
    if len(value) not in _GTIN_LENGTHS:
        raise Gs1Error("gtin_length_invalid")
    if not value.strip("0"):
        raise Gs1Error("gtin_reserved")  # all zeros passes mod-10 but GS1 never allocates it
    if gs1_check_digit(value[:-1]) != int(value[-1]):
        raise Gs1Error("gtin_check_digit_invalid")
    return value


def _symbology_for(value: str, symbology_name: str) -> Symbology:
    """The recorded symbology; the GTIN length only has to agree with it."""
    sym = SYMBOLOGIES.get(symbology_name)
    if sym is None:
        raise Gs1Error("symbology_invalid")
    if len(value) != sym.gtin_length:
        raise Gs1Error("gtin_does_not_match_barcode_type")
    return sym


def gtin_from_projection(projection: FeedProjection, sku: str, *, level: str | None = None) -> Gtin:
    """GTIN and symbology of the active ERP product whose ``sku`` (or record id) is ``sku``,
    from its active ``product_barcode`` record (``data.gtin`` with ``data.barcode_type``).

    ``level`` asks for the symbol of one packaging level: CARTON/PALLET with a recorded
    ``carton_barcode_type``/``pallet_barcode_type`` read ``carton_gtin``/``pallet_gtin``
    (GTIN-14); otherwise it must be the record's own ``packaging_level``."""
    matches = [
        r for r in records_of(projection, "product") if sku in (r.get("sku"), r["feed_record_id"])
    ]
    if not matches:
        raise Gs1Error("erp_product_missing_in_projection")
    if len(matches) > 1:
        raise Gs1Error("erp_product_ambiguous_in_projection")
    (product,) = matches
    barcodes = [
        r
        for r in records_of(projection, BARCODE_ENTITY)
        if r.get("product_id") == product["feed_record_id"] and r.get("is_active") is True
    ]
    if not barcodes:
        raise Gs1Error("erp_barcode_record_missing")  # 1.3.x data: no symbology to read
    if len(barcodes) > 1:
        raise Gs1Error("erp_barcode_record_ambiguous")
    (record,) = barcodes
    recorded = record.get("packaging_level")
    if recorded not in PACKAGING_LEVELS:
        raise Gs1Error("packaging_level_invalid")
    gtin_field, type_field = "gtin", "barcode_type"
    asked = level or recorded  # no level = the record's own level, same checks (V03-R1 LOW-2)
    level_fields = LEVEL_FIELDS.get(asked)
    if level_fields and record.get(level_fields[1]) is not None:  # 1.5.0: null or
        gtin_field, type_field = level_fields  # absent = not set in the ERP
        own = (record.get("gtin"), record.get("barcode_type"))
        if (
            asked == recorded
            and own[0] is not None
            and record.get(gtin_field) is not None
            and own != (record.get(gtin_field), record.get(type_field))
        ):  # review V03 MEDIUM-1: the ERP describes this level twice, differently
            raise Gs1Error(f"erp_level_gtin_conflict:{asked}")
        recorded = asked  # carton_gtin/pallet_gtin is the item of the asked level
    elif level is not None and level != recorded:
        raise Gs1Error(f"symbology_not_recorded_for_level:{level}")
    barcode_type = record.get(type_field)
    if barcode_type in ERP_UNSUPPORTED_BARCODE_TYPES:
        raise Gs1Error(f"symbology_not_supported:{barcode_type}")
    if barcode_type not in ERP_BARCODE_TYPES:
        raise Gs1Error("barcode_type_invalid")
    value = validate_gtin(record.get(gtin_field))
    if gtin_field != "gtin" and len(value) != 14:
        raise Gs1Error("gtin_length_invalid")  # contract: carton_gtin/pallet_gtin are GTIN-14
    symbology_name = ERP_BARCODE_TYPES[barcode_type]
    _symbology_for(value, symbology_name)
    return Gtin(
        value,
        symbology_name,
        product["feed_record_id"],
        product["feed_version"],
        record["feed_record_id"],
        record["feed_version"],
        barcode_type,
        recorded,
        f"erp_projection:{BARCODE_ENTITY}.data.{gtin_field}",
        f"erp_projection:{BARCODE_ENTITY}.data.{type_field}",
    )


# --- 2. Symbol data -----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Gs1Symbol:
    symbology: Symbology
    gtin: str
    magnification: float
    x_dim_mm: float
    elements: tuple[float, ...]  # alternating bar/space widths in X, starting with a bar
    bar_height_mm: float
    bearer_mm: float  # ITF-14 frame thickness, 0 otherwise

    @property
    def modules(self) -> float:
        return sum(self.elements)

    @property
    def bars_width_mm(self) -> float:
        return self.modules * self.x_dim_mm

    @property
    def quiet_left_mm(self) -> float:
        return self.symbology.quiet_left_x * self.x_dim_mm

    @property
    def quiet_right_mm(self) -> float:
        return self.symbology.quiet_right_x * self.x_dim_mm

    @property
    def width_with_quiet_zones_mm(self) -> float:
        return self.bars_width_mm + self.quiet_left_mm + self.quiet_right_mm

    @property
    def overall_mm(self) -> tuple[float, float]:
        """Width and height including quiet zones and any bearer frame (no HRI text)."""
        return (
            self.width_with_quiet_zones_mm + 2 * self.bearer_mm,
            self.bar_height_mm + 2 * self.bearer_mm,
        )

    @property
    def pattern(self) -> str:
        """Module string ('1' bar, '0' space); EAN/UPC only (ITF-14 widths are not integer)."""
        if self.symbology.name == "ITF-14":
            raise Gs1Error("gs1_pattern_not_modular")
        return "".join(str(1 - i % 2) * int(w) for i, w in enumerate(self.elements))


def ean_upc_pattern(gtin: str) -> str:
    if len(gtin) == 8:
        left, right, parity = gtin[:4], gtin[4:], "LLLL"
    else:
        digits = gtin.zfill(13)  # UPC-A is EAN-13 with a leading 0 (all-L left half)
        left, right, parity = digits[1:7], digits[7:], _EAN13_PARITY[int(digits[0])]
    halves = "".join((_L if p == "L" else _G)[int(d)] for d, p in zip(left, parity, strict=True))
    return "101" + halves + "01010" + "".join(_R[int(d)] for d in right) + "101"


def _runs(pattern: str) -> tuple[float, ...]:
    runs = [1]
    for prev, cur in zip(pattern, pattern[1:], strict=False):
        if cur == prev:
            runs[-1] += 1
        else:
            runs.append(1)
    return tuple(float(r) for r in runs)


def itf14_elements(gtin: str, wide: float = ITF14_WIDE_RATIO) -> tuple[float, ...]:
    out = [1.0, 1.0, 1.0, 1.0]  # start: narrow bar, space, bar, space
    for a, b in zip(gtin[::2], gtin[1::2], strict=True):
        for bar, space in zip(_ITF[int(a)], _ITF[int(b)], strict=True):
            out += [wide if bar == "w" else 1.0, wide if space == "w" else 1.0]
    return (*out, wide, 1.0, 1.0)  # stop: wide bar, narrow space, narrow bar


def gs1_symbol(
    gtin: Gtin | str, magnification: float = 1.0, *, symbology: str | None = None
) -> Gs1Symbol:
    """Symbol of an ERP ``Gtin`` (its recorded symbology), or of a raw GTIN string with an
    explicit ``symbology`` (a SYMBOLOGIES key); the GTIN length is never the decision."""
    name: str | None
    if isinstance(gtin, Gtin):
        value, name = validate_gtin(gtin.value), gtin.symbology_name
    else:
        value, name = validate_gtin(gtin), symbology
    if name is None:
        raise Gs1Error("symbology_missing")
    sym = _symbology_for(value, name)
    if (
        isinstance(magnification, bool)
        or not isinstance(magnification, int | float)
        or not math.isfinite(magnification)
        or magnification <= 0.0
    ):
        raise Gs1Error("gs1_magnification_invalid")
    x_dim = round(sym.nominal_x_mm * magnification, 6)
    if sym.name == "ITF-14":
        elements = itf14_elements(value)
        bearer = round(ITF14_BEARER_100_MM * magnification, 6)
    else:
        elements, bearer = _runs(ean_upc_pattern(value)), 0.0
    height = sym.bar_height_100_mm * (magnification if sym.height_scales else 1.0)
    return Gs1Symbol(sym, value, float(magnification), x_dim, elements, height, bearer)


# --- 3./4. Placement ----------------------------------------------------------------------


@dataclass(frozen=True, slots=True)
class Gs1Placement:
    gtin: Gtin
    symbol: Gs1Symbol
    orientation: Orientation
    element: PrintElement  # bar area in panel mm (quiet zones and bearer frame outside it)
    bar_rects_mm: tuple[tuple[float, float, float, float], ...]  # x, y, w, h in dieline mm
    print_fit: PrintFitReport
    gs1_checks: tuple[PrintFitCheck, ...]

    @property
    def passed(self) -> bool:
        return self.print_fit.passed and all(c.passed for c in self.gs1_checks)

    def svg_fragment(self) -> str:
        """Vector ``<g>`` in dieline mm, the coordinates ``label_dieline_svg`` writes."""
        rects = "".join(
            f'<rect x="{x:.6g}" y="{y:.6g}" width="{w:.6g}" height="{h:.6g}"/>'
            for x, y, w, h in self.bar_rects_mm
        )
        return (
            f'<g id="gs1-symbol" fill="black" stroke="none" data-gtin="{self.gtin.value}" '
            f'data-symbology="{self.symbol.symbology.name}" data-orientation="{self.orientation}" '
            f'data-x-dim-mm="{self.symbol.x_dim_mm:.6g}">{rects}</g>'
        )

    def as_dict(self) -> dict[str, object]:
        width, height = self.symbol.overall_mm
        return {
            "contract": GS1_PLACEMENT_CONTRACT,
            "gtin": self.gtin.value,
            "gtin_source": self.gtin.source,
            "erp_product_record_id": self.gtin.product_record_id,
            "erp_product_version": self.gtin.product_version,
            "erp_barcode_record_id": self.gtin.barcode_record_id,
            "erp_barcode_record_version": self.gtin.barcode_record_version,
            "erp_barcode_type": self.gtin.barcode_type,
            "barcode_type_source": self.gtin.barcode_type_source,
            "packaging_level": self.gtin.packaging_level,
            "symbology": self.symbol.symbology.name,
            "magnification": self.symbol.magnification,
            "x_dim_mm": self.symbol.x_dim_mm,
            "overall_mm": [round(width, 4), round(height, 4)],
            "orientation": self.orientation,
            "element": self.element.as_dict(),
            "result": "PASS" if self.passed else "FAIL",
            "gs1_checks": [
                {
                    "rule": c.rule,
                    "result": "PASS" if c.passed else "FAIL",
                    "measured": round(c.measured, 4) if c.measured is not None else None,
                    "limit": c.limit,
                    "unit": c.unit,
                    "basis": c.basis,
                    "reason": c.reason,
                }
                for c in self.gs1_checks
            ],
            "print_fit": self.print_fit.as_dict(),
            "gs1_verified": False,
            "print_verified": False,
        }


def place_gs1_symbol(
    gtin: Gtin,
    dieline: LabelDielineRevision,
    *,
    x_mm: float,
    y_mm: float,
    magnification: float = 1.0,
    orientation: Orientation = "PICKET_FENCE",
    rules: PrintFitRules | None = None,
    other_elements: Sequence[PrintElement] = (),
) -> Gs1Placement:
    """Place the bar area's lower-left corner at (x_mm, y_mm) of the dieline's lay-flat panel.

    PICKET_FENCE: modules run along panel x. LADDER: the symbol is turned 90 degrees
    counter-clockwise, modules run along panel y with the left quiet zone at the bottom.
    """
    if not isinstance(gtin, Gtin):
        raise Gs1Error("gtin_missing_in_erp_projection")  # only a projection GTIN is accepted
    if orientation not in ("PICKET_FENCE", "LADDER"):
        raise Gs1Error("gs1_orientation_invalid")
    rules = load_effective_print_fit_rules() if rules is None else rules
    panel = panel_from_label_dieline(dieline)
    symbol = gs1_symbol(gtin, magnification)
    ladder = orientation == "LADDER"
    along, across = symbol.bars_width_mm, symbol.bar_height_mm
    w, h = (across, along) if ladder else (along, across)
    element = PrintElement("gs1-symbol", "BARCODE", x_mm, y_mm, w, h, x_dim_mm=symbol.x_dim_mm)
    report = check_print_fit(panel, [element, *other_elements], rules)
    radius = panel.wrap_radius_mm

    checks = [
        PrintFitCheck("gs1_min_x_dim", None, symbol.x_dim_mm >= symbol.symbology.min_x_mm,
                      symbol.x_dim_mm, symbol.symbology.min_x_mm, "mm"),
        PrintFitCheck("gs1_max_x_dim", None, symbol.x_dim_mm <= symbol.symbology.max_x_mm,
                      symbol.x_dim_mm, symbol.symbology.max_x_mm, "mm"),
    ]  # fmt: skip
    # Per-side quiet zone along the module direction: panel edge, or another element that
    # overlaps the bar area across the module direction.
    left, right, bottom, top = _edge_gaps(element, panel)
    start, end = (bottom, top) if ladder else (left, right)
    for other in other_elements:
        gap_x, gap_y = _gaps(element, other)
        gap_along, gap_across = (gap_y, gap_x) if ladder else (gap_x, gap_y)
        if gap_across < 0.0:
            before = (other.y_mm < element.y_mm) if ladder else (other.x_mm < element.x_mm)
            if before:
                start = min(start, gap_along)
            else:
                end = min(end, gap_along)
    project = radius is not None and not ladder  # picket fence: quiet zones run around the arc
    for rule, gap, need in (
        ("gs1_quiet_zone_left", start, symbol.quiet_left_mm),
        ("gs1_quiet_zone_right", end, symbol.quiet_right_mm),
    ):
        seen = _project(gap, along / 2.0, radius) if project else gap
        checks.append(
            PrintFitCheck(rule, None, seen >= round(need, 6) - 1e-9, seen, round(need, 6), "mm",
                          PROJECTED if project else LAY_FLAT, gap)
        )  # fmt: skip
    if radius is not None:
        arc_mm = symbol.overall_mm[1 if ladder else 0]  # incl. quiet zones and ITF-14 frame
        angle = math.degrees(arc_mm / radius)
        ok = angle <= rules.max_barcode_wrap_angle_deg
        reason = None if ok else ("bar_length_arc_exceeded" if ladder else "use_ladder_orientation")
        checks.append(PrintFitCheck("gs1_symbol_wrap_arc", None, ok, angle,
                                    rules.max_barcode_wrap_angle_deg, "deg", reason=reason))  # fmt: skip
    if symbol.bearer_mm:
        b = symbol.bearer_mm
        pad_along, pad_across = symbol.quiet_left_mm + b, b
        pad_x, pad_y = (pad_across, pad_along) if ladder else (pad_along, pad_across)
        frame = PrintElement("itf14-bearer-frame", "BARCODE", x_mm - pad_x, y_mm - pad_y,
                             w + 2 * pad_x, h + 2 * pad_y, x_dim_mm=symbol.x_dim_mm)  # fmt: skip
        margin = min(_edge_gaps(frame, panel))
        checks.append(PrintFitCheck("gs1_bearer_frame_safe_margin", None,
                                    margin >= rules.safe_margin_mm, margin, rules.safe_margin_mm,
                                    "mm"))  # fmt: skip
        if other_elements:
            sep = min(max(_gaps(frame, o)) for o in other_elements)
            checks.append(PrintFitCheck("gs1_bearer_frame_no_overlap", None, sep >= 0.0, sep,
                                        0.0, "mm"))  # fmt: skip
    rects = _bar_rects(symbol, panel.origin_x_mm + x_mm, panel.origin_y_mm + y_mm, ladder)
    return Gs1Placement(gtin, symbol, orientation, element, rects, report, tuple(checks))


def _bar_rects(
    symbol: Gs1Symbol, x0: float, y0: float, ladder: bool
) -> tuple[tuple[float, float, float, float], ...]:
    rects: list[tuple[float, float, float, float]] = []
    offset, height = 0.0, symbol.bar_height_mm
    for i, width in enumerate(symbol.elements):
        size = width * symbol.x_dim_mm
        if i % 2 == 0:
            rects.append(
                (x0, y0 + offset, height, size) if ladder else (x0 + offset, y0, size, height)
            )
        offset += size
    if symbol.bearer_mm:  # ITF-14 frame around bars + 10X quiet zones; (u along, v across)
        b, q, bars = symbol.bearer_mm, symbol.quiet_left_mm, symbol.bars_width_mm
        full = bars + 2 * q + 2 * b
        sides = ((-q - b, -b, full, b), (-q - b, height, full, b),
                 (-q - b, 0.0, b, height), (bars + q, 0.0, b, height))  # fmt: skip
        for u, v, du, dv in sides:
            rects.append((x0 + v, y0 + u, dv, du) if ladder else (x0 + u, y0 + v, du, dv))
    return tuple(rects)


def main(argv: Sequence[str] | None = None) -> int:
    """Print the GTIN and symbol size for a SKU from the saved ERP projection (no placement)."""
    import argparse

    parser = argparse.ArgumentParser(description="PackLab GS1 symbol from ERP (PL-0518)")
    parser.add_argument("--projection", type=Path, required=True)
    parser.add_argument("--company", required=True)
    parser.add_argument("--sku", required=True)
    parser.add_argument("--magnification", type=float, default=1.0)
    parser.add_argument("--level", choices=sorted(PACKAGING_LEVELS), default=None)
    args = parser.parse_args(argv)
    try:
        if not args.projection.is_file():
            raise Gs1Error("erp_projection_missing")
        projection = load_projection(args.projection, args.company)
        gtin = gtin_from_projection(projection, args.sku, level=args.level)
        symbol = gs1_symbol(gtin, args.magnification)
    except (Gs1Error, ValueError) as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    width, height = symbol.overall_mm
    print(json.dumps({
        "gtin": gtin.value, "gtin_source": gtin.source,
        "erp_product_record_id": gtin.product_record_id,
        "erp_barcode_record_id": gtin.barcode_record_id,
        "erp_barcode_record_version": gtin.barcode_record_version,
        "erp_barcode_type": gtin.barcode_type, "barcode_type_source": gtin.barcode_type_source,
        "packaging_level": gtin.packaging_level,
        "symbology": symbol.symbology.name,
        "x_dim_mm": symbol.x_dim_mm, "bars_width_mm": round(symbol.bars_width_mm, 4),
        "bar_height_mm": round(symbol.bar_height_mm, 4),
        "overall_mm": [round(width, 4), round(height, 4)],
    }, indent=2))  # fmt: skip
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
