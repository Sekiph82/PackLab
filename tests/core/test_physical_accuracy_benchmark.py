from __future__ import annotations

import json
from dataclasses import replace
from pathlib import Path

import pytest
from jsonschema import Draft202012Validator
from tests.core.threshold_fixtures import benchmark_fixture

from packlab_core.physical_accuracy_benchmark import (
    BenchmarkEnvironment,
    CaliperGroundTruth,
    PhysicalAccuracyBenchmarkRecord,
    PhysicalBenchmarkError,
    PhysicalBenchmarkSample,
    blank_physical_benchmark_record,
    instrument_reading_uncertainty_mm,
    serialize_physical_benchmark_record,
)

SCHEMA = (
    Path(__file__).parents[2] / "docs/calibration/benchmarks/physical-benchmark-record.schema.json"
)
NOW = "2026-12-04T00:00:00Z"


def _truth(**change: object) -> CaliperGroundTruth:
    """Invented software-only values: exercises the contract, never physical evidence."""

    fields: dict[str, object] = {
        "ground_truth_id": "gt-1",
        "dimension_id": "height",
        "value_mm": 180.5,
        "repeated_readings_mm": (180.0, 180.5, 181.0),
        "uncertainty_mm": 1.25,
        "caliper_reference": "ref:steel-rule",
        "calibration_record_reference": "ref:mat-100mm-bar-check",
        "owner_reference": "ref:owner",
        "measured_at_utc": NOW,
        "instrument_type": "ruler",
        "resolution_mm": 1.0,
    }
    fields.update(change)
    return CaliperGroundTruth(**fields)  # type: ignore[arg-type]


def _record(truth: CaliperGroundTruth) -> PhysicalAccuracyBenchmarkRecord:
    samples = tuple(
        PhysicalBenchmarkSample(
            f"SAMPLE-{category.upper()}-001",
            category,
            "ACCEPTED",
            "scan-1",
            "scan-rev-1",
            "meas-1",
            "meas-rev-1",
            "ref:evidence",
            truth,
            None,
        )  # fmt: skip
        for category in ("matte_bottle", "glossy_bottle", "jerrycan")
    )
    environment = BenchmarkEnvironment(21.0, 50.0, "diffuse", "mat", "turntable", "phone", "main")
    return PhysicalAccuracyBenchmarkRecord(
        "BENCH-RULER-1", "READY_FOR_AUDIT", "ref:operator", NOW, environment, samples
    )


def test_public_template_matches_executable_blank_record_and_schema() -> None:
    repository_root = Path(__file__).parents[2]
    template_path = (
        repository_root
        / "docs"
        / "calibration"
        / "benchmarks"
        / "physical-benchmark-record-template.json"
    )
    schema_path = (
        repository_root
        / "docs"
        / "calibration"
        / "benchmarks"
        / "physical-benchmark-record.schema.json"
    )
    template = json.loads(template_path.read_text(encoding="utf-8"))
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    Draft202012Validator.check_schema(schema)
    Draft202012Validator(schema).validate(template)
    record = blank_physical_benchmark_record()
    assert template == record.as_dict()
    assert schema["properties"]["record_version"]["const"] == record.record_version
    assert schema["properties"]["acceptance_thresholds"]["type"] == "null"
    assert schema["properties"]["benchmark_categories_required"]["const"] == list(
        template["benchmark_categories_required"]
    )
    assert set(schema["required"]).issubset(template)
    assert set(template).issubset(schema["properties"])
    assert set(schema["$defs"]["sample"]["required"]) == set(template["samples"][0])


def test_blank_template_has_missing_ground_truth_and_owner_required_status() -> None:
    record = blank_physical_benchmark_record()
    assert record.record_status == "OWNER_REQUIRED"
    assert {sample.category for sample in record.samples} == {
        "matte_bottle",
        "glossy_bottle",
        "jerrycan",
    }
    assert all(sample.disposition == "MISSING_MEASUREMENT" for sample in record.samples)
    assert all(sample.ground_truth is None for sample in record.samples)
    assert all(sample.measurement_id is None for sample in record.samples)


def test_accepted_sample_requires_caliper_ground_truth_and_revision_links() -> None:
    with pytest.raises(PhysicalBenchmarkError, match="ground_truth_or_links_missing"):
        PhysicalBenchmarkSample(
            "SAMPLE-MATTE-001",
            "matte_bottle",
            "ACCEPTED",
            "scan-001",
            "scan-revision-1",
            None,
            None,
            "ref:private-evidence-1",
            None,
            None,
        )


def test_rejected_samples_are_retained_in_record_digest_and_serialization() -> None:
    blank = blank_physical_benchmark_record()
    rejected = PhysicalBenchmarkSample(
        "SAMPLE-MATTE-REJECTED-001",
        "matte_bottle",
        "REJECTED",
        "scan-rejected-001",
        "scan-revision-1",
        "measurement-rejected-001",
        "measurement-revision-1",
        "sha256:" + "a" * 64,
        None,
        "Capture was rejected by the owner for recorded review.",
    )
    record = replace(blank, samples=(*blank.samples, rejected))
    reversed_record = replace(record, samples=tuple(reversed(record.samples)))
    encoded = serialize_physical_benchmark_record(record).decode("utf-8")
    assert len(record.samples) == 4
    assert "SAMPLE-MATTE-REJECTED-001" in encoded
    assert "Capture was rejected by the owner" in encoded
    assert record.record_digest != blank.record_digest
    assert record.record_digest == reversed_record.record_digest


