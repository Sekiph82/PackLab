"""Nominal 3D export of the PL-0524 closure thread and seal land (STEP + GLB).

Geometry derives only from the ``BottleFinishThread`` values recorded on a Design Model
revision by ``attach_closure_thread``. Everything stays mm_unverified / METRIC_UNVERIFIED:
nominal diameters, no tolerance stack, no physical validation, not for mould use.

Finish-local frame: z is the bottle axis, z = 0 is the finish base (H below the top) and
z = H is the top (seal plane). The thread is a sharp V in axial section (the parameters
carry no crest/root flat), right-hand (no handedness parameter), starting S below the top
and running ``turns`` turns of lead ``pitch * starts``. The STEP solid sweeps the same
stations as ruled sections, so both formats share one piecewise-ruled approximation.
"""

from __future__ import annotations

import hashlib
import importlib
import json
import math
import re
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .cad_mesh_export import _encode_glb
from .cad_step_export import _STEP_EXPORT_LOCK, _model_timestamp
from .closure_thread_profile import (
    CLOSURE_THREAD_CONTRACT,
    CLOSURE_THREAD_PARAMETER_ID,
    BottleFinishThread,
    ClosureThreadError,
)
from .design_model import DesignModelRevision
from .geometry_adapter import TriangleMeshData
from .reconstruction import ScaleState

CLOSURE_THREAD_EXPORT_CONTRACT = "packlab.closure-thread-export.v1"
STEP_PRODUCT_NAME = "closure-thread-mm-unverified-not-for-mould-use"

type _Point = tuple[float, float, float]
type _Tri = tuple[int, int, int]


@dataclass(frozen=True, slots=True)
class ClosureThreadBody:
    name: str
    kind: str  # FINISH_WALL | THREAD | SEAL_LAND
    closed: bool  # True: watertight solid; False: open surface patch
    vertices: tuple[_Point, ...]
    triangles: tuple[_Tri, ...]


@dataclass(frozen=True, slots=True)
class ClosureThreadExport:
    step_path: Path
    glb_path: Path
    metadata_path: Path
    step_sha256: str
    glb_sha256: str
    metadata: dict[str, object]


def finish_from_model(model: DesignModelRevision) -> BottleFinishThread:
    """Rebuild (and re-validate) the finish recorded on ``model``; nothing else is read."""
    recorded = _recorded_parameter(model).get("bottle_finish")
    try:
        assert isinstance(recorded, dict)
        names = BottleFinishThread.__dataclass_fields__.keys() - {
            "starts",
            "provenance",
            "owner_measured",
        }
        return BottleFinishThread(
            **{name: recorded[name]["value"] for name in names}, starts=recorded["starts"]
        )
    except (AssertionError, KeyError, TypeError) as error:
        raise ClosureThreadError("closure_thread_parameter_malformed") from error


def _recorded_parameter(model: DesignModelRevision) -> dict[str, Any]:
    if not isinstance(model, DesignModelRevision):
        raise ClosureThreadError("design_model_revision_required")
    value = next(
        (
            p.as_dict()["value"]
            for p in model.parameters
            if p.parameter_id == CLOSURE_THREAD_PARAMETER_ID
        ),
        None,
    )
    if not isinstance(value, dict) or value.get("contract") != CLOSURE_THREAD_CONTRACT:
        raise ClosureThreadError("closure_thread_parameter_required")
    return value


def closure_thread_bodies(
    finish: BottleFinishThread, *, segments_per_turn: int = 64, ring_segments: int = 128
) -> tuple[ClosureThreadBody, ...]:
    """Finish wall (I..E), one V ridge per start (E..T) and the seal land annulus at z = H."""
    if not isinstance(finish, BottleFinishThread):
        raise ClosureThreadError("closure_thread_parameters_required")
    if segments_per_turn < 8 or ring_segments < 16:
        raise ClosureThreadError("closure_thread_tessellation_too_coarse")
    height = finish.h_height
    wall = _revolve(
        (
            (finish.i_diameter / 2, 0.0),
            (finish.e_diameter / 2, 0.0),
            (finish.e_diameter / 2, height),
            (finish.i_diameter / 2, height),
        ),
        ring_segments,
    )
    bodies = [ClosureThreadBody("finish-wall", "FINISH_WALL", True, *wall)]
    for start in range(finish.starts):
        stations = thread_stations(finish, start, segments_per_turn)
        bodies.append(
            ClosureThreadBody(f"thread-start-{start + 1}", "THREAD", True, *_sweep(stations))
        )
    inner = finish.seal_diameter / 2 - finish.seal_land_width / 2
    outer = finish.seal_diameter / 2 + finish.seal_land_width / 2
    bodies.append(
        ClosureThreadBody(
            "seal-land", "SEAL_LAND", False, *_annulus(inner, outer, height, ring_segments)
        )
    )
    return tuple(bodies)


