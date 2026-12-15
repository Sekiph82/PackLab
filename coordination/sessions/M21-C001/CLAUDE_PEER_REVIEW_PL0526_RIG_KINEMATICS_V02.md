# CLAUDE_PEER_REVIEW PL-0526 rig kinematics and safe motion envelope V02 (re-review)

- Reviewer: independent Claude peer reviewer. I did not write the implementation or TASKS.md.
- Diff reviewed: `8316f7ef..ab8ec945` on branch `pl0525-station-setup` (base origin/main e759fdfb)
- Files: `core/src/packlab_core/rig_kinematics.py`, `tests/core/test_rig_kinematics.py`,
  `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md`, `TASKS.md:1031`
- Previous review: `CLAUDE_PEER_REVIEW_PL0526_RIG_KINEMATICS_V01.md`. Its verdict was FAIL,
  blocked by F1 and F2.

## Verdict: PASS_WITH_FOLLOWUPS at ab8ec945

F1 and F2 are fixed, and I checked the fixes myself. F3 is now documented as built. F8 is
fixed. F4, F6 and F7 are recorded in the plan doc as follow-ups. Parts of F5 are still
open (see below). None of the remaining items blocks PL-0526 as a planning-only task.
The task still needs the PL-0517 reconciliation when it is checked, and its claims stay
`mm_unverified` / `DEFERRED_PL_0533`.

## Commands run by this reviewer
- `pytest -q -p no:cacheprovider tests/core/test_rig_kinematics.py test_rig_backend.py
  test_edelkrone_rig.py test_turntable_driver.py test_station_recipe.py`: 94 passed (1.89 s)
- `ruff check` and `ruff format --check` on the changed .py files: clean, already formatted
- I wrote my own probe. It loads the 8316f7ef `rig_kinematics.py` from `git show` into a
  scratch directory and runs it next to the ab8ec945 module. The probe is not committed.

## V01 findings re-checked
- F1 (floor check covers only the camera point): FIXED.
  - `StationGeometry.table_z_mm` (`rig_kinematics.py:79`, default -60) is validated as finite
    (`:97`) and as 0 or below (`:120-121`).
  - `_arm_points` (`:222-234`) now samples the riser between the arm tip and the camera at 8
    points (`:231-233`).
  - `_clearance` (`:246-259`) adds `point[2] - table_z_mm` for every arm, riser and camera
    point. It is used both at the pose (`:295`) and at every transit sample, including the
    overshoot (`:333`). So the table check covers the pose and transit.
  - Riser sampling also covers a negative `head_offset_z_mm`, where the camera is below the tip.
  - Non-tautology check: the 8316f7ef code ACCEPTS the reproduced case (jib -86.06 deg,
    camera z 300.9). On ab8ec945 the minimum point z is -99.05 mm and the clearance is -39.05 mm,
    so the case is refused with `clearance_too_small` on `e10-s01`. The new test
    (`test_rig_kinematics.py:168-185`) asserts that refusal. It also asserts that the same pose
    is accepted over a deep table (-1000 mm), which shows that the table term, and not some
    other check, is what refuses.
- F2 (TASKS line said constant distance): FIXED. `TASKS.md:1031` now reads "per-ring camera
  distance (a fixed-length jib cannot keep it constant), frame-fit check". This matches the plan
  doc and the module docstring.
- F3 (lift, move and lower not done): DOCUMENTED. The as-built note in the plan doc (lines
  116-121) says that one jib arc, checked every 0.5 deg plus the overshoot, replaces the
  lift/move/lower legs while jib pan is 0. The older "Transit safety" bullet (lines 122-126)
  still describes lift/move/lower. A reader can reconcile the two through the as-built note,
  but deleting or marking that bullet would be cleaner (INFO).
- F4 (overshoot clamped silently at a joint limit): RECORDED as a PL-0533 follow-up in the
  as-built note. The code is unchanged (`:327`).
- F5 (test gaps): PARTLY CLOSED.
  - Closed: the floor case is tested (`:168-185`), and per-shot `camera_too_low` is tested
    (`:188-192`).
  - Still open: no test raises `transit_clearance_too_small` (`:334`), and no test uses a
    non-zero `jib_pan`/`head_pan` in `forward`.
  - My probe with `head_offset_z_mm=-100` on the synthetic rig is refused with
    `product_does_not_fit_frame`, not a clearance code. A negative offset therefore does not
    reach the clearance branch on this geometry, and it has no test of its own. LOW follow-up.
- F6 (park pose never checked; speed basis is the tip): RECORDED for the park pose. The
  meaning of `transit_speed_mm_s` (tip speed) is still not stated in the code. INFO.
- F7 (payload): RECORDED (PL-0527/PL-0533). PL-0527 does not model it either. Carry it to
  PL-0533.
- F8 (robustness and labels): FIXED.
  - `source=["SYNTHETIC"]` now gives `geometry_source_invalid` because of an `isinstance(str)`
    guard (`:122-127`). There is a test at `:198-199`.
  - `KinematicPlan.as_dict` adds `authority_class: PLANNED_RIG_MOTION` and
    `scan_master_replaced: False` (`:357-358`), with assertions at `test_rig_kinematics.py:94-95`.

## New observations (this review)
- N1 INFO: the table term shares the 80 mm `clearance_mm` margin. With the defaults
  (table -60), this coincides with `min_camera_height_mm` = 20 for the camera. A refusal
  caused by the table is reported as `clearance_too_small`, not as a separate code. That is
  acceptable, but a `below_table` / `table_clearance_too_small` code would make operator
  messages clearer.
- N2 INFO: nothing in the diff touches authority. The recipe, PackScan and Scan Master are not
  touched. `station_recipe.py` is unchanged. There is no personal data, no local path and no
  secret in the diff.

## Limits
This is a code, test and doc review only. The geometry is synthetic. Nothing ran on the real
JibPLUS, head or turntable. I did not observe a CI run for ab8ec945.
