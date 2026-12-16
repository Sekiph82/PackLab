"""ERP contract 1.7.0/1.8.0 additions PackLab uses (ERP 4ce46fc7, 846fba0c). All SYNTHETIC.

* a packaging BOM line names its approved spec revision in ``source_ref``;
* a BOM proposal no approver could approve is rejected at once with its code (1.8.0);
* lot / stock_balance carry the QC status; ERP's 3D viewer takes plain GLBs only.
"""

from __future__ import annotations

import io
import json
import struct
from pathlib import Path
from typing import Any

import pytest
from tests.core.test_erp_contract import COMPANY, ENGINEER, REPO, _valid

from packlab_core import erp_client
from packlab_core import erp_contract as ec
from packlab_core.erp_client import ErpClient, ErpCommandRejected, ErpRequestError

BOTTLE = {"id": "00000000-0000-4000-8000-000000000021", "code": "BTL-1L"}
LABEL = {"id": "00000000-0000-4000-8000-000000000023", "code": "LBL-PP"}
PARENT = {"id": "00000000-0000-4000-8000-000000000020", "code": "SKU-1L-OVAL"}
REVISION = "packaging-asset:" + "b" * 64


def _schema() -> dict[str, Any]:
    root = ec.contract_root(REPO)
    return json.loads((root / "v1" / "povu-contract.schema.json").read_text("utf-8"))["$defs"]


def test_a_packaging_line_names_its_approved_spec_revision() -> None:
    payload = ec.packaging_bom_proposal(
        parent=PARENT,
        basis_pcs=1,
        lines=[("packaging_item", BOTTLE, 1, "pcs", REVISION), ("material", LABEL, 0.002, "m2")],
        source_revision_id=REVISION,
    )
    assert _valid("bom_propose_draft_payload", payload)
    assert payload["lines"][0]["source_ref"] == REVISION
    assert "source_ref" not in payload["lines"][1]  # ERP links only packaging items to a spec
    with pytest.raises(ec.ErpContractError, match="only_for_packaging_items"):
        ec.packaging_bom_proposal(
            parent=PARENT,
            basis_pcs=1,
            lines=[("material", LABEL, 1, "m2", REVISION)],
            source_revision_id=REVISION,
        )
    with pytest.raises(ec.ErpContractError, match="spec_revision_invalid"):
        ec.packaging_bom_proposal(
            parent=PARENT,
            basis_pcs=1,
            lines=[("packaging_item", BOTTLE, 1, "pcs", "x" * 201)],
            source_revision_id=REVISION,
        )


class _Response(io.BytesIO):
    def __init__(self, status: int, body: object) -> None:
        super().__init__(json.dumps(body).encode())
        self.status = status


def _command() -> dict[str, Any]:
    payload = ec.packaging_bom_proposal(
        parent=PARENT,
        basis_pcs=1,
        lines=[("packaging_item", BOTTLE, 1, "pcs", REVISION)],
        source_revision_id=REVISION,
    )
    return ec.command(
        intent_id="5f0c7a52-3d1e-4b7a-9a0e-6c2f4b1d8e32",
        command_type="bom.propose_draft",
        company_id=COMPANY,
        issued_by=ENGINEER,
        issued_at="2026-12-16T09:00:00Z",
        payload=payload,
    )


def _client(answer: tuple[int, object]) -> tuple[ErpClient, list[dict[str, Any]]]:
    sent: list[dict[str, Any]] = []

    def opener(request: Any, timeout: float) -> _Response:
        sent.append(json.loads(request.data))
        return _Response(*answer)

    return ErpClient("https://erp.example", lambda: "synthetic-token", opener=opener), sent


def test_a_bom_proposal_waits_for_a_person_in_erp() -> None:
    command = _command()
    assert _valid("command", command)
    client, sent = _client(
        (200, {"command_id": command["command_id"], "status": "pending_approval"})
    )
    assert client.propose_bom(command)["status"] == "pending_approval"
    assert sent[0]["payload"]["lines"][0]["source_ref"] == REVISION
    with pytest.raises(ec.ErpContractError, match="command_type_must_be"):
        client.propose_bom({**command, "type": "packaging_spec.qc_result"})


def test_what_packlab_sees_of_an_approved_or_refused_proposal() -> None:
    """After a person decides, a replay of the same command reads the stored result: applied
    with the draft BOM id, or rejected (forbidden) by the reviewer."""
    command = _command()
    applied = {
        "command_id": command["command_id"],
        "status": "applied",
        "entity": "bom",
        "record_id": "00000000-0000-4000-8000-0000000000b1",
    }
    client, _ = _client((200, applied))
    assert client.propose_bom(command)["record_id"] == applied["record_id"]
    rejected = {
        "command_id": command["command_id"],
        "status": "rejected",
        "error": {"code": "forbidden", "detail": "SYNTHETIC reviewer refusal", "retryable": False},
    }
    with pytest.raises(ErpCommandRejected) as caught:
        _client((200, rejected))[0].propose_bom(command)
    assert caught.value.code == "forbidden" and not caught.value.retryable
    stale = {"code": "version_conflict", "detail": "SYNTHETIC stale", "retryable": False}
    with pytest.raises(ErpRequestError) as early:  # the commands endpoint's error envelope
        _client((409, stale))[0].propose_bom(command)
    assert (early.value.status, early.value.code) == (409, "version_conflict")


