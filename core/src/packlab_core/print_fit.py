"""Geometric print-fit checks and the print-QC reference record (PL-0519).

Checks placed label elements against rules supplied by the label owner: minimum text cap
height, minimum panel area, barcode quiet zone and minimum module (X-dimension), and a safe
margin to the panel edge, fold or seam. Geometry only: no symbology, no legal text content
(FormuLab owns that) and no regulatory claim. The built-in rule values are PLACEHOLDERS that
the label owner must confirm; a report made with them says so.

A panel is a lay-flat rectangle in mm (origin bottom-left). A panel wrapped around a vertical
cylinder (``wrap_radius_mm``, e.g. a CYLINDRICAL_WRAP label dieline) runs its x axis around the
circumference, so horizontal clear space seen from in front of a barcode shrinks with the wrap
(projected distance r * sin(arc / r)); the checker measures that projected value and the
barcode's wrap angle. The panel edge at the wrap seam is treated as an edge (conservative).
"""

from __future__ import annotations

import hashlib
import json
import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, fields
from pathlib import Path
from typing import TYPE_CHECKING, Any, Literal

if TYPE_CHECKING:
    from .label_metric_surface_binding import LabelDielineRevision

PRINT_FIT_RULES_CONTRACT = "packlab.print-fit-rules.v1"
PRINT_FIT_REPORT_CONTRACT = "packlab.print-fit-report.v1"
PRINT_QC_REFERENCE_CONTRACT = "packlab.print-qc-reference.v1"
PLACEHOLDER = "PLACEHOLDER_LABEL_OWNER_TO_CONFIRM"
CONFIRMED = "CONFIRMED_BY_LABEL_OWNER"
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_LIMITS = (
    "min_text_cap_height_mm",
    "min_panel_area_mm2",
    "barcode_quiet_zone_mm",
    "min_barcode_x_dim_mm",
    "safe_margin_mm",
    "max_barcode_wrap_angle_deg",
)

