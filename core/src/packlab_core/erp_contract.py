"""PackLab side of the ERP-owned POVU ecosystem contract (PL-0507).

The contract is ERP's (``Sekiph82/fmcg-erp-system`` ``contracts/``); PackLab pins one released
version by its content hash and vendors that exact tree under ``contracts/erp/`` so nothing is
downloaded at run time. This module only builds and checks messages; transport and identity
(ERP gate E3) come later. ERP stays the writer of ERP data: PackLab sends commands and
packaging specification releases, and follows ERP's change feed.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import uuid
from collections.abc import Iterable, Mapping
from dataclasses import dataclass, field
from decimal import Decimal
from pathlib import Path, PurePosixPath
from typing import Any

CONTRACT_NAME = "povu-ecosystem"
CONTRACT_VERSION = "1.9.0"
CONTRACT_CONTENT_SHA256 = "fd73d513f68b925dd533623c065f9acdcfac1b20d10278b1b204f69a4ed1871e"
CONTRACT_SOURCE = "Sekiph82/fmcg-erp-system contracts/ (release 1.9.0 at 239b4985)"
CONTRACT_DIRNAME = f"{CONTRACT_NAME}-{CONTRACT_VERSION}"

UNITS = frozenset(
    {"g", "kg", "t", "mg", "mL", "L", "m3", "mm", "cm", "m", "m2", "pcs", "%", "g/m2", "kN/m", "N"}
)
# Packaging Library family (packlab_core.packaging_asset.PackagingFamily) -> contract family.
# UNKNOWN is refused. Jerrycans, closures, triggers and pumps are stored as OTHER in the library
# today (see the PL-0507 conflict review).
FAMILY_MAP = {
    "BOTTLE": "bottle",
    "JAR": "jar",
    "TUBE": "tube",
    "POUCH": "pouch",
    "CAN": "can",
    "CARTON": "carton",
    "JERRYCAN": "jerrycan",  # not a library family yet; ready for when it is
    "OTHER": "other",
}
# 1.2.0: the digest covers the whole release except these, with artifacts replaced by the
# sorted list of their content_sha256 (reproduced from ERP's golden fixtures in the tests).
SPEC_DIGEST_EXCLUDED = ("release_id", "released_at", "approval", "content_sha256")
_DIMENSION_NAME = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
_DECIMAL = re.compile(r"^-?(0|[1-9][0-9]*)(\.[0-9]+)?$")


class ErpContractError(ValueError):
    pass


class FeedGap(ErpContractError):
    """Events are missing between the applied sequence and the page: re-read from the cursor."""


class CursorExpired(ErpContractError):
    """ERP no longer serves this cursor: load a snapshot, then follow from its resume cursor."""


def contract_root(repo_root: Path) -> Path:
    return Path(repo_root) / "contracts" / "erp" / CONTRACT_DIRNAME


def release_hash(tree: Path) -> str:
    """ERP's release hash: per file ``<rel path>\\n<sha256 of bytes, CRLF->LF>\\n``, sorted."""
    digest = hashlib.sha256()
    files = {p.relative_to(tree).as_posix(): p for p in Path(tree).rglob("*") if p.is_file()}
    for rel, path in sorted(files.items(), key=lambda item: PurePosixPath(item[0])):
        body = hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()
        digest.update(f"{rel}\n{body}\n".encode())
    return digest.hexdigest()


def verify_vendored_contract(repo_root: Path) -> None:
    root = contract_root(repo_root)
    release = json.loads((root / "RELEASE.json").read_text(encoding="utf-8"))
    actual = release_hash(root / "v1")
    if (
        release.get("contract") != CONTRACT_NAME
        or release.get("version") != CONTRACT_VERSION
        or release.get("content_sha256") != CONTRACT_CONTENT_SHA256
        or actual != CONTRACT_CONTENT_SHA256
    ):
        raise ErpContractError(f"vendored_contract_mismatch: files {actual}")


