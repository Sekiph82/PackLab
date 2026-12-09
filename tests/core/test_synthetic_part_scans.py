"""PL-0486: the SYNTHETIC jar fixture set and its known answer through PL-0483 and PL-0484.

Passing proves the alignment and placement recover transforms that are known exactly by
construction; it says nothing about physical accuracy on real captures.
"""

from __future__ import annotations

import hashlib
import json

import numpy as np
import pytest

pytest.importorskip("open3d")

from packlab_core.multiscan_alignment import (  # noqa: E402
    MultiScanAlignmentError,
    align_part_pair,
)
from packlab_core.part_placement import (  # noqa: E402
    PartInput,
    part_from_scan,
    place_closure_on_body,
)
from packlab_core.synthetic_part_scans import (  # noqa: E402
    ASSEMBLED_HEIGHT,
    BODY_HEIGHT,
    CLOSURE_HEIGHT,
    ENGAGED_DEPTH,
    SCANS,
    SEAT,
    synthetic_part_scan,
    synthetic_part_scans,
    write_fixture_set,
)

HEIGHT = {"body": BODY_HEIGHT, "closure": CLOSURE_HEIGHT, "assembled": ASSEMBLED_HEIGHT}


@pytest.fixture(scope="module")
def scans():
    return synthetic_part_scans(seed=0)


@pytest.fixture(scope="module")
def merged(scans):
    return {
        part: align_part_pair(scans[part].scan_input(), scans[f"{part}_flipped"].scan_input())
        for part in ("body", "closure", "assembled")
    }


def _apply(m, p):
    return p @ m[:3, :3].T + m[:3, 3]


def _rigid_error(m):
    rotation = m[:3, :3] / np.cbrt(np.linalg.det(m[:3, :3]))
    angle = np.degrees(np.arccos(np.clip((np.trace(rotation) - 1) / 2, -1, 1)))
    return angle, float(np.linalg.norm(m[:3, 3]))


def test_generation_is_deterministic_and_refuses_bad_requests() -> None:
    a, b = synthetic_part_scan("closure_flipped", 3), synthetic_part_scan("closure_flipped", 3)
    assert np.array_equal(a.points, b.points) and np.array_equal(a.mat_to_scan, b.mat_to_scan)
    assert not np.array_equal(a.points, synthetic_part_scan("closure_flipped", 4).points)
    with pytest.raises(ValueError, match="unknown synthetic scan"):
        synthetic_part_scan("lid")
    with pytest.raises(ValueError, match="density"):
        synthetic_part_scan("body", density=0.0)


@pytest.mark.parametrize("name", SCANS)
def test_each_scan_stands_on_the_mat_with_its_known_transform(scans, name) -> None:
    scan = scans[name]
    in_mat = _apply(np.linalg.inv(scan.mat_to_scan), scan.points)
    obj, mat = in_mat[: scan.object_points], in_mat[scan.object_points :]
    assert abs(np.median(mat[:, 2])) < 0.05 and np.ptp(mat[:, 0]) > 290
    assert obj[:, 2].min() == pytest.approx(0.0, abs=0.8)  # 0.15 mm noise
    assert obj[:, 2].max() == pytest.approx(HEIGHT[scan.part], abs=0.8)
    # mm per unit is the inverse of the similarity's scale
    scale = np.cbrt(np.linalg.det(scan.mat_to_scan[:3, :3]))
    assert scan.mm_per_unit == pytest.approx(1 / scale)
    assert scan.flipped == name.endswith("_flipped")


def test_fixture_folder_matches_its_manifest(tmp_path) -> None:
    import open3d as o3d

    manifest = write_fixture_set(tmp_path, seed=0, density=0.1)
    assert manifest["provenance"] == "SYNTHETIC_PROXY" and manifest["license"] == "CC0-1.0"
    assert manifest == json.loads((tmp_path / "manifest.json").read_text("utf-8"))
    assert [item["name"] for item in manifest["scans"]] == list(SCANS)
    assert manifest["truth_mm"]["seat"] == SEAT and manifest["truth_mm"]["engaged_depth"] == 13
    for item in manifest["scans"]:
        data = (tmp_path / item["file"]).read_bytes()
        assert hashlib.sha256(data).hexdigest() == item["sha256"]
        cloud = o3d.io.read_point_cloud(str(tmp_path / item["file"]))
        points = np.asarray(cloud.points)
        expected = synthetic_part_scan(item["name"], 0, 0.1).points.astype(np.float32)
        assert len(points) == item["points"] and np.allclose(points, expected, atol=1e-6)
        assert cloud.has_colors()
        truth = np.array(item["mat_to_scan"]).reshape(4, 4) @ np.array(
            item["object_to_mat"]
        ).reshape(4, 4)
        assert np.allclose(truth, synthetic_part_scan(item["name"], 0, 0.1).object_to_scan)
    assert sum(path.stat().st_size for path in tmp_path.iterdir()) < 2_000_000


@pytest.mark.parametrize("part", ["body", "closure", "assembled"])
def test_pl0483_upright_and_flipped_pairs_recover_the_known_transform(scans, merged, part):
    result = merged[part]
    up, down = scans[part], scans[f"{part}_flipped"]
    reference = result.alignments[0].matrix @ up.object_to_scan
    other = result.alignments[1].matrix @ down.object_to_scan
    angle, shift = _rigid_error(np.linalg.inv(reference) @ other)
    assert angle < 0.5 and shift < 0.2, (angle, shift)
    assert result.alignments[1].flipped and result.alignments[1].yaw_determined
    assert result.metric_status == "METRIC_UNVERIFIED"
    assert np.percentile(result.points[:, 2], 99.5) == pytest.approx(HEIGHT[part], abs=0.5)


def test_pl0483_a_body_and_a_closure_are_not_one_part(scans) -> None:
    with pytest.raises(MultiScanAlignmentError):
        align_part_pair(scans["body"].scan_input(), scans["closure_flipped"].scan_input())


def test_pl0484_closure_placed_on_body_at_the_known_seat(scans, merged) -> None:
    assembled = part_from_scan(scans["assembled"].scan_input())
    body = PartInput("body", merged["body"].points)
    closure = PartInput("closure", merged["closure"].points)
    result = place_closure_on_body(assembled, body, closure)
    assert result.observed_seat_mm == pytest.approx(SEAT, abs=0.5)
    assert result.engaged_depth_mm == pytest.approx(ENGAGED_DEPTH, abs=0.5)
    assert result.interference_depth_mm < 0.5
    # truth: in the parts' own frames the lid sits 67 mm up, tab at the boss's azimuth
    lift = np.eye(4)
    lift[2, 3] = SEAT
    body_frame = merged["body"].alignments[0].matrix @ scans["body"].object_to_scan
    closure_frame = merged["closure"].alignments[0].matrix @ scans["closure"].object_to_scan
    truth = body_frame @ lift @ np.linalg.inv(closure_frame)
    angle, shift = _rigid_error(np.linalg.inv(truth) @ result.closure_on_body)
    assert angle < 1.0 and shift < 0.5, (angle, shift)
