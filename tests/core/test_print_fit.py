from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from packlab_core.print_fit import (
    CONFIRMED,
    DEFAULT_RULES_JSON,
    PLACEHOLDER,
    PrintElement,
    PrintFitError,
    PrintPanel,
    PrintQcReference,
    check_print_fit,
    load_print_fit_rules,
    panel_from_label_dieline,
    record_print_qc_reference,
)

ART = "a" * 64


def _text(eid: str, x: float, y: float, w: float, h: float, cap: float = 1.5) -> PrintElement:
    return PrintElement(eid, "TEXT", x, y, w, h, cap_height_mm=cap)


def _bar(eid: str, x: float, y: float, w: float, h: float, xd: float = 0.33) -> PrintElement:
    return PrintElement(eid, "BARCODE", x, y, w, h, x_dim_mm=xd)


def _results(report: Any) -> dict[tuple[str, str | None], tuple[bool, float]]:
    return {(c.rule, c.element_id): (c.passed, c.measured) for c in report.checks}


def test_default_rules_are_marked_placeholders() -> None:
    rules = load_print_fit_rules()
    assert rules.status == PLACEHOLDER and rules.confirmed_by is None
    report = check_print_fit(PrintPanel("p", 100.0, 60.0), [], rules).as_dict()
    assert report["label_owner_rules_confirmed"] is False
    assert report["print_fit_verified"] is False


def test_rules_load_from_file_and_refuse_bad_json(tmp_path: Path) -> None:
    data = json.loads(DEFAULT_RULES_JSON) | {"status": CONFIRMED, "confirmed_by": "label owner"}
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_print_fit_rules(path).status == CONFIRMED
    for bad in (
        data | {"status": CONFIRMED, "confirmed_by": None},
        data | {"safe_margin_mm": -1},
        data | {"safe_margin_mm": True},
        data | {"extra": 1},
        data | {"contract": "other"},
    ):
        with pytest.raises(PrintFitError):
            load_print_fit_rules(json.dumps(bad))
    with pytest.raises(PrintFitError):
        load_print_fit_rules("{not json")


def test_flat_panel_checks_report_measured_mm() -> None:
    rules = load_print_fit_rules()
    elements = [
        _text("ok", 5, 5, 40, 10),
        _text("small", 5, 40, 30, 5, cap=1.0),
        _bar("bc", 50, 20, 30, 20),
    ]
    got = _results(check_print_fit(PrintPanel("p", 100.0, 60.0), elements, rules))
    assert got[("min_panel_area", None)] == (True, 6000.0)
    assert got[("min_text_cap_height", "ok")] == (True, 1.5)
    assert got[("min_text_cap_height", "small")] == (False, 1.0)
    assert got[("safe_margin", "ok")] == (True, 5.0)
    assert got[("min_barcode_x_dim", "bc")] == (True, 0.33)
    # nearest: "ok" text is 5 mm left and 5 mm below (diagonal), panel edges 20 mm.
    assert got[("barcode_quiet_zone", "bc")] == (True, 5.0)


def test_quiet_zone_safe_margin_and_area_failures() -> None:
    rules = load_print_fit_rules()
    elements = [_text("t", 5, 20, 43.5, 10), _bar("bc", 50, 20, 30, 20), _text("edge", 99, 1, 5, 5)]
    report = check_print_fit(PrintPanel("p", 100.0, 60.0), elements, rules)
    got = _results(report)
    assert got[("barcode_quiet_zone", "bc")] == (False, pytest.approx(1.5))
    assert got[("safe_margin", "edge")] == (False, -4.0)
    assert not report.passed
    tiny = _results(check_print_fit(PrintPanel("p", 30.0, 40.0), [], rules))
    assert tiny[("min_panel_area", None)] == (False, 1200.0)