def thread_stations(
    finish: BottleFinishThread, start: int, segments_per_turn: int
) -> tuple[tuple[_Point, _Point, _Point], ...]:
    """Axial-section V (root below, crest, root above) at each helix station of one start."""
    lead = finish.pitch * finish.starts
    count = max(1, math.ceil(finish.turns * segments_per_turn - 1e-9))
    half_base = finish.thread_depth * math.tan(math.radians(finish.flank_angle_degrees / 2))
    root, crest = finish.e_diameter / 2, finish.t_diameter / 2
    stations = []
    for index in range(count + 1):
        fraction = index / count
        # Right hand: going down the finish (z decreasing) turns clockwise seen from the top.
        angle = 2 * math.pi * (start / finish.starts - finish.turns * fraction)
        centre = finish.h_height - finish.s_start - finish.turns * lead * fraction
        cos, sin = math.cos(angle), math.sin(angle)
        stations.append(
            (
                (root * cos, root * sin, centre - half_base),
                (crest * cos, crest * sin, centre),
                (root * cos, root * sin, centre + half_base),
            )
        )
    return tuple(stations)


def closure_thread_review_codes(finish: BottleFinishThread) -> tuple[str, ...]:
    half_base = finish.thread_depth * math.tan(math.radians(finish.flank_angle_degrees / 2))
    codes = ["metric_unverified_until_measured", "nominal_geometry_no_tolerance_stack"]
    if half_base > finish.s_start:
        codes.append("thread_tooth_extends_above_finish_top")
    if finish.s_start + finish.turns * finish.pitch * finish.starts + half_base > finish.h_height:
        codes.append("thread_tooth_extends_below_finish_base")
    return tuple(codes)


