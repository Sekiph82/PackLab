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
    assert _valid(path.stem.split("__")[0], json.loads(path.read_text(encoding="utf-8")))


@pytest.mark.parametrize("path", sorted((V1 / "fixtures" / "invalid").glob("*.json")), ids=str)
def test_erp_golden_invalid_fixtures(path: Path) -> None:
    case = json.loads(path.read_text(encoding="utf-8"))
    assert not _valid(case["$def"], case["document"])


def _measured(name: str, value: float) -> ec.SpecDimension:
    # SYNTHETIC contract-test fixture: the "metric_verified" state and CAL-CALIPER-07 are invented
    # so the releasable path can be exercised. Never use it for a release sent to any ERP (gate
    # rehearsals included); use provenance="designed", scale_state="not_applicable" with tolerances.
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
        "packlab_family": "CARTON",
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
        "content_sha256": ec.spec_digest(content),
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
        "intent_id": "5f0c7a52-3d1e-4b7a-9a0e-6c2f4b1d8e01",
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
    # two separate actions with the same payload (e.g. two equal receipts) stay distinct
    other = ec.command(**{**args, "intent_id": "5f0c7a52-3d1e-4b7a-9a0e-6c2f4b1d8e02"})
    assert other["idempotency_key"] != first["idempotency_key"]
    assert other["command_id"] != first["command_id"]
    with pytest.raises(ec.ErpContractError, match="intent_id_must_be_a_uuid"):
        ec.command(**{**args, "intent_id": "retry-1"})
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
    projection.load_snapshot(page["company_id"], 1040, [], "c1.1040")
    assert projection.apply_page(page) == 2
    error = json.loads((V1 / "fixtures/valid/error.json").read_text(encoding="utf-8"))
    with pytest.raises(ec.CursorExpired):
        ec.raise_for_error({**error, "code": "cursor_expired"})


@pytest.mark.parametrize(
    "name",
    [
        "packaging_spec_release.json",
        "packaging_spec_release__designed_jerrycan.json",
        "packaging_spec_release__no_artifacts.json",
        "packaging_spec_import_release_payload.json",
    ],
)
def test_spec_digest_reproduces_the_erp_golden_fixtures(name: str) -> None:
    fixture = json.loads((V1 / "fixtures/valid" / name).read_text(encoding="utf-8"))
    fixture = fixture.get("release", fixture)
    assert ec.spec_digest(fixture) == fixture["content_sha256"]
    assert fixture["approval"]["content_sha256"] == fixture["content_sha256"]


def test_library_families_map_and_unknown_is_refused(tmp_path: Path) -> None:
    from packlab_core.packaging_asset import PackagingFamily

    for family in PackagingFamily:
        if family is PackagingFamily.UNKNOWN:
            with pytest.raises(ec.ErpContractError, match="family_not_mapped"):
                _content(tmp_path, packlab_family=family.value)
        else:
            assert _content(tmp_path, packlab_family=family.value)["family"] == family.value.lower()


@pytest.mark.parametrize(
    "kwargs",
    [
        {"name": "Overall Height"},
        {"nominal_mm": -1.0},
        {"tolerance_minus_mm": -0.1},
        {"standard_uncertainty_mm": float("nan")},
        {"nominal_mm": "5"},
    ],
)
def test_invalid_dimensions_are_refused(kwargs: dict[str, Any]) -> None:
    values: dict[str, Any] = {
        "name": "overall_height",
        "nominal_mm": 172.5,
        "provenance": "measured",
        "scale_state": "metric_verified",
    }
    values.update(kwargs)
    with pytest.raises(ec.ErpContractError):
        ec.SpecDimension(**values)


def test_measured_but_not_applicable_scale_is_not_releasable() -> None:
    assert not ec.SpecDimension("h", 1.0, "measured", "not_applicable").releasable()


def _designed(name: str, value: float) -> ec.SpecDimension:
    return ec.SpecDimension(name, value, "designed", "not_applicable", 1.0, 1.0)


