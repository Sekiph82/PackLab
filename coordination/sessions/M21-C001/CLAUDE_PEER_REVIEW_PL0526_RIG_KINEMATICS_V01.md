# CLAUDE_PEER_REVIEW PL-0526 rig kinematics and safe motion envelope V01

- Reviewer: independent Claude peer reviewer (did not author the implementation or TASKS.md)
- Diff reviewed: `66bea6a1..8316f7ef`, branch `pl0525-station-setup`,
  commit 8316f7ef83487522e7d5a77775a4ce0563e8f216
- Files: `core/src/packlab_core/rig_kinematics.py` (new, 403 lines),
  `tests/core/test_rig_kinematics.py` (new, 163 lines),
  `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md` (distance-policy correction)
- Acceptance sources: `TASKS.md:1031` (PL-0526) and the plan section "PL-0526 Rig kinematics
  and safe motion envelope"

## Verdict: FAIL (CHANGES_REQUIRED) at 8316f7ef

The kinematics maths is correct and the honesty labels are correct. However, the plan lists
floor clearance as a plan-time refusal, and that check is only partly done. The floor and
height check looks only at the camera point. The arm tip and head body, which sit below the
camera when `head_offset_z_mm > 0`, are never checked against the floor. A plan can be accepted
with the head below the platter-top plane (F1, reproduced). The TASKS line also still states
"constant camera distance", which contradicts the corrected plan doc (F2). A re-review after
F1 and F2 can give PASS_WITH_FOLLOWUPS, with F3-F8 left as follow-ups.

## Commands run by this reviewer
- pytest on test_station_recipe.py, test_multi_ring_capture_recipe.py and test_rig_kinematics.py -> 58 passed
- `ruff check` and `ruff format --check` on rig_kinematics.py and test_rig_kinematics.py -> clean, already formatted
- Independent probe scripts in a scratch directory (not committed). They recompute
  |tip - pivot| for every pose, check frame fit, and brute-force a geometry search for
  floor violations.

## Maths verified independently
- Inverse quadratic (`rig_kinematics.py:256-264`): tip = target + s*u - (0,0,h), and
  |tip - pivot| = L, give s^2 + 2(w.u)s + |w|^2 - L^2 = 0 with w = target - (0,0,h) - pivot. The
  code matches this (u is a unit vector, w_y = 0). I recomputed |tip - pivot| for all 81 poses on
  the synthetic rig, and it equals 1200.0000 mm every time. Only positive roots are kept, and the
  farther root is tried first.
- Forward kinematics (`:193-210`) is an independent formula, so the round-trip test
  (`test_rig_kinematics.py:56-68`) is not tautological. It checks the camera position, the
  distance, that the view direction points at the target (dot = 1), and that the elevation
  recovered from the direction equals the shot elevation.
- Head tilt sign: `head_tilt = -elevation` (`:270`). With hp = 0 the direction is
  (cos, 0, sin(-e)), which looks down and towards +x. The camera sits at x = -s*cos(e), so it
  looks towards the platter axis. This is correct. Top-down is -90, which gives direction
  (0, 0, -1) (verified by the test at `:161-163`).
- Clearance (`:226-244`): the point-to-finite-cylinder distance is correct. The platter is
  modelled as a column of radius `platter_radius_mm` from z = -1e9 to 0. This covers the platter
  and anything directly under it, but nothing outside that radius.
- Frame fit (`:284-287`): asin(bounding_radius / s) is compared with frame_fill * fov / 2,
  which is a conservative bounding-sphere test. My probe for e10 gives 14.37 deg against a limit
  of 22.95 deg, which matches.
- Transit and overshoot (`:302-322`): overshoot in degrees = speed * latency / (L * pi / 180).
  The arc is sampled every 0.5 deg from the start, past the end by the overshoot, then clamped
  to the joint limits. The test at `:114-120` shows that a slow speed passes and a fast speed is
  refused with `transit_camera_too_low`, so the overshoot really changes the outcome.
- Distance policy: on the synthetic rig the 6 distances are 868, 688, 611, 576 and 570 mm, plus
  1300 mm for top-down. The plan-doc correction (a fixed-length jib cannot hold a constant
  distance) is mathematically right, and the test at `:51-53` asserts that the distances differ.
- Ordering (`:357-388`): only one unit moves per step. The platter is the only unit with
  `then_capture`. The jib moves 7 times (5 rings, top-down, park). The test checks that the
  capture order equals the recipe order. Honesty: the geometry `source` must be one of
  UNMEASURED (the default), SYNTHETIC or OWNER_MEASURED. The plan dict carries
  `units: mm_unverified`, `hardware_control_performed: False` and
  `physical_validation: DEFERRED_PL_0533`. The tests label their geometry SYNTHETIC. There is
  no hardware claim.

## Findings

