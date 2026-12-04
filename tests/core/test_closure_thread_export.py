"""PL-0524 closure thread STEP/GLB export: geometric invariants on nominal entered values.

The fixture finish is entered, not measured; passing proves the geometry follows the
BottleFinishThread parameters, not physical accuracy or mould suitability.
"""

from __future__ import annotations

import json
import math
from collections import Counter
from dataclasses import replace

import pytest
from tests.core.test_closure_thread_profile import FINISH, _attach

from packlab_core.closure_thread_export import (
    STEP_PRODUCT_NAME,
    closure_thread_bodies,
    closure_thread_review_codes,
    export_closure_thread,
    read_step_summary,
    thread_stations,
)
from packlab_core.closure_thread_profile import ClosureThreadError

SPT = 64
TWO_START = replace(FINISH, starts=2, turns=1.0)


def _signed_volume(vertices, triangles) -> float:
    total = 0.0
    for a, b, c in triangles:
        (ax, ay, az), (bx, by, bz), (cx, cy, cz) = vertices[a], vertices[b], vertices[c]
        total += ax * (by * cz - bz * cy) - ay * (bx * cz - bz * cx) + az * (bx * cy - by * cx)
    return total / 6


@pytest.mark.parametrize("finish", [FINISH, TWO_START], ids=["one-start", "two-start"])
def test_thread_follows_pitch_lead_radii_and_axial_extent(finish) -> None:
    lead = finish.pitch * finish.starts
    top = finish.h_height - finish.s_start
    for start in range(finish.starts):
        stations = thread_stations(finish, start, SPT)
        assert len(stations) == math.ceil(finish.turns * SPT) + 1
        crests = [station[1] for station in stations]
        roots = [point for station in stations for point in (station[0], station[2])]
        assert all(math.hypot(x, y) == pytest.approx(finish.t_diameter / 2) for x, y, _ in crests)
        assert all(math.hypot(x, y) == pytest.approx(finish.e_diameter / 2) for x, y, _ in roots)
        # Centre line runs S .. S + turns * pitch * starts below the top.
        assert crests[0][2] == pytest.approx(top)
        assert crests[-1][2] == pytest.approx(top - finish.turns * lead)
        # One full turn (same angle) moves exactly one lead along the axis, downward.
        for index in range(len(crests) - SPT):
            here, later = crests[index], crests[index + SPT]
            assert here[0] == pytest.approx(later[0], abs=1e-12)
            assert here[1] == pytest.approx(later[1], abs=1e-12)
            assert here[2] - later[2] == pytest.approx(lead)
        # Right hand: going down the finish turns clockwise seen from the top.
        a0 = math.atan2(crests[0][1], crests[0][0])
        a1 = math.atan2(crests[1][1], crests[1][0])
        assert math.remainder(a1 - a0, 2 * math.pi) == pytest.approx(-2 * math.pi / SPT)
        # V flanks: tooth base at the root is 2 * depth * tan(flank / 2).
        base = stations[0][2][2] - stations[0][0][2]
        expected = 2 * finish.thread_depth * math.tan(math.radians(finish.flank_angle_degrees / 2))
        assert base == pytest.approx(expected)
    if finish.starts == 2:
        # Adjacent starts at the same angle are one pitch apart.
        first, second = thread_stations(finish, 0, SPT), thread_stations(finish, 1, SPT)
        assert first[SPT // 2][1][0] == pytest.approx(second[0][1][0], abs=1e-12)
        assert first[SPT // 2][1][1] == pytest.approx(second[0][1][1], abs=1e-12)
        assert second[0][1][2] - first[SPT // 2][1][2] == pytest.approx(finish.pitch)


@pytest.mark.parametrize("finish", [FINISH, TWO_START], ids=["one-start", "two-start"])
def test_closed_bodies_are_watertight_consistently_wound_and_positive(finish) -> None:
    bodies = closure_thread_bodies(finish, segments_per_turn=SPT, ring_segments=96)
    assert [body.kind for body in bodies] == [
        "FINISH_WALL",
        *["THREAD"] * finish.starts,
        "SEAL_LAND",
    ]
    for body in bodies:
        directed = Counter((t[i], t[(i + 1) % 3]) for t in body.triangles for i in range(3))
        undirected = Counter(frozenset(edge) for edge in directed.elements())
        if body.closed:
            assert set(directed.values()) == {1}, body.name  # consistent winding
            assert set(undirected.values()) == {2}, body.name  # every edge shared twice
            assert _signed_volume(body.vertices, body.triangles) > 0, body.name
        else:
            assert 1 in undirected.values()  # the seal land is an open surface marker
    wall = bodies[0]
    ri, ro = finish.i_diameter / 2, finish.e_diameter / 2
    polygon = 96 / (2 * math.pi) * math.sin(2 * math.pi / 96)
    assert _signed_volume(wall.vertices, wall.triangles) == pytest.approx(
        math.pi * (ro**2 - ri**2) * finish.h_height * polygon
    )
    seal = bodies[-1]
    radii = {round(math.hypot(x, y), 9) for x, y, _ in seal.vertices}
    assert radii == {
        round(finish.seal_diameter / 2 - finish.seal_land_width / 2, 9),
        round(finish.seal_diameter / 2 + finish.seal_land_width / 2, 9),
    }
    assert {z for _, _, z in seal.vertices} == {finish.h_height}


def test_export_writes_deterministic_step_glb_and_unverified_metadata(tmp_path) -> None:
    _, attachment = _attach()
    first_dir, second_dir = tmp_path / "a", tmp_path / "b"
    first_dir.mkdir()
    second_dir.mkdir()
    static = pytest.importorskip("OCP.Interface").Interface_Static
    pytest.importorskip("OCP.STEPControl").STEPControl_Controller.Init_s()
    keys = ("write.step.unit", "write.step.product.name")
    before = [static.CVal_s(key) for key in keys] + [static.IVal_s("write.step.assembly")]
    first = export_closure_thread(attachment.model, first_dir)
    second = export_closure_thread(attachment.model, second_dir)
    # The process-global OCCT write settings other STEP exports rely on are restored.
    assert [static.CVal_s(key) for key in keys] + [static.IVal_s("write.step.assembly")] == before
    assert first.step_path.read_bytes() == second.step_path.read_bytes()
    assert first.glb_path.read_bytes() == second.glb_path.read_bytes()
    assert first.metadata_path.read_bytes() == second.metadata_path.read_bytes()
    assert sorted(path.name for path in first_dir.iterdir()) == [
        "closure-thread.glb",
        "closure-thread.json",
        "closure-thread.step",
    ]
    metadata = json.loads(first.metadata_path.read_text("ascii"))
    assert metadata["source_design_model_revision_id"] == attachment.model.revision_id
    assert metadata["unit"] == metadata["coordinate_unit"] == "mm_unverified"
    assert metadata["scale_state"] == "metric-unverified"
    assert metadata["mold_use_authorized"] is False and metadata["not_for_mould_use"] is True
    assert metadata["tolerance_stack_applied"] is False
    assert metadata["physical_accuracy_validation_status"] == "DEFERRED_OWNER_VALIDATION"
    assert metadata["bottle_finish"]["pitch"] == FINISH.pitch
    # Per-value provenance and owner-measured names survive into the export.
    assert metadata["owner_measured"] == ["t_diameter"]
    assert metadata["bottle_finish_provenance"]["t_diameter"]["provenance"] == ("OWNER_MEASUREMENT")
    assert metadata["bottle_finish_provenance"]["pitch"] == {
        "unit": "mm_unverified",
        "scale_state": "metric-unverified",
        "provenance": "ENTERED",
    }
    assert metadata["bottle_finish_provenance"]["flank_angle_degrees"]["unit"] == "degrees"
    assert metadata["cap_thread"]["pitch"]["value"] == 0.3
    assert metadata["stale_codes"] is None and metadata["source_revision_saved"] is None
    assert b'"owner_measured":["t_diameter"]' in first.glb_path.read_bytes()
    assert metadata["step"]["sha256"] == first.step_sha256
    assert STEP_PRODUCT_NAME.encode() in first.step_path.read_bytes()
    assert b"not_for_mould_use" in first.glb_path.read_bytes()  # GLB node extras
    with pytest.raises(ClosureThreadError, match="destination_exists"):
        export_closure_thread(attachment.model, first_dir)


def test_independent_readers_reopen_step_and_glb(tmp_path) -> None:
    _, attachment = _attach()
    done = export_closure_thread(attachment.model, tmp_path)
    # OCCT reader on the STEP file: millimetre label, wall + one thread solid, nominal bounds.
    summary = read_step_summary(done.step_path)
    assert summary["length_units"] == ["millimetre"]
    assert summary["solid_count"] == 2
    radius = FINISH.t_diameter / 2
    xmin, ymin, zmin, xmax, ymax, zmax = summary["bounds"]
    for value in (xmin, ymin):
        assert value == pytest.approx(-radius, abs=1e-4)
    for value in (xmax, ymax):
        assert value == pytest.approx(radius, abs=1e-4)
    assert (zmin, zmax) == pytest.approx((0.0, FINISH.h_height), abs=1e-6)
    # Open3D reader on the GLB: node scale mm -> m, the closed bodies stay watertight.
    o3d = pytest.importorskip("open3d")
    mesh = o3d.io.read_triangle_mesh(str(done.glb_path))
    box = mesh.get_axis_aligned_bounding_box()
    assert box.get_max_bound()[2] * 1000 == pytest.approx(FINISH.h_height, rel=1e-5)
    assert max(box.get_max_bound()[:2]) * 1000 == pytest.approx(radius, rel=1e-5)
    triangles = mesh.triangles
    for record in done.metadata["bodies"]:
        if not record["closed_solid"]:
            continue
        first, last = record["triangle_range"]
        part = o3d.geometry.TriangleMesh(mesh.vertices, triangles)
        part.remove_triangles_by_index(
            [index for index in range(len(triangles)) if not first <= index < last]
        )
        part.remove_unreferenced_vertices()
        assert part.is_watertight(), record["name"]
        assert part.is_orientable(), record["name"]


def test_loft_failure_refuses_with_a_stable_code_and_writes_nothing(tmp_path, monkeypatch) -> None:
    offset = pytest.importorskip("OCP.BRepOffsetAPI")

    class FailingLoft:
        def __init__(self, *_args) -> None:
            pass

        def AddWire(self, _wire) -> None:  # noqa: N802 - OCCT method name
            pass

        def CheckCompatibility(self, _flag) -> None:  # noqa: N802
            pass

        def Build(self) -> None:  # noqa: N802
            pass

        def IsDone(self) -> bool:  # noqa: N802
            return False

    _, attachment = _attach()
    monkeypatch.setattr(offset, "BRepOffsetAPI_ThruSections", FailingLoft)
    with pytest.raises(ClosureThreadError, match="^closure_thread_loft_failed$"):
        export_closure_thread(attachment.model, tmp_path)
    assert list(tmp_path.iterdir()) == []


def test_a_user_file_named_like_the_old_temp_file_is_never_touched(tmp_path) -> None:
    _, attachment = _attach()
    user_file = tmp_path / ".packlab-closure-thread.step.tmp"
    user_file.write_bytes(b"owner data")
    export_closure_thread(attachment.model, tmp_path)
    assert user_file.read_bytes() == b"owner data"
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        ".packlab-closure-thread.step.tmp",
        "closure-thread.glb",
        "closure-thread.json",
        "closure-thread.step",
    ]


def test_export_refuses_models_without_closure_parameter_and_flags_protruding_teeth(
    tmp_path,
) -> None:
    revolved, _attachment = _attach()
    with pytest.raises(ClosureThreadError, match="closure_thread_parameter_required"):
        export_closure_thread(revolved.model, tmp_path)
    assert list(tmp_path.iterdir()) == []
    assert closure_thread_review_codes(FINISH) == (
        "metric_unverified_until_measured",
        "nominal_geometry_no_tolerance_stack",
    )
    near_top = replace(FINISH, s_start=0.0)
    assert "thread_tooth_extends_above_finish_top" in closure_thread_review_codes(near_top)
    full = replace(FINISH, s_start=0.0, turns=1.0 / 0.3)
    assert "thread_tooth_extends_below_finish_base" in closure_thread_review_codes(full)
