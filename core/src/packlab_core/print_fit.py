"""Geometric print-fit checks and the print-QC reference record (PL-0519).

Checks placed label elements against rules supplied by the label owner: minimum text cap
height and x-height, minimum panel area, barcode quiet zone and minimum module (X-dimension),
a safe margin to the panel edge, fold or seam, and element overlap. Geometry only: no
symbology, no legal text content (FormuLab owns that) and no regulatory claim. The built-in
rules are standard default values the owner adopted (chat 2026-12-04); an owner-local JSON file
replaces them (``load_effective_print_fit_rules``, ``python -m packlab_core.print_fit
--export-rules PATH``). Rules from older records may still carry the PLACEHOLDER status.

A panel is a lay-flat rectangle in mm; element coordinates are relative to its lower-left
corner (``origin_*_mm`` keeps where that corner sits in the source dieline). A panel wrapped
around a vertical cylinder (``wrap_radius_mm``, a CYLINDRICAL_WRAP label dieline) runs its x
axis around the circumference. Barcodes are assumed to have their bars parallel to the
cylinder axis (panel y), so the barcode width runs around the circumference; horizontal clear
space and the outer bar width are then measured as seen from in front of the barcode
(``projected_front_mm``: r * sin(arc / r)), with the lay-flat arc value kept alongside, and
the barcode's wrap angle is checked. This front view is a conservative supplement, not a
symbology-standard substrate metric. The quiet zone is checked conservatively as the same
mm on all four sides: the larger of the rule value and 11X of the barcode's declared
X-dimension (EAN-13 left quiet zone). The panel edge at the wrap seam is treated as an edge.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import sys
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from typing import Any, Literal

from .config import user_config_path
from .label_artwork import LabelArtworkAssetRevision
from .label_metric_surface_binding import LabelDielineRevision

PRINT_FIT_RULES_CONTRACT = "packlab.print-fit-rules.v1"
PRINT_FIT_REPORT_CONTRACT = "packlab.print-fit-report.v1"
PRINT_QC_REFERENCE_CONTRACT = "packlab.print-qc-reference.v1"
PLACEHOLDER = "PLACEHOLDER_LABEL_OWNER_TO_CONFIRM"
CONFIRMED = "CONFIRMED_BY_LABEL_OWNER"
LAY_FLAT = "lay_flat_mm"
PROJECTED = "projected_front_mm"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_QUIET_ZONE_X = 11  # GS1 EAN-13 left quiet zone, in modules (X)
_LIMITS = (
    "min_text_cap_height_mm",
    "min_text_x_height_mm",
    "min_panel_area_mm2",
    "barcode_quiet_zone_mm",
    "min_barcode_x_dim_mm",
    "safe_margin_mm",
    "max_barcode_wrap_angle_deg",
)

# Standard default values, adopted by the owner (chat 2026-12-04) and changeable through an
# owner-local override file. Field sources (not legal advice; Kenyan labelling rules, e.g.
# KS EAS 38 for prepackaged food, and the printer's specification are not verified):
# - min_text_x_height_mm 1.2: Regulation (EU) No 1169/2011, Art. 13(2) and Annex IV. Packs
#   whose largest surface is under 80 cm2 may use 0.9 mm; not applied here (no input gives
#   the largest pack surface), lower the value in the override file for such packs.
# - min_text_cap_height_mm 0: not required; the x-height governs (a limit of 0 is skipped).
# - min_barcode_x_dim_mm 0.264: GS1 General Specifications, EAN-13/UPC-A general retail POS,
#   80 % magnification (100 % is 0.330).
# - barcode_quiet_zone_mm 3.63: GS1 EAN-13 left quiet zone, 11X at 100 % magnification; the
#   right one is 7X = 2.31 mm. One field for all sides takes the larger value. This fixed
#   value alone covers only X <= 0.330 mm, so the checker raises each barcode's limit to 11X
#   of its declared X-dimension (e.g. 5.445 mm at 150 %, X 0.495); 11X assumes EAN/UPC (and
#   is above ITF-14's 10X). Other symbologies need their own value in the override file.
# - safe_margin_mm 3.0: common printer practice, not a standard.
# - min_panel_area_mm2 1500 and max_barcode_wrap_angle_deg 30: PackLab practice values, no
#   standard; the owner may change them.
# Cap height (top of capitals) and x-height (top of lowercase x) are different measures.
DEFAULT_RULES_JSON = json.dumps(
    {
        "contract": PRINT_FIT_RULES_CONTRACT,
        "rules_version": "standard-defaults-2026-12-04",
        "status": CONFIRMED,
        "confirmed_by": "OWNER (chat 2026-12-04: adopt standard defaults, editable later)",
        "min_text_cap_height_mm": 0.0,
        "min_text_x_height_mm": 1.2,
        "min_panel_area_mm2": 1500.0,
        "barcode_quiet_zone_mm": 3.63,
        "min_barcode_x_dim_mm": 0.264,
        "safe_margin_mm": 3.0,
        "max_barcode_wrap_angle_deg": 30.0,
    }
)


class PrintFitError(ValueError):
    """Raised for invalid rules, geometry or reference records."""


@dataclass(frozen=True, slots=True)
class PrintFitRules:
    rules_version: str
    status: str
    confirmed_by: str | None
    min_text_cap_height_mm: float
    min_text_x_height_mm: float
    min_panel_area_mm2: float
    barcode_quiet_zone_mm: float
    min_barcode_x_dim_mm: float
    safe_margin_mm: float
    max_barcode_wrap_angle_deg: float

    def __post_init__(self) -> None:
        if not _text(self.rules_version):
            raise PrintFitError("print_fit_rules_version_missing")
        if self.status not in (PLACEHOLDER, CONFIRMED):
            raise PrintFitError("print_fit_rules_status_invalid")
        if self.confirmed_by is not None and not isinstance(self.confirmed_by, str):
            raise PrintFitError("print_fit_rules_confirmed_by_invalid")
        if self.status == CONFIRMED and not _text(self.confirmed_by):
            raise PrintFitError("print_fit_rules_confirmation_without_owner")
        for name in _LIMITS:
            if not _number(getattr(self, name), minimum=0.0):
                raise PrintFitError(f"print_fit_rule_invalid:{name}")

    @property
    def sha256(self) -> str:
        return _digest(self.as_dict())

    def as_dict(self) -> dict[str, object]:
        return {"contract": PRINT_FIT_RULES_CONTRACT} | {
            f.name: getattr(self, f.name) for f in fields(self)
        }


def load_print_fit_rules(source: str | bytes | Path = DEFAULT_RULES_JSON) -> PrintFitRules:
    """Rules from a JSON text/bytes or file; with no argument, the built-in standard defaults."""
    text = source.read_bytes() if isinstance(source, Path) else source
    try:
        data = json.loads(text, object_pairs_hook=_unique_keys)
        if not isinstance(data, dict) or data.pop("contract", None) != PRINT_FIT_RULES_CONTRACT:
            raise PrintFitError("print_fit_rules_contract_mismatch")
        if set(data) != {f.name for f in fields(PrintFitRules)}:
            raise PrintFitError("print_fit_rules_fields_mismatch")
        values: dict[str, Any] = {
            k: float(v) if k in _LIMITS and _number(v) else v for k, v in data.items()
        }
    except PrintFitError:
        raise
    # ValueError: an integer over the int-to-str digit limit; RecursionError: deep nesting.
    except (ValueError, UnicodeDecodeError, OverflowError, RecursionError) as error:
        raise PrintFitError("print_fit_rules_not_json") from error
    return PrintFitRules(**values)


def print_fit_rules_override_path() -> Path:
    """Owner-local override file, next to the PackLab user config (``config.user_config_path``)."""
    return user_config_path().with_name("print-fit-rules.json")


def load_effective_print_fit_rules(override: Path | None = None) -> PrintFitRules:
    """The given override file, else the owner-local one if present, else the built-in defaults.

    An override is validated like any rules file. A named override, or anything present at
    the owner-local path (a folder, a dangling link), that cannot be read as a file is refused
    rather than silently replaced by the defaults.
    """
    path = print_fit_rules_override_path() if override is None else Path(override)
    if override is None and not path.exists() and not path.is_symlink():
        return load_print_fit_rules()
    try:
        return load_print_fit_rules(path.read_bytes())
    except OSError as error:
        raise PrintFitError("print_fit_rules_override_unreadable") from error


def export_print_fit_rules(path: Path, rules: PrintFitRules) -> None:
    """Write rules as editable JSON; an existing file is never overwritten."""
    try:
        with Path(path).open("x", encoding="utf-8") as handle:
            handle.write(json.dumps(rules.as_dict(), indent=2) + "\n")
    except FileExistsError as error:
        raise PrintFitError("print_fit_rules_export_target_exists") from error
    except OSError as error:  # missing folder, target is a folder, no permission
        raise PrintFitError("print_fit_rules_export_target_unwritable") from error


@dataclass(frozen=True, slots=True)
class PrintPanel:
    panel_id: str
    width_mm: float
    height_mm: float
    wrap_radius_mm: float | None = None
    origin_x_mm: float = 0.0
    origin_y_mm: float = 0.0

    def __post_init__(self) -> None:
        if (
            not _text(self.panel_id)
            or not _number(self.width_mm, positive=True)
            or not _number(self.height_mm, positive=True)
            or not (self.wrap_radius_mm is None or _number(self.wrap_radius_mm, positive=True))
            or not _number(self.origin_x_mm)
            or not _number(self.origin_y_mm)
        ):
            raise PrintFitError("print_fit_panel_invalid")

    def as_dict(self) -> dict[str, object]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass(frozen=True, slots=True)
class PrintElement:
    """A placed box in panel mm: TEXT declares cap and/or x-height, BARCODE its X-dimension."""

    element_id: str
    kind: Literal["TEXT", "BARCODE"]
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    cap_height_mm: float | None = None
    x_height_mm: float | None = None
    x_dim_mm: float | None = None

    def __post_init__(self) -> None:
        text_metrics = (self.cap_height_mm, self.x_height_mm)
        if (
            not _text(self.element_id)
            or self.kind not in ("TEXT", "BARCODE")
            or not _number(self.x_mm)
            or not _number(self.y_mm)
            or not _number(self.width_mm, positive=True)
            or not _number(self.height_mm, positive=True)
            or not all(
                v is None or _number(v, positive=True) for v in (*text_metrics, self.x_dim_mm)
            )
            or (self.kind == "TEXT" and self.x_dim_mm is not None)
            or (self.kind == "BARCODE" and (self.x_dim_mm is None or text_metrics != (None, None)))
        ):
            raise PrintFitError("print_fit_element_invalid")

    def as_dict(self) -> dict[str, object]:
        return {f.name: getattr(self, f.name) for f in fields(self)}


@dataclass(frozen=True, slots=True)
class PrintFitCheck:
    rule: str
    element_id: str | None
    passed: bool
    measured: float | None
    limit: float
    unit: str
    basis: str = LAY_FLAT
    lay_flat_measured: float | None = None
    reason: str | None = None


@dataclass(frozen=True, slots=True)
class PrintFitReport:
    panel: PrintPanel
    rules: PrintFitRules
    elements: tuple[PrintElement, ...]
    checks: tuple[PrintFitCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    @property
    def elements_sha256(self) -> str:
        return _digest(
            sorted((e.as_dict() for e in self.elements), key=lambda d: str(d["element_id"]))
        )

    def as_dict(self) -> dict[str, object]:
        return {
            "contract": PRINT_FIT_REPORT_CONTRACT,
            "panel": self.panel.as_dict(),
            "elements_sha256": self.elements_sha256,
            "rules_version": self.rules.rules_version,
            "rules_sha256": self.rules.sha256,
            "rules_status": self.rules.status,
            "geometric_result": "PASS" if self.passed else "FAIL",
            "checks": [
                {
                    "rule": c.rule,
                    "element_id": c.element_id,
                    "result": "PASS" if c.passed else "FAIL",
                    "measured": None if c.measured is None else round(c.measured, 4),
                    "limit": c.limit,
                    "unit": c.unit,
                    "basis": c.basis,
                    "lay_flat_measured": (
                        None if c.lay_flat_measured is None else round(c.lay_flat_measured, 4)
                    ),
                    "reason": c.reason,
                }
                for c in self.checks
            ],
            "coordinate_unit": "mm_unverified",
            "label_owner_rules_confirmed": self.rules.status == CONFIRMED,
            "print_fit_verified": False,
            "regulatory_approval": False,
        }


def check_print_fit(
    panel: PrintPanel, elements: Sequence[PrintElement], rules: PrintFitRules
) -> PrintFitReport:
    if len({e.element_id for e in elements}) != len(elements):
        raise PrintFitError("print_fit_element_ids_not_unique")
    radius = panel.wrap_radius_mm
    checks = [
        _check(
            "min_panel_area",
            None,
            panel.width_mm * panel.height_mm,
            rules.min_panel_area_mm2,
            "mm2",
        )
    ]
    for element in elements:
        eid = element.element_id
        checks.append(
            _check("safe_margin", eid, min(_edge_gaps(element, panel)), rules.safe_margin_mm)
        )
        others = [o for o in elements if o is not element]
        if others:
            separation = min(max(_gaps(element, o)) for o in others)
            checks.append(_check("no_element_overlap", eid, separation, 0.0))
        if element.kind == "TEXT":
            for rule, declared, limit in (
                ("min_text_cap_height", element.cap_height_mm, rules.min_text_cap_height_mm),
                ("min_text_x_height", element.x_height_mm, rules.min_text_x_height_mm),
            ):
                if limit <= 0.0:
                    continue
                if declared is None:
                    checks.append(
                        PrintFitCheck(
                            rule, eid, False, None, limit, "mm", reason="metric_not_declared"
                        )
                    )
                else:
                    checks.append(_check(rule, eid, declared, limit))
            continue
        assert element.x_dim_mm is not None
        half = element.width_mm / 2.0
        basis = LAY_FLAT if radius is None else PROJECTED
        x_dim = element.x_dim_mm
        if radius is not None:
            angle = math.degrees(element.width_mm / radius)
            checks.append(
                PrintFitCheck(
                    "max_barcode_wrap_angle",
                    eid,
                    angle <= rules.max_barcode_wrap_angle_deg,
                    angle,
                    rules.max_barcode_wrap_angle_deg,
                    "deg",
                )
            )
            # Outermost bars seen from in front are foreshortened by cos(half-angle).
            x_dim *= math.cos(min(half / radius, math.pi / 2.0))
        checks.append(
            _check(
                "min_barcode_x_dim",
                eid,
                x_dim,
                rules.min_barcode_x_dim_mm,
                basis=basis,
                flat=element.x_dim_mm,
            )
        )
        left, right, bottom, top = _edge_gaps(element, panel)
        flat = [left, right, bottom, top]
        clear = [_project(left, half, radius), _project(right, half, radius), bottom, top]
        for other in others:
            gap_x, gap_y = _gaps(element, other)
            flat.append(max(gap_x, gap_y))
            clear.append(max(_project(gap_x, half, radius), gap_y))
        # The quiet zone scales with the module: never less than 11X (EAN-13 left quiet zone,
        # the largest EAN/UPC one; ITF-14 needs 10X), from the declared lay-flat X-dimension.
        # Rounded to 1 nm so that e.g. 11 * 0.33 is 3.63, not 3.6300000000000003.
        quiet_zone = max(rules.barcode_quiet_zone_mm, round(_QUIET_ZONE_X * element.x_dim_mm, 6))
        checks.append(
            _check(
                "barcode_quiet_zone",
                eid,
                min(clear),
                quiet_zone,
                basis=basis,
                flat=min(flat),
            )
        )
    return PrintFitReport(panel=panel, rules=rules, elements=tuple(elements), checks=tuple(checks))


def panel_from_label_dieline(dieline: LabelDielineRevision) -> PrintPanel:
    """Lay-flat panel of a planar-rectangular or cylinder-wrap label dieline.

    The panel origin is the dieline's lower-left extent (negative for e.g. a BACK zone), so
    element coordinates are relative to that corner. Disc and prism-perimeter dielines are
    refused: their print surface is not modelled here.
    """
    if not isinstance(dieline, LabelDielineRevision):
        raise PrintFitError("print_fit_label_dieline_required")
    radius: float | None = None
    if dieline.mapping_mode == "CYLINDRICAL_WRAP":
        value = dict(dieline.binding.mapping_parameters).get("radius_mm_unverified")
        if not _number(value, positive=True):
            raise PrintFitError("print_fit_cylinder_radius_missing")
        radius = float(value)  # type: ignore[arg-type]
    elif dieline.mapping_mode != "PLANAR_RECTANGULAR":
        raise PrintFitError("unsupported_mapping_mode")
    x0, y0, x1, y1 = dieline.extents
    return PrintPanel(
        panel_id=dieline.revision_id,
        width_mm=x1 - x0,
        height_mm=y1 - y0,
        wrap_radius_mm=radius,
        origin_x_mm=x0,
        origin_y_mm=y0,
    )


@dataclass(frozen=True, slots=True)
class PrintQcReference:
    """Approved artwork + dieline geometry + elements + rules, fixed by its own hash.

    Integrity only: the hash shows the record was not edited after it was made, and
    ``verify_print_qc_reference`` re-derives it from the artwork, dieline, elements and rules.
    It is not an authenticated approval: ``approved_by`` is free text, not an IdP subject, and
    anyone can compute a matching hash. The gate facts (label-owner-confirmed rules, passing
    geometric result) are part of the identity and refused when absent.
    """

    revision_id: str
    artwork_revision_id: str
    artwork_sha256: str
    dieline_revision_id: str
    panel_sha256: str
    elements_sha256: str
    rules_version: str
    rules_sha256: str
    rules_status: str
    geometric_result: str
    report_sha256: str
    approved_by: str

    def __post_init__(self) -> None:
        if not all(isinstance(getattr(self, f.name), str) for f in fields(self)):
            raise PrintFitError("print_qc_reference_invalid")
        if (
            not all(
                _SHA256.fullmatch(value)
                for value in (
                    self.artwork_sha256,
                    self.panel_sha256,
                    self.elements_sha256,
                    self.rules_sha256,
                    self.report_sha256,
                )
            )
            or not all(
                _text(value)
                for value in (
                    self.artwork_revision_id,
                    self.dieline_revision_id,
                    self.rules_version,
                    self.approved_by,
                )
            )
            or self.revision_id != "print-qc-reference:" + _digest(self._identity())
        ):
            raise PrintFitError("print_qc_reference_invalid")
        if self.rules_status != CONFIRMED:
            raise PrintFitError("print_qc_reference_rules_not_confirmed_by_label_owner")
        if self.geometric_result != "PASS":
            raise PrintFitError("print_qc_reference_report_not_passing")

    def _identity(self) -> dict[str, object]:
        return {"contract": PRINT_QC_REFERENCE_CONTRACT} | {
            f.name: getattr(self, f.name) for f in fields(self) if f.name != "revision_id"
        }

    def as_dict(self) -> dict[str, object]:
        return self._identity() | {"revision_id": self.revision_id}

    @classmethod
    def from_dict(cls, value: Mapping[str, object]) -> PrintQcReference:
        """Reload a stored record; any edited field breaks the identity hash and is refused."""
        data = dict(value)
        if data.pop("contract", None) != PRINT_QC_REFERENCE_CONTRACT or set(data) != {
            f.name for f in fields(cls)
        }:
            raise PrintFitError("print_qc_reference_invalid")
        return cls(**data)  # type: ignore[arg-type]


def record_print_qc_reference(
    *,
    artwork: LabelArtworkAssetRevision,
    dieline: LabelDielineRevision,
    elements: Sequence[PrintElement],
    rules: PrintFitRules,
    approved_by: str,
) -> PrintQcReference:
    """Check the elements on the dieline and record the artwork if the check passes."""
    if not isinstance(artwork, LabelArtworkAssetRevision):
        raise PrintFitError("print_qc_reference_artwork_required")
    report = check_print_fit(panel_from_label_dieline(dieline), elements, rules)
    if rules.status != CONFIRMED:
        raise PrintFitError("print_qc_reference_rules_not_confirmed_by_label_owner")
    if not report.passed:
        raise PrintFitError("print_qc_reference_report_not_passing")
    identity: dict[str, Any] = {
        "artwork_revision_id": artwork.revision_id,
        "artwork_sha256": artwork.content_sha256,
        "dieline_revision_id": dieline.revision_id,
        "panel_sha256": _digest(report.panel.as_dict()),
        "elements_sha256": report.elements_sha256,
        "rules_version": rules.rules_version,
        "rules_sha256": rules.sha256,
        "rules_status": rules.status,
        "geometric_result": "PASS",
        "report_sha256": _digest(report.as_dict()),
        "approved_by": approved_by,
    }
    if not _text(approved_by):
        raise PrintFitError("print_qc_reference_invalid")
    revision = "print-qc-reference:" + _digest({"contract": PRINT_QC_REFERENCE_CONTRACT} | identity)
    return PrintQcReference(revision_id=revision, **identity)


def verify_print_qc_reference(
    record: PrintQcReference,
    *,
    artwork: LabelArtworkAssetRevision,
    dieline: LabelDielineRevision,
    elements: Sequence[PrintElement],
    rules: PrintFitRules,
) -> None:
    """Re-derive the record from its inputs; raise unless it matches exactly."""
    rebuilt = record_print_qc_reference(
        artwork=artwork,
        dieline=dieline,
        elements=elements,
        rules=rules,
        approved_by=record.approved_by,
    )
    if rebuilt != record:
        raise PrintFitError("print_qc_reference_mismatch")


def _check(
    rule: str,
    element_id: str | None,
    measured: float,
    limit: float,
    unit: str = "mm",
    *,
    basis: str = LAY_FLAT,
    flat: float | None = None,
) -> PrintFitCheck:
    return PrintFitCheck(rule, element_id, measured >= limit, measured, limit, unit, basis, flat)


def _edge_gaps(element: PrintElement, panel: PrintPanel) -> tuple[float, float, float, float]:
    return (
        element.x_mm,
        panel.width_mm - element.x_mm - element.width_mm,
        element.y_mm,
        panel.height_mm - element.y_mm - element.height_mm,
    )


def _gaps(a: PrintElement, b: PrintElement) -> tuple[float, float]:
    """Horizontal and vertical gaps between two boxes (negative when they overlap on that axis)."""
    return (
        max(b.x_mm - (a.x_mm + a.width_mm), a.x_mm - (b.x_mm + b.width_mm)),
        max(b.y_mm - (a.y_mm + a.height_mm), a.y_mm - (b.y_mm + b.height_mm)),
    )


def _project(gap: float, half_width: float, radius: float | None) -> float:
    """Horizontal clear space beyond a barcode edge as seen from in front of the barcode."""
    if radius is None or gap <= 0.0:
        return gap
    edge = half_width / radius
    far = min((half_width + gap) / radius, math.pi / 2.0)
    return max(0.0, radius * (math.sin(far) - math.sin(min(edge, math.pi / 2.0))))


def _unique_keys(pairs: list[tuple[str, object]]) -> dict[str, object]:
    result = dict(pairs)
    if len(result) != len(pairs):
        raise PrintFitError("print_fit_rules_duplicate_key")
    return result


def _text(value: object) -> bool:
    return isinstance(value, str) and bool(value.strip())


def _number(value: object, *, minimum: float | None = None, positive: bool = False) -> bool:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return False
    try:
        number = float(value)
    except OverflowError:
        return False
    return (
        math.isfinite(number)
        and (minimum is None or number >= minimum)
        and (not positive or number > 0.0)
    )


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()


def main(argv: Sequence[str] | None = None) -> int:
    import argparse

    parser = argparse.ArgumentParser(description="PackLab print-fit rules (PL-0519)")
    parser.add_argument("--export-rules", type=Path, required=True, metavar="PATH")
    parser.add_argument("--rules", type=Path, help="override file (default: owner-local file)")
    args = parser.parse_args(argv)
    try:
        rules = load_effective_print_fit_rules(args.rules)
        export_print_fit_rules(args.export_rules, rules)
    except PrintFitError as error:
        print(f"error: {error}", file=sys.stderr)
        return 2
    print(f"wrote {rules.rules_version} ({rules.sha256}) to {args.export_rules}")
    return 0


__all__ = [
    "CONFIRMED",
    "DEFAULT_RULES_JSON",
    "LAY_FLAT",
    "PLACEHOLDER",
    "PROJECTED",
    "PrintElement",
    "PrintFitCheck",
    "PrintFitError",
    "PrintFitReport",
    "PrintFitRules",
    "PrintPanel",
    "PrintQcReference",
    "check_print_fit",
    "export_print_fit_rules",
    "load_effective_print_fit_rules",
    "load_print_fit_rules",
    "main",
    "panel_from_label_dieline",
    "print_fit_rules_override_path",
    "record_print_qc_reference",
    "verify_print_qc_reference",
]


if __name__ == "__main__":
    raise SystemExit(main())