def export_closure_thread(
    model: DesignModelRevision,
    directory: str | Path,
    *,
    stem: str = "closure-thread",
    segments_per_turn: int = 64,
    ring_segments: int = 128,
    stale_codes: tuple[str, ...] | None = None,
    source_revision_saved: bool | None = None,
) -> ClosureThreadExport:
    """Write ``<stem>.step``, ``<stem>.glb`` and ``<stem>.json`` create-only, deterministically."""
    if not isinstance(model, DesignModelRevision):
        raise ClosureThreadError("design_model_revision_required")
    if (
        model.coordinate_unit != "mm_unverified"
        or model.scale_state is not ScaleState.METRIC_UNVERIFIED
        or model.mold_use_authorized is not False
    ):
        raise ClosureThreadError("closure_thread_export_requires_metric_unverified_model")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,80}", stem):
        raise ClosureThreadError("closure_thread_export_stem_invalid")
    folder = Path(directory)
    if not folder.is_dir():
        raise ClosureThreadError("closure_thread_export_directory_missing")
    paths = tuple(folder / f"{stem}{suffix}" for suffix in (".step", ".glb", ".json"))
    if any(path.exists() for path in paths):
        raise ClosureThreadError("closure_thread_export_destination_exists")
    finish = finish_from_model(model)
    recorded = _recorded_parameter(model)
    # Per-value unit/scale/provenance exactly as attach_closure_thread recorded them.
    provenance = {
        name: {key: item[key] for key in ("unit", "scale_state", "provenance")}
        for name, item in recorded["bottle_finish"].items()
        if isinstance(item, dict)
    }
    bodies = closure_thread_bodies(
        finish, segments_per_turn=segments_per_turn, ring_segments=ring_segments
    )
    vertices: list[_Point] = []
    triangles: list[_Tri] = []
    body_records = []
    for body in bodies:
        offset, first = len(vertices), len(triangles)
        vertices.extend(body.vertices)
        triangles.extend((a + offset, b + offset, c + offset) for a, b, c in body.triangles)
        body_records.append(
            {
                "name": body.name,
                "kind": body.kind,
                "closed_solid": body.closed,
                "triangle_range": [first, len(triangles)],
            }
        )
    lead = finish.pitch * finish.starts
    metadata: dict[str, object] = {
        "contract": CLOSURE_THREAD_EXPORT_CONTRACT,
        "source_design_model_revision_id": model.revision_id,
        "bottle_finish": {
            **{name: getattr(finish, name) for name in _finish_names()},
            "starts": finish.starts,
            "lead": lead,
        },
        "bottle_finish_provenance": provenance,
        "owner_measured": sorted(
            name for name, item in provenance.items() if item["provenance"] == "OWNER_MEASUREMENT"
        ),
        "cap_thread": recorded.get("cap_thread"),
        # None = the caller did not check (core has no project/revolved context here).
        "stale_codes": None if stale_codes is None else list(stale_codes),
        "source_revision_saved": source_revision_saved,
        "frame": "finish-local: z = bottle axis, z = 0 finish base, z = H finish top (seal "
        "plane); not placed on the Design Model axial frame",
        "thread_form": "SHARP_V_AXIAL_SECTION",
        "handedness": "RIGHT_HAND_ASSUMED",
        "approximation": {
            "kind": "piecewise_ruled_helix",
            "segments_per_turn": segments_per_turn,
            "ring_segments": ring_segments,
            "max_crest_chord_sagitta": finish.t_diameter
            / 2
            * (1 - math.cos(math.pi / segments_per_turn)),
        },
        "bodies": body_records,
        "seal_land": "open annulus surface on the top plane, marker only (no thickness)",
        "unit": "mm_unverified",
        "scale_state": ScaleState.METRIC_UNVERIFIED.value,
        "coordinate_unit": "mm_unverified",
        "physical_accuracy_validation_status": "DEFERRED_OWNER_VALIDATION",
        "tolerance_stack_applied": False,
        "mold_use_authorized": False,
        "not_for_mould_use": True,
        "review_codes": list(closure_thread_review_codes(finish)),
    }
    glb = _encode_glb(
        TriangleMeshData(tuple(vertices), tuple(triangles)),
        "closure-thread",
        metadata,
        ScaleState.METRIC_UNVERIFIED,
    )
    step, step_check = _step_bytes(finish, bodies, segments_per_turn, model.created_at_utc, folder)
    metadata = {
        **metadata,
        "step": {
            "sha256": hashlib.sha256(step).hexdigest(),
            "product_name": STEP_PRODUCT_NAME,
            "unit_label": "millimetre (numeric values are mm_unverified)",
            **step_check,
        },
        "glb": {"sha256": hashlib.sha256(glb).hexdigest(), "viewer_scale_to_metres": 0.001},
    }
    manifest = json.dumps(metadata, sort_keys=True, indent=1, allow_nan=False).encode("ascii")
    written: list[Path] = []
    try:
        for path, payload in zip(paths, (step, glb, manifest)):
            with path.open("xb") as handle:
                written.append(path)
                handle.write(payload)
    except OSError as error:
        for path in written:
            path.unlink(missing_ok=True)
        raise ClosureThreadError("closure_thread_export_write_failed") from error
    return ClosureThreadExport(
        paths[0],
        paths[1],
        paths[2],
        hashlib.sha256(step).hexdigest(),
        hashlib.sha256(glb).hexdigest(),
        metadata,
    )


def _finish_names() -> tuple[str, ...]:
    return tuple(
        name
        for name in BottleFinishThread.__dataclass_fields__
        if name not in {"starts", "provenance", "owner_measured"}
    )


def _revolve(
    profile: tuple[tuple[float, float], ...], segments: int
) -> tuple[tuple[_Point, ...], tuple[_Tri, ...]]:
    """Closed solid of revolution of a counter-clockwise (r, z) polygon."""
    vertices = [
        (r * math.cos(2 * math.pi * i / segments), r * math.sin(2 * math.pi * i / segments), z)
        for i in range(segments)
        for r, z in profile
    ]
    corners = len(profile)
    triangles: list[_Tri] = []
    for i in range(segments):
        j = (i + 1) % segments
        for k in range(corners):
            m = (k + 1) % corners
            a, b = i * corners + k, i * corners + m
            c, d = j * corners + m, j * corners + k
            triangles.extend(((a, d, c), (a, c, b)))
    return tuple(vertices), tuple(triangles)


def _sweep(
    stations: tuple[tuple[_Point, _Point, _Point], ...],
) -> tuple[tuple[_Point, ...], tuple[_Tri, ...]]:
    """Closed triangular prism chain through the stations, capped at both ends."""
    vertices = [point for station in stations for point in station]
    triangles: list[_Tri] = []
    for s in range(len(stations) - 1):
        for k in range(3):
            m = (k + 1) % 3
            a, b = 3 * s + k, 3 * s + m
            c, d = a + 3, b + 3
            triangles.extend(((a, b, d), (a, d, c)))
    last = 3 * (len(stations) - 1)
    triangles.extend(((0, 2, 1), (last, last + 1, last + 2)))
    return tuple(vertices), tuple(triangles)


