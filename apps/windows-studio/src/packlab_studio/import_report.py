"""Portable, deterministic report generation for validated PackScan ingest."""

from __future__ import annotations

import json
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path

from packlab_core.packscan import PackScanReport
from packlab_core.packscan.part_roles import manifest_part_role


def _safe_transfer_provenance(value: dict[str, str] | None) -> dict[str, str] | None:
    if value is None:
        return None
    allowed = {"receiver_id", "transfer_id"}
    clean: dict[str, str] = {}
    for key in sorted(allowed):
        item = value.get(key)
        if (
            isinstance(item, str)
            and item
            and len(item) <= 128
            and "\\" not in item
            and "/" not in item
            and "Bearer" not in item
        ):
            clean[key] = item
    return clean or None


def _report_integer(value: object) -> int:
    """Preserve the existing int() conversion for validated JSON scalar values."""
    if not isinstance(value, (str, int, float)):
        raise TypeError("PackScan integer field is invalid")
    return int(value)


@dataclass(frozen=True, slots=True)
class ImportReport:
    capture_id: str
    schema_version: str
    source_channel: str
    package_sha256: str
    image_count: int
    image_bytes: int
    photo_metadata_count: int
    capture_mode: str
    device_summary: dict[str, str]
    calibration_profile_reference: str | None
    calibration_status: str
    optional_payload_counts: dict[str, int]
    warnings: list[dict[str, str]]
    raw_location: str | None
    transfer_provenance: dict[str, str] | None
    # PL-0482: role the manifest declared; None = not declared (reads as assembled).
    part_role: str | None = None

    def to_dict(self) -> dict[str, object]:
        return {
            "capture_id": self.capture_id,
            "schema_version": self.schema_version,
            "source_channel": self.source_channel,
            "package_sha256": self.package_sha256,
            "image_count": self.image_count,
            "image_bytes": self.image_bytes,
            "photo_metadata_count": self.photo_metadata_count,
            "capture_mode": self.capture_mode,
            "device_summary": self.device_summary,
            "calibration_profile_reference": self.calibration_profile_reference,
            "calibration_status": self.calibration_status,
            "optional_payload_counts": self.optional_payload_counts,
            "warnings": self.warnings,
            "raw_location": self.raw_location,
            "transfer_provenance": self.transfer_provenance,
            "part_role": self.part_role,
        }


def build_import_report(
    report: PackScanReport,
    *,
    package_sha256: str,
    source_channel: str,
    raw_location: str | None = None,
    transfer_provenance: dict[str, str] | None = None,
) -> ImportReport:
    manifest = report.manifest
    raw_payloads = manifest.get("payloads", [])
    if not isinstance(raw_payloads, list):
        raise TypeError("validated PackScan payloads must be a list")
    payloads: list[dict[str, object]] = []
    for item in raw_payloads:
        if not isinstance(item, dict):
            raise TypeError("validated PackScan payload entries must be objects")
        payloads.append(item)
    images = [item for item in payloads if item.get("kind") == "image"]
    metadata_bytes = report.payloads.get("metadata/photos.json", b"{}")
    try:
        photo_document = json.loads(metadata_bytes.decode("utf-8"))
        photo_count = (
            len(photo_document.get("photos", []))
            if isinstance(photo_document, dict) and isinstance(photo_document.get("photos"), list)
            else 0
        )
    except (UnicodeDecodeError, json.JSONDecodeError):
        photo_count = 0
    calibration_value = manifest.get("calibration_profile_ref")
    calibration_ref = calibration_value if isinstance(calibration_value, str) else None
    capture_mode_value = manifest.get("capture_mode", {})
    device_value = manifest.get("device", {})
    if not isinstance(capture_mode_value, dict) or not isinstance(device_value, dict):
        raise TypeError("validated PackScan capture and device fields must be objects")
    warnings: list[dict[str, str]] = []
    if calibration_ref is None:
        warnings.append(
            {
                "code": "calibration_owner_required",
                "severity": "owner_required",
                "message": "calibration reference is not present",
            }
        )
    optional_counts: dict[str, int] = {}
    for item in payloads:
        if isinstance(item, dict) and item.get("required") is False:
            kind = str(item.get("kind", "other"))
            optional_counts[kind] = optional_counts.get(kind, 0) + 1
    for kind in ("mask", "diagnostics", "calibration"):
        if kind not in optional_counts:
            warnings.append(
                {
                    "code": f"optional_{kind}_missing",
                    "severity": "optional",
                    "message": f"optional {kind} payload is absent",
                }
            )
    return ImportReport(
        capture_id=str(manifest["capture_id"]),
        schema_version=str(manifest["schema_version"]),
        source_channel=source_channel,
        package_sha256=package_sha256,
        image_count=len(images),
        image_bytes=sum(_report_integer(item.get("size_bytes", 0)) for item in images),
        photo_metadata_count=photo_count,
        capture_mode=str(capture_mode_value.get("mode", "unknown")),
        part_role=manifest_part_role(manifest) if "part_role" in manifest else None,
        # PL-0530: a capture-station camera has make and lens, no OS version.
        device_summary={
            key: str(device_value.get(key, ""))
            for key in ("platform", "model", "os_version")
            + (("make", "lens") if device_value.get("platform") == "camera" else ())
        },
        calibration_profile_reference=calibration_ref,
        calibration_status="available" if calibration_ref else "owner_required",
        optional_payload_counts=dict(sorted(optional_counts.items())),
        warnings=warnings,
        raw_location=raw_location,
        transfer_provenance=_safe_transfer_provenance(transfer_provenance),
    )


class ImportReportStore:
    def __init__(self, root: str | Path) -> None:
        self.root = Path(root)
        self.root.mkdir(parents=True, exist_ok=True)

    def write(self, report: ImportReport) -> str:
        filename = f"{report.package_sha256}.json"
        target = self.root / filename
        fd, temporary_name = tempfile.mkstemp(prefix=f".{filename}-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(report.to_dict(), handle, sort_keys=True, separators=(",", ":"))
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, target)
        finally:
            Path(temporary_name).unlink(missing_ok=True)
        return f"reports/{filename}"
