# CLAUDE_PEER_REVIEW PL-0532 capture station safety and faults (software half), V01

- Reviewer: independent Claude Code reviewer subagent (not the builder; no code written by me).
- Branch `pl0532-safety-faults`, head 1ba811d3, base c789753e (`git diff origin/main...HEAD`, 13 files, +499/-14).
- Date: 2026-12-16. All runs are SIMULATED/SYNTHETIC. No hardware evidence is claimed.

## Verdict: CHANGES_REQUIRED

Required before merge: F1, F2, F3 (all small). F4..F12 are follow-ups.
The core safety idea holds. No motion starts without home, a battery check and (in the runner) a transit check. The Pause key and the status-bar stop work. L1 and L2 are fixed.
But the shot that gets marked failed is wrong in several paths. The reconnect path clears the rig latch before the position is known or checked. The audit log misses the operator's own idle e-stop.

## Tests run by me
`PYTHONPATH="core/src;apps/windows-studio/src;tests/core" QT_QPA_PLATFORM=offscreen .venv python -m pytest -p no:cacheprovider -q tests/core/test_station_faults.py tests/core/test_station_run.py tests/core/test_rig_backend.py tests/core/test_edelkrone_rig.py tests/studio/test_capture_station_view.py tests/studio/test_studio_setup_view.py`
-> **78 passed in 62.98 s**. Basetemp `.claude/scratch/rv532` deleted afterwards (with the probes).
I did not check CI myself.

Probes (scratch, deleted) on the simulated rig:
- P1: a run is STOPPED with 3 good shots and 1 failed shot. Retry of the failed shot hits a link drop. Result: an untouched PENDING shot is marked FAILED with `not_connected`, and the `fault` event names it. The retried shot keeps its old `photo_missing` error.
- P2: a link drop, then the hand-moved arm makes `check_transit` refuse after the reconnect. Rig state: IDLE, `homed=False`, `fault_code=None` (the latch is cleared). Runner state: FAULT. `runner.run`/`runner.home`/`rig.execute` are all refused, and no arm command is sent. A second Recover after the arm is moved back works, and the run completes 9/9.
- P3: a link drop, then the unit is still held at the reconnect (`sdk_already_connected`). Rig: DISCONNECTED, `fault_code=None` (the latch is cleared, the position was never read). Runner: FAULT.
- P4: audit path not writable. The run COMPLETEs 9/9, and `audit_error=PermissionError`.
- P5: a stall fault, Recover, then a low battery on the rejoin. Now two shots are FAILED: the first one and the next, never-attempted one.
- P6: e-stop asked during a rejoin with steps left. Result: ESTOP, rig ESTOP_LATCHED.
- I also read the SDK 0.1.6 wheel (`.local-data/vendor/edelkrone-sdk-0.1.6`, read-only, not installed). It has `DeviceStatus.battery_percent: float | None` (`edelkrone/api/status.py:68`; "A tripod is powered from the mains and reports none") and the reason string `"already_connected"` (`api/connect.py:363`). The field and the code names used here are real.

## Findings

### F1 (MEDIUM, required): the shot marked failed is "the first PENDING shot", not the shot being worked on
`core/src/packlab_core/station_run.py:212-214` (`_rig_stopped`), called from `home` (:240-241), the rejoin loop (:331-333), `run` (:356-358) and `retry` (:432-433).
- In **retry** (P1): a fault during the retry of shot X in a STOPPED run marks an unrelated, never-reached shot Y as FAILED with the fault code. The audit/log `fault` event names Y. X keeps its stale error. If the operator then stops and finishes with gaps, the package `run_log` records Y as `shot_failed` with a motion code instead of `shot_skipped` (`finish`, :457-459). That is a provenance error. In a COMPLETE run the event gets `shot_id: None` and X's error is not updated.
- With **repeated faults before the retake** (P5, e.g. a low battery on the rejoin), each new fault marks one more innocent shot, because the earlier one is now FAILED, not PENDING.
- A fault in **runner.home** (e.g. a turntable home failure) marks shot 0 FAILED before any shot was attempted.
- The normal resume path self-heals, because the plan re-captures those shots, so the end state of a completed run is right. The audit trail and stopped/partial runs are wrong.
- Fix: pass the shot explicitly. In run/rejoin it is the `then_capture` of the first step at or after `_cursor`. In retry it is `shot_id`. In home it is none. Mark that shot only. Add tests for a fault during retry and for two faults before the retake.

