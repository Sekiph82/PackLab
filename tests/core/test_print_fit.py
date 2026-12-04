from __future__ import annotations

import json
import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest

from packlab_core import label_metric_surface_binding as lmsb
from packlab_core import print_fit
from packlab_core.label_artwork import ingest_label_artwork
from packlab_core.label_metric_surface_binding import (
    LabelDielineRevision,
    LabelMetricSurfaceBinding,
)
from packlab_core.print_fit import (
    CONFIRMED,
    DEFAULT_RULES_JSON,
    LAY_FLAT,
    PLACEHOLDER,
    PROJECTED,
    PrintElement,
    PrintFitError,
    PrintFitRules,
    PrintPanel,
    PrintQcReference,
    _digest,
    check_print_fit,
    export_print_fit_rules,
    load_effective_print_fit_rules,
    load_print_fit_rules,
    panel_from_label_dieline,
    record_print_qc_reference,
    verify_print_qc_reference,
)

SVG = b'<svg xmlns="http://www.w3.org/2000/svg" width="100" height="60"><rect width="1" height="1"/></svg>'


def _text(
    eid: str,
    x: float,
    y: float,
    w: float,
    h: float,
    cap: float | None = 1.6,
    xh: float | None = 1.2,
) -> PrintElement:
    return PrintElement(eid, "TEXT", x, y, w, h, cap_height_mm=cap, x_height_mm=xh)


def _bar(eid: str, x: float, y: float, w: float, h: float, xd: float = 0.33) -> PrintElement:
    return PrintElement(eid, "BARCODE", x, y, w, h, x_dim_mm=xd)


def _results(report: Any) -> dict[tuple[str, str | None], tuple[bool, float | None]]:
    return {(c.rule, c.element_id): (c.passed, c.measured) for c in report.checks}


# The pre-2026-12-04 placeholder rules: geometry tests below are written against these values,
# and they show that a PLACEHOLDER rules file from an older record still loads.
LEGACY_RULES = {
    "contract": "packlab.print-fit-rules.v1",
    "rules_version": "placeholder-0",
    "status": PLACEHOLDER,
    "confirmed_by": None,
    "min_text_cap_height_mm": 1.6,
    "min_text_x_height_mm": 1.2,
    "min_panel_area_mm2": 1500.0,
    "barcode_quiet_zone_mm": 2.5,
    "min_barcode_x_dim_mm": 0.25,
    "safe_margin_mm": 2.0,
    "max_barcode_wrap_angle_deg": 30.0,
}


def _legacy() -> PrintFitRules:
    return load_print_fit_rules(json.dumps(LEGACY_RULES))


def _confirmed() -> PrintFitRules:
    return replace(_legacy(), status=CONFIRMED, confirmed_by="label owner")


def _dieline(
    mode: str, vertices: tuple[tuple[float, float], ...], **params: float
) -> LabelDielineRevision:
    """A real LabelDielineRevision built without OCP, using the module's own identity hashes."""
    xs, ys = [p[0] for p in vertices], [p[1] for p in vertices]
    extents = (min(xs), min(ys), max(xs), max(ys))
    width, height = extents[2] - extents[0], extents[3] - extents[1]
    binding_fields: dict[str, Any] = {
        "zone_id": "zone-1",
        "placement_revision_id": "placement-1",
        "source_design_model_revision_id": "dm-1",
        "source_brep_revision_id": "brep-1",
        "source_brep_geometry_sha256": "c" * 64,
        "parent_kind": "BODY",
        "parent_authority_revision_id": "parent-1",
        "analysis_revision_id": "analysis-1",
        "analysis_region_id": "region-1",
        "mapping_mode": mode,
        "host_width_mm_unverified": width,
        "host_height_mm_unverified": height,
        "mapping_parameters": tuple(params.items()),
        "limitations": (),
    }
    binding_id = "label-metric-surface-binding:" + lmsb._digest(
        lmsb._binding_identity(SimpleNamespace(**binding_fields))  # type: ignore[arg-type]
    )
    binding = LabelMetricSurfaceBinding(revision_id=binding_id, **binding_fields)
    fields: dict[str, Any] = {
        "binding": binding,
        "zone_id": "zone-1",
        "placement_revision_id": "placement-1",
        "mapping_mode": mode,
        "coordinate_unit": "mm_unverified",
        "boundary_vertices": vertices,
        "winding": "COUNTERCLOCKWISE",
        "width": width,
        "height": height,
        "extents": extents,
        "limitations": (),
    }
    revision = "label-dieline:" + lmsb._digest(lmsb._dieline_identity(SimpleNamespace(**fields)))  # type: ignore[arg-type]
    return LabelDielineRevision(revision_id=revision, **fields)


