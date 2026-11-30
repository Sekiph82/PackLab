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
CONTRACT_VERSION = "1.0.0"
CONTRACT_CONTENT_SHA256 = "9ad4385e56a0bfb5c493df0d4faa6b1be1aa299f1abe89e66662ebd54942dad6"
CONTRACT_SOURCE = "Sekiph82/fmcg-erp-system contracts/ (release b77a43f, read at 60fb01e5b4)"
CONTRACT_DIRNAME = f"{CONTRACT_NAME}-{CONTRACT_VERSION}"

UNITS = frozenset({"g", "kg", "t", "mg", "mL", "L", "m3", "mm", "cm", "m", "m2", "pcs", "%"})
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
    "OTHER": "other",
}
# ERP's approval digest covers exactly these fields (ERP backend/tests/test_m57_contract_v1.py,
# reproduced from the golden fixture in tests/core/test_erp_contract.py).
SPEC_DIGEST_FIELDS = ("packaging_item", "source", "family", "dimensions")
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
    provenance: str  # measured | supplier_fact | estimate | unknown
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
        return (self.provenance == "measured" and self.scale_state == "metric_verified") or (
            self.provenance == "supplier_fact"
            and self.scale_state in ("metric_verified", "not_applicable")
        )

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
) -> dict[str, Any]:
    """The part of a ``packaging_spec_release`` that the approval digest covers.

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
    if arts:
        content["artifacts"] = arts
    return content


def spec_digest(content: Mapping[str, Any]) -> str:
    """ERP's approval digest of a packaging spec: canonical JSON of SPEC_DIGEST_FIELDS only."""
    return canonical_sha256({name: content[name] for name in SPEC_DIGEST_FIELDS})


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
    if (
        not isinstance(approver, Mapping)
        or not approver.get("user_id")
        or not approver.get("display_name")
    ):
        raise ErpContractError("approval_needs_a_named_human_approver")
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
    "SpecDimension",
    "artifact_ref",
    "canonical_sha256",
    "command",
    "contract_root",
    "decimal_text",
    "packaging_spec_release",
    "quantity",
    "raise_for_error",
    "release_hash",
    "spec_content",
    "spec_digest",
    "verify_vendored_contract",
]