### F2 (MEDIUM, required): the reconnect path in `recover` clears the rig latch before the arm position is read or checked
`station_run.py:264-272` and the refused branch at :297-303. The docstring at :252 says "An unsafe swing keeps the latch".
- On a link or layout loss, `recover` disconnects, then runs `reset(acknowledge())` (latch gone), then `connect()`, then reads, then `check_transit`.
- If the connect fails (P3), the read is None or `position_not_trusted`, or the transit check refuses (P2), the rig is left IDLE or DISCONNECTED with `fault_code=None` and the arm in an unknown or known-unsafe pose.
- Motion is still impossible today:
  - `homed=False`, so `execute` is refused (`not_homed`).
  - The runner stays FAULT, so `runner.run`/`runner.home` are refused, and the page keeps Home/Start disabled because `_latched()` counts the runner state.
  - So this is not an exploitable path in the current UI. But the rig-level guarantee now depends on the runner's state.
  - `StationRig.home()` without `park` (used by recover) does not check where the arm is. Any other caller of the rig (a PL-0533 calibration page, a script) would see an unlatched, IDLE rig and could home it and then `execute` a jib move with no transit check (transit checks live only in the runner).
- The comment at :300 admits that "the missing home" is the guard. That contradicts the docstring.
- Fix (small): after the reconnect, if the read fails or `check_transit` refuses, latch FAULT again. Use a public `StationRig.latch_fault(code)` that stops the units and sets FAULT/`homed=False`, so the next Recover needs a new acknowledgement. Or allow a latched rig to re-link without clearing the latch. Add a test that `rig.state` is FAULT after a refused reconnect-recover.

### F3 (MEDIUM, required): the audit log misses the operator's idle e-stop (status-bar button, Pause key, page button when not busy)
`apps/windows-studio/src/packlab_studio/capture_station_view.py:488-494`.
- When the page is not busy, for example a PAUSED run (the usual moment to hit stop), `emergency_stop` sets `runner.state = ESTOP` and does `runner.log.append({...})` directly. It does not go through `StationRunner._event`, so nothing is written to `<run>.audit.jsonl`, and the entry has no `at` time.
- The audit then shows `run_paused` followed by `recovered` with no e-stop between them. That is the event a safety audit most needs.
- Also not audited:
  - the `shot_failed`/`shot_skipped` entries that `finish` adds (station_run.py:457-459);
  - rig-level `acknowledge`/`reset`/`connect`/`disconnect` records, which go only to `StationRig.log`.
- Fix: add a runner method (e.g. `latched_while_idle(code)`) that uses `_event` (and, after F1, the shot rule). Optionally mirror the rig's acknowledge/reset records into the audit.

### F4 (LOW): what the audit records for a move does not fully match "command, target, reported position, settle time"
`station_run.py:172-183`.
- Moves are logged only when they succeed. A faulted move has a `fault` event with the step index, but no target and no last reported position.
- For head moves, `target` uses plan names (`head_pan_deg`) while `reported` uses SDK names (`pan_deg`). I saw this in a probe audit line.
- There is no header (run id, plan/recipe digest, rig/profile, operator).
- Lines are not fsynced, so a power cut (the primary e-stop) can lose the last lines.
- Suggest:
  - log `target` with the rig's axis names, or both;
  - add a `move_failed` entry with the step, target and the last reading;
  - write a header line;
  - call `flush`/`os.fsync` per line (cheap at this rate).

### F5 (LOW): the battery check covers only the arm (head and jib), not the HeadONE turntable
`core/src/packlab_core/rig_backend.py:223-225`, `edelkrone_rig.py:229-231`.
- The plan says "lowest unit". The SDK exposes `battery_percent` for HeadONE too, but `EdelkroneTurntableTransport` does not read it, and `home()` (which moves the platter) has no battery check.
- A NaN reading passes the `isinstance` filter and then `NaN < 20` is False, so it silently passes. Treat a non-finite value as low or unknown.
- The head battery is a 4-bit value (`(ptr[17]&0xF)*100/15` in the SDK), so it moves in steps of about 6.7 %. What a unit on an adapter or LP-E6 dummy reports (possibly 0, which would block every step) stays for PL-0533, as the plan already says.