def test_designed_geometry_needs_tolerances_and_a_dieline(tmp_path: Path) -> None:
    assert not ec.SpecDimension("h", 1.0, "designed", "not_applicable").releasable()
    assert not ec.SpecDimension("h", 1.0, "designed", "metric_unverified", 1, 1).releasable()
    content = _content(tmp_path, dimensions=[_designed("inside_length", 248.0)])
    message = ec.packaging_spec_release(
        content,
        approval={
            "decision": "approved",
            "approver": ENGINEER,
            "decided_at": "2026-11-30T09:00:00Z",
            "content_sha256": ec.spec_digest(content),
            "reason": "synthetic design approval",
        },
        released_at="2026-11-30T09:00:00Z",
    )
    assert _valid("packaging_spec_release", message)
    with pytest.raises(ec.ErpContractError, match="dieline_or_drawing"):
        _content(tmp_path, dimensions=[_designed("inside_length", 248.0)], artifacts=[])


def test_materials_contact_and_sustainability_are_in_the_release_and_its_digest(
    tmp_path: Path,
) -> None:
    material = {"id": "00000000-0000-4000-8000-000000000007", "code": "MAT-KRAFT-B"}
    plain = _content(tmp_path)
    full = _content(
        tmp_path,
        materials=[(material, "case board", 184.2)],
        product_contact=False,
        sustainability={
            "recycled_content_percent": 70,
            "recyclability_class": "paper",
            "mass_per_pack_g": 184.2,
        },
    )
    assert full["materials"][0]["mass"] == {"value": "184.2", "unit": "g"}
    assert full["sustainability"]["mass_per_pack"] == {"value": "184.2", "unit": "g"}
    assert ec.spec_digest(full) != ec.spec_digest(plain)  # 1.2.0 binds these fields too
    approval = {
        "decision": "approved",
        "approver": ENGINEER,
        "decided_at": "2026-11-30T09:00:00Z",
        "content_sha256": ec.spec_digest(full),
        "reason": "x",
    }
    release = ec.packaging_spec_release(full, approval=approval, released_at="2026-11-30T09:00:00Z")
    assert _valid("packaging_spec_release", release)
    command = ec.spec_import_command(
        release,
        intent_id="5f0c7a52-3d1e-4b7a-9a0e-6c2f4b1d8e09",
        issued_by=ENGINEER,
        issued_at="2026-11-30T09:00:00Z",
    )
    assert _valid("command", command)
    assert _valid("packaging_spec_import_release_payload", command["payload"])
    with pytest.raises(ec.ErpContractError, match="product_contact"):
        _content(tmp_path, product_contact="no")


def test_packaging_bom_proposal_and_artifact_upload_request(tmp_path: Path) -> None:
    payload = ec.packaging_bom_proposal(
        parent={"id": "00000000-0000-4000-8000-000000000020", "code": "SKU-1L-OVAL"},
        basis_pcs=1,
        lines=[
            (
                "packaging_item",
                {"id": "00000000-0000-4000-8000-000000000021", "code": "BTL-1L"},
                1,
                "pcs",
            ),
            (
                "packaging_item",
                {"id": "00000000-0000-4000-8000-000000000022", "code": "CAP-28"},
                1,
                "pcs",
            ),
            (
                "material",
                {"id": "00000000-0000-4000-8000-000000000023", "code": "LBL-PP"},
                0.002,
                "m2",
            ),
        ],
        source_revision_id="packaging-asset:" + "a" * 64,
    )
    assert _valid("bom_propose_draft_payload", payload)
    assert [line["line_no"] for line in payload["lines"]] == [1, 2, 3]
    with pytest.raises(ec.ErpContractError, match="item_kind"):
        ec.packaging_bom_proposal(
            parent={"id": "x", "code": "y"},
            basis_pcs=1,
            lines=[("product", {"id": "x", "code": "y"}, 1, "pcs")],
            source_revision_id="r",
        )
    dieline = tmp_path / "case.dxf"
    dieline.write_bytes(b"0\r\nEOF\r\n")
    request = ec.artifact_upload_request(ec.artifact_ref(dieline, "image/vnd.dxf", "dieline"))
    assert _valid("artifact_upload_request", request)