def _annulus(
    inner: float, outer: float, z: float, segments: int
) -> tuple[tuple[_Point, ...], tuple[_Tri, ...]]:
    vertices = [
        (r * math.cos(2 * math.pi * i / segments), r * math.sin(2 * math.pi * i / segments), z)
        for i in range(segments)
        for r in (inner, outer)
    ]
    triangles: list[_Tri] = []
    for i in range(segments):
        j = (i + 1) % segments
        triangles.extend(((2 * i, 2 * i + 1, 2 * j + 1), (2 * i, 2 * j + 1, 2 * j)))
    return tuple(vertices), tuple(triangles)


def _step_bytes(
    finish: BottleFinishThread,
    bodies: tuple[ClosureThreadBody, ...],
    segments_per_turn: int,
    created_at_utc: str,
    folder: Path,
) -> tuple[bytes, dict[str, object]]:
    """Exact revolved wall, ruled-loft V ridges and planar seal annulus, as one STEP."""
    try:
        occ = {
            name: importlib.import_module(f"OCP.{name}")
            for name in (
                "gp",
                "BRepBuilderAPI",
                "BRepPrimAPI",
                "BRepOffsetAPI",
                "BRepCheck",
                "BRep",
                "TopoDS",
                "TopAbs",
                "TopExp",
                "STEPControl",
                "IFSelect",
                "Interface",
                "TColStd",
            )
        }
    except ImportError as error:
        raise ClosureThreadError("cad_kernel_unavailable_step_not_written") from error
    gp, make, prim = occ["gp"], occ["BRepBuilderAPI"], occ["BRepPrimAPI"]
    axis = gp.gp_Ax1(gp.gp_Pnt(0, 0, 0), gp.gp_Dir(0, 0, 1))

    def polygon(points: tuple[_Point, ...]) -> Any:
        builder = make.BRepBuilderAPI_MakePolygon()
        for point in points:
            builder.Add(gp.gp_Pnt(*point))
        builder.Close()
        return builder.Wire()

    ri, ro, height = finish.i_diameter / 2, finish.e_diameter / 2, finish.h_height
    wall_face = make.BRepBuilderAPI_MakeFace(
        polygon(((ri, 0, 0), (ro, 0, 0), (ro, 0, height), (ri, 0, height))), True
    ).Face()
    shapes = [prim.BRepPrimAPI_MakeRevol(wall_face, axis, 2 * math.pi).Shape()]
    for start in range(finish.starts):
        loft = occ["BRepOffsetAPI"].BRepOffsetAPI_ThruSections(True, True, 1e-7)
        for station in thread_stations(finish, start, segments_per_turn):
            loft.AddWire(polygon(station))
        loft.CheckCompatibility(False)
        loft.Build()
        if not loft.IsDone():
            raise ClosureThreadError("closure_thread_loft_failed")
        shapes.append(loft.Shape())
    inner = finish.seal_diameter / 2 - finish.seal_land_width / 2
    outer = finish.seal_diameter / 2 + finish.seal_land_width / 2
    seal_edge = make.BRepBuilderAPI_MakeEdge(
        gp.gp_Pnt(inner, 0, height), gp.gp_Pnt(outer, 0, height)
    ).Edge()
    shapes.append(prim.BRepPrimAPI_MakeRevol(seal_edge, axis, 2 * math.pi).Shape())
    compound = occ["TopoDS"].TopoDS_Compound()
    builder = occ["BRep"].BRep_Builder()
    builder.MakeCompound(compound)
    for shape in shapes:
        builder.Add(compound, shape)
    if not occ["BRepCheck"].BRepCheck_Analyzer(compound).IsValid():
        raise ClosureThreadError("closure_thread_step_shape_invalid")

    step, ifselect = occ["STEPControl"], occ["IFSelect"]
    static = occ["Interface"].Interface_Static
    timestamp = _model_timestamp(created_at_utc)
    # Same lock as cad_step_export: OCCT write settings are process-global statics.
    with _STEP_EXPORT_LOCK:
        if not step.STEPControl_Controller.Init_s():
            raise ClosureThreadError("closure_thread_step_controller_initialization_failed")
        previous = (
            static.CVal_s("write.step.unit"),
            static.CVal_s("write.step.product.name"),
            static.IVal_s("write.step.assembly"),
        )
        if not previous[0] or not previous[1]:
            raise ClosureThreadError("closure_thread_step_static_parameters_unavailable")
        # Unique name: never touches an existing file in the owner's folder.
        with tempfile.NamedTemporaryFile(
            prefix=".packlab-closure-thread-", suffix=".step", dir=folder, delete=False
        ) as handle:
            temporary = Path(handle.name)
        try:
            # One product with all bodies; an assembly would carry process-global NAUO ids.
            if not (
                static.SetCVal_s("write.step.unit", "MM")
                and static.SetCVal_s("write.step.product.name", STEP_PRODUCT_NAME)
                and static.SetIVal_s("write.step.assembly", 0)
            ):
                raise ClosureThreadError("closure_thread_step_option_configuration_failed")
            writer = step.STEPControl_Writer()
            if writer.Transfer(compound, step.STEPControl_AsIs) != ifselect.IFSelect_RetDone:
                raise ClosureThreadError("closure_thread_step_transfer_failed")
            if writer.Write(str(temporary)) != ifselect.IFSelect_RetDone:
                raise ClosureThreadError("closure_thread_step_write_failed")
            data, count = re.subn(
                rb"(FILE_NAME\('[^']*',')[^']*(')",
                rb"\g<1>" + timestamp.encode("ascii") + rb"\2",
                temporary.read_bytes(),
                count=1,
            )
            if count != 1:
                raise ClosureThreadError("closure_thread_step_timestamp_missing")
            # OCCT numbers product names per process ("name 1", "name 2.3"): drop the
            # process counter, keep the per-body suffix.
            data, count = re.subn(
                re.escape(STEP_PRODUCT_NAME.encode()) + rb" \d+", STEP_PRODUCT_NAME.encode(), data
            )
            if count < 1:
                raise ClosureThreadError("closure_thread_step_product_label_missing")
            temporary.write_bytes(data)
            check = read_step_summary(temporary)
        finally:
            static.SetCVal_s("write.step.unit", previous[0])
            static.SetCVal_s("write.step.product.name", previous[1])
            static.SetIVal_s("write.step.assembly", previous[2])
            temporary.unlink(missing_ok=True)
    if check["length_units"] != ["millimetre"] or check["solid_count"] != 1 + finish.starts:
        raise ClosureThreadError("closure_thread_step_reopen_mismatch")
    return data, check