### F6 (LOW): the fault help is incomplete or unreachable for some codes
`capture_station_view.py:90-110`.
- `sdk_dropped` (the SDK maps a lost session to `dropped`, `api/errors.py:75`) has no help entry. The same goes for `position_not_trusted`, `arm_position_unknown`, `unit_not_idle_on_connect`, `arm_not_at_park` and `unexpected_*`.
- The `sdk_already_connected` help is never shown today:
  - it only happens at connect;
  - in the reconnect-recover path the error becomes "Refused: sdk_already_connected" while the runner's `fault_code` stays the original code;
  - the rig's `fault_code` is None after the reset (P3).
- After a refused recover, `runner.fault_code` is overwritten with the `transit_*` code (station_run.py:301). The original fault (e.g. `battery_low`) is no longer shown, although the rig may still hold it.

### F7 (LOW): the fake-SDK "unit busy" injection is missing
- The plan asks for faults injected "in the simulator and the fake SDK".
- `busy_on_connect` raises the finished code `sdk_already_connected` straight from `SimulatedArm`. So `test_a_unit_held_by_another_program_is_refused_on_connect` does not exercise `_sdk_code` mapping the SDK reason `already_connected`.
- Add a `FakeSdk` connect that raises `FakeError("already_connected")` in `tests/core/test_edelkrone_rig.py`.

### F8 (LOW): test gaps
- `test_station_stop_is_on_every_page_once_connected` presses Pause but never clicks the status-bar button.
- No test covers Pause while the run is busy (the request path).
- No test covers e-stop during a retry, or audit content for e-stop/recover_refused.
- `test_a_first_ring_at_park_is_rejoined_at_park` checks only `_rejoin[0]` and does not resume the run to completion.
- `test_low_battery_...` swaps `rig.arm._faults`, a private field. That is acceptable for a simulator.

### F9 (LOW): L1 side effect
- `station_run.py:337-348`: a Stop requested during the last capture now ends STOPPED instead of COMPLETE. Finish allows both, so this is harmless.
- When the rejoin loop breaks on a Stop (:327-328), `_rejoin` is left set on a STOPPED runner. Today it is unreachable (run refuses STOPPED, and Home makes a new runner), but clearing it would be tidier.

### F10 (INFO): Pause shortcut and status-bar button
- `shell.py:776-791`. No other `Key_Pause` binding exists in Studio. Esc/Space stay page-scoped (`WidgetWithChildrenShortcut`), so there is no ambiguity.
- `ApplicationShortcut` also fires while a modal dialog (e.g. the finish-gaps confirm) or another Studio window has focus. That is good for an e-stop.
- The status bar is never hidden; full screen keeps it. The button is shown on connect and never hidden (there is no disconnect action on the page), which is acceptable.
- Many laptop keyboards have no Pause key (Fn combinations). The SAFETY_NOTE and tooltip could add "or the red Stop station button".
- With no station connected, Pause does nothing (`rig is None`), as it should.

### F11 (INFO): TR texts
- Every new string has a TR entry (the test covers FAULT_HELP values and the two shell strings). The Studio Setup strings are covered by the passing setup test.
- The Turkish is correct and natural, with one wording suggestion. "One switched power strip" -> "Anahtarlı tek bir priz" (`i18n.py:1323`) says "a switched socket". "Anahtarlı tek bir grup priz" or "anahtarlı çoklu priz" says "power strip" more exactly; the same applies to "prizden"/"prizi" in the two step texts.
- No private data in the diff: no MAC addresses, names, suppliers or paths. The operator id is the generic "studio-operator".

### F12 (INFO): L1 and L2 fixes
- **L1** (station_run.py:326-348): the e-stop/stop check now runs before the end-of-plan check, and the rejoin loop breaks on a pending e-stop/stop. On the old code the test `test_e_stop_asked_while_rejoining_with_no_steps_left_still_latches` would return COMPLETE, so the test is not tautological. P6 confirms the case with steps left. Correct.
- **L2** (:281-284): when no jib step has run yet but `_cursor > 0`, a park jib step (`jib_pan 0`) is rejoined. That is right, because `home` requires the jib at park, and the transit target becomes park. On the old code the test would fail (the rejoin started with the head). Correct.

