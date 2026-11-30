from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import jsonschema
import pytest

from packlab_core import erp_contract as ec

REPO = Path(__file__).resolve().parents[2]
V1 = ec.contract_root(REPO) / "v1"
SCHEMA = json.loads((V1 / "povu-contract.schema.json").read_text(encoding="utf-8"))
COMPANY = "0b5c2f4e-7a1d-4e6b-9c3a-2f8e1d4c6a01"
ENGINEER = {
    "user_id": "00000000-0000-4000-8000-000000000102",
    "display_name": "Packaging engineer (synthetic)",
    "role": "packaging_engineer",
}


def _validator(name: str) -> jsonschema.protocols.Validator:
    schema = {**SCHEMA, "$ref": f"#/$defs/{name}"}
    return jsonschema.Draft202012Validator(schema, format_checker=jsonschema.FormatChecker())


def _valid(name: str, document: Any) -> bool:
    return _validator(name).is_valid(document)


def test_vendored_contract_matches_the_pinned_release() -> None:
    ec.verify_vendored_contract(REPO)
    assert ec.release_hash(V1) == ec.CONTRACT_CONTENT_SHA256


@pytest.mark.parametrize("path", sorted((V1 / "fixtures" / "valid").glob("*.json")), ids=str)
def test_erp_golden_valid_fixtures(path: Path) -> None:
    assert _valid(path.stem, json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("path", sorted((V1 / "fixtures" / "invalid").glob("*.json")), ids=str)
def test_erp_golden_invalid_fixtures(path: Path) -> None:
    case = json.loads(path.read_text(encoding="utf-8"))
    assert not _valid(case["$def"], case["document"])


def _measured(name: str, value: float) -> ec.SpecDimension:
    return ec.SpecDimension(
        name=name,
        nominal_mm=value,
        provenance="measured",
        scale_state="metric_verified",
        tolerance_minus_mm=0.5,
        tolerance_plus_mm=0.5,
        calibration_ref="CAL-CALIPER-07",
        standard_uncertainty_mm=0.05,
        measured_at="2026-11-30T09:00:00Z",
    )


def _content(tmp_path: Path, **overrides: Any) -> dict[str, Any]:
    dieline = tmp_path / "case.svg"
    dieline.write_bytes(b"<svg/>")
    values: dict[str, Any] = {
        "company_id": COMPANY,
        "packaging_item": {"id": "00000000-0000-4000-8000-000000000004", "code": "PK-CASE-24"},
        "asset_id": "shipping_case_24",
        "revision_id": "carton-case:" + "a" * 64,
        "packlab_family": "shipping_case",
        "dimensions": [_measured("inside_length", 248.0), _measured("inside_width", 207.8)],
        "artifacts": [ec.artifact_ref(dieline, "image/svg+xml", "dieline")],
        "empty_weight_g": 184.2,
    }
    values.update(overrides)
    return ec.spec_content(**values)


def test_packlab_spec_release_validates_and_binds_the_approval(tmp_path: Path) -> None:
    content = _content(tmp_path)
    approval = {
        "decision": "approved",
        "approver": ENGINEER,
        "decided_at": "2026-11-30T09:00:00Z",
        "content_sha256": ec.canonical_sha256(content),
        "reason": "synthetic test approval",
    }
    message = ec.packaging_spec_release(
        content, approval=approval, released_at="2026-11-30T09:00:00Z"
    )
    assert _valid("packaging_spec_release", message), list(
        _validator("packaging_spec_release").iter_errors(message)
    )
    assert message["family"] == "carton"
    assert message["dimensions"][1]["nominal"] == {"value": "207.8", "unit": "mm"}
    with pytest.raises(ec.ErpContractError, match="approval_not_bound"):
        ec.packaging_spec_release(
            {**content, "family": "jar"}, approval=approval, released_at="2026-11-30T09:00:00Z"
        )


@pytest.mark.parametrize(
    ("provenance", "scale"),
    [("estimate", "metric_unverified"), ("measured", "metric_unverified"), ("unknown", "relative")],
)
def test_estimated_or_unverified_geometry_is_never_released(
    tmp_path: Path, provenance: str, scale: str
) -> None:
    weak = ec.SpecDimension("overall_height", 172.5, provenance, scale)
    with pytest.raises(ec.ErpContractError, match="geometry_not_releasable: overall_height"):
        _content(tmp_path, dimensions=[_measured("inside_length", 248.0), weak])


def test_decimals_and_units_follow_the_wire_rules() -> None:
    assert ec.decimal_text(207.8) == "207.8"
    assert ec.decimal_text(210.0) == "210"
    assert ec.decimal_text(1e-7) == "0.0000001"
    assert ec.decimal_text(-0.0) == "0"
    for bad in (float("nan"), float("inf"), True):
        with pytest.raises(ec.ErpContractError):
            ec.decimal_text(bad)
    with pytest.raises(ec.ErpContractError, match="unit_not_in_contract"):
        ec.quantity(1, "ml")
    assert _valid("quantity", ec.quantity(500, "mL"))


def test_commands_are_valid_and_their_key_is_stable_across_retries() -> None:
    args: dict[str, Any] = {
        "command_type": "bom.propose_draft",
        "company_id": COMPANY,
        "issued_by": ENGINEER,
        "issued_at": "2026-11-30T09:00:00Z",
        "payload": {"lines": []},
        "target": {"entity": "bom", "id": "00000000-0000-4000-8000-000000000010"},
        "expected_version": 3,
    }
    first = ec.command(**args)
    retry = ec.command(**{**args, "issued_at": "2026-11-30T10:00:00Z"})
    assert _valid("command", first)
    assert first["idempotency_key"] == retry["idempotency_key"]
    assert first["command_id"] == retry["command_id"]
    assert (
        ec.command(**{**args, "payload": {"lines": [1]}})["idempotency_key"]
        != (first["idempotency_key"])
    )
    with pytest.raises(ec.ErpContractError, match="expected_version_required"):
        ec.command(**{**args, "expected_version": None})


def _event(seq: int, record: str, version: int, op: str = "upsert") -> dict[str, Any]:
    event: dict[str, Any] = {
        "sequence": seq,
        "event_id": f"00000000-0000-4000-8000-{seq:012d}",
        "company_id": COMPANY,
        "entity": "material",
        "record_id": record,
        "op": op,
        "version": version,
        "committed_at": "2026-11-30T09:00:00Z",
    }
    if op == "upsert":
        event["data"] = {"v": version}
    return event


def _page(*events: dict[str, Any]) -> dict[str, Any]:
    last = events[-1]["sequence"] if events else 0
    page = {
        "company_id": COMPANY,
        "events": list(events),
        "next_cursor": f"c1.{last}",
        "has_more": False,
        "high_watermark": last,
    }
    assert _valid("change_feed_page", page)
    return page


def test_feed_projection_orders_dedupes_versions_and_tombstones() -> None:
    a, b = "00000000-0000-4000-8000-0000000000aa", "00000000-0000-4000-8000-0000000000bb"
    projection = ec.FeedProjection(COMPANY)
    assert projection.apply_page(_page(_event(1, a, 1), _event(2, b, 1))) == 2
    # replayed page: nothing applied twice
    assert projection.apply_page(_page(_event(1, a, 1), _event(2, b, 1))) == 0
    # an older version arriving later never overwrites
    projection.apply_page(_page(_event(3, a, 3), _event(4, a, 2)))
    assert projection.records[("material", a)] == {"version": 3, "active": True, "data": {"v": 3}}
    projection.apply_page(_page(_event(5, b, 2, "tombstone")))
    assert projection.records[("material", b)]["active"] is False
    assert projection.health()["last_sequence"] == 5 and projection.cursor == "c1.5"
    # a gap stops before anything out of order is applied
    with pytest.raises(ec.FeedGap):
        projection.apply_page(_page(_event(7, a, 4)))
    assert projection.last_sequence == 5
    with pytest.raises(ec.ErpContractError, match="another_company"):
        projection.apply_page({**_page(_event(6, a, 4)), "company_id": "x"})


def test_golden_feed_page_and_cursor_expiry_lead_to_a_snapshot() -> None:
    page = json.loads((V1 / "fixtures/valid/change_feed_page.json").read_text(encoding="utf-8"))
    projection = ec.FeedProjection(page["company_id"])
    projection.load_snapshot(1040, [], "c1.1040")
    assert projection.apply_page(page) == 2
    error = json.loads((V1 / "fixtures/valid/error.json").read_text(encoding="utf-8"))
    with pytest.raises(ec.CursorExpired):
        ec.raise_for_error({**error, "code": "cursor_expired"})