BACK = ((-100.0, 0.0), (0.0, 0.0), (0.0, 60.0), (-100.0, 60.0))


STANDARD = {
    "min_text_cap_height_mm": 0.0,
    "min_text_x_height_mm": 1.2,
    "min_panel_area_mm2": 1500.0,
    "barcode_quiet_zone_mm": 3.63,
    "min_barcode_x_dim_mm": 0.264,
    "safe_margin_mm": 3.0,
    "max_barcode_wrap_angle_deg": 30.0,
}


def test_default_rules_are_owner_confirmed_standard_values() -> None:
    rules = load_print_fit_rules()
    assert rules.status == CONFIRMED
    assert rules.rules_version == "standard-defaults-2026-12-04"
    assert rules.confirmed_by is not None and rules.confirmed_by.startswith(
        "OWNER (chat 2026-12-04"
    )
    assert {k: getattr(rules, k) for k in STANDARD} == STANDARD
    # cap height 0 = not required: a text element declaring only x-height is checked on x-height
    report = check_print_fit(
        PrintPanel("p", 100.0, 60.0), [_text("t", 5, 5, 40, 10, cap=None)], rules
    )
    assert {c.rule for c in report.checks if c.element_id == "t"} == {
        "safe_margin",
        "min_text_x_height",
    }
    data = report.as_dict()
    assert data["rules_version"] == "standard-defaults-2026-12-04"
    assert data["rules_sha256"] == rules.sha256 and data["rules_status"] == CONFIRMED
    assert data["label_owner_rules_confirmed"] is True and data["print_fit_verified"] is False
    assert "placeholder" not in json.dumps(data).lower()


def test_legacy_placeholder_rules_still_load_and_are_reported_as_such() -> None:
    rules = _legacy()
    assert rules.status == PLACEHOLDER and rules.confirmed_by is None
    report = check_print_fit(PrintPanel("p", 100.0, 60.0), [], rules).as_dict()
    assert report["label_owner_rules_confirmed"] is False
    assert report["rules_version"] == "placeholder-0" and report["rules_status"] == PLACEHOLDER


