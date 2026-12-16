"""ERP contract 1.7.0 additions PackLab uses (ERP 4ce46fc7, M60). All values are SYNTHETIC.

* a packaging BOM line names its approved spec revision in ``source_ref``;
* ``unit_mismatch`` and ``packaging_spec_not_approved`` refusals reach the caller by code;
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


@pytest.mark.parametrize("code", ["packaging_spec_not_approved", "unit_mismatch"])
def test_refusals_keep_their_code(code: str) -> None:
    command = _command()
    rejected = {
        "command_id": command["command_id"],
        "status": "rejected",
        "error": {"code": code, "detail": "SYNTHETIC refusal", "retryable": False},
    }
    with pytest.raises(ErpCommandRejected) as caught:
        _client((200, rejected))[0].propose_bom(command)
    assert caught.value.code == code and not caught.value.retryable
    # the same refusal before acceptance (HTTP 422, ERP's detail object)
    client, _ = _client((422, {"detail": {"code": code, "message": "SYNTHETIC"}}))
    with pytest.raises(ErpRequestError) as early:
        client.propose_bom(command)
    assert (early.value.status, early.value.code, early.value.retryable) == (422, code, False)


def test_contract_1_7_0_additions_packlab_reads() -> None:
    defs = _schema()
    assert "unit_mismatch" in defs["error"]["properties"]["code"]["enum"]
    assert "source_ref" in defs["bom_line_proposal"]["properties"]
    text = defs["entity"]["description"]
    for field in ("retest_date", "retest_overdue", "qc_status"):
        assert field in text, field
    # 1.6.x payloads stay valid: the old fixtures are still in the 1.7.0 tree
    fixtures = ec.contract_root(REPO) / "v1" / "fixtures" / "valid"
    for name in ("bom_propose_draft_payload", "packaging_spec_release", "command"):
        doc = json.loads((fixtures / f"{name}.json").read_text("utf-8"))
        assert _valid(doc.get("$def", name), doc.get("document", doc))


def _glb(document: dict[str, Any], path: Path) -> Path:
    body = json.dumps(document).encode()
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
