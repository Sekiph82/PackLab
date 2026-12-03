from __future__ import annotations

import math
from pathlib import Path

import pytest
from tests.core.test_cad_loft import _loft_inputs

from packlab_core.cad_adapter import cad_shape_precise_bounds
from packlab_core.cad_brep import loft_design_model_to_brep
from packlab_core.cad_step_export import export_design_model_step
from packlab_core.cad_step_import import StepImportError, import_step_reference


def _cylinder_step(path: Path, radius: float = 31.0, height: float = 120.0) -> Path:
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    writer = STEPControl_Writer()
    writer.Transfer(BRepPrimAPI_MakeCylinder(radius, height).Shape(), STEPControl_AsIs)
    writer.Write(str(path))
    return path


def test_known_cylinder_volume_area_bounds_and_mesh(tmp_path: Path) -> None:
    reference = import_step_reference(_cylinder_step(tmp_path / "cylinder.step"))
    assert reference.declared_length_units == ("millimetre",)
    assert reference.solid_count == 1 and reference.face_count == 3 and reference.brep_valid
    assert reference.size_mm == pytest.approx((62.0, 62.0, 120.0), abs=1e-6)
    assert reference.volume_mm3 == pytest.approx(math.pi * 31**2 * 120, rel=1e-9)
    area = 2 * math.pi * 31 * 120 + 2 * math.pi * 31**2
    assert reference.area_mm2 == pytest.approx(area, rel=1e-9)
    assert len(reference.triangles) > 0 and max(max(t) for t in reference.triangles) < len(
        reference.vertices
    )
    data = reference.as_dict()
    assert data["authority_class"] == "EXTERNAL_CAD_REFERENCE"
    assert data["measured_by_packlab"] is False and data["mold_use_authorized"] is False
    assert len(data["file_sha256"]) == 64  # type: ignore[arg-type]


def test_a_file_declared_in_centimetres_is_converted_to_millimetres(tmp_path: Path) -> None:
    source = _cylinder_step(tmp_path / "mm.step").read_text(encoding="latin-1")
    marker = "SI_UNIT(.MILLI.,.METRE.)"
    assert source.count(marker) == 1
    centimetres = tmp_path / "cm.step"
    centimetres.write_text(source.replace(marker, "SI_UNIT(.CENTI.,.METRE.)"), encoding="latin-1")
    reference = import_step_reference(centimetres)
    assert reference.declared_length_units == ("centimetre",)
    assert reference.size_mm == pytest.approx((620.0, 620.0, 1200.0), abs=1e-5)


def test_millimetres_even_when_another_part_of_the_process_set_metres(tmp_path: Path) -> None:
    from OCP.Interface import Interface_Static

    path = _cylinder_step(tmp_path / "cylinder.step")
    before = Interface_Static.CVal_s("xstep.cascade.unit")
    Interface_Static.SetCVal_s("xstep.cascade.unit", "M")
    try:
        reference = import_step_reference(path)
    finally:
        Interface_Static.SetCVal_s("xstep.cascade.unit", before)
    assert reference.size_mm == pytest.approx((62.0, 62.0, 120.0), abs=1e-6)


def test_a_surface_only_file_has_no_volume(tmp_path: Path) -> None:
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Pln
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer

    writer = STEPControl_Writer()
    writer.Transfer(BRepBuilderAPI_MakeFace(gp_Pln(), 0, 10, 0, 20).Face(), STEPControl_AsIs)
    writer.Write(str(tmp_path / "face.step"))
    reference = import_step_reference(tmp_path / "face.step")
    assert reference.solid_count == 0 and reference.volume_mm3 is None
    assert reference.area_mm2 == pytest.approx(200.0)


def test_packlab_design_model_step_round_trip(tmp_path: Path) -> None:
    model, sections, operation = _loft_inputs()
    representation = loft_design_model_to_brep(model, sections, operation)
    export_design_model_step(model, representation, tmp_path / "loft.step", part_name="Loft Body")
    reference = import_step_reference(tmp_path / "loft.step")
    x0, y0, z0, x1, y1, z1 = cad_shape_precise_bounds(representation.shape_handle)
    assert reference.size_mm == pytest.approx((x1 - x0, y1 - y0, z1 - z0), abs=1e-6)
    assert reference.solid_count == representation.solid_count
    assert "Loft Body" in reference.product_names and reference.brep_valid


@pytest.mark.parametrize(
    ("name", "content", "code"),
    [
        ("model.obj", b"v 0 0 0", "extension"),
        ("empty.step", b"", "size"),
        ("fake.step", b"not a step file", "not_a_step_file"),
        (
            "broken.step",
            b"ISO-10303-21;\nHEADER;\nENDSEC;\nDATA;\nENDSEC;\n",
            "unreadable|transfer",
        ),
    ],
)
def test_bad_files_are_refused(tmp_path: Path, name: str, content: bytes, code: str) -> None:
    path = tmp_path / name
    path.write_bytes(content)
    with pytest.raises(StepImportError, match=code):
        import_step_reference(path)


