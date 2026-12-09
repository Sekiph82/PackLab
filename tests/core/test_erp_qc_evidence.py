"""PL-0520 QC results and PL-0521 revision evidence against ERP contract 1.3.0.

All values are SYNTHETIC. The ERP side is a mocked HTTP transport that follows the ERP handler
read from fmcg-erp-system 6b0dff2d (backend/app/services/ecosystem_commands.py): 409-type
refusals come back as a stored ``rejected`` command_result with code version_conflict, 422-type
ones with validation_failed; the detail text names the refusal.
"""

from __future__ import annotations

import copy
import hashlib
import io
import json
from decimal import Decimal
from typing import Any

import pytest
from tests.core.test_erp_contract import COMPANY, ENGINEER, V1, _valid

from packlab_core import erp_contract as ec
from packlab_core.erp_client import (
    COMMANDS_PATH,
    ErpClient,
    ErpCommandRejected,
    ErpRequestError,
)

RELEASE = json.loads((V1 / "fixtures/valid/packaging_spec_release.json").read_text("utf-8"))
NOW = "2026-12-04T08:30:00Z"
INTENT = "5f0c7a52-3d1e-4b7a-9a0e-6c2f4b1d8e31"


def _plan() -> ec.InspectionPlan:
    return ec.inspection_plan(RELEASE)


def _reading(value: str = "210.2", **kw: Any) -> ec.QcMeasurement:
    values: dict[str, Any] = {
        "name": "overall_height",
        "value": value,
        "scale_state": "metric_unverified",
        "instrument_ref": "SYNTHETIC-CALIPER",
    }
    values.update(kw)
    return ec.QcMeasurement(**values)


def _qc(inspection: str = "packlab-qc:synthetic-01", value: str = "210.2") -> dict[str, Any]:
    return ec.qc_result_payload(
        _plan(),
        [_reading(value)],
        inspection_id=inspection,
        inspected_at=NOW,
        synthetic=True,
        sample_size=5,
    )


def _cmd(payload: dict[str, Any], kind: str = "packaging_spec.qc_result", **kw: Any) -> dict:
    values: dict[str, Any] = {
        "intent_id": INTENT,
        "command_type": kind,
        "company_id": COMPANY,
        "issued_by": ENGINEER,
        "issued_at": NOW,
        "payload": payload,
    }
    values.update(kw)
    return ec.command(**values)


def _evidence(**kw: Any) -> dict[str, Any]:
    values: dict[str, Any] = {
        "source_event_id": "packlab-event:synthetic-1",
        "event": "approved",
        "revision_id": "packaging-asset:" + "a" * 64,
        "actor": ENGINEER,
        "occurred_at": NOW,
        "content_sha256": RELEASE["content_sha256"],
        "reason": "synthetic test event",
        "release_id": RELEASE["release_id"],
    }
    values.update(kw)
    return ec.revision_evidence_payload(**values)


# --- contract 1.3.0 defs (still in the current pin, see test_gs1_placement) -----------------


def test_pinned_contract_keeps_the_1_3_0_defs() -> None:
    release = json.loads((V1.parent / "RELEASE.json").read_text("utf-8"))
    assert {"version": "1.3.0", "released_at": "2026-12-04", "erp_commit": "6b0dff2d",
            "content_sha256": "683ff8641514866e5267cd0c96d90e1c7f3657f06f07dafda56eea1987ab48a5",
            } in release["previous"]  # fmt: skip
    schema = json.loads((V1 / "povu-contract.schema.json").read_text("utf-8"))
    assert {"packaging_qc_result_payload", "packaging_revision_evidence_payload"} <= set(
        schema["$defs"]
    )
    types = schema["$defs"]["command"]["properties"]["type"]["enum"]
    assert {"packaging_spec.qc_result", "packaging_spec.revision_evidence"} <= set(types)


# --- PL-0520 inspection plan and QC payload -----------------------------------------------


def test_inspection_plan_takes_toleranced_dimensions_of_an_approved_release() -> None:
    plan = _plan()
    assert plan.release_id == RELEASE["release_id"]
    assert plan.content_sha256 == RELEASE["content_sha256"]
    # neck_finish_diameter has no tolerance in the golden release: it cannot be judged
    assert [d.name for d in plan.dimensions] == ["overall_height"]
    height = plan.dimension("overall_height")
    assert (height.lower, height.upper) == (Decimal("209.5"), Decimal("210.5"))
    with pytest.raises(ec.ErpContractError, match="no_tolerance: neck_finish_diameter"):
        ec.inspection_plan(RELEASE, critical=["neck_finish_diameter"])