def read_step_summary(path: str | Path) -> dict[str, Any]:
    """Reopen a STEP file with the OCCT reader: units, solids, faces, bounds, validity."""
    step = importlib.import_module("OCP.STEPControl")
    ifselect = importlib.import_module("OCP.IFSelect")
    top_abs = importlib.import_module("OCP.TopAbs")
    top_exp = importlib.import_module("OCP.TopExp")
    bnd = importlib.import_module("OCP.Bnd")
    bnd_lib = importlib.import_module("OCP.BRepBndLib")
    sequence = importlib.import_module("OCP.TColStd").TColStd_SequenceOfAsciiString
    reader = step.STEPControl_Reader()
    if reader.ReadFile(str(path)) != ifselect.IFSelect_RetDone or reader.TransferRoots() <= 0:
        raise ClosureThreadError("closure_thread_step_reopen_failed")
    lengths, angles, solid_angles = sequence(), sequence(), sequence()
    reader.FileUnits(lengths, angles, solid_angles)
    shape = reader.OneShape()

    def count(kind: Any) -> int:
        explorer, total = top_exp.TopExp_Explorer(shape, kind), 0
        while explorer.More():
            total += 1
            explorer.Next()
        return total

    box = bnd.Bnd_Box()
    bnd_lib.BRepBndLib.AddOptimal_s(shape, box, False, False)
    return {
        "length_units": [lengths.Value(i).ToCString() for i in range(1, lengths.Length() + 1)],
        "solid_count": count(top_abs.TopAbs_SOLID),
        "face_count": count(top_abs.TopAbs_FACE),
        "bounds": [round(value, 9) for value in box.Get()],
        "reader": "OCCT STEPControl_Reader",
    }


__all__ = [
    "CLOSURE_THREAD_EXPORT_CONTRACT",
    "STEP_PRODUCT_NAME",
    "ClosureThreadBody",
    "ClosureThreadExport",
    "closure_thread_bodies",
    "closure_thread_review_codes",
    "export_closure_thread",
    "finish_from_model",
    "read_step_summary",
    "thread_stations",
]
