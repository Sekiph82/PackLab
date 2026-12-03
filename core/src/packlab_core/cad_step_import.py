"""Read an external STEP file as a reference geometry (PL-0498).

A STEP file from a supplier or another CAD tool is *external CAD reference* geometry: its sizes
are what the file declares, not something PackLab measured, so it never becomes a Scan Master,
never gets METRIC_VERIFIED and never authorises moulds. The reader keeps the exact file identity
(SHA-256, product names, declared length unit) and gives numbers that can be compared with
other tools: solid/face counts, tight bounds, volume and surface area in mm, BREP validity, and
a triangle mesh for viewing. OCCT converts lengths to millimetres on transfer.
"""

from __future__ import annotations

import hashlib
import importlib
import math
import re
from dataclasses import dataclass
from pathlib import Path
from typing import Any

STEP_IMPORT_CONTRACT = "packlab.step-import-reference.v1"
# reading takes about ten times the file size in memory
MAX_STEP_BYTES = 200 * 1024 * 1024
# PRODUCT('id','name',...): the second field is the product name
_PRODUCT_NAME = re.compile(rb"(?m)\bPRODUCT\s*\(\s*'(?:''|[^'])*'\s*,\s*'((?:''|[^'])*)'")


class StepImportError(ValueError):
    pass


@dataclass(frozen=True, slots=True)
class StepImportReference:
    file_name: str
    file_sha256: str
    byte_size: int
    product_names: tuple[str, ...]
    declared_length_units: tuple[str, ...]
    solid_count: int
    shell_count: int
    face_count: int
    brep_valid: bool
    bounds_mm: tuple[float, float, float, float, float, float]
    volume_mm3: float | None  # None when the file has no closed solid
    area_mm2: float
    vertices: tuple[tuple[float, float, float], ...]
    triangles: tuple[tuple[int, int, int], ...]

    @property
    def size_mm(self) -> tuple[float, float, float]:
        x0, y0, z0, x1, y1, z1 = self.bounds_mm
        return (x1 - x0, y1 - y0, z1 - z0)

    def as_dict(self) -> dict[str, object]:
        return {
            "contract": STEP_IMPORT_CONTRACT,
            "authority_class": "EXTERNAL_CAD_REFERENCE",
            "file_name": self.file_name,
            "file_sha256": self.file_sha256,
            "byte_size": self.byte_size,
            "product_names": list(self.product_names),
            "declared_length_units": list(self.declared_length_units),
            "coordinate_unit": "mm_declared_by_file",
            "solid_count": self.solid_count,
            "shell_count": self.shell_count,
            "face_count": self.face_count,
            "brep_valid": self.brep_valid,
            "bounds_mm": list(self.bounds_mm),
            "size_mm": list(self.size_mm),
            "volume_mm3": self.volume_mm3,
            "area_mm2": self.area_mm2,
            "mesh_vertex_count": len(self.vertices),
            "mesh_triangle_count": len(self.triangles),
            "measured_by_packlab": False,
            "scale_state": "DECLARED_BY_EXTERNAL_CAD",
            "mold_use_authorized": False,
            "manufacturing_authorized": False,
        }


def import_step_reference(
    path: Path, *, linear_deflection_mm: float = 0.2, angular_deflection_rad: float = 0.35
) -> StepImportReference:
    source = Path(path)
    if source.suffix.lower() not in {".step", ".stp"}:
        raise StepImportError("step_import_extension_invalid")
    if source.is_symlink() or not source.is_file():
        raise StepImportError("step_import_file_unavailable")
    size = source.stat().st_size
    if size <= 0 or size > MAX_STEP_BYTES:
        raise StepImportError("step_import_file_size_invalid")
    data = source.read_bytes()
    if not data.lstrip().startswith(b"ISO-10303-21"):
        raise StepImportError("step_import_not_a_step_file")
    if not (0.001 <= linear_deflection_mm <= 10.0 and 0.01 <= angular_deflection_rad <= 1.0):
        raise StepImportError("step_import_tessellation_invalid")
    occ = _occt()
    try:
        return _import(source, data, occ, linear_deflection_mm, angular_deflection_rad)
    except (StepImportError, MemoryError):
        raise
    except Exception as error:  # an OCCT failure on a foreign file is a refusal, not a crash
        raise StepImportError(f"step_import_kernel_error: {type(error).__name__}") from error