# Placeholder values only, chosen so the checker has something to run against. They are not
# taken from any regulation or symbology specification; the label owner replaces them.
DEFAULT_RULES_JSON = json.dumps(
    {
        "contract": PRINT_FIT_RULES_CONTRACT,
        "rules_version": "placeholder-0",
        "status": PLACEHOLDER,
        "confirmed_by": None,
        "min_text_cap_height_mm": 1.2,
        "min_panel_area_mm2": 1500.0,
        "barcode_quiet_zone_mm": 2.5,
        "min_barcode_x_dim_mm": 0.25,
        "safe_margin_mm": 2.0,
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
    min_panel_area_mm2: float
    barcode_quiet_zone_mm: float
    min_barcode_x_dim_mm: float
    safe_margin_mm: float
    max_barcode_wrap_angle_deg: float

    def __post_init__(self) -> None:
        if not isinstance(self.rules_version, str) or not self.rules_version.strip():
            raise PrintFitError("print_fit_rules_version_missing")
        if self.status not in (PLACEHOLDER, CONFIRMED):
            raise PrintFitError("print_fit_rules_status_invalid")
        if self.confirmed_by is not None and not isinstance(self.confirmed_by, str):
            raise PrintFitError("print_fit_rules_confirmed_by_invalid")
        if self.status == CONFIRMED and not (self.confirmed_by or "").strip():
            raise PrintFitError("print_fit_rules_confirmation_without_owner")
        for name in _LIMITS:
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int | float):
                raise PrintFitError(f"print_fit_rule_not_a_number:{name}")
            if not math.isfinite(value) or value < 0.0:
                raise PrintFitError(f"print_fit_rule_invalid:{name}")

    @property
    def sha256(self) -> str:
        return _digest(self.as_dict())

    def as_dict(self) -> dict[str, object]:
        return {"contract": PRINT_FIT_RULES_CONTRACT} | {
            f.name: getattr(self, f.name) for f in fields(self)
        }


def load_print_fit_rules(source: str | bytes | Path = DEFAULT_RULES_JSON) -> PrintFitRules:
    """Rules from a JSON text/bytes or file; with no argument, the placeholder defaults."""
    text = source.read_bytes() if isinstance(source, Path) else source
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        raise PrintFitError("print_fit_rules_not_json") from error
    if not isinstance(data, dict) or data.pop("contract", None) != PRINT_FIT_RULES_CONTRACT:
        raise PrintFitError("print_fit_rules_contract_mismatch")
    names = {f.name for f in fields(PrintFitRules)}
    if set(data) != names:
        raise PrintFitError("print_fit_rules_fields_mismatch")
    values: dict[str, Any] = {
        k: float(v) if k in _LIMITS and _plain_number(v) else v for k, v in data.items()
    }
    return PrintFitRules(**values)


@dataclass(frozen=True, slots=True)
class PrintPanel:
    panel_id: str
    width_mm: float
    height_mm: float
    wrap_radius_mm: float | None = None

    def __post_init__(self) -> None:
        values = (self.width_mm, self.height_mm) + (
            () if self.wrap_radius_mm is None else (self.wrap_radius_mm,)
        )
        if not self.panel_id or not all(math.isfinite(v) and v > 0.0 for v in values):
            raise PrintFitError("print_fit_panel_invalid")


@dataclass(frozen=True, slots=True)
class PrintElement:
    """A placed text box (``cap_height_mm``) or barcode box (``x_dim_mm``), lay-flat mm."""

    element_id: str
    kind: Literal["TEXT", "BARCODE"]
    x_mm: float
    y_mm: float
    width_mm: float
    height_mm: float
    cap_height_mm: float | None = None
    x_dim_mm: float | None = None

    def __post_init__(self) -> None:
        size = self.cap_height_mm if self.kind == "TEXT" else self.x_dim_mm
        other = self.x_dim_mm if self.kind == "TEXT" else self.cap_height_mm
        if (
            not self.element_id
            or self.kind not in ("TEXT", "BARCODE")
            or size is None
            or other is not None
            or not all(math.isfinite(v) for v in (self.x_mm, self.y_mm))
            or not all(math.isfinite(v) and v > 0.0 for v in (self.width_mm, self.height_mm, size))
        ):
            raise PrintFitError("print_fit_element_invalid")


@dataclass(frozen=True, slots=True)
class PrintFitCheck:
    rule: str
    element_id: str | None
    passed: bool
    measured: float
    limit: float
    unit: str


@dataclass(frozen=True, slots=True)
class PrintFitReport:
    panel: PrintPanel
    rules: PrintFitRules
    checks: tuple[PrintFitCheck, ...]

    @property
    def passed(self) -> bool:
        return all(check.passed for check in self.checks)

    def as_dict(self) -> dict[str, object]:
        return {
            "contract": PRINT_FIT_REPORT_CONTRACT,
            "panel": {
                "panel_id": self.panel.panel_id,
                "width_mm": self.panel.width_mm,
                "height_mm": self.panel.height_mm,
                "wrap_radius_mm": self.panel.wrap_radius_mm,
            },
            "rules_version": self.rules.rules_version,
            "rules_sha256": self.rules.sha256,
            "rules_status": self.rules.status,
            "geometric_result": "PASS" if self.passed else "FAIL",
            "checks": [
                {
                    "rule": c.rule,
                    "element_id": c.element_id,
                    "result": "PASS" if c.passed else "FAIL",
                    "measured": round(c.measured, 4),
                    "limit": c.limit,
                    "unit": c.unit,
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
        margin = min(_edge_gaps(element, panel))
        checks.append(_check("safe_margin", element.element_id, margin, rules.safe_margin_mm, "mm"))
        if element.kind == "TEXT":
            assert element.cap_height_mm is not None
            checks.append(
                _check(
                    "min_text_cap_height",
                    element.element_id,
                    element.cap_height_mm,
                    rules.min_text_cap_height_mm,
                    "mm",
                )
            )
            continue
        assert element.x_dim_mm is not None
        radius = panel.wrap_radius_mm
        half = element.width_mm / 2.0
        x_dim = element.x_dim_mm
        if radius is not None:
            angle = math.degrees(element.width_mm / radius)
            checks.append(
                PrintFitCheck(
                    "max_barcode_wrap_angle",
                    element.element_id,
                    angle <= rules.max_barcode_wrap_angle_deg,
                    angle,
                    rules.max_barcode_wrap_angle_deg,
                    "deg",
                )
            )
            # Outermost bars seen from in front are foreshortened by cos(half-angle).
            x_dim *= math.cos(min(half / radius, math.pi / 2.0))
        checks.append(
            _check("min_barcode_x_dim", element.element_id, x_dim, rules.min_barcode_x_dim_mm, "mm")
        )
        left, right, bottom, top = _edge_gaps(element, panel)
        clear = [_project(left, half, radius), _project(right, half, radius), bottom, top]
        for other in elements:
            if other is element:
                continue
            gap_x = max(
                other.x_mm - (element.x_mm + element.width_mm),
                element.x_mm - (other.x_mm + other.width_mm),
            )
            gap_y = max(
                other.y_mm - (element.y_mm + element.height_mm),
                element.y_mm - (other.y_mm + other.height_mm),
            )
            clear.append(max(_project(gap_x, half, radius), gap_y))
        checks.append(
            _check(
                "barcode_quiet_zone",
                element.element_id,
                min(clear),
                rules.barcode_quiet_zone_mm,
                "mm",
            )
        )
    return PrintFitReport(panel=panel, rules=rules, checks=tuple(checks))


def panel_from_label_dieline(dieline: LabelDielineRevision) -> PrintPanel:
    """Lay-flat panel of a label dieline; a cylinder wrap keeps its radius."""
    radius = dict(dieline.binding.mapping_parameters).get("radius_mm_unverified")
    wrapped = dieline.mapping_mode == "CYLINDRICAL_WRAP" and radius is not None
    return PrintPanel(
        panel_id=dieline.revision_id,
        width_mm=float(dieline.width),
        height_mm=float(dieline.height),
        wrap_radius_mm=float(radius) if wrapped else None,  # type: ignore[arg-type]
    )


@dataclass(frozen=True, slots=True)
class PrintQcReference:
    """Approved artwork + dieline revision + rules version, fixed by its own hash."""

    revision_id: str
    artwork_sha256: str
    dieline_revision_id: str
    rules_version: str
    rules_sha256: str
    report_sha256: str
    approved_by: str

    def __post_init__(self) -> None:
        if (
            not _SHA256.fullmatch(self.artwork_sha256)
            or not _SHA256.fullmatch(self.rules_sha256)
            or not _SHA256.fullmatch(self.report_sha256)
            or not self.dieline_revision_id.strip()
            or not self.rules_version.strip()
            or not self.approved_by.strip()
            or self.revision_id != "print-qc-reference:" + _digest(self._identity())
        ):
            raise PrintFitError("print_qc_reference_invalid")

    def _identity(self) -> dict[str, object]:
        return {
            "contract": PRINT_QC_REFERENCE_CONTRACT,
            "artwork_sha256": self.artwork_sha256,
            "dieline_revision_id": self.dieline_revision_id,
            "rules_version": self.rules_version,
            "rules_sha256": self.rules_sha256,
            "report_sha256": self.report_sha256,
            "approved_by": self.approved_by,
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
        if not all(isinstance(v, str) for v in data.values()):
            raise PrintFitError("print_qc_reference_invalid")
        return cls(**data)  # type: ignore[arg-type]


def record_print_qc_reference(
    *,
    artwork_sha256: str,
    dieline_revision_id: str,
    report: PrintFitReport,
    approved_by: str,
) -> PrintQcReference:
    """Record the approved artwork against a passing print-fit report of that dieline."""
    if not report.passed:
        raise PrintFitError("print_qc_reference_report_not_passing")
    if report.rules.status != CONFIRMED:
        raise PrintFitError("print_qc_reference_rules_not_confirmed_by_label_owner")
    if report.panel.panel_id != dieline_revision_id:
        raise PrintFitError("print_qc_reference_dieline_mismatch")
    identity = {
        "artwork_sha256": artwork_sha256,
        "dieline_revision_id": dieline_revision_id,
        "rules_version": report.rules.rules_version,
        "rules_sha256": report.rules.sha256,
        "report_sha256": _digest(report.as_dict()),
        "approved_by": approved_by,
    }
    if not all(isinstance(v, str) for v in identity.values()):
        raise PrintFitError("print_qc_reference_invalid")
    revision = "print-qc-reference:" + _digest({"contract": PRINT_QC_REFERENCE_CONTRACT} | identity)
    return PrintQcReference(revision_id=revision, **identity)


def _check(
    rule: str, element_id: str | None, measured: float, limit: float, unit: str
) -> PrintFitCheck:
    return PrintFitCheck(rule, element_id, measured >= limit, measured, limit, unit)


def _edge_gaps(element: PrintElement, panel: PrintPanel) -> tuple[float, float, float, float]:
    return (
        element.x_mm,
        panel.width_mm - element.x_mm - element.width_mm,
        element.y_mm,
        panel.height_mm - element.y_mm - element.height_mm,
    )


def _project(gap: float, half_width: float, radius: float | None) -> float:
    """Horizontal clear space beyond a barcode edge as seen from in front of the barcode."""
    if radius is None or gap <= 0.0:
        return gap
    edge = half_width / radius
    far = min((half_width + gap) / radius, math.pi / 2.0)
    return max(0.0, radius * (math.sin(far) - math.sin(min(edge, math.pi / 2.0))))


def _plain_number(value: object) -> bool:
    return isinstance(value, int | float) and not isinstance(value, bool)


def _digest(value: object) -> str:
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()


__all__ = [
    "CONFIRMED",
    "DEFAULT_RULES_JSON",
    "PLACEHOLDER",
    "PrintElement",
    "PrintFitCheck",
    "PrintFitError",
    "PrintFitReport",
    "PrintFitRules",
    "PrintPanel",
    "PrintQcReference",
    "check_print_fit",
    "load_print_fit_rules",
    "panel_from_label_dieline",
    "record_print_qc_reference",
]