def test_wrapped_panel_foreshortens_horizontal_quiet_zone_and_bars() -> None:
    rules = load_print_fit_rules()
    radius = 20.0
    panel = PrintPanel("p", 2 * math.pi * radius, 60.0, wrap_radius_mm=radius)
    elements = [_bar("bc", 40, 20, 10, 20), _text("t", 52.6, 20, 10, 10)]
    flat = _results(check_print_fit(replace(panel, wrap_radius_mm=None), elements, rules))
    assert flat[("barcode_quiet_zone", "bc")] == (True, pytest.approx(2.6))
    got = _results(check_print_fit(panel, elements, rules))
    projected = radius * (math.sin(7.6 / radius) - math.sin(5 / radius))
    assert got[("barcode_quiet_zone", "bc")] == (False, pytest.approx(projected))
    assert got[("max_barcode_wrap_angle", "bc")] == (True, pytest.approx(math.degrees(0.5)))
    assert got[("min_barcode_x_dim", "bc")][1] == pytest.approx(0.33 * math.cos(0.25))
    wide = _results(check_print_fit(panel, [_bar("w", 40, 20, 30, 20)], rules))
    assert wide[("max_barcode_wrap_angle", "w")][0] is False
    assert wide[("min_barcode_x_dim", "w")] == (False, pytest.approx(0.33 * math.cos(0.75)))


def test_panel_from_cylindrical_label_dieline_keeps_radius() -> None:
    binding = SimpleNamespace(mapping_parameters=(("radius_mm_unverified", 20.0), ("axis", "Z")))
    dieline = SimpleNamespace(
        revision_id="label-dieline:x",
        mapping_mode="CYLINDRICAL_WRAP",
        binding=binding,
        width=125.6,
        height=60.0,
    )
    panel = panel_from_label_dieline(dieline)  # type: ignore[arg-type]
    assert (panel.panel_id, panel.width_mm, panel.wrap_radius_mm) == (
        "label-dieline:x",
        125.6,
        20.0,
    )
    dieline.mapping_mode = "PLANAR_RECTANGULAR"
    assert panel_from_label_dieline(dieline).wrap_radius_mm is None  # type: ignore[arg-type]


def test_print_qc_reference_is_bound_and_immutable() -> None:
    confirmed = replace(load_print_fit_rules(), status=CONFIRMED, confirmed_by="label owner")
    panel = PrintPanel("label-dieline:x", 100.0, 60.0)
    passing = check_print_fit(panel, [_text("t", 5, 5, 40, 10)], confirmed)
    record = record_print_qc_reference(
        artwork_sha256=ART, dieline_revision_id="label-dieline:x", report=passing, approved_by="qa"
    )
    assert record.rules_version == "placeholder-0" and record.rules_sha256 == confirmed.sha256
    stored = json.loads(json.dumps(record.as_dict()))
    assert PrintQcReference.from_dict(stored) == record
    with pytest.raises(PrintFitError):
        PrintQcReference.from_dict(stored | {"artwork_sha256": "b" * 64})
    with pytest.raises(AttributeError):
        record.artwork_sha256 = "b" * 64  # type: ignore[misc]
    with pytest.raises(PrintFitError, match="not_confirmed"):
        record_print_qc_reference(
            artwork_sha256=ART,
            dieline_revision_id="label-dieline:x",
            report=check_print_fit(panel, [], load_print_fit_rules()),
            approved_by="qa",
        )
    failing = check_print_fit(panel, [_text("t", 5, 5, 40, 10, cap=0.5)], confirmed)
    for kwargs in (
        {"report": failing},
        {"dieline_revision_id": "label-dieline:other"},
        {"artwork_sha256": "not-a-sha"},
        {"approved_by": " "},
    ):
        args: dict[str, Any] = {
            "artwork_sha256": ART,
            "dieline_revision_id": "label-dieline:x",
            "report": passing,
            "approved_by": "qa",
        } | kwargs
        with pytest.raises(PrintFitError):
            record_print_qc_reference(**args)