@pytest.mark.parametrize(
    "code", ["packaging_spec_not_approved", "validation_failed", "not_found", "unit_mismatch"]
)
def test_a_proposal_no_approver_could_approve_is_rejected_at_once(code: str) -> None:
    """1.8.0: ERP 846fba0c runs the approver's checks on arrival and stores a rejected result."""
    command = _command()
    rejected = {
        "command_id": command["command_id"],
        "status": "rejected",
        "error": {  # ERP 846fba0c's shape: message twice, the command id as correlation id
            "error": "SYNTHETIC refusal",
            "code": code,
            "detail": "SYNTHETIC refusal",
            "retryable": False,
            "correlation_id": command["command_id"],
        },
    }
    assert _valid("command_result", rejected)
    with pytest.raises(ErpCommandRejected) as caught:
        _client((200, rejected))[0].propose_bom(command)
    error = caught.value
    assert (error.code, error.retryable, error.status) == (code, False, 422)
    assert error.detail == "SYNTHETIC refusal" and error.correlation_id == command["command_id"]


def test_a_waiting_proposal_is_read_again_by_replay() -> None:
    """Pending first; the same command later returns the stored rejection (checks failed when a
    person tried to approve)."""
    command = _command()
    answers = [
        {"command_id": command["command_id"], "status": "pending_approval"},
        {
            "command_id": command["command_id"],
            "status": "rejected",
            "error": {
                "error": "spec no longer approved",
                "code": "packaging_spec_not_approved",
                "detail": "spec no longer approved",
                "retryable": False,
                "correlation_id": command["command_id"],
            },
        },
    ]
    sent: list[bytes] = []

    def opener(request: Any, timeout: float) -> _Response:
        sent.append(request.data)
        return _Response(200, answers.pop(0))

    client = ErpClient("https://erp.example", lambda: "synthetic-token", opener=opener)
    assert client.propose_bom(command)["status"] == "pending_approval"
    with pytest.raises(ErpCommandRejected) as caught:
        client.propose_bom(command)
    assert caught.value.code == "packaging_spec_not_approved"
    assert sent[0] == sent[1]  # the very same command: ERP keys it by its idempotency key


def test_contract_1_7_0_additions_packlab_reads() -> None:
    defs = _schema()
    codes = defs["error"]["properties"]["code"]["enum"]
    assert {"unit_mismatch", "packaging_spec_not_approved"} <= set(codes)  # 1.7.0, 1.8.0
    assert "source_ref" in defs["bom_line_proposal"]["properties"]
    text = defs["entity"]["description"]
    for field in ("retest_date", "retest_overdue", "qc_status"):
        assert field in text, field
    # earlier payloads stay valid: the old fixtures are still in the pinned tree
    fixtures = ec.contract_root(REPO) / "v1" / "fixtures" / "valid"
    for name in ("bom_propose_draft_payload", "packaging_spec_release", "command"):
        doc = json.loads((fixtures / f"{name}.json").read_text("utf-8"))
        assert _valid(doc.get("$def", name), doc.get("document", doc))


def _glb(document: Any, path: Path, bom: bool = False) -> Path:
    body = (b"\xef\xbb\xbf" if bom else b"") + json.dumps(document).encode()
    body += b" " * (-len(body) % 4)
    data = struct.pack("<4sII", b"glTF", 2, 12 + 8 + len(body))
    data += struct.pack("<I4s", len(body), b"JSON") + body
    path.write_bytes(data)
    return path


def test_only_plain_glbs_go_to_the_erp_viewer(tmp_path: Path) -> None:
    plain = _glb({"asset": {"version": "2.0"}, "buffers": [{"byteLength": 0}]}, tmp_path / "a.glb")
    assert erp_client.glb_view_problems(plain) == []
    draco = _glb(
        {"asset": {"version": "2.0"}, "extensionsUsed": ["KHR_draco_mesh_compression"]},
        tmp_path / "b.glb",
    )
    assert erp_client.glb_view_problems(draco) == ["extension:KHR_draco_mesh_compression"]
    external = _glb(
        {"asset": {"version": "2.0"}, "buffers": [{"uri": "mesh.bin", "byteLength": 4}]},
        tmp_path / "c.glb",
    )
    assert erp_client.glb_view_problems(external) == ["external_buffer"]
    (tmp_path / "d.glb").write_bytes(b"not a glb at all, just text")
    assert erp_client.glb_view_problems(tmp_path / "d.glb") == ["not_a_glb"]
    inline = _glb(  # a data: URI stays inside the file: ERP shows it
        {"asset": {"version": "2.0"}, "images": [{"uri": "data:image/png;base64,AAAA"}]},
        tmp_path / "e.glb",
    )
    assert erp_client.glb_view_problems(inline) == []
    bom = _glb({"asset": {"version": "2.0"}}, tmp_path / "f.glb", bom=True)
    assert erp_client.glb_view_problems(bom) == []  # the browser's decoder drops the BOM
    padded = tmp_path / "g.glb"
    padded.write_bytes(plain.read_bytes() + b"\0\0\0\0")  # header length != file size
    assert erp_client.glb_view_problems(padded) == ["not_a_glb"]
    for odd in ({"extensionsUsed": [{}], "buffers": 5}, {"images": [None, 3]}, [1, 2]):
        odd_path = _glb(odd, tmp_path / "h.glb")
        assert erp_client.glb_view_problems(odd_path) in ([], ["not_a_glb"])  # never crashes
    client = ErpClient("https://erp.example", lambda: "t", opener=lambda *a, **k: None)
    with pytest.raises(ec.ErpContractError, match="glb_not_viewable_in_erp"):
        client.upload_artifact(draco, "model/gltf-binary", "model_3d")


def test_packlab_glb_exports_are_plain(tmp_path: Path) -> None:
    from tests.core.test_cad_mesh_export import _export_inputs

    from packlab_core.cad_mesh_export import export_design_model_obj_glb

    model, representation, preview = _export_inputs()
    export_design_model_obj_glb(
        model, representation, preview, tmp_path / "mesh.obj", tmp_path / "mesh.glb"
    )
    assert erp_client.glb_view_problems(tmp_path / "mesh.glb") == []
