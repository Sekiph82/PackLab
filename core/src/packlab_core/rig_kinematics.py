"""PL-0526: jib + pan/tilt head kinematics and safe motion envelope (plan time only).

Frame: millimetres and degrees. Origin at the platter centre on the platter top surface, z up.
The jib pivot stands on the camera side at x = -base_distance_mm, height pivot_height_mm. The
arm (fixed length) carries the head at its tip; a parallelogram jib keeps the head level, so
the camera centre sits head_offset_z_mm above (or, if negative, below) the arm tip.

Joint convention (sent to the rig backend later, PL-0527):
- jib_tilt_deg: arm angle above horizontal, measured towards the platter (+x); above 90 the arm
  leans back over the pivot.
- jib_pan_deg: arm rotation about the vertical pivot axis; 0 points at the platter centre.
- head_tilt_deg: camera pitch, negative looks down; -90 looks straight down.
- head_pan_deg: camera yaw relative to the arm direction; 0 looks towards the platter axis.
- platter_deg: platter angle, clockwise_from_reference (PL-0525).

A fixed-length jib keeps the camera on a sphere around its pivot, so the camera-to-target
distance cannot stay constant across rings. Each ring gets its own distance; every shot is
then checked to fit the product in the frame.

Every geometry value is measured on the real rig and entered once in a station profile
(PL-0533). Until then a profile is ``UNMEASURED`` and nothing here is physical evidence. The
plan only orders moves; it never drives hardware. Unreachable or unsafe shots are refused here,
at plan time, never during a run.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from packlab_core.station_recipe import StationRecipe, StationShot

RIG_KINEMATICS_CONTRACT = "packlab.station-rig-kinematics.v1"
_ARM_SAMPLES = 24
_TRANSIT_STEP_DEG = 0.5
_RISER_SAMPLES = 8
_CHECK_ORDER = (
    "jib_tilt_outside_limits",
    "head_tilt_outside_limits",
    "camera_too_low",
    "clearance_too_small",
    "product_does_not_fit_frame",
)


class RigKinematicsError(ValueError):
    """A shot or move is unreachable or unsafe; ``code`` names why, ``shot`` which shot."""

    def __init__(self, code: str, shot: str = "") -> None:
        super().__init__(f"{code}: {shot}" if shot else code)
        self.code = code
        self.shot = shot


def _finite(value: object, code: str, *, positive: bool = False) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise RigKinematicsError(code)
    if positive and value <= 0:
        raise RigKinematicsError(code)
    return float(value)


@dataclass(frozen=True, slots=True)
class StationGeometry:
    """Jib, head, camera and limits of one rig; all lengths mm, angles degrees."""

    base_distance_mm: float
    pivot_height_mm: float
    arm_length_mm: float
    head_offset_z_mm: float
    jib_tilt_min_deg: float
    jib_tilt_max_deg: float
    head_tilt_min_deg: float
    head_tilt_max_deg: float
    platter_radius_mm: float
    camera_fov_deg: float  # the narrower (vertical) field of view of the lens in use
    park_jib_tilt_deg: float
    min_camera_height_mm: float = 20.0
    table_z_mm: float = -60.0  # surface the platter and the jib stand on (platter top is 0)
    clearance_mm: float = 80.0
    frame_fill: float = 0.85  # product may use at most this share of the half field of view
    transit_speed_mm_s: float = 100.0
    stop_latency_s: float = 1.3  # SDK stop() in a layout, about 0.6-1.3 s (plan section 2)
    source: str = "UNMEASURED"  # becomes OWNER_MEASURED only through PL-0533

    def __post_init__(self) -> None:
        for name in (
            "base_distance_mm",
            "pivot_height_mm",
            "head_offset_z_mm",
            "jib_tilt_min_deg",
            "jib_tilt_max_deg",
            "head_tilt_min_deg",
            "head_tilt_max_deg",
            "park_jib_tilt_deg",
            "min_camera_height_mm",
            "table_z_mm",
        ):
            _finite(getattr(self, name), f"{name}_invalid")
        for name in (
            "arm_length_mm",
            "platter_radius_mm",
            "camera_fov_deg",
            "clearance_mm",
            "transit_speed_mm_s",
            "stop_latency_s",
        ):
            _finite(getattr(self, name), f"{name}_invalid", positive=True)
        if not -90.0 <= self.jib_tilt_min_deg < self.jib_tilt_max_deg <= 180.0:
            raise RigKinematicsError("jib_tilt_limits_invalid")
        if not -90.0 <= self.head_tilt_min_deg < self.head_tilt_max_deg <= 90.0:
            raise RigKinematicsError("head_tilt_limits_invalid")
        if not self.jib_tilt_min_deg <= self.park_jib_tilt_deg <= self.jib_tilt_max_deg:
            raise RigKinematicsError("park_jib_tilt_outside_limits")
        if not self.camera_fov_deg < 170.0:
            raise RigKinematicsError("camera_fov_deg_invalid")
        fill = _finite(self.frame_fill, "frame_fill_invalid", positive=True)
        if fill > 1.0:
            raise RigKinematicsError("frame_fill_invalid")
        if self.table_z_mm > 0.0:
            raise RigKinematicsError("table_z_mm_invalid")
        if not isinstance(self.source, str) or self.source not in {
            "UNMEASURED",
            "SYNTHETIC",
            "OWNER_MEASURED",
        }:
            raise RigKinematicsError("geometry_source_invalid")

    @property
    def pivot(self) -> tuple[float, float, float]:
        return (-self.base_distance_mm, 0.0, self.pivot_height_mm)


@dataclass(frozen=True, slots=True)
class ProductEnvelope:
    """Upright cylinder on the platter centre that holds the product (mm)."""

    radius_mm: float
    height_mm: float

    def __post_init__(self) -> None:
        _finite(self.radius_mm, "product_radius_invalid", positive=True)
        _finite(self.height_mm, "product_height_invalid", positive=True)

    @property
    def target_height_mm(self) -> float:
        return self.height_mm / 2.0

    @property
    def bounding_radius_mm(self) -> float:
        return math.hypot(self.radius_mm, self.height_mm / 2.0)


@dataclass(frozen=True, slots=True)
class JointTarget:
    jib_tilt_deg: float
    jib_pan_deg: float
    head_tilt_deg: float
    head_pan_deg: float

    def as_dict(self) -> dict[str, float]:
        return {
            "jib_tilt_deg": self.jib_tilt_deg,
            "jib_pan_deg": self.jib_pan_deg,
            "head_tilt_deg": self.head_tilt_deg,
            "head_pan_deg": self.head_pan_deg,
        }


@dataclass(frozen=True, slots=True)
class PlannedPose:
    shot: StationShot
    joints: JointTarget
    camera_mm: tuple[float, float, float]
    distance_mm: float
    clearance_mm: float

    def as_dict(self) -> dict[str, object]:
        return {
            "shot_id": self.shot.shot_id,
            "label": self.shot.label,
            "platter_deg": self.shot.platter_deg,
            **self.joints.as_dict(),
            "camera_mm": list(self.camera_mm),
            "distance_mm": self.distance_mm,
            "clearance_mm": self.clearance_mm,
        }


@dataclass(frozen=True, slots=True)
class MotionStep:
    """One unit moves at a time: ``unit`` is "jib", "head" or "platter"."""

    unit: str
    target: dict[str, float]
    then_capture: str = ""  # shot_id captured after this step settles, if any

    def as_dict(self) -> dict[str, object]:
        return {"unit": self.unit, "target": dict(self.target), "then_capture": self.then_capture}


def forward(
    geometry: StationGeometry, joints: JointTarget
) -> tuple[tuple[float, float, float], tuple[float, float, float]]:
    """Camera centre and unit viewing direction for a joint target."""
    t = math.radians(joints.jib_tilt_deg)
    p = math.radians(joints.jib_pan_deg)
    px, py, pz = geometry.pivot
    length = geometry.arm_length_mm
    tip = (
        px + length * math.cos(t) * math.cos(p),
        py + length * math.cos(t) * math.sin(p),
        pz + length * math.sin(t),
    )
    camera = (tip[0], tip[1], tip[2] + geometry.head_offset_z_mm)
    ht = math.radians(joints.head_tilt_deg)
    hp = math.radians(joints.head_pan_deg + joints.jib_pan_deg)
    direction = (math.cos(ht) * math.cos(hp), math.cos(ht) * math.sin(hp), math.sin(ht))
    return camera, direction


def _arm_points(geometry: StationGeometry, jib_tilt_deg: float) -> list[tuple[float, float, float]]:
    t = math.radians(jib_tilt_deg)
    px, _py, pz = geometry.pivot
    length = geometry.arm_length_mm
    points = []
    for i in range(1, _ARM_SAMPLES + 1):
        f = i / _ARM_SAMPLES
        points.append((px + f * length * math.cos(t), 0.0, pz + f * length * math.sin(t)))
    tip = points[-1]
    for i in range(1, _RISER_SAMPLES + 1):  # head riser from the arm tip to the camera centre
        f = i / _RISER_SAMPLES
        points.append((tip[0], 0.0, tip[2] + f * geometry.head_offset_z_mm))
    return points


def _cylinder_distance(
    point: tuple[float, float, float], radius: float, z0: float, z1: float
) -> float:
    radial = math.hypot(point[0], point[1])
    dr = max(radial - radius, 0.0)
    dz = max(z0 - point[2], point[2] - z1, 0.0)
    return math.hypot(dr, dz)


def _clearance(geometry: StationGeometry, product: ProductEnvelope, jib_tilt_deg: float) -> float:
    """Smallest distance from arm, head riser and camera to product, platter or table (mm).

    Negative when a point is below the table surface.
    """
    worst = math.inf
    for point in _arm_points(geometry, jib_tilt_deg):
        worst = min(
            worst,
            _cylinder_distance(point, product.radius_mm, 0.0, product.height_mm),
            _cylinder_distance(point, geometry.platter_radius_mm, -1e9, 0.0),
            point[2] - geometry.table_z_mm,
        )
    return worst


def solve_shot(
    geometry: StationGeometry, product: ProductEnvelope, shot: StationShot
) -> PlannedPose:
    """Inverse kinematics for one shot, with reachability, clearance and frame checks."""
    label = shot.label
    e = math.radians(shot.elevation_deg)
    u = (-math.cos(e), 0.0, math.sin(e)) if not shot.top_down else (0.0, 0.0, 1.0)
    target_z = product.target_height_mm
    px, _py, pz = geometry.pivot
    # Arm tip = target + s*u - head offset; |tip - pivot| = arm length -> quadratic in s.
    w = (0.0 - px, 0.0, target_z - geometry.head_offset_z_mm - pz)
    wu = w[0] * u[0] + w[2] * u[2]
    disc = wu * wu - (w[0] ** 2 + w[2] ** 2) + geometry.arm_length_mm**2
    if disc < 0:
        raise RigKinematicsError("elevation_unreachable", label)
    roots = sorted(
        (r for r in (-wu + math.sqrt(disc), -wu - math.sqrt(disc)) if r > 0), reverse=True
    )  # farther first: more clearance
    reasons: list[str] = []
    for s in roots:
        camera = (u[0] * s, 0.0, target_z + u[2] * s)
        tip = (camera[0], 0.0, camera[2] - geometry.head_offset_z_mm)
        jib_tilt = math.degrees(math.atan2(tip[2] - pz, tip[0] - px))
        head_tilt = -90.0 if shot.top_down else -shot.elevation_deg
        if not geometry.jib_tilt_min_deg <= jib_tilt <= geometry.jib_tilt_max_deg:
            reasons.append("jib_tilt_outside_limits")
            continue
        if not geometry.head_tilt_min_deg <= head_tilt <= geometry.head_tilt_max_deg:
            reasons.append("head_tilt_outside_limits")
            continue
        if camera[2] < geometry.min_camera_height_mm:
            reasons.append("camera_too_low")
            continue
        clearance = _clearance(geometry, product, jib_tilt)
        if clearance < geometry.clearance_mm:
            reasons.append("clearance_too_small")
            continue
        half_view = math.degrees(math.asin(min(1.0, product.bounding_radius_mm / s)))
        if half_view > geometry.frame_fill * geometry.camera_fov_deg / 2.0:
            reasons.append("product_does_not_fit_frame")
            continue
        joints = JointTarget(round(jib_tilt, 6), 0.0, head_tilt, 0.0)
        return PlannedPose(
            shot,
            joints,
            tuple(round(c, 6) for c in camera),  # type: ignore[arg-type]
            round(s, 6),
            round(clearance, 6),
        )
    if not reasons:
        raise RigKinematicsError("elevation_unreachable", label)
    # Name the check that the most promising root got furthest through.
    raise RigKinematicsError(max(reasons, key=_CHECK_ORDER.index), label)


def _check_transit(
    geometry: StationGeometry, product: ProductEnvelope, start: float, end: float, label: str
) -> None:
    """Sample the jib arc from start to end and past end by the stop-latency overshoot."""
    if start == end:
        return
    direction = 1.0 if end > start else -1.0
    tip_mm_per_deg = geometry.arm_length_mm * math.pi / 180.0
    overshoot = geometry.transit_speed_mm_s * geometry.stop_latency_s / tip_mm_per_deg
    stop = end + direction * overshoot
    stop = min(max(stop, geometry.jib_tilt_min_deg), geometry.jib_tilt_max_deg)
    angle = start
    while (stop - angle) * direction > 0:
        angle = angle + direction * _TRANSIT_STEP_DEG
        if (angle - stop) * direction > 0:
            angle = stop
        if _clearance(geometry, product, angle) < geometry.clearance_mm:
            raise RigKinematicsError("transit_clearance_too_small", label)
        camera_z = geometry.pivot[2] + geometry.arm_length_mm * math.sin(math.radians(angle))
        if camera_z + geometry.head_offset_z_mm < geometry.min_camera_height_mm:
            raise RigKinematicsError("transit_camera_too_low", label)


check_transit = _check_transit  # public: a retake moves the jib outside the plan order


@dataclass(frozen=True, slots=True)
class KinematicPlan:
    recipe: StationRecipe
    geometry: StationGeometry
    product: ProductEnvelope
    poses: tuple[PlannedPose, ...]
    steps: tuple[MotionStep, ...]

    def as_dict(self) -> dict[str, object]:
        return {
            "contract": RIG_KINEMATICS_CONTRACT,
            "recipe_id": self.recipe.recipe_id,
            "geometry_source": self.geometry.source,
            "product": {"radius_mm": self.product.radius_mm, "height_mm": self.product.height_mm},
            "poses": [pose.as_dict() for pose in self.poses],
            "steps": [step.as_dict() for step in self.steps],
            "units": "mm_unverified",
            "authority_class": "PLANNED_RIG_MOTION",
            "scan_master_replaced": False,
            "hardware_control_performed": False,
            "physical_validation": "DEFERRED_PL_0533",
        }


def plan_station_run(
    recipe: StationRecipe, geometry: StationGeometry, product: ProductEnvelope
) -> KinematicPlan:
    """Solve every shot and order the moves; refuse the whole plan if any part is unsafe.

    Move order: the jib moves from park (or the previous ring) to the ring pose, then the head
    tilts, then the platter steps through the ring; only one unit moves at a time, so the
    platter never turns while the arm moves. Each jib move is checked along its arc and past
    its end by the distance travelled during a late stop.
    """
    poses = tuple(solve_shot(geometry, product, shot) for shot in recipe.shots())
    steps: list[MotionStep] = []
    jib = geometry.park_jib_tilt_deg
    head: float | None = None
    for pose in poses:
        target = pose.joints
        if target.jib_tilt_deg != jib:
            _check_transit(geometry, product, jib, target.jib_tilt_deg, pose.shot.label)
            steps.append(
                MotionStep(
                    "jib", {"jib_tilt_deg": target.jib_tilt_deg, "jib_pan_deg": target.jib_pan_deg}
                )
            )
            jib = target.jib_tilt_deg
        if target.head_tilt_deg != head:
            steps.append(
                MotionStep(
                    "head",
                    {"head_tilt_deg": target.head_tilt_deg, "head_pan_deg": target.head_pan_deg},
                )
            )
            head = target.head_tilt_deg
        steps.append(
            MotionStep(
                "platter", {"platter_deg": pose.shot.platter_deg}, then_capture=pose.shot.shot_id
            )
        )
    _check_transit(geometry, product, jib, geometry.park_jib_tilt_deg, "park")
    steps.append(
        MotionStep("jib", {"jib_tilt_deg": geometry.park_jib_tilt_deg, "jib_pan_deg": 0.0})
    )
    return KinematicPlan(recipe, geometry, product, poses, tuple(steps))


__all__ = [
    "RIG_KINEMATICS_CONTRACT",
    "JointTarget",
    "KinematicPlan",
    "MotionStep",
    "PlannedPose",
    "ProductEnvelope",
    "RigKinematicsError",
    "StationGeometry",
    "check_transit",
    "forward",
    "plan_station_run",
    "solve_shot",
]