def test_privacy_safe_references_reject_paths_and_ambient_identity() -> None:
    blank = blank_physical_benchmark_record()
    with pytest.raises(PhysicalBenchmarkError, match="evidence_reference_unsafe"):
        bad_sample = replace(blank.samples[0], evidence_reference="C:/private/scan.jpg")
        replace(blank, samples=(bad_sample, *blank.samples[1:]))
    with pytest.raises(PhysicalBenchmarkError, match="operator_reference_unsafe"):
        replace(blank, operator_reference="owner@example.com")
    with pytest.raises(PhysicalBenchmarkError, match="environment_lighting_description_invalid"):
        BenchmarkEnvironment(lighting_description="owner@example.com")


def test_record_digest_is_deterministic_and_contains_no_measured_values_or_thresholds() -> None:
    first = blank_physical_benchmark_record()
    second = blank_physical_benchmark_record()
    assert first.record_digest == second.record_digest
    assert serialize_physical_benchmark_record(first) == serialize_physical_benchmark_record(second)
    payload = first.as_dict()
    assert payload["acceptance_thresholds"] is None
    assert payload["threshold_status"] == "NOT_DEFINED_BY_PROTOCOL"
    assert payload["synthetic_evidence_is_physical_evidence"] is False
    assert all(sample["ground_truth"] is None for sample in payload["samples"])
    assert all(sample["disposition"] == "MISSING_MEASUREMENT" for sample in payload["samples"])


def test_ready_for_audit_is_blocked_by_missing_measurement_or_environment() -> None:
    blank = blank_physical_benchmark_record()
    with pytest.raises(PhysicalBenchmarkError, match="missing_measurement_blocks_ready_status"):
        replace(
            blank,
            record_id="BENCH-UNRECORDED-EXAMPLE",
            record_status="READY_FOR_AUDIT",
        )


def test_reading_uncertainty_math() -> None:
    # 1 mm ruler, consistent readings: 0.5 (half division) + 0.25 (parallax) = 0.75 mm.
    assert instrument_reading_uncertainty_mm("ruler", 1.0, (180.0, 180.0)) == 0.75
    # Spread adds half the range: 0.5 + 0.25 + 0.5.
    assert instrument_reading_uncertainty_mm("ruler", 1.0, (180.0, 180.5, 181.0)) == 1.25
    # Tape: 0.5 + 0.5 hook/sag allowance.
    assert instrument_reading_uncertainty_mm("tape", 1.0, (250.0, 250.0)) == 1.0
    assert instrument_reading_uncertainty_mm("caliper", 0.01, (50.0, 50.02)) == pytest.approx(0.015)
    with pytest.raises(PhysicalBenchmarkError, match="instrument_type_unsupported"):
        instrument_reading_uncertainty_mm("laser", 1.0, (1.0,))


def test_ruler_record_validates_against_code_and_schema_and_is_not_caliper_grade() -> None:
    validator = Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8")))
    truth = _truth()
    assert truth.complete and not truth.caliper_grade
    assert truth.minimum_uncertainty_mm == 1.25
    payload = json.loads(serialize_physical_benchmark_record(_record(truth)))
    validator.validate(payload)
    gt = payload["samples"][0]["ground_truth"]
    assert gt["instrument_type"] == "ruler" and gt["resolution_mm"] == 1.0
    missing = json.loads(json.dumps(payload))
    del missing["samples"][0]["ground_truth"]["resolution_mm"]
    assert not validator.is_valid(missing)
    laser = json.loads(json.dumps(payload))
    laser["samples"][0]["ground_truth"]["instrument_type"] = "laser"
    assert not validator.is_valid(laser)


def test_ruler_record_refuses_understated_uncertainty_missing_resolution_and_one_reading() -> None:
    with pytest.raises(PhysicalBenchmarkError, match="uncertainty_understated"):
        _truth(uncertainty_mm=0.5)
    with pytest.raises(PhysicalBenchmarkError, match="resolution_required"):
        _truth(instrument_type="tape", resolution_mm=None)
    with pytest.raises(PhysicalBenchmarkError, match="resolution_invalid"):
        _truth(resolution_mm=0.0)
    with pytest.raises(PhysicalBenchmarkError, match="instrument_type_unsupported"):
        _truth(instrument_type="laser")
    assert not _truth(repeated_readings_mm=(180.5,), uncertainty_mm=0.75).complete


def test_existing_caliper_record_keeps_shape_digest_and_schema_validity() -> None:
    caliper = _truth(
        instrument_type="caliper", resolution_mm=None, uncertainty_mm=0.02,
        repeated_readings_mm=(180.5,), caliper_reference="ref:caliper",
    )  # fmt: skip
    assert caliper.complete and caliper.caliper_grade
    # Pinned pre-change digest of the shared caliper fixture: instrument fields must not move it.
    assert benchmark_fixture()[0].record_digest == (
        "sha256:690caaf4e7351327b1aacbcfc303c3de54c260be41751c0577a3c1e0752693cc"
    )
    with pytest.raises(PhysicalBenchmarkError, match="caliper_resolution_too_coarse"):
        _truth(instrument_type="caliper", resolution_mm=0.5, uncertainty_mm=0.02)
    assert _truth(instrument_type="caliper", resolution_mm=0.01, uncertainty_mm=0.02).caliper_grade
    payload = json.loads(serialize_physical_benchmark_record(_record(caliper)))
    gt = payload["samples"][0]["ground_truth"]
    assert gt["instrument_type"] == "caliper" and "resolution_mm" not in gt
    Draft202012Validator(json.loads(SCHEMA.read_text(encoding="utf-8"))).validate(payload)