## Answers to the coordinator's safety questions
1. Can the reconnect path move a unit without a transit check? No. Every move after it needs `home()`, which comes only after `check_transit` passes. The only motion before that is `rig.connect` (stop-if-moving) and, after the check, the platter homing.
   Can it clear a latch while the arm position is unknown? **Yes**: P2/P3, see F2.
2. Is the rig really unable to move after a refused transit check that follows a reconnect? Yes, through the runner and the page: not homed, runner FAULT, Home/Start disabled. But the rig itself is unlatched (F2).
3. Is the battery check placed so no motion starts on low battery? Yes. It is inside `execute`, after the idle/e-stop checks and before any `send_to`/`rotate_to`, so retry and rejoin are covered too. `None` is skipped, which is harmless. NaN is a gap, and the turntable battery is not covered (F5).
4. Is marking the shot failed correct for every fault? **No** for retry, home and repeated faults before the retake (F1). For e-stop and run-path faults it marks the next shot, which is then retaken.
5. Is the audit log complete and safe on a write failure? Safe on a write failure (P4: shown, logged once, the run continues). Not complete: see F3 and F4.
6. Does Pause conflict with anything, and does the status-bar button work on every page? No conflict. The button works on every page (F10).
7. TR complete and correct, no private data? Yes, with one wording suggestion (F11).
8. Are the L1 and L2 fixes correct? Yes (F12).

## Note
The worktree showed uncommitted edits by another session (`build_model.py`, `station_masks.py`, `tests/core/test_station_masks.py`, `tests/studio/test_build_station.py`) while I worked. They are not part of this review, and I did not touch them. This file is not committed by me.

## Builder response (V01 -> V02)
The uncommitted edits noted above were the builder's PL-0530 OpenMVS-mask work. They were set aside and are not part of PL-0532.

- **F1 fixed.** `_rig_stopped(error, shot_id)` now receives the shot being worked on:
  - in `run` and the rejoin, the next capture at or after the cursor;
  - in `retry`, the retried shot;
  - in `home`, none.
  - A DONE shot is never marked.
  - Tests: `test_a_fault_during_retry_marks_only_the_retried_shot` (the old code left the retried shot `photo_missing`), and the low-battery test now checks that a second fault marks no other shot.
- **F2 fixed.** `StationRig.latch_fault(code)` is new, and `_fault` uses it. A recover refused by the transit check, an unknown arm position, or a failed reconnect or read now latches the rig in FAULT again (unless it is already e-stop latched) through `_refuse_recover`. The docstring is corrected.
  - Tests: `test_a_refused_recover_leaves_the_rig_latched` (rig FAULT, not homed, `home()` refused, then recovers to the end) and `test_a_failed_reconnect_leaves_the_rig_latched` (busy unit on reconnect).
- **F3 fixed.** The idle e-stop now goes through `StationRunner.record_emergency_stop()` and lands in the audit with time, step and shot.
  - The rig's own records (connect, stop, emergency_stop, fault, acknowledge, reset) since the runner was made are audited as `rig_<event>`.
  - The `finish` gap entries are audited too.
  - Tests: `test_an_operator_e_stop_while_idle_and_the_recover_are_audited` (order: run_paused, emergency_stop, rig_acknowledge, rig_reset, recovered, run_complete). The Studio test now clicks the status-bar button with a run set up and checks the audit.
- **Follow-ups taken now:**
  - F4: each audit line is fsynced.
  - F5: a NaN battery is refused, and the adapter keeps NaN rather than letting `min()` drop it.
  - F6: help added for `sdk_*`, `position_not_trusted` and `arm_position_unknown`, with exact codes matched before prefixes.
  - F11: TR now says "grup priz".
- **Still open (low):**
  - F4: failed-move targets, head key names and the header line.
  - F5: turntable battery, and the check in `home`.
  - F7: busy unit injected through the fake SDK.
  - F8: rest of the test gaps.
  - F9: Stop on the last capture.
  - F10: note text.
