# CLAUDE_PEER_REVIEW PL-0531 Capture Station page - V02

- Reviewer: independent Claude reviewer subagent (did not write the code or TASKS.md)
- Scope: `git diff c661e72e 742a2a7b` (V01 fixes), re-checked against V01 findings F1-F10
- Date: 2026-12-15
- Verdict: **PASS_WITH_FOLLOWUPS** (all V01 findings are resolved; one new Medium data-integrity follow-up, N1, must close before any real-rig run, so in PL-0532 or before PL-0533)

## Evidence I gathered myself
- Focused tests at HEAD 742a2a7b, run by me: `tests/core/test_station_run.py tests/studio/test_capture_station_view.py tests/core/test_station_package.py tests/core/test_station_build.py`, offscreen Qt, project venv: **45 passed in 79.66 s** (41 before, plus 4 new tests). Basetemp `.claude/scratch/rv531` deleted afterwards.
- My probe scripts against 742a2a7b (same scratch folder, deleted) are summarised per finding below.

## V01 findings re-checked

| V01 | Status | Evidence |
|---|---|---|
| F1 HIGH recover without park/transit check | RESOLVED (residual N1) | `station_run.py` `recover()` reads the jib and runs `check_transit(reading -> next planned jib target or park)` before acknowledge/reset; a refusal raises and keeps the latch. New test `test_recover_checks_the_swing_from_where_the_arm_stands` stubs `check_transit` to refuse and asserts its arguments, then the real path recovers and completes. The stub is justified: my probe shows that with `SIMULATED_GEOMETRY` and an 80x400 mm product, every swing I tried (120, 100, 60, 30, -85 deg to the first ring at -73.28 deg) is legitimately clear, so only a stub can drive the refusal. The test is not tautological because it asserts the start (the reading, 100) and the end (the first plan jib target). |
| F2 MED Connect wipes latch | RESOLVED | `connect_devices` refuses while the runner or rig is latched ("Recover first"). Test `test_connect_does_not_wipe_a_latched_stop` asserts the same rig object and Recover enabled. |
| F3 MED stale busy on last repaint | RESOLVED | `_busy()` reads `_working`, which the worker clears before its final `emit`. Probe: with a thread that lingers 0.2 s after its target, Resume is enabled after Recover (V01: stayed disabled). |
| F4 MED idle e-stop AssertionError without plan | RESOLVED | The idle path latches the rig and needs no runner; the page derives ESTOP from the rig latch, and the rig-only Recover does acknowledge, reset and `home(park)` (which refuses an arm off park). Test `test_emergency_stop_without_a_reachable_setup_latches`. |
| F5 MED provenance from live widgets | RESOLVED | `StationDevice` is snapshotted at Connect; the simulated camera is fixed as "PackLab / Simulated camera (SYNTHETIC)"; `rig_info` is always `simulated`/SYNTHETIC. Test `test_package_records_the_devices_as_connected` changes the combo and model after connecting and checks the package JSON. The hot-folder camera's make/model are still operator-entered at Connect, which is acceptable for a real camera. |
| F6 LOW busy e-stop not shown | RESOLVED | `_estop_pending` latches when the work returns (`_refresh` calls `emergency_stop()` once the worker is idle). Probe: e-stop during a 0.3 s non-moving job gives rig `ESTOP_LATCHED`, runner `estop` and Recover enabled. Minor: while the job is still running, the label still says "Ready" (see N2). |
| F7 LOW non-latching fault stuck | RESOLVED | `recover()` acknowledges and resets only if the rig is latched; otherwise it runs the transit check and re-homes. |
| F8 LOW kinematics error class name | RESOLVED | `RigKinematicsError` is caught and shown as "Refused: code shot". |
| F9 LOW loose cross-thread test | RESOLVED | The test now asserts `RunState.ESTOP`. |
| F10 INFO | Partly addressed | A malformed feature flag is treated as off in `_refresh`. The Esc/Space focus scope is deferred to PL-0532, which is acceptable. |

## New findings

### N1 - MEDIUM (follow-up, before any real rig run) - After Recover with the arm moved off-plan, the next photos get a wrong pose prior and a stale "reported" joint
`core/src/packlab_core/station_run.py` `recover()` (transit check only) together with `_capture()` (`joints_reported=dict(self._joints)`, `pose=pose`).
When the next step after the interrupted cursor is a head or platter step (the e-stop came between steps inside a ring), `recover()` only checks the swing to the next ring's jib target. It does not require the jib to still be at the current ring's planned angle. Probe: e-stop after shot 1, jib moved by hand from -73.28 deg to -48.29 deg, Recover accepted, run completed. Shot 2 was recorded with the planned pose jib -73.28 and `joints_reported` jib -73.26: a value read before the e-stop, not at capture. So the package claims a reported joint that was never measured, and the PL-0530 pose prior for the remaining shots of that ring is off by 25 deg. This is not a collision issue, because the transit to the next jib target is checked. It is a metric and traceability issue: the station package would carry wrong reported joints.
Fix:
- In `recover()`, when the next step is not a jib move, require `|reading - current planned jib| <= rig.tolerance_deg` (or queue a checked jib re-approach step).
- In `_capture()`, record `joints_reported` from a fresh `rig.arm.read()` rather than from `_joints`.
- Add a test with the arm moved off-plan mid-ring.
Today only the simulated station connects, so this cannot reach a real package yet.

### N2 - LOW - Pending e-stop is not visible while the worker finishes
`capture_station_view.py` `emergency_stop()` busy branch and `_refresh`. Between the press and the end of a long non-moving job (a hot-folder shoot of up to 60 s, or finish), the label still shows the previous state. The press did reach the rig (request flag), and nothing moves. Suggest a "Stopping..." line when `_estop_pending` is set.

### N3 - INFO
- `_refresh` maps any rig latch with no latched runner to ESTOP text, including a rig FAULT. This is cosmetic; the runner covers the usual FAULT path.
- The V01 review file was committed in 742a2a7b with the builder response appended. This file (V02) is not committed by me.

## Confirmed unchanged and correct
- The edelkrone rig still cannot connect (`connect_devices` returns before building anything for a non-simulated choice; geometry is SYNTHETIC only).
- Gap-package rules, the dry-run refusal, stop-while-paused and shutdown-on-close are unchanged from V01 and still tested.
- The one new string has a Turkish entry, and the AST i18n test passes.
- The fix diff contains no private data (owner name, local paths, UUIDs).

## Acceptance note
The code review is PASS_WITH_FOLLOWUPS. PL-0531 still requires the owner real-app check per TASKS. The screenshots in `.claude/scratch/pl0531app` are builder evidence of a SYNTHETIC simulated run only, and I did not reproduce them. N1 should be tracked (PL-0532 safety/fault handling is the natural place) and closed before PL-0533 connects real hardware.

## Builder response (Claude, main session)

- N1: fixed before merge. `recover()` remembers the last planned jib and head steps (`_rejoin`); the jib swing from the reading to the last planned jib angle is checked; on resume `run()` executes those steps first (stop/e-stop still win), so the next photos are taken at, and record fresh readings of, the planned ring. Test `test_resume_after_recover_returns_to_the_planned_ring_first` reads the arm at shutter time; it fails without the fix and passes with it.
- N2: the run label shows "Emergency stop requested: waiting for the current step to end." while a pressed e-stop waits on non-moving work (TR entry added).
- N3: left as is (cosmetic); the V01 file was committed on purpose as the review record, as for earlier tasks.