NIST = Path(__file__).resolve().parents[1] / "fixtures" / "nist_step" / "nist_ftc_11_asme1_rb.stp"


def test_a_step_file_written_by_another_cad_system_imports() -> None:
    """PL-0498 interop: NIST FTC-11 (AP203, a commercial CAD writer; see PROVENANCE.md)."""
    import hashlib

    assert hashlib.sha256(NIST.read_bytes()).hexdigest() == (
        "a5abfea460499dc31bc812aca68917948a117565fea4f5a080e36eb32f39650d"
    )
    reference = import_step_reference(NIST)
    assert reference.declared_length_units == ("millimetre",)
    assert reference.solid_count == 1 and reference.brep_valid
    assert all(math.isclose(a, b, abs_tol=1e-3) for a, b in zip(reference.size_mm, (63, 63, 3)))
    assert reference.volume_mm3 is not None and 0 < reference.volume_mm3 < 63 * 63 * 3
    record = reference.as_dict()
    assert record["authority_class"] == "EXTERNAL_CAD_REFERENCE"
    assert record["measured_by_packlab"] is False


def test_faceted_only_and_kernel_failures_are_refusals(monkeypatch) -> None:  # noqa: ANN001
    from packlab_core import cad_step_import

    real = cad_step_import._occt()

    class _NoBounds:  # what a faceted-only (tessellated) STEP gives: a void box
        @staticmethod
        def AddOptimal_s(*_args: object) -> None:  # noqa: N802
            return None

    monkeypatch.setattr(
        cad_step_import,
        "_occt",
        lambda: {**real, "BRepBndLib": type("M", (), {"BRepBndLib": _NoBounds})},
    )
    with pytest.raises(StepImportError, match="step_import_no_exact_surfaces"):
        import_step_reference(NIST)

    class _Broken:
        @staticmethod
        def BRepCheck_Analyzer(*_args: object) -> None:  # noqa: N802
            raise RuntimeError("Standard_ConstructionError")

    monkeypatch.setattr(cad_step_import, "_occt", lambda: {**real, "BRepCheck": _Broken})
    with pytest.raises(StepImportError, match="step_import_kernel_error: RuntimeError"):
        import_step_reference(NIST)


def test_loose_curves_and_faces_do_not_enlarge_the_part(tmp_path: Path) -> None:
    """PL-0498: some CAD files carry curves and faces beside the solid (NIST CTC-01, FTC-07)."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.TopoDS import TopoDS_Compound

    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    builder.Add(compound, BRepPrimAPI_MakeBox(80.0, 45.0, 15.0).Shape())
    builder.Add(compound, BRepBuilderAPI_MakeEdge(gp_Pnt(0, 0, 0), gp_Pnt(500, 300, 0)).Edge())
    loose_face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 200), gp_Dir(0, 0, 1)), 0, 10, 0, 10)
    builder.Add(compound, loose_face.Face())  # a loose face above the part (NIST FTC-07)
    writer = STEPControl_Writer()
    writer.Transfer(compound, STEPControl_AsIs)
    writer.Write(str(tmp_path / "with_curve.step"))
    reference = import_step_reference(tmp_path / "with_curve.step")
    assert all(math.isclose(a, b, abs_tol=1e-3) for a, b in zip(reference.size_mm, (80, 45, 15)))
    assert math.isclose(reference.volume_mm3 or 0.0, 80 * 45 * 15, rel_tol=1e-6)


def test_a_file_without_solids_is_measured_by_its_faces(tmp_path: Path) -> None:
    """Review V02: a surface-only file with a loose curve keeps the face's size."""
    from OCP.BRep import BRep_Builder
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakeFace
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer
    from OCP.TopoDS import TopoDS_Compound

    compound = TopoDS_Compound()
    builder = BRep_Builder()
    builder.MakeCompound(compound)
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(0, 0, 0), gp_Dir(0, 0, 1)), 0, 10, 0, 20)
    builder.Add(compound, face.Face())
    builder.Add(compound, BRepBuilderAPI_MakeEdge(gp_Pnt(0, 0, 0), gp_Pnt(500, 300, 40)).Edge())
    writer = STEPControl_Writer()
    writer.Transfer(compound, STEPControl_AsIs)
    writer.Write(str(tmp_path / "face_and_curve.step"))
    reference = import_step_reference(tmp_path / "face_and_curve.step")
    assert reference.solid_count == 0 and reference.volume_mm3 is None
    assert all(math.isclose(a, b, abs_tol=1e-3) for a, b in zip(reference.size_mm, (10, 20, 0)))