### F1 MEDIUM (acceptance gap, reproduced): the floor check covers only the camera point; the arm tip and head body can go below the floor
`rig_kinematics.py:277` (`camera[2] < min_camera_height_mm`) and `:320-322` (the transit check
also tests only camera z). With `head_offset_z_mm > 0` the arm tip, and the head and riser
between the tip and the camera, sit *below* the camera. `_clearance` (`:235-244`) checks those
points only against the product cylinder and the platter column (radius 225 mm). Nothing checks
them against a floor or table plane outside the platter radius. The plan requires "minimum
clearance to the product cylinder, **floor**, turntable rim".
Reproduced: `StationGeometry(base_distance_mm=600, pivot_height_mm=300, arm_length_mm=400,
head_offset_z_mm=400, jib_tilt -89..179, head -90..30, platter_radius_mm=225, fov 60,
frame_fill=1.0)` with recipe `(10 deg,)` x 4 stops and no top-down gives a plan that is
accepted with no refusal. The camera is at z = 300.9 mm and the arm tip at z = -99.1 mm, which
is below the platter-top plane, at x = -572 mm.
Related: only the tip and the camera are sampled on the vertical riser (`:222`). If the riser
spans the product's height range while both ends lie outside it, the clearance distance is
overestimated by up to the vertical end gap.
Fix: apply the floor or minimum-height test to every point from `_arm_points`, at the pose and
in transit. Better, add an explicit floor or table z (and its height under the platter top) to
`StationGeometry`. Sample the tip-to-camera riser as well. Add a test for the reproduced case.

### F2 LOW (tracker inconsistency): the PL-0526 TASKS line still says "at constant camera distance"
`TASKS.md:1031`. The plan doc (`PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md`, distance-policy
bullet) and the module docstring (`rig_kinematics.py:16-18`) now say that a constant distance is
impossible with a fixed-length jib. The task cannot be checked against a line that it contradicts. The
coordinator should correct the line (for example "per-ring distance with frame-fit check")
before PL-0526 is marked `[x]`, together with the PL-0517 reconciliation.

### F3 LOW (plan item silently not done as written): no "lift, move, lower" between rings
The plan says: "between rings the arm first lifts to a safe height above the product cylinder,
then changes tilt/pan, then lowers to the next ring. Every intermediate point is checked". The
code makes one direct jib-tilt arc per ring change (`:363-370`) and checks every 0.5 deg of
that arc. Because `jib_pan` is always 0 (`:288`), the jib has only one degree of freedom and the
checked arc is a reasonable equivalent. But the plan doc was not updated to say so, and no lift
or "safe height" step exists. Either document that the checked single arc replaces the
lift-move-lower sequence, or implement the sequence once jib pan is used.

### F4 LOW: overshoot past a joint limit is clamped silently
`:311-312`. The stop point after overshoot is clamped to `[jib_tilt_min, jib_tilt_max]`. My probe
with `transit_speed_mm_s=1e6` (overshoot of about 1 km of tip travel) passes, because the whole
clamped range happens to be clear. This is only safe if the limits are hard mechanical stops. If
they are software limits, an overshoot beyond them is never checked. Suggestion: refuse with a
named code (such as `transit_overshoot_beyond_limit`) when the unclamped stop lies outside the
limits, or record in the profile (PL-0533) that the limits are hard stops.

### F5 LOW (test gaps)
`tests/core/test_rig_kinematics.py`:
- `transit_clearance_too_small` (`rig_kinematics.py:319`) and the per-shot `camera_too_low`
  (`:277-278`) are never raised by any test.
- No test covers the floor case in F1.
- No test covers a negative `head_offset_z_mm` (camera below the arm tip), which is the case
  where the camera *is* the lowest point.
- No test covers a non-zero `jib_pan` or `head_pan` in `forward`. `_clearance` ignores pan
  (`:220` puts y = 0), so pan support is only latent.

### F6 INFO: the transit sampling step and speed basis
A 0.5 deg step with L = 1200 mm gives a chord of about 10.5 mm, so a contact between samples
could be missed by up to about 5 mm, which the 80 mm margin covers. The overshoot uses the arm-tip
arc speed (`:309`). The camera radius from the pivot differs when the head offset is non-zero.
State that `transit_speed_mm_s` means the tip speed, or use the largest radius. The park pose
itself is never checked (sampling starts at park + 0.5 deg).

### F7 INFO: payload is not modelled
TASKS mentions products of about 3.5 kg. `ProductEnvelope` has no mass, and the jib or turntable
payload is not checked. This probably belongs to PL-0533 or PL-0527. Record it so that it is not
lost.

### F8 INFO: robustness and labels
- `source=["x"]` raises `TypeError` (an unhashable value in the set test at `:117`), not
  `RigKinematicsError`.
- `KinematicPlan.as_dict` (`:333-344`) has no `authority_class` field (for example
  `PLANNED_MOTION_ONLY`) and no `scan_master_replaced: False`, although `StationRecipe.as_dict`
  has both. This is cosmetic, but it would keep authority labelling the same across PL-0525 and
  PL-0526.

## Checks that passed
- Recipe, PackScan and Scan Master authority are untouched. `station_recipe.py` and the v1
  `multi_ring_capture_recipe.py` are unchanged in this commit.
- Refusals happen at plan time with named codes and shot labels. Refusing any shot refuses the
  whole plan (`:357`). The code reports the check the best root got furthest through
  (`:296-299`).
- Geometry validation rejects NaN, bool, non-positive, inverted-limit, out-of-range park, fov
  of 170 deg or more, and frame_fill outside (0, 1] (tests at `:136-152`).
- Public-repo hygiene: the diff contains no personal names, local paths, secrets or supplier data.

## Limits
This review covers the code and docs only. The geometry is synthetic. Nothing was measured on the
real JibPLUS or turntable, and nothing ran on hardware. No CI run was observed for 8316f7ef.