def test_effective_rules_override_file_wins_and_is_validated(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    local = tmp_path / "config" / "print-fit-rules.json"
    monkeypatch.setattr(print_fit, "print_fit_rules_override_path", lambda: local)
    assert load_effective_print_fit_rules() == load_print_fit_rules()  # no local file: defaults
    edited = json.loads(DEFAULT_RULES_JSON) | {"rules_version": "owner-1", "safe_margin_mm": 4.0}
    local.parent.mkdir()
    local.write_text(json.dumps(edited), encoding="utf-8")
    rules = load_effective_print_fit_rules()
    assert (rules.rules_version, rules.safe_margin_mm) == ("owner-1", 4.0)
    report = check_print_fit(PrintPanel("p", 100.0, 60.0), [], rules).as_dict()
    assert (report["rules_version"], report["rules_sha256"]) == ("owner-1", rules.sha256)
    assert rules.sha256 != load_print_fit_rules().sha256
    explicit = tmp_path / "explicit.json"
    explicit.write_text(json.dumps(edited | {"rules_version": "owner-2"}), encoding="utf-8")
    assert load_effective_print_fit_rules(explicit).rules_version == "owner-2"
    for bad, code in (
        (edited | {"safe_margin_mm": -1}, "print_fit_rule_invalid:safe_margin_mm"),
        (edited | {"status": "MAYBE"}, "print_fit_rules_status_invalid"),
        (edited | {"confirmed_by": None}, "print_fit_rules_confirmation_without_owner"),
        (edited | {"note": "x"}, "print_fit_rules_fields_mismatch"),
    ):
        local.write_text(json.dumps(bad), encoding="utf-8")
        with pytest.raises(PrintFitError, match=code):
            load_effective_print_fit_rules()
    with pytest.raises(PrintFitError, match="override_unreadable"):
        load_effective_print_fit_rules(tmp_path / "missing.json")
    # something at the owner-local path that is not a readable file is refused, not ignored
    local.unlink()
    local.mkdir()
    with pytest.raises(PrintFitError, match="override_unreadable"):
        load_effective_print_fit_rules()


def test_default_rules_at_their_exact_limits() -> None:
    rules, panel = load_print_fit_rules(), PrintPanel("p", 100.0, 60.0)

    def bar(x: float, xd: float) -> dict[str, tuple[bool, float | None]]:
        got = _results(check_print_fit(panel, [_bar("b", x, 10, 30, 20, xd=xd)], rules))
        return {r: v for (r, _), v in got.items()}

    assert bar(3.63, 0.264)["barcode_quiet_zone"] == (True, 3.63)
    assert bar(3.62, 0.264)["barcode_quiet_zone"] == (False, 3.62)
    assert bar(3.63, 0.264)["min_barcode_x_dim"] == (True, 0.264)
    assert bar(3.63, 0.263)["min_barcode_x_dim"] == (False, 0.263)
    margin = {
        x: _results(check_print_fit(panel, [_text("t", x, 10, 40, 10, cap=None)], rules))
        for x in (3.0, 2.99)
    }
    assert margin[3.0][("safe_margin", "t")] == (True, 3.0)
    assert margin[2.99][("safe_margin", "t")] == (False, 2.99)


def test_quiet_zone_scales_with_the_x_dimension() -> None:
    rules, panel = load_print_fit_rules(), PrintPanel("p", 100.0, 60.0)

    def qz(x: float, xd: float) -> tuple[bool, float]:
        report = check_print_fit(panel, [_bar("b", x, 10, 30, 20, xd=xd)], rules)
        (check,) = [c for c in report.checks if c.rule == "barcode_quiet_zone"]
        return check.passed, check.limit

    assert qz(3.63, 0.33) == (True, 3.63)  # 100 %: 11X equals the rule value exactly
    assert qz(3.62, 0.33) == (False, 3.63)
    assert qz(4.0, 0.495) == (False, 5.445)  # 150 %: 4.0 mm clear is not enough
    assert qz(5.44, 0.495) == (False, 5.445)
    assert qz(5.445, 0.495) == (True, 5.445)


def test_print_qc_reference_records_with_the_built_in_defaults() -> None:
    artwork, dieline, rules = (
        ingest_label_artwork(SVG),
        _dieline("PLANAR_RECTANGULAR", BACK),
        load_print_fit_rules(),
    )
    elements = [_text("t", 5, 5, 40, 10, cap=None), _bar("b", 50, 10, 30, 20, xd=0.33)]
    record = record_print_qc_reference(
        artwork=artwork, dieline=dieline, elements=elements, rules=rules, approved_by="qa"
    )
    assert (record.rules_version, record.rules_status) == (
        "standard-defaults-2026-12-04",
        CONFIRMED,
    )
    assert record.rules_sha256 == rules.sha256
    verify_print_qc_reference(
        record, artwork=artwork, dieline=dieline, elements=elements, rules=rules
    )


def test_override_path_is_next_to_the_user_config() -> None:
    from packlab_core.config import user_config_path

    assert print_fit.print_fit_rules_override_path() == user_config_path().with_name(
        "print-fit-rules.json"
    )


def test_export_writes_editable_rules_and_refuses_to_overwrite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(print_fit, "print_fit_rules_override_path", lambda: tmp_path / "none.json")
    target = tmp_path / "rules.json"
    assert print_fit.main(["--export-rules", str(target)]) == 0
    assert load_print_fit_rules(target) == load_print_fit_rules()
    before = target.read_bytes()
    assert print_fit.main(["--export-rules", str(target)]) == 2
    assert "export_target_exists" in capsys.readouterr().err
    assert target.read_bytes() == before
    with pytest.raises(PrintFitError, match="export_target_exists"):
        export_print_fit_rules(target, _legacy())
    # --rules exports a given file; its values round-trip unchanged
    other = tmp_path / "copy.json"
    assert print_fit.main(["--rules", str(target), "--export-rules", str(other)]) == 0
    assert load_print_fit_rules(other).sha256 == load_print_fit_rules().sha256
    assert print_fit.main(["--export-rules", str(tmp_path / "no-such-folder" / "r.json")]) == 2
    assert "export_target_unwritable" in capsys.readouterr().err
    # a folder target: PermissionError on Windows ("unwritable"), EEXIST on POSIX ("exists")
    assert print_fit.main(["--export-rules", str(tmp_path)]) == 2
    assert "error: print_fit_rules_export_target_" in capsys.readouterr().err


def test_rules_load_from_file_and_refuse_bad_input(tmp_path: Path) -> None:
    data = json.loads(DEFAULT_RULES_JSON) | {"status": CONFIRMED, "confirmed_by": "label owner"}
    path = tmp_path / "rules.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    assert load_print_fit_rules(path).status == CONFIRMED
    for bad in (
        data | {"status": CONFIRMED, "confirmed_by": None},
        data | {"safe_margin_mm": -1},
        data | {"safe_margin_mm": True},
        data | {"safe_margin_mm": 10**400},
        data | {"extra": 1},
        data | {"contract": "other"},
    ):
        with pytest.raises(PrintFitError):
            load_print_fit_rules(json.dumps(bad))
    text = json.dumps(data)
    for raw in (
        "{not json",
        text.replace('"safe_margin_mm": 3.0', '"safe_margin_mm": 1e999'),
        text[:-1] + ', "safe_margin_mm": 3.0}',
    ):
        with pytest.raises(PrintFitError):
            load_print_fit_rules(raw)
    for raw in (
        text.replace('"safe_margin_mm": 3.0', '"safe_margin_mm": ' + "9" * 5000),  # ValueError
        "[" * 200_000,  # RecursionError
    ):
        with pytest.raises(PrintFitError, match="print_fit_rules_not_json"):
            load_print_fit_rules(raw)
    # rule errors raised inside the parse keep their own code
    with pytest.raises(PrintFitError, match="contract_mismatch"):
        load_print_fit_rules(json.dumps(data | {"contract": "other"}))
    with pytest.raises(PrintFitError, match="duplicate_key"):
        load_print_fit_rules(text[:-1] + ', "safe_margin_mm": 3.0}')
    for build in (
        lambda: PrintPanel(5, 10.0, 10.0),  # type: ignore[arg-type]
        lambda: PrintElement(5, "TEXT", 0, 0, 1, 1, cap_height_mm=1.0),  # type: ignore[arg-type]
        lambda: PrintElement("b", "BARCODE", 0, 0, 1, 1, x_dim_mm=0.3, cap_height_mm=1.0),
        lambda: PrintElement("t", "TEXT", 0, 0, 1, 1, x_dim_mm=0.3),
        lambda: PrintPanel("p", 10.0, float("inf")),
    ):
        with pytest.raises(PrintFitError):
            build()


def test_flat_panel_checks_report_measured_mm_at_exact_limits() -> None:
    rules = _legacy()
    elements = [
        _text("ok", 5, 5, 40, 10),  # cap 1.6 / x 1.2 equal the limits
        _text("small", 5, 40, 30, 5, cap=1.0, xh=None),
        _bar("bc", 47.5, 20, 30, 20, xd=0.25),
    ]
    got = _results(check_print_fit(PrintPanel("p", 100.0, 60.0), elements, rules))
    assert got[("min_panel_area", None)] == (True, 6000.0)
    assert got[("min_text_cap_height", "ok")] == (True, 1.6)
    assert got[("min_text_x_height", "ok")] == (True, 1.2)
    assert got[("min_text_cap_height", "small")] == (False, 1.0)
    assert got[("min_text_x_height", "small")] == (False, None)
    assert got[("safe_margin", "ok")] == (True, 5.0)
    assert got[("min_barcode_x_dim", "bc")] == (True, 0.25)
    # "ok" ends at x 45 -> 2.5 mm gap, but 5 mm below: clear diagonal = max(2.5, 5) = 5.
    assert got[("barcode_quiet_zone", "bc")] == (True, 5.0)
    edge = _results(
        check_print_fit(PrintPanel("p", 100.0, 60.0), [_bar("e", 2.5, 2.5, 20, 10, xd=0.2)], rules)
    )
    assert edge[("barcode_quiet_zone", "e")] == (True, 2.5)
    margin = _results(
        check_print_fit(PrintPanel("p", 100.0, 60.0), [_text("m", 2.0, 30, 5, 5)], rules)
    )
    assert margin[("safe_margin", "m")] == (True, 2.0)
    zero = replace(rules, min_text_x_height_mm=0.0)
    only_cap = _results(check_print_fit(PrintPanel("p", 100.0, 60.0), elements[1:2], zero))
    assert ("min_text_x_height", "small") not in only_cap


def test_missing_metric_failure_carries_a_reason() -> None:
    report = check_print_fit(
        PrintPanel("p", 100.0, 60.0), [_text("t", 5, 5, 9, 9, xh=None)], _legacy()
    )
    (check,) = [c for c in report.checks if c.rule == "min_text_x_height"]
    assert not check.passed and check.reason == "metric_not_declared"


def test_quiet_zone_overlap_safe_margin_and_area_failures() -> None:
    rules = _legacy()
    elements = [
        _text("t", 5, 20, 43.5, 10),
        _bar("bc", 50, 20, 30, 20),
        _text("edge", 99, 1, 5, 5),
        _text("over", 40, 25, 5, 5),
    ]
    report = check_print_fit(PrintPanel("p", 100.0, 60.0), elements, rules)
    got = _results(report)
    assert got[("barcode_quiet_zone", "bc")] == (False, pytest.approx(1.5))
    assert got[("safe_margin", "edge")] == (False, -4.0)
    assert got[("no_element_overlap", "t")] == (False, -5.0)  # "over" sits inside "t"
    assert got[("no_element_overlap", "edge")][0] is True
    assert not report.passed
    tiny = _results(check_print_fit(PrintPanel("p", 30.0, 40.0), [], rules))
    assert tiny[("min_panel_area", None)] == (False, 1200.0)


def test_wrapped_panel_foreshortens_horizontal_quiet_zone_and_bars() -> None:
    radius = 20.0
    # X 0.23 keeps the 11X quiet zone (2.53 mm) under the 2.6 mm lay-flat gap used below.
    rules = replace(
        _legacy(), max_barcode_wrap_angle_deg=math.degrees(10 / radius), min_barcode_x_dim_mm=0.2
    )
    panel = PrintPanel("p", 2 * math.pi * radius, 60.0, wrap_radius_mm=radius)
    elements = [_bar("bc", 40, 20, 10, 20, xd=0.23), _text("t", 52.6, 20, 10, 10)]
    flat = _results(check_print_fit(replace(panel, wrap_radius_mm=None), elements, rules))
    assert flat[("barcode_quiet_zone", "bc")] == (True, pytest.approx(2.6))
    report = check_print_fit(panel, elements, rules)
    got = _results(report)
    projected = radius * (math.sin(7.6 / radius) - math.sin(5 / radius))
    assert got[("barcode_quiet_zone", "bc")] == (False, pytest.approx(projected))
    (qz,) = [c for c in report.checks if c.rule == "barcode_quiet_zone"]
    assert qz.basis == PROJECTED and qz.lay_flat_measured == pytest.approx(2.6)
    # wrap angle exactly at its limit passes
    assert got[("max_barcode_wrap_angle", "bc")] == (True, pytest.approx(math.degrees(0.5)))
    assert got[("min_barcode_x_dim", "bc")][1] == pytest.approx(0.23 * math.cos(0.25))
    wide = _results(check_print_fit(panel, [_bar("w", 40, 20, 30, 20, xd=0.23)], rules))
    assert wide[("max_barcode_wrap_angle", "w")][0] is False
    assert wide[("min_barcode_x_dim", "w")] == (False, pytest.approx(0.23 * math.cos(0.75)))
    # panel edge (seam) clear space is also projected: 2.6 mm lay-flat fails when wrapped
    edge = check_print_fit(panel, [_bar("e", 2.6, 20, 10, 20, xd=0.23)], rules)
    (eqz,) = [c for c in edge.checks if c.rule == "barcode_quiet_zone"]
    assert (eqz.passed, eqz.measured) == (False, pytest.approx(projected))
    assert check_print_fit(
        replace(panel, wrap_radius_mm=None), [_bar("e", 2.6, 20, 10, 20, xd=0.23)], rules
    ).passed
    flat_qz = [
        c for c in check_print_fit(replace(panel, wrap_radius_mm=None), elements, rules).checks
    ]
    assert {c.basis for c in flat_qz} == {LAY_FLAT}


def test_panel_from_real_label_dieline() -> None:
    back = panel_from_label_dieline(_dieline("PLANAR_RECTANGULAR", BACK))
    assert (back.width_mm, back.height_mm, back.origin_x_mm, back.wrap_radius_mm) == (
        100.0,
        60.0,
        -100.0,
        None,
    )
    circ = 2 * math.pi * 20.0
    wrap = _dieline(
        "CYLINDRICAL_WRAP",
        ((0.0, 0.0), (circ, 0.0), (circ, 60.0), (0.0, 60.0)),
        radius_mm_unverified=20.0,
    )
    assert panel_from_label_dieline(wrap).wrap_radius_mm == 20.0
    for mode in ("PLANAR_DISC", "PRISM_PERIMETER_WRAP"):
        with pytest.raises(PrintFitError, match="unsupported_mapping_mode"):
            panel_from_label_dieline(_dieline(mode, BACK, outer_radius_mm_unverified=30.0))
    with pytest.raises(PrintFitError):
        panel_from_label_dieline(SimpleNamespace())  # type: ignore[arg-type]


def test_print_qc_reference_is_bound_to_inputs_and_immutable() -> None:
    artwork, dieline, rules = (
        ingest_label_artwork(SVG),
        _dieline("PLANAR_RECTANGULAR", BACK),
        _confirmed(),
    )
    elements = [_text("t", 5, 5, 40, 10)]
    record = record_print_qc_reference(
        artwork=artwork, dieline=dieline, elements=elements, rules=rules, approved_by="qa"
    )
    assert record.artwork_sha256 == artwork.content_sha256 and record.rules_status == CONFIRMED
    verify_print_qc_reference(
        record, artwork=artwork, dieline=dieline, elements=elements, rules=rules
    )
    stored = json.loads(json.dumps(record.as_dict()))
    assert PrintQcReference.from_dict(stored) == record
    with pytest.raises(PrintFitError):
        PrintQcReference.from_dict(stored | {"artwork_sha256": "b" * 64})
    with pytest.raises(AttributeError):
        record.artwork_sha256 = "b" * 64  # type: ignore[misc]
    for change in (
        {"elements": [_text("t", 6, 5, 40, 10)]},
        {"artwork": ingest_label_artwork(SVG.replace(b'"1"', b'"2"'))},
        {
            "dieline": _dieline(
                "PLANAR_RECTANGULAR", ((0.0, 0.0), (100.0, 0.0), (100.0, 60.0), (0.0, 60.0))
            )
        },
        {"rules": replace(rules, safe_margin_mm=1.0)},
    ):
        inputs: dict[str, Any] = {
            "artwork": artwork,
            "dieline": dieline,
            "elements": elements,
            "rules": rules,
        }
        with pytest.raises(PrintFitError, match="mismatch"):
            verify_print_qc_reference(record, **(inputs | change))
    with pytest.raises(PrintFitError, match="not_confirmed"):
        record_print_qc_reference(
            artwork=artwork,
            dieline=dieline,
            elements=elements,
            rules=_legacy(),
            approved_by="qa",
        )
    for bad in (
        {"elements": [_text("t", 5, 5, 40, 10, cap=0.5)]},
        {"artwork": "a" * 64},
        {"approved_by": " "},
    ):
        args: dict[str, Any] = {
            "artwork": artwork,
            "dieline": dieline,
            "elements": elements,
            "rules": rules,
            "approved_by": "qa",
        } | bad
        with pytest.raises(PrintFitError):
            record_print_qc_reference(**args)


def _forge(record: PrintQcReference, **changes: str) -> dict[str, Any]:
    body = {
        k: v for k, v in record.as_dict().items() if k not in ("contract", "revision_id")
    } | changes
    return body | {
        "revision_id": "print-qc-reference:"
        + _digest({"contract": "packlab.print-qc-reference.v1"} | body)
    }


def test_forged_records_are_refused() -> None:
    artwork, dieline, elements = (
        ingest_label_artwork(SVG),
        _dieline("PLANAR_RECTANGULAR", BACK),
        [_text("t", 5, 5, 40, 10)],
    )
    record = record_print_qc_reference(
        artwork=artwork, dieline=dieline, elements=elements, rules=_confirmed(), approved_by="qa"
    )
    with pytest.raises(PrintFitError, match="not_confirmed"):
        PrintQcReference(**_forge(record, rules_status=PLACEHOLDER))
    with pytest.raises(PrintFitError, match="not_passing"):
        PrintQcReference(**_forge(record, geometric_result="FAIL"))
    # A self-consistent forgery with a made-up report hash passes the integrity check (the
    # record is not an authenticated approval) but is caught when re-derived from its inputs.
    forged = PrintQcReference(**_forge(record, report_sha256="d" * 64))
    with pytest.raises(PrintFitError, match="mismatch"):
        verify_print_qc_reference(
            forged, artwork=artwork, dieline=dieline, elements=elements, rules=_confirmed()
        )