@pytest.mark.parametrize(
    "change",
    [
        lambda r: r["approval"].update(decision="rejected"),
        lambda r: r["approval"].update(content_sha256="0" * 64),
        lambda r: r.update(content_sha256="0" * 64),  # only the release's own digest is wrong
        lambda r: r["dimensions"][0]["nominal"].update(value="211"),  # content no longer digested
    ],
)
def test_inspection_plan_refuses_an_unapproved_or_altered_release(change: Any) -> None:
    release = copy.deepcopy(RELEASE)
    change(release)
    with pytest.raises(ec.ErpContractError, match="needs_an_approved_release"):
        ec.inspection_plan(release)


def test_inspection_plan_refuses_the_erp_stored_body_with_a_contract_error() -> None:
    """The ERP stores artifacts as bare digest strings and no approval block: the plan comes
    from PackLab's own approved release, and the ERP copy is refused, not a TypeError."""
    stored = {k: v for k, v in RELEASE.items() if k != "approval"}
    stored["artifacts"] = [a["content_sha256"] for a in RELEASE["artifacts"]]
    with pytest.raises(ec.ErpContractError, match="needs_packlab_approved_release"):
        ec.inspection_plan(stored)
    with pytest.raises(ec.ErpContractError, match="artifacts_must_be_artifact_objects"):
        ec.inspection_plan({**stored, "approval": RELEASE["approval"]})


@pytest.mark.parametrize("size", [0, -1, True, "5", 2.0])
def test_qc_payload_refuses_a_sample_size_that_is_not_a_positive_count(size: Any) -> None:
    with pytest.raises(ec.ErpContractError, match="sample_size_must_be_a_positive_count"):
        ec.qc_result_payload(
            _plan(), [_reading()], inspection_id="i", inspected_at=NOW, synthetic=True,
            sample_size=size,
        )  # fmt: skip


def test_qc_payload_refuses_empty_measurements() -> None:
    with pytest.raises(ec.ErpContractError, match="measurements_required"):
        ec.qc_result_payload(_plan(), [], inspection_id="i", inspected_at=NOW, synthetic=True)


def test_qc_payload_validates_and_carries_no_verdict() -> None:
    payload = _qc()
    assert _valid("packaging_qc_result_payload", payload)
    assert payload["notes"] == ec.SYNTHETIC_NOTE
    flat = json.dumps(payload)
    for word in ("verdict", "pass", "fail", "result"):
        assert f'"{word}"' not in flat
    # what the ERP would refuse: a verdict at either level (ERP invalid fixtures)
    assert not _valid("packaging_qc_result_payload", {**payload, "verdict": "pass"})
    bad = copy.deepcopy(payload)
    bad["measurements"][0]["result"] = "pass"
    assert not _valid("packaging_qc_result_payload", bad)
    command = _cmd(payload)
    assert _valid("command", command) and command["company_id"] == COMPANY


@pytest.mark.parametrize(
    ("reading", "code"),
    [
        ({"name": "base_width"}, "unknown_dimension"),
        ({"unit": "cm"}, "unit_differs"),
        ({"scale_state": "guessed"}, "scale_state_invalid"),
        ({"scale_state": "metric_verified", "calibration_ref": "CAL-X"}, "real_calibration"),
    ],
)
def test_qc_payload_refuses_dishonest_or_unplanned_readings(reading: dict, code: str) -> None:
    with pytest.raises(ec.ErpContractError, match=code):
        ec.qc_result_payload(
            _plan(), [_reading(**reading)], inspection_id="i", inspected_at=NOW, synthetic=True
        )


def test_metric_verified_needs_a_calibration_reference_even_when_real() -> None:
    with pytest.raises(ec.ErpContractError, match="real_calibration"):
        ec.qc_result_payload(
            _plan(),
            [_reading(scale_state="metric_verified")],
            inspection_id="i",
            inspected_at=NOW,
            synthetic=False,
        )


# --- PL-0521 revision evidence ------------------------------------------------------------


def test_revision_evidence_validates_and_is_never_an_approval() -> None:
    payload = _evidence()
    assert _valid("packaging_revision_evidence_payload", payload)
    command = _cmd(payload, "packaging_spec.revision_evidence")
    assert _valid("command", command) and "target" not in command
    # it is not an approval_evidence, and no release can be bound to it as its approval
    assert not _valid("approval_evidence", payload)
    content = {k: v for k, v in RELEASE.items() if k not in ec.SPEC_DIGEST_EXCLUDED}
    with pytest.raises(ec.ErpContractError, match="approval_not_bound"):
        ec.packaging_spec_release(content, approval=payload, released_at=NOW)