def test_volume_unit_and_approver_are_checked(tmp_path: Path) -> None:
    with pytest.raises(ec.ErpContractError, match="nominal_volume_unit"):
        _content(tmp_path, nominal_volume=(500, "g"))
    content = _content(tmp_path)
    approval = {
        "decision": "approved",
        "approver": {"user_id": "", "display_name": ""},
        "decided_at": "2026-11-30T09:00:00Z",
        "content_sha256": ec.spec_digest(content),
        "reason": "x",
    }
    with pytest.raises(ec.ErpContractError, match="named_human_approver"):
        ec.packaging_spec_release(content, approval=approval, released_at="2026-11-30T09:00:00Z")


def test_non_canonical_decimal_strings_are_refused() -> None:
    for bad in ("1_000", " 1.5 ", "+5", "1e3"):
        with pytest.raises(ec.ErpContractError, match="not_canonical"):
            ec.decimal_text(bad)
    assert ec.decimal_text("12.50") == "12.5"


def test_snapshot_load_is_all_or_nothing_and_company_scoped() -> None:
    projection = ec.FeedProjection(COMPANY)
    good = {"entity": "material", "record_id": "r1", "version": 1, "data": {"a": 1}}
    projection.load_snapshot(COMPANY, 10, [good], "c1.10")
    with pytest.raises(ec.ErpContractError, match="snapshot_record_invalid"):
        projection.load_snapshot(COMPANY, 20, [good, {"entity": "material"}], "c1.20")
    assert projection.last_sequence == 10 and projection.cursor == "c1.10"
    assert list(projection.records) == [("material", "r1")]
    with pytest.raises(ec.ErpContractError, match="another_company"):
        projection.load_snapshot("other", 30, [], "c1.30")


def test_a_release_without_artifacts_digests_like_erp_self_test() -> None:
    fixture = json.loads(
        (V1 / "fixtures/valid/packaging_spec_release.json").read_text(encoding="utf-8")
    )
    fixture.pop("artifacts")
    body = {
        k: v
        for k, v in fixture.items()
        if k not in ("release_id", "released_at", "approval", "content_sha256")
    }
    body["artifacts"] = []  # ERP backend/tests/test_m57_contract_v1.py convention
    assert ec.spec_digest(fixture) == ec.canonical_sha256(body)


@pytest.mark.parametrize(
    ("kwargs", "code"),
    [
        ({"sustainability": {"recycled_content_percent": -1}}, "recycled_content"),
        ({"sustainability": {"recyclability_class": "x" * 41}}, "recyclability_class"),
        ({"materials": [({"id": "a", "code": "b"}, "c" * 101, 1.0)]}, "component_name"),
        ({"materials": [({"id": "a", "code": "b"}, None, 0.0)]}, "material_mass"),
    ],
)
def test_builder_enforces_schema_limits(tmp_path: Path, kwargs: dict[str, Any], code: str) -> None:
    with pytest.raises(ec.ErpContractError, match=code):
        _content(tmp_path, **kwargs)


def test_approver_must_be_an_idp_subject_uuid(tmp_path: Path) -> None:
    content = _content(tmp_path)
    approval = {
        "decision": "approved",
        "approver": {"user_id": "local-user-7", "display_name": "Engineer"},
        "decided_at": "2026-11-30T09:00:00Z",
        "content_sha256": ec.spec_digest(content),
        "reason": "x",
    }
    with pytest.raises(ec.ErpContractError, match="idp_subject_uuid"):
        ec.packaging_spec_release(content, approval=approval, released_at="2026-11-30T09:00:00Z")
    with pytest.raises(ec.ErpContractError, match="quantity_must_be_positive"):
        ec.packaging_bom_proposal(
            parent={"id": "x", "code": "y"},
            basis_pcs=1,
            lines=[("material", {"id": "x", "code": "y"}, 0, "pcs")],
            source_revision_id="r",
        )