def canonical_sha256(value: object) -> str:
    """Contract digest: canonical JSON (sorted keys, no whitespace, UTF-8)."""
    text = json.dumps(
        value, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False
    )
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def decimal_text(value: float | int | str | Decimal) -> str:
    """PackLab numbers on the wire as contract decimals (no exponent, no trailing zeros)."""
    if isinstance(value, bool):
        raise ErpContractError("decimal_must_be_a_number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ErpContractError("decimal_must_be_finite")
    if isinstance(value, str) and not _DECIMAL.fullmatch(value):
        raise ErpContractError("decimal_text_not_canonical")
    try:
        number = value if isinstance(value, Decimal) else Decimal(str(value))
    except ArithmeticError as exc:
        raise ErpContractError("decimal_invalid") from exc
    if not number.is_finite():
        raise ErpContractError("decimal_must_be_finite")
    text = format(number, "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    if text in ("-0", ""):
        text = "0"
    return text


def quantity(value: float | int | str | Decimal, unit: str) -> dict[str, str]:
    if unit not in UNITS:
        raise ErpContractError(f"unit_not_in_contract: {unit}")
    return {"value": decimal_text(value), "unit": unit}


@dataclass(frozen=True, slots=True)
class SpecDimension:
    """One dimension of a packaging specification with the evidence behind it."""

    name: str
    nominal_mm: float
    provenance: str  # measured | supplier_fact | designed | estimate | unknown
    scale_state: str  # metric_verified | metric_unverified | relative | not_applicable
    tolerance_minus_mm: float | None = None
    tolerance_plus_mm: float | None = None
    calibration_ref: str | None = None
    standard_uncertainty_mm: float | None = None
    measured_at: str | None = None

    def __post_init__(self) -> None:
        if not _DIMENSION_NAME.fullmatch(self.name):
            raise ErpContractError(f"dimension_name_invalid: {self.name}")
        numbers = (
            self.nominal_mm,
            self.tolerance_minus_mm,
            self.tolerance_plus_mm,
            self.standard_uncertainty_mm,
        )
        if any(
            v is not None and (isinstance(v, bool) or not isinstance(v, (int, float)))
            for v in numbers
        ):
            raise ErpContractError(f"dimension_values_must_be_numbers: {self.name}")
        if not (math.isfinite(self.nominal_mm) and self.nominal_mm > 0):
            raise ErpContractError(f"dimension_nominal_must_be_positive: {self.name}")
        for value in (
            self.tolerance_minus_mm,
            self.tolerance_plus_mm,
            self.standard_uncertainty_mm,
        ):
            if value is not None and not (math.isfinite(value) and value >= 0):
                raise ErpContractError(f"dimension_tolerance_must_not_be_negative: {self.name}")

    def releasable(self) -> bool:
        if self.provenance == "measured":
            return self.scale_state == "metric_verified"
        if self.provenance == "supplier_fact":
            return self.scale_state in ("metric_verified", "not_applicable")
        if self.provenance == "designed":  # CAD/dieline nominal: needs design tolerances
            return (
                self.scale_state == "not_applicable"
                and self.tolerance_minus_mm is not None
                and self.tolerance_plus_mm is not None
            )
        return False

    def as_contract(self) -> dict[str, Any]:
        out: dict[str, Any] = {"name": self.name, "nominal": quantity(self.nominal_mm, "mm")}
        if self.tolerance_minus_mm is not None:
            out["tolerance_minus"] = quantity(self.tolerance_minus_mm, "mm")
        if self.tolerance_plus_mm is not None:
            out["tolerance_plus"] = quantity(self.tolerance_plus_mm, "mm")
        evidence: dict[str, Any] = {"provenance": self.provenance, "scale_state": self.scale_state}
        if self.calibration_ref:
            evidence["calibration_ref"] = self.calibration_ref
        if self.standard_uncertainty_mm is not None:
            evidence["standard_uncertainty"] = quantity(self.standard_uncertainty_mm, "mm")
        if self.measured_at:
            evidence["measured_at"] = self.measured_at
        out["evidence"] = evidence
        return out


def spec_content(
    *,
    company_id: str,
    packaging_item: Mapping[str, str],
    asset_id: str,
    revision_id: str,
    packlab_family: str,
    dimensions: Iterable[SpecDimension],
    artifacts: Iterable[Mapping[str, Any]] = (),
    supplier: Mapping[str, str] | None = None,
    nominal_volume: tuple[float, str] | None = None,
    empty_weight_g: float | None = None,
    supersedes_release_id: str | None = None,
    materials: Iterable[tuple[Mapping[str, str], str | None, float]] = (),
    product_contact: bool | None = None,
    sustainability: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Everything of a ``packaging_spec_release`` except its id, time, approval and digest.

    ``materials``: (ERP material ref, component name or None, mass in g). ``sustainability``:
    ``recycled_content_percent`` (number), ``recyclability_class`` (text), ``mass_per_pack_g``.

    Refuses estimated, unknown or unverified geometry: the contract rejects it and an estimate
    must never authorise manufacturing.
    """
    dims = list(dimensions)
    if not dims:
        raise ErpContractError("dimensions_required")
    refused = [d.name for d in dims if not d.releasable()]
    if refused:
        raise ErpContractError("geometry_not_releasable: " + ", ".join(refused))
    if len({d.name for d in dims}) != len(dims):
        raise ErpContractError("duplicate_dimension_name")
    family = FAMILY_MAP.get(packlab_family)
    if family is None:
        raise ErpContractError(f"family_not_mapped: {packlab_family}")
    source: dict[str, Any] = {"system": "packlab", "asset_id": asset_id, "revision_id": revision_id}
    if supersedes_release_id:
        source["supersedes_release_id"] = supersedes_release_id
    content: dict[str, Any] = {
        "company_id": company_id,
        "packaging_item": dict(packaging_item),
        "source": source,
        "family": family,
        "dimensions": [d.as_contract() for d in dims],
    }
    if supplier is not None:
        content["supplier"] = dict(supplier)
    if nominal_volume is not None:
        if nominal_volume[1] not in ("mL", "L"):
            raise ErpContractError("nominal_volume_unit_must_be_mL_or_L")
        content["nominal_volume"] = quantity(*nominal_volume)
    if empty_weight_g is not None:
        content["empty_weight"] = quantity(empty_weight_g, "g")
    arts = [dict(a) for a in artifacts]
    if any(d.provenance == "designed" for d in dims) and not any(
        a.get("kind") in ("dieline", "drawing") for a in arts
    ):
        raise ErpContractError("designed_geometry_needs_a_dieline_or_drawing_artifact")
    if arts:
        content["artifacts"] = arts
    mats = []
    for ref, component, mass_g in materials:
        if isinstance(mass_g, bool) or not isinstance(mass_g, (int, float)) or not mass_g > 0:
            raise ErpContractError("material_mass_must_be_positive")
        item: dict[str, Any] = {"material": dict(ref), "mass": quantity(mass_g, "g")}
        if component:
            if len(component) > 100:
                raise ErpContractError("material_component_name_too_long")
            item["component"] = component
        mats.append(item)
    if mats:
        content["materials"] = mats
    if product_contact is not None:
        if type(product_contact) is not bool:
            raise ErpContractError("product_contact_must_be_true_or_false")
        content["product_contact"] = product_contact
    if sustainability is not None:
        block: dict[str, Any] = {}
        recycled = sustainability.get("recycled_content_percent")
        if recycled is not None:
            text = decimal_text(recycled)
            if not 0 <= Decimal(text) <= 100:
                raise ErpContractError("recycled_content_percent_out_of_range")
            block["recycled_content_percent"] = text
        if sustainability.get("recyclability_class"):
            klass = str(sustainability["recyclability_class"])
            if len(klass) > 40:
                raise ErpContractError("recyclability_class_too_long")
            block["recyclability_class"] = klass
        if sustainability.get("mass_per_pack_g") is not None:
            block["mass_per_pack"] = quantity(sustainability["mass_per_pack_g"], "g")
        if block:
            content["sustainability"] = block
    return content


def spec_digest(content: Mapping[str, Any]) -> str:
    """ERP 1.2.0 digest of a packaging spec: canonical JSON of the release without
    SPEC_DIGEST_EXCLUDED, artifacts replaced by the sorted list of their content_sha256."""
    body = {k: v for k, v in content.items() if k not in SPEC_DIGEST_EXCLUDED}
    artifacts = body.get("artifacts", [])
    if not isinstance(artifacts, list) or not all(
        isinstance(a, Mapping) and isinstance(a.get("content_sha256"), str) for a in artifacts
    ):  # e.g. the ERP-stored body, whose artifacts are bare digest strings
        raise ErpContractError("spec_artifacts_must_be_artifact_objects")
    # As ERP's own self-test does: an empty list when the release has no artifacts.
    body["artifacts"] = sorted(a["content_sha256"] for a in artifacts)
    return canonical_sha256(body)


def packaging_spec_release(
    content: Mapping[str, Any],
    *,
    approval: Mapping[str, Any],
    released_at: str,
    release_id: str | None = None,
) -> dict[str, Any]:
    """Wrap approved content as the contract message. The approval must name a human from the
    shared identity provider (ERP gate E3) and be bound to this exact content digest."""
    digest = spec_digest(content)
    if approval.get("content_sha256") != digest or approval.get("decision") != "approved":
        raise ErpContractError("approval_not_bound_to_this_content")
    approver = approval.get("approver")
    if not isinstance(approver, Mapping) or not approver.get("display_name"):
        raise ErpContractError("approval_needs_a_named_human_approver")
    try:  # the identity provider's subject UUID (ERP gate E3)
        uuid.UUID(str(approver.get("user_id")))
    except ValueError as exc:
        raise ErpContractError("approver_user_id_must_be_an_idp_subject_uuid") from exc
    return {
        "release_id": release_id or str(uuid.uuid4()),
        **dict(content),
        "content_sha256": digest,
        "approval": dict(approval),
        "released_at": released_at,
    }


def artifact_ref(
    path: Path, media_type: str, kind: str, artifact_id: str | None = None
) -> dict[str, Any]:
    data = Path(path).read_bytes()
    if not data:
        raise ErpContractError("artifact_empty")
    return {
        "artifact_id": artifact_id or str(uuid.uuid4()),
        "media_type": media_type,
        "byte_size": len(data),
        "content_sha256": hashlib.sha256(data).hexdigest(),
        "file_name": Path(path).name,
        "kind": kind,
    }


def command(
    *,
    intent_id: str,
    command_type: str,
    company_id: str,
    issued_by: Mapping[str, str],
    issued_at: str,
    payload: Mapping[str, Any],
    target: Mapping[str, str] | None = None,
    expected_version: int | None = None,
) -> dict[str, Any]:
    """Command envelope. ``intent_id`` is a UUID the client creates once per user action and
    stores with the queued command; a retry reuses it, so ERP answers once. Two separate actions
    with equal payloads (two receipts of the same quantity) get different intents and keys."""
    try:
        intent = str(uuid.UUID(intent_id))
    except (ValueError, TypeError, AttributeError) as exc:
        raise ErpContractError("intent_id_must_be_a_uuid") from exc
    if target is not None and "id" in target and expected_version is None:
        raise ErpContractError("expected_version_required_for_a_targeted_command")
    body: dict[str, Any] = {
        "company_id": company_id,
        "type": command_type,
        "payload": dict(payload),
        "source_system": "packlab",
    }
    if target is not None:
        body["target"] = dict(target)
    if expected_version is not None:
        body["expected_version"] = expected_version
    return {
        "command_id": intent,
        "idempotency_key": "packlab-" + intent,
        **body,
        "issued_at": issued_at,
        "issued_by": dict(issued_by),
    }


def spec_import_command(
    release: Mapping[str, Any],
    *,
    intent_id: str,
    issued_by: Mapping[str, str],
    issued_at: str,
) -> dict[str, Any]:
    """``packaging_spec.import_release`` command around an approved release."""
    return command(
        intent_id=intent_id,
        command_type="packaging_spec.import_release",
        company_id=str(release["company_id"]),
        issued_by=issued_by,
        issued_at=issued_at,
        payload={"release": dict(release)},
    )


def packaging_bom_proposal(
    *,
    parent: Mapping[str, str],
    basis_pcs: int,
    lines: Iterable[
        tuple[str, Mapping[str, str], float, str]
        | tuple[str, Mapping[str, str], float, str, str | None]
    ],
    source_revision_id: str,
    notes: str | None = None,
) -> dict[str, Any]:
    """Payload of ``bom.propose_draft`` for a packaging BOM. ``lines``: (item_kind, ERP ref,
    quantity, unit[, spec revision]) with item_kind ``packaging_item`` or ``material``. ERP
    keeps it a DRAFT and returns the draft BOM's id when a person approves the proposal.

    Contract 1.7.0 (ERP M60 INT-125): the spec revision of a ``packaging_item`` line goes in
    ``source_ref`` = the ``source.revision_id`` of a packaging_spec_release ERP imported and
    APPROVED for that item; without it ERP links the item's latest approved spec. Since 1.8.0 ERP
    checks this when the proposal arrives and rejects it at once with
    ``packaging_spec_not_approved``; if the spec is no longer approved when a person tries to
    approve the waiting proposal, ERP closes it as rejected with that code. PackLab's publisher writes revision ids as
    ``<asset id>:<revision>``."""
    if type(basis_pcs) is not int or basis_pcs < 1:
        raise ErpContractError("bom_basis_must_be_a_positive_count")
    out_lines = []
    for number, line in enumerate(lines, start=1):
        kind, ref, amount, unit = line[:4]
        spec_revision = line[4] if len(line) > 4 else None
        if kind not in ("packaging_item", "material"):
            raise ErpContractError("bom_line_item_kind_invalid")
        if isinstance(amount, bool) or not isinstance(amount, (int, float)) or not amount > 0:
            raise ErpContractError("bom_line_quantity_must_be_positive")
        out_line: dict[str, Any] = {
            "line_no": number,
            "item_kind": kind,
            "item": dict(ref),
            "quantity": quantity(amount, unit),
        }
        if spec_revision is not None:
            if kind != "packaging_item":
                raise ErpContractError("bom_line_spec_revision_only_for_packaging_items")
            if not isinstance(spec_revision, str) or not 1 <= len(spec_revision) <= 200:
                raise ErpContractError("bom_line_spec_revision_invalid")
            out_line["source_ref"] = spec_revision
        out_lines.append(out_line)
    if not out_lines:
        raise ErpContractError("bom_lines_required")
    payload: dict[str, Any] = {
        "bom_kind": "packaging",
        "parent": dict(parent),
        "basis": quantity(basis_pcs, "pcs"),
        "lines": out_lines,
        "source": {"system": "packlab", "revision_id": source_revision_id},
    }
    if notes:
        payload["notes"] = notes
    return payload


@dataclass(frozen=True, slots=True)
class PlannedDimension:
    """A critical dimension to inspect: the released nominal and its tolerance band (decimals)."""

    name: str
    unit: str
    nominal: Decimal
    tolerance_minus: Decimal
    tolerance_plus: Decimal

    @property
    def lower(self) -> Decimal:
        return self.nominal - self.tolerance_minus

    @property
    def upper(self) -> Decimal:
        return self.nominal + self.tolerance_plus


@dataclass(frozen=True, slots=True)
class InspectionPlan:
    """PL-0520: what QC measures for one released spec. The ERP, not PackLab, decides pass/fail."""

    release_id: str
    content_sha256: str
    dimensions: tuple[PlannedDimension, ...]

    def dimension(self, name: str) -> PlannedDimension:
        for dim in self.dimensions:
            if dim.name == name:
                return dim
        raise ErpContractError(f"unknown_dimension: {name}")


def inspection_plan(
    release: Mapping[str, Any], critical: Iterable[str] | None = None
) -> InspectionPlan:
    """Inspection plan from PackLab's own stored, approved ``packaging_spec_release`` (the
    message PackLab sent to the ERP), not from the ERP's stored copy: that copy keeps artifacts
    as bare digest strings and has no approval block, and is refused here.

    Only an approved release whose approval and digest match its content is planned. Critical
    dimensions are those with both tolerances (``critical`` narrows them by name); a dimension
    without a tolerance cannot be judged and is refused when named."""
    if not isinstance(release, Mapping) or not isinstance(release.get("approval"), Mapping):
        raise ErpContractError(
            "inspection_plan_needs_packlab_approved_release: no approval block"
            " (the ERP-stored copy cannot be planned)"
        )
    digest = spec_digest(release)
    approval = release["approval"]
    if (
        release.get("content_sha256") != digest
        or approval.get("content_sha256") != digest
        or approval.get("decision") != "approved"
    ):
        raise ErpContractError("inspection_plan_needs_an_approved_release")
    toleranced = {
        d["name"]: PlannedDimension(
            name=d["name"],
            unit=d["nominal"]["unit"],
            nominal=Decimal(d["nominal"]["value"]),
            tolerance_minus=Decimal(d["tolerance_minus"]["value"]),
            tolerance_plus=Decimal(d["tolerance_plus"]["value"]),
        )
        for d in release.get("dimensions", [])
        if "tolerance_minus" in d and "tolerance_plus" in d
    }
    names = list(toleranced) if critical is None else list(critical)
    missing = [n for n in names if n not in toleranced]
    if missing:
        raise ErpContractError("dimension_has_no_tolerance: " + ", ".join(missing))
    if not names:
        raise ErpContractError("inspection_plan_has_no_critical_dimension")
    return InspectionPlan(
        release_id=str(release["release_id"]),
        content_sha256=digest,
        dimensions=tuple(toleranced[n] for n in dict.fromkeys(names)),
    )


@dataclass(frozen=True, slots=True)
class QcMeasurement:
    """One raw QC reading. ``scale_state`` is stated by the caller, never assumed: the ERP only
    passes a ``metric_verified`` reading, and that claim needs a calibration reference."""

    name: str
    value: float | int | str | Decimal
    scale_state: str  # metric_verified | metric_unverified | relative | not_applicable
    unit: str = "mm"
    calibration_ref: str | None = None
    instrument_ref: str | None = None
    standard_uncertainty: float | None = None  # same unit as the value


_SCALE_STATES = ("metric_verified", "metric_unverified", "relative", "not_applicable")
SYNTHETIC_NOTE = "SYNTHETIC test values, not a physical inspection"


def qc_result_payload(
    plan: InspectionPlan,
    measurements: Iterable[QcMeasurement],
    *,
    inspection_id: str,
    inspected_at: str,
    synthetic: bool,
    sample_size: int | None = None,
    lot_ref: str | None = None,
    notes: str | None = None,
    artifact_sha256: Iterable[str] = (),
) -> dict[str, Any]:
    """Payload of ``packaging_spec.qc_result`` (contract 1.3.0). Carries raw readings only:
    there is no verdict, pass or fail field; the ERP judges them against the release.

    ``inspection_id`` is the ERP's dedupe key for this inspection (same id + same content =
    the stored result; same id + other content = 409 inspection_conflict). ``synthetic`` must be
    said explicitly: synthetic values are labelled in the notes and may not claim
    ``metric_verified``."""
    if not isinstance(inspection_id, str) or not 1 <= len(inspection_id) <= 200:
        raise ErpContractError("inspection_id_invalid")
    out: list[dict[str, Any]] = []
    for m in measurements:
        dim = plan.dimension(m.name)
        if m.unit != dim.unit:
            raise ErpContractError(f"measurement_unit_differs_from_release: {m.name}")
        if m.scale_state not in _SCALE_STATES:
            raise ErpContractError(f"scale_state_invalid: {m.name}")
        if m.scale_state == "metric_verified" and (synthetic or not m.calibration_ref):
            raise ErpContractError(f"metric_verified_needs_a_real_calibration: {m.name}")
        item: dict[str, Any] = {
            "name": m.name,
            "value": decimal_text(m.value),
            "unit": m.unit,
            "scale_state": m.scale_state,
        }
        if m.calibration_ref:
            item["calibration_ref"] = m.calibration_ref
        if m.instrument_ref:
            item["instrument_ref"] = m.instrument_ref
        if m.standard_uncertainty is not None:
            item["standard_uncertainty"] = quantity(m.standard_uncertainty, m.unit)
        out.append(item)
    if not out:
        raise ErpContractError("measurements_required")
    payload: dict[str, Any] = {
        "release_id": plan.release_id,
        "content_sha256": plan.content_sha256,
        "inspection_id": inspection_id,
        "inspected_at": inspected_at,
        "measurements": out,
    }
    if sample_size is not None:
        if type(sample_size) is not int or sample_size < 1:
            raise ErpContractError("sample_size_must_be_a_positive_count")
        payload["sample_size"] = sample_size
    if lot_ref:
        payload["lot_ref"] = lot_ref
    text = (f"{SYNTHETIC_NOTE}: {notes}" if notes else SYNTHETIC_NOTE) if synthetic else notes
    if text:
        payload["notes"] = text[:2000]
    arts = sorted(set(artifact_sha256))
    if arts:
        payload["artifacts"] = arts
    return payload


REVISION_EVENTS = (
    "revision_created",
    "submitted_for_review",
    "approved",
    "rejected",
    "superseded",
    "released",
)


def revision_evidence_payload(
    *,
    source_event_id: str,
    event: str,
    revision_id: str,
    actor: Mapping[str, str],
    occurred_at: str,
    asset_id: str | None = None,
    content_sha256: str | None = None,
    reason: str | None = None,
    release_id: str | None = None,
) -> dict[str, Any]:
    """Payload of ``packaging_spec.revision_evidence`` (contract 1.3.0, PL-0521).

    Source evidence only: the ERP writes it to its audit log (ECOSYSTEM_SOURCE_EVIDENCE,
    target = release_id). It is never an ERP approval, even for ``event="approved"``: it changes
    no ERP record, and it is not an ``approval`` a release can be bound to. ``actor.user_id`` is
    the IdP subject UUID of the person who acted in PackLab."""
    if event not in REVISION_EVENTS:
        raise ErpContractError(f"revision_event_unknown: {event}")
    try:
        uuid.UUID(str(actor.get("user_id")))
    except ValueError as exc:
        raise ErpContractError("actor_user_id_must_be_an_idp_subject_uuid") from exc
    if not actor.get("display_name"):
        raise ErpContractError("actor_needs_a_display_name")
    if content_sha256 is not None and not re.fullmatch(r"[0-9a-f]{64}", content_sha256):
        raise ErpContractError("content_sha256_invalid")
    payload: dict[str, Any] = {
        "source_event_id": source_event_id,
        "event": event,
        "revision_id": revision_id,
        "actor": dict(actor),
        "occurred_at": occurred_at,
    }
    optional = {
        "asset_id": asset_id,
        "content_sha256": content_sha256,
        "reason": reason,
        "release_id": release_id,
    }
    payload.update({k: v for k, v in optional.items() if v})
    return payload


# The command result carries only the contract code (409 -> version_conflict, 422 ->
# validation_failed); the ERP's detail text names the actual refusal. Full sentences of the
# packaging_spec.qc_result refusals in ERP 6b0dff2d backend/app/services/ecosystem_commands.py,
# so refusals of other commands (e.g. packaging_import) never get a QC reason.
_REFUSAL_HINTS = (
    (
        "The QC result names another content digest than the released specification.",
        "digest_mismatch",
    ),
    ("This inspection id was already recorded with different content.", "inspection_conflict"),
    (
        "A QC measurement names a dimension the released specification does not have.",
        "unknown_dimension",
    ),
    ("No ERP packaging specification exists for this release id.", "unknown_release"),
)


def command_refusal(result: Mapping[str, Any]) -> tuple[str, str] | None:
    """(contract code, PackLab reason) of a rejected ``command_result``; None when not rejected.
    The reason is the contract code unless the ERP detail is a known QC refusal sentence."""
    if result.get("status") != "rejected":
        return None
    error = result.get("error") or {}
    code = str(error.get("code") or "rejected")
    detail = str(error.get("detail") or "")
    reason = next((r for hint, r in _REFUSAL_HINTS if hint in detail), code)
    return code, reason


def artifact_upload_request(artifact: Mapping[str, Any]) -> dict[str, Any]:
    """Announce a content-addressed artifact; ERP answers ``artifact_upload_grant``."""
    request = {
        "content_sha256": artifact["content_sha256"],
        "byte_size": artifact["byte_size"],
        "media_type": artifact["media_type"],
        "file_name": artifact["file_name"],
    }
    if artifact.get("kind"):
        request["kind"] = artifact["kind"]
    return request


@dataclass(slots=True)
class FeedProjection:
    """Read-only local projection of ERP records from the ordered per-company change feed.

    Applies events strictly in sequence; duplicates are ignored, a gap stops the page so
    nothing is applied out of order, an older entity version never overwrites a newer one,
    and a tombstone deactivates (keeps the last data, marks it inactive)."""

    company_id: str
    last_sequence: int = 0
    cursor: str | None = None
    records: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)

    def apply_page(self, page: Mapping[str, Any]) -> int:
        if page.get("company_id") != self.company_id:
            raise ErpContractError("page_for_another_company")
        applied = 0
        for event in page.get("events", []):
            if event.get("company_id") != self.company_id:
                raise ErpContractError("event_for_another_company")
            sequence = int(event["sequence"])
            if sequence <= self.last_sequence:
                continue  # duplicate delivery or replay: already applied
            if sequence != self.last_sequence + 1:
                raise FeedGap(f"expected {self.last_sequence + 1}, got {sequence}")
            self._apply(event)
            self.last_sequence = sequence
            applied += 1
        self.cursor = str(page["next_cursor"])
        return applied

    def load_snapshot(
        self,
        company_id: str,
        as_of_sequence: int,
        records: Iterable[Mapping[str, Any]],
        resume_cursor: str,
    ) -> None:
        """Replace the projection with a consistent snapshot (after ``cursor_expired``).
        All or nothing: a malformed record leaves the old projection untouched."""
        if company_id != self.company_id:
            raise ErpContractError("snapshot_for_another_company")
        loaded: dict[tuple[str, str], dict[str, Any]] = {}
        try:
            for record in records:
                key = (str(record["entity"]), str(record["record_id"]))
                loaded[key] = {
                    "version": int(record["version"]),
                    "active": True,
                    "data": dict(record["data"]),
                }
            sequence = int(as_of_sequence)
        except (KeyError, TypeError, ValueError) as exc:
            raise ErpContractError("snapshot_record_invalid") from exc
        self.records = loaded
        self.last_sequence = sequence
        self.cursor = resume_cursor

    def _apply(self, event: Mapping[str, Any]) -> None:
        key = (str(event["entity"]), str(event["record_id"]))
        version = int(event["version"])
        current = self.records.get(key)
        if current is not None and current["version"] >= version:
            return  # an older or equal version never overwrites
        if event["op"] == "tombstone":
            data = {} if current is None else current["data"]
            self.records[key] = {"version": version, "active": False, "data": data}
        else:
            self.records[key] = {"version": version, "active": True, "data": dict(event["data"])}

    def health(self) -> dict[str, Any]:
        return {
            "company_id": self.company_id,
            "last_sequence": self.last_sequence,
            "cursor": self.cursor,
            "records": len(self.records),
            "inactive": sum(1 for r in self.records.values() if not r["active"]),
        }


def raise_for_error(envelope: Mapping[str, Any]) -> None:
    """Map the contract error envelope to PackLab handling."""
    code = envelope.get("code")
    if code == "cursor_expired":
        raise CursorExpired(str(envelope.get("detail", "")))
    raise ErpContractError(f"{code}: {envelope.get('detail', '')}")


__all__ = [
    "CONTRACT_CONTENT_SHA256",
    "CONTRACT_NAME",
    "CONTRACT_VERSION",
    "FAMILY_MAP",
    "CursorExpired",
    "ErpContractError",
    "FeedGap",
    "FeedProjection",
    "InspectionPlan",
    "PlannedDimension",
    "QcMeasurement",
    "REVISION_EVENTS",
    "SYNTHETIC_NOTE",
    "SpecDimension",
    "artifact_ref",
    "canonical_sha256",
    "command",
    "command_refusal",
    "contract_root",
    "decimal_text",
    "inspection_plan",
    "packaging_spec_release",
    "qc_result_payload",
    "quantity",
    "raise_for_error",
    "release_hash",
    "revision_evidence_payload",
    "spec_content",
    "spec_digest",
    "spec_import_command",
    "packaging_bom_proposal",
    "artifact_upload_request",
    "verify_vendored_contract",
]