@pytest.mark.parametrize(
    ("kw", "code"),
    [
        ({"event": "erp_approved"}, "revision_event_unknown"),
        ({"actor": {"user_id": "local-7", "display_name": "x"}}, "idp_subject_uuid"),
        ({"content_sha256": "abc"}, "content_sha256_invalid"),
    ],
)
def test_revision_evidence_refuses_bad_input(kw: dict, code: str) -> None:
    with pytest.raises(ec.ErpContractError, match=code):
        _evidence(**kw)


# --- idempotency ----------------------------------------------------------------------------


def test_a_retry_reuses_the_key_and_the_payload() -> None:
    first = _cmd(_qc())
    retry = _cmd(_qc(), issued_at="2026-12-04T09:00:00Z")
    assert first["idempotency_key"] == retry["idempotency_key"]
    assert first["payload"] == retry["payload"]
    assert ec.canonical_sha256(first["payload"]) == ec.canonical_sha256(retry["payload"])


# --- client wiring against a mocked transport -----------------------------------------------


class _Response(io.BytesIO):
    def __init__(self, status: int, body: object) -> None:
        super().__init__(json.dumps(body).encode())
        self.status = status


class FakeErp:
    """Mimics ERP 6b0dff2d POST /api/v1/sync/commands for the two 1.3.0 commands."""

    def __init__(self, rights: bool = True) -> None:
        self.rights = rights
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.keys: dict[str, tuple[str, dict[str, Any]]] = {}
        self.inspections: dict[str, str] = {}
        self.audit: list[dict[str, Any]] = []

    def __call__(self, request: Any, timeout: float) -> _Response:
        doc = json.loads(request.data)
        self.calls.append((request.full_url, doc))
        digest = ec.canonical_sha256({k: v for k, v in doc.items() if k != "issued_at"})
        key = doc["idempotency_key"]
        if key in self.keys:
            if self.keys[key][0] != digest:
                return _Response(409, {"code": "idempotency_conflict", "detail": "key reused"})
            return _Response(200, self.keys[key][1])
        if not _valid("command", doc):
            return _Response(422, {"code": "validation_failed", "detail": "not a command"})
        result: dict[str, Any] = {"command_id": doc["command_id"]}
        try:
            result.update(self._apply(doc))
        except _Refused as refusal:
            code = "version_conflict" if refusal.status == 409 else "validation_failed"
            if refusal.status == 403:
                code = "forbidden"
            result.update(status="rejected", error={"code": code, "detail": refusal.detail})
        self.keys[key] = (digest, result)
        return _Response(200, result)

    def _apply(self, doc: dict[str, Any]) -> dict[str, Any]:
        if not self.rights:
            raise _Refused(403, "The issuing person lacks the ERP right quality.create.")
        p = doc["payload"]
        if doc["type"] == "packaging_spec.revision_evidence":
            if not _valid("packaging_revision_evidence_payload", p):
                raise _Refused(422, "The packaging payload does not match the contract.")
            self.audit.append({"event_type": "ECOSYSTEM_SOURCE_EVIDENCE", **p})
            return {"status": "applied"}
        if not _valid("packaging_qc_result_payload", p):
            raise _Refused(422, "The packaging payload does not match the contract.")
        if p["content_sha256"] != RELEASE["content_sha256"]:
            raise _Refused(
                409, "The QC result names another content digest than the released specification."
            )
        names = {d["name"] for d in RELEASE["dimensions"]}
        if any(m["name"] not in names for m in p["measurements"]):
            raise _Refused(
                422, "A QC measurement names a dimension the released specification does not have."
            )
        body = ec.canonical_sha256(p)
        if self.inspections.setdefault(p["inspection_id"], body) != body:
            raise _Refused(409, "This inspection id was already recorded with different content.")
        record = "00000000-0000-4000-8000-" + hashlib.sha256(body.encode()).hexdigest()[:12]
        return {"status": "applied", "entity": "packaging_qc_result", "record_id": record}