def _import(
    source: Path,
    data: bytes,
    occ: dict[str, Any],
    linear_deflection_mm: float,
    angular_deflection_rad: float,
) -> StepImportReference:
    reader = occ["STEPControl"].STEPControl_Reader()
    if reader.ReadFile(str(source)) != occ["IFSelect"].IFSelect_RetDone:
        raise StepImportError("step_import_unreadable")
    # Millimetres whatever xstep.cascade.unit another part of the process has set.
    reader.SetSystemLengthUnit(1.0)
    if reader.TransferRoots() <= 0:
        raise StepImportError("step_import_transfer_failed")
    shape = reader.OneShape()
    if shape.IsNull():
        raise StepImportError("step_import_shape_missing")
    units = _declared_units(reader, occ)
    solids = _count(shape, occ, "TopAbs_SOLID")
    shells = _count(shape, occ, "TopAbs_SHELL")
    faces = _count(shape, occ, "TopAbs_FACE")
    if faces <= 0:
        raise StepImportError("step_import_no_surfaces")
    valid = bool(occ["BRepCheck"].BRepCheck_Analyzer(shape).IsValid())
    # The part is its solids (its faces when it has none): loose curves, points and faces in
    # some files (construction geometry, PMI support) are not the object and made it look
    # bigger (PL-0498: NIST CTC-01 by curves, FTC-07 AP242 by two loose faces).
    part = _part(shape, occ, "TopAbs_SOLID" if solids > 0 else "TopAbs_FACE")
    box = occ["Bnd"].Bnd_Box()
    occ["BRepBndLib"].BRepBndLib.AddOptimal_s(part, box, False, False)
    if box.IsVoid():  # faceted-only (tessellated) STEP: no exact surfaces to measure
        raise StepImportError("step_import_no_exact_surfaces")
    bounds = tuple(float(v) for v in box.Get())
    volume_props = occ["GProp"].GProp_GProps()
    occ["BRepGProp"].BRepGProp.VolumeProperties_s(part, volume_props)
    area_props = occ["GProp"].GProp_GProps()
    occ["BRepGProp"].BRepGProp.SurfaceProperties_s(part, area_props)
    vertices, triangles = _mesh(part, occ, linear_deflection_mm, angular_deflection_rad)
    product_names = tuple(
        item.decode("latin-1").replace("''", "'") for item in _PRODUCT_NAME.findall(data)
    )
    reference = StepImportReference(
        file_name=source.name,
        file_sha256=hashlib.sha256(data).hexdigest(),
        byte_size=len(data),
        product_names=product_names,
        declared_length_units=units,
        solid_count=solids,
        shell_count=shells,
        face_count=faces,
        brep_valid=valid,
        bounds_mm=(bounds[0], bounds[1], bounds[2], bounds[3], bounds[4], bounds[5]),
        volume_mm3=float(volume_props.Mass()) if solids > 0 else None,
        area_mm2=float(area_props.Mass()),
        vertices=vertices,
        triangles=triangles,
    )
    if not all(math.isfinite(v) for v in reference.bounds_mm):
        raise StepImportError("step_import_bounds_invalid")
    # the geometry must come from exactly the bytes whose SHA-256 is recorded
    if hashlib.sha256(source.read_bytes()).hexdigest() != reference.file_sha256:
        raise StepImportError("step_import_file_changed_while_reading")
    return reference


def _occt() -> dict[str, Any]:
    names = (
        "STEPControl", "IFSelect", "TColStd", "TopAbs", "TopExp", "TopoDS", "BRepCheck",
        "Bnd", "BRepBndLib", "GProp", "BRepGProp", "BRepMesh", "BRep", "TopLoc",
    )  # fmt: skip
    try:
        return {name: importlib.import_module(f"OCP.{name}") for name in names}
    except ImportError as error:  # pragma: no cover - the locked runtime ships OCP
        raise StepImportError("step_import_cad_kernel_unavailable") from error


def _declared_units(reader: Any, occ: dict[str, Any]) -> tuple[str, ...]:
    lengths = occ["TColStd"].TColStd_SequenceOfAsciiString()
    angles = occ["TColStd"].TColStd_SequenceOfAsciiString()
    solid_angles = occ["TColStd"].TColStd_SequenceOfAsciiString()
    reader.FileUnits(lengths, angles, solid_angles)
    names = (lengths.Value(i).ToCString() for i in range(1, lengths.Length() + 1))
    # e.g. CONVERSION_BASED_UNIT('inch') in some AP242 files: scaled right, but no name
    return tuple(name or "unnamed_length_unit" for name in names)


def _part(shape: Any, occ: dict[str, Any], kind: str) -> Any:
    """A compound of the shape's solids (or faces) only."""
    compound = occ["TopoDS"].TopoDS_Compound()
    builder = occ["BRep"].BRep_Builder()
    builder.MakeCompound(compound)
    explorer = occ["TopExp"].TopExp_Explorer(shape, getattr(occ["TopAbs"], kind))
    while explorer.More():
        builder.Add(compound, explorer.Current())
        explorer.Next()
    return compound


def _count(shape: Any, occ: dict[str, Any], kind: str) -> int:
    explorer = occ["TopExp"].TopExp_Explorer(shape, getattr(occ["TopAbs"], kind))
    count = 0
    while explorer.More():
        count += 1
        explorer.Next()
    return count


def _mesh(
    shape: Any, occ: dict[str, Any], linear: float, angular: float
) -> tuple[tuple[tuple[float, float, float], ...], tuple[tuple[int, int, int], ...]]:
    occ["BRepMesh"].BRepMesh_IncrementalMesh(shape, linear, False, angular, True).Perform()
    vertices: list[tuple[float, float, float]] = []
    triangles: list[tuple[int, int, int]] = []
    explorer = occ["TopExp"].TopExp_Explorer(shape, occ["TopAbs"].TopAbs_FACE)
    while explorer.More():
        face = occ["TopoDS"].TopoDS.Face_s(explorer.Current())
        location = occ["TopLoc"].TopLoc_Location()
        triangulation = occ["BRep"].BRep_Tool.Triangulation_s(face, location)
        if triangulation is not None:
            transform = location.Transformation()
            base = len(vertices)
            for i in range(1, triangulation.NbNodes() + 1):
                point = triangulation.Node(i).Transformed(transform)
                vertices.append((point.X(), point.Y(), point.Z()))
            reversed_face = face.Orientation() == occ["TopAbs"].TopAbs_REVERSED
            for i in range(1, triangulation.NbTriangles() + 1):
                a, b, c = triangulation.Triangle(i).Get()
                if reversed_face:
                    b, c = c, b
                triangles.append((base + a - 1, base + b - 1, base + c - 1))
        explorer.Next()
    return tuple(vertices), tuple(triangles)


__all__ = [
    "MAX_STEP_BYTES",
    "STEP_IMPORT_CONTRACT",
    "StepImportError",
    "StepImportReference",
    "import_step_reference",
]