class _Refused(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status, self.detail = status, detail


def _client(erp: FakeErp) -> ErpClient:
    return ErpClient("https://erp.example", lambda: "synthetic-token", opener=erp)


def test_client_sends_qc_result_and_a_retry_is_replayed_once() -> None:
    erp = FakeErp()
    command = _cmd(_qc())
    first = _client(erp).send_qc_result(command)
    again = _client(erp).send_qc_result({**command, "issued_at": "2026-12-04T09:00:00Z"})
    assert first["status"] == "applied" and first["entity"] == "packaging_qc_result"
    assert again == first and len(erp.inspections) == 1
    url, sent = erp.calls[0]
    assert url == "https://erp.example" + COMMANDS_PATH
    assert sent["type"] == "packaging_spec.qc_result" and "verdict" not in json.dumps(sent)
    with pytest.raises(ec.ErpContractError, match="command_type_must_be"):
        _client(erp).send_qc_result(_cmd(_evidence(), "packaging_spec.revision_evidence"))


@pytest.mark.parametrize(
    ("payload", "code", "status", "reason"),
    [
        ({"content_sha256": "0" * 64}, "version_conflict", 409, "digest_mismatch"),
        ({"inspection_id": "packlab-qc:synthetic-01"}, "version_conflict", 409, "inspection_conflict"),
        ({"measurements": [{"name": "base_width", "value": "1", "unit": "mm",
                            "scale_state": "relative"}]}, "validation_failed", 422,
         "unknown_dimension"),
    ],
)  # fmt: skip
def test_qc_refusals_map_to_stable_codes(
    payload: dict, code: str, status: int, reason: str
) -> None:
    erp = FakeErp()
    client = _client(erp)
    client.send_qc_result(_cmd(_qc("packlab-qc:synthetic-01", "210.2")))
    other = {**_qc("packlab-qc:synthetic-02", "210.4"), **payload}
    if reason == "inspection_conflict":
        other = _qc("packlab-qc:synthetic-01", "210.4")  # same inspection, other content
    with pytest.raises(ErpCommandRejected) as caught:
        client.send_qc_result(_cmd(other, intent_id="5f0c7a52-3d1e-4b7a-9a0e-6c2f4b1d8e32"))
    assert (caught.value.code, caught.value.status, caught.value.reason) == (code, status, reason)
    assert caught.value.retryable is False and caught.value.result["status"] == "rejected"


@pytest.mark.parametrize(
    ("code", "detail"),
    [  # ERP 6b0dff2d backend/app/services/packaging_import.py refusals
        ("version_conflict", "This release id was already imported with different content."),
        ("validation_failed", "Every designed dimension needs a metric_verified measurement"
         " with a calibration reference."),
    ],
)  # fmt: skip
def test_non_qc_refusal_texts_get_no_qc_reason(code: str, detail: str) -> None:
    result = {"status": "rejected", "error": {"code": code, "detail": detail}}
    assert ec.command_refusal(result) == (code, code)


def test_a_result_for_another_command_is_refused() -> None:
    def opener(request: Any, timeout: float) -> _Response:
        return _Response(200, {"command_id": "00000000-0000-4000-8000-000000000999",
                               "status": "applied"})  # fmt: skip

    client = ErpClient("https://erp.example", lambda: "synthetic-token", opener=opener)
    with pytest.raises(ErpRequestError) as caught:
        client.send_qc_result(_cmd(_qc()))
    assert caught.value.code == "command_result_invalid"


def test_missing_quality_create_is_forbidden_and_a_reused_key_conflicts() -> None:
    erp = FakeErp(rights=False)
    with pytest.raises(ErpCommandRejected) as caught:
        _client(erp).send_revision_evidence(_cmd(_evidence(), "packaging_spec.revision_evidence"))
    assert (caught.value.code, caught.value.status) == ("forbidden", 403)
    assert "quality.create" in caught.value.detail
    with pytest.raises(ErpRequestError) as conflict:  # same intent, other payload
        _client(erp).send_qc_result(_cmd(_qc()))
    assert (conflict.value.status, conflict.value.code) == (409, "idempotency_conflict")


def test_revision_evidence_is_logged_not_approved() -> None:
    erp = FakeErp()
    result = _client(erp).send_revision_evidence(
        _cmd(_evidence(), "packaging_spec.revision_evidence")
    )
    assert result == {"command_id": INTENT, "status": "applied"}  # no record, no approval
    assert erp.audit[0]["event_type"] == "ECOSYSTEM_SOURCE_EVIDENCE"
    assert erp.audit[0]["release_id"] == RELEASE["release_id"]


def test_import_release_through_commands_must_be_wrapped() -> None:
    """ERP 6b0dff2d: packaging_spec.import_release via /commands needs {"release": ...}.
    PackLab imports through POST packaging-releases (erp_publisher); this guards the other path."""
    erp = FakeErp()
    bare = _cmd(RELEASE, "packaging_spec.import_release")
    assert not _valid("packaging_spec_import_release_payload", bare["payload"])
    with pytest.raises(ec.ErpContractError, match="release_wrapper"):
        _client(erp).submit_command(bare)
    assert erp.calls == []
    wrapped = ec.spec_import_command(RELEASE, intent_id=INTENT, issued_by=ENGINEER, issued_at=NOW)
    assert _valid("packaging_spec_import_release_payload", wrapped["payload"])
