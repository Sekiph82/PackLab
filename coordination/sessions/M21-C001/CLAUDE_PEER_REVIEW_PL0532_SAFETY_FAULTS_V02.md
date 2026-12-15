# CLAUDE_PEER_REVIEW PL-0532 capture station safety and faults (software half), V02

- Reviewer: the same independent Claude Code reviewer subagent as V01. I am not the builder and wrote no code.
- Delta reviewed: `git diff 1ba811d3..fbe334ff` (10 files, +377/-29) on `pl0532-safety-faults`, head fbe334ff. The worktree was clean at the start; the PL-0530 edits noted in V01 are gone.
- Date: 2026-12-16. All runs are SIMULATED/SYNTHETIC. No hardware evidence is claimed.

## Verdict: PASS_WITH_FOLLOWUPS

- F1, F2 and F3 from V01 are fixed, and tests pin each fix. My probes confirm them.
- No new MEDIUM or higher issue.
- One residual LOW hole in F2 (N1) and a few LOW wording/audit items (N2..N5). These, plus the V01 follow-ups the builder left open (F4 rest, F5 turntable/home, F7, F8 rest, F9, F10), can go to follow-up or PL-0533.
- PL-0532 stays `[ ]`: the physical power-cut test and real-rig behaviour are PL-0533/PL-0534.

## Tests run by me (at fbe334ff)
- Same command as V01, with basetemp `.claude/scratch/rv532b/bt`: **82 passed in 72.53 s**.
- The first attempt errored at setup only because the basetemp's parent folder did not exist yet. That was my environment, not the code.
- Scratch `.claude/scratch/rv532b` (basetemp and probes) was deleted afterwards. I did not check CI myself.

## V01 required findings
### F1: FIXED
- `station_run.py:231-260`: `_next_shot()` gives the next `then_capture` at or after the cursor.
- `_rig_stopped(error, shot_id)` marks only that shot and never a DONE one. `home` passes None, and `retry` passes its own shot id.
- Probe P1 (fault during a retry in a STOPPED run): only the retried shot is FAILED, now with `not_connected`, and the event names it (the V01 behaviour marked an untouched shot).
- Probe P5 (stall, Recover, then low battery on the rejoin): the same shot 4 stays FAILED, its code moves to `battery_low`, and no second shot is marked.
- Probe P6 (e-stop right after shot 2's capture): the next shot is marked. That is the intended "shot the plan is working towards", and it is taken again on resume.
- New tests: `test_a_fault_during_retry_marks_only_the_retried_shot`, and the extra check in the low-battery test. Both would fail on 1ba811d3.

### F2: FIXED (one residual LOW, N1)
- `rig_backend.py:364-375`: `latch_fault(code)` stops the units and sets FAULT with `homed=False`; `_fault` now uses it.
- `station_run.py:306-316, 339-342, 352-357`: `_refuse_recover` latches again on:
  - a reconnect or read failure,
  - a None position,
  - a refused transit check.
- An e-stop latch is kept, not downgraded to FAULT.
- Probes:
  - P2 (reconnect, then transit refused): rig FAULT, `fault_code=transit_clearance_too_small`, not homed. The next Recover needed a new acknowledgement (+1 `acknowledge` record) and then resumed.
  - P2b (refusal while e-stop latched): the rig stays ESTOP_LATCHED.
  - P2c (position None after reconnect): rig FAULT `arm_position_unknown`.
  - P3 (unit busy on reconnect): rig FAULT `sdk_already_connected`, not linked. The next Recover re-runs disconnect, reset and connect correctly.
- The docstring is corrected.
- Tests: `test_a_refused_recover_leaves_the_rig_latched` (it also checks that `rig.home()` is refused) and `test_a_failed_reconnect_leaves_the_rig_latched`.

### F3: FIXED
- `station_run.py:175-180`: `record_emergency_stop()` goes through `_event`, so the entry has a time, step and `shot_id=None`, and is audited. The page uses it at `capture_station_view.py:500-501`.
- `_audit_rig` (:165-173) mirrors the rig's own records (`rig_emergency_stop`, `rig_acknowledge`, `rig_reset`, `rig_fault`, `rig_connect`...) into the audit.
- The gap entries written by `finish` are audited.
- Tests:
  - the order check in `test_an_operator_e_stop_while_idle_and_the_recover_are_audited`;
  - the Studio test now clicks the status-bar button on another page with a run set up, and checks for `"event": "emergency_stop"` in the audit. This also closes part of V01 F8.

## Follow-ups taken in this delta (checked)
- **fsync** (`station_run.py:189-190`): flush plus `os.fsync` per line. It is inside the `try`, so an `OSError` from fsync is caught like a write error. Probe P4: audit path not writable, run COMPLETE 9/9, `audit_error=PermissionError`.
  - Cost: one open, write, fsync and close per line, on the worker thread between steps. That is negligible next to the multi-second moves, but it can be slow on a network or USB runs folder (INFO).
- **NaN battery:**
  - `rig_backend.py:225` uses `not battery >= min`, so NaN and negative values are refused, and None (mains) is still skipped.
  - `edelkrone_rig.py:239-243` keeps a NaN from any unit instead of letting `min()` drop it by order. That is correct: `min([64, nan])` returns 64.
  - `+inf` would pass, which is unrealistic (INFO).
  - Tested in `test_edelkrone_rig.py`.
- **`fault_help` order** (`capture_station_view.py:119-126`): an exact key first, then prefixes in dict order (`sdk_`, `turntable_`, `transit_`). The keys do not overlap: `turntable_sdk_*` does not start with `sdk_`. `sdk_not_found`/`sdk_timed_out`/`sdk_already_connected` match exactly; `sdk_dropped`/`sdk_error` get the generic `sdk_` text. Correct.
- **TR wording:** "grup priz" in all three strings. Correct.

## New findings (V02)
### N1 (LOW): a non-`RigError` exception during the reconnect still leaves the rig unlatched
`station_run.py:310`: `except RigError`.
- The reconnect runs `rig.reset(...)` first (:303-304), then `connect()`/`read()`. If those raise anything other than `RigError`, `_refuse_recover` is skipped.
- Probe: `arm.connect` raising `OSError("bluetooth adapter gone")` left the rig DISCONNECTED, `fault_code=None`, with the last runner event still `fault` and no `recover_refused`.
- `EdelkroneArm._open` converts only `sdk.Error`. A bleak/WinRT or OS error that the SDK does not wrap would take this path.
- Motion is still impossible: the rig is not homed, the runner stays FAULT, and the page keeps Home/Start disabled. So this is defence-in-depth only.
- Fix: `except Exception as error:` → `_refuse_recover(getattr(error, "code", "reconnect_failed"), None)`, then `raise`.

### N2 (LOW): two help texts promise the wrong next step
`capture_station_view.py:97-102`, TR at `i18n.py:371,375`.
- `sdk_already_connected` says "Close it, then connect again." It is now reachable after a failed reconnect (P3). But Connect is refused while the station is latched ("Recover first, then connect"), so the operator's next step is **Recover**.
- `position_not_trusted` says "Recover homes it again" ("Kurtar onu yeniden sıfır konumuna getirir"). Recover only re-links and homes the platter; it never re-establishes an edelkrone unit's position trust. A unit that does not trust its position will simply be refused and latched again (safe, but misleading). Suggest something like: "Re-home it in the edelkrone app or on the unit, then Recover". Check this on the rig (PL-0533).

### N3 (LOW): rig records reach the audit late, timestamped when written, and duplicate the moves
`station_run.py:165-173`.
- `_audit_rig` runs only inside `_event`, and gives every record the flush time as `at`, not its own time.
- Probe P8 audit order: `move, move, move, rig_move, rig_move, rig_move, shot_taken`.
- Each successful move appears twice (`move` from the runner and `rig_move` from the rig). There were 6 of each in P8.
- Records after the last event of a `retry` (the park move) are written only at the next event.
- Nothing is lost, and `at` stays monotonic, but the order is not strictly chronological.
- Suggest: skip `move` records in `_audit_rig`, or give rig records their own clock time; and flush rig records at the end of `run`/`retry`.

### N4 (INFO): a fault during a retry of a STOPPED run turns it into a resumable run
- After Recover the runner is PAUSED, and Resume continues the rest of the plan the operator had stopped. P1 resume ran to COMPLETE 8/9, with the retried shot still failed and retryable.
- This comes from the PL-0531 design, not from this delta. It is acceptable because Resume is an explicit operator action.

### N5 (INFO): `record_emergency_stop` from FAULT replaces the runner code
- From FAULT it sets the runner code to `emergency_stop`, while the rig keeps its own code (P7: rig `fault_code=position_error`). The original fault is still in the audit and the log.
- The two new TR strings end in "sonra Kurtar." where the others say "sonra Kurtar'a basın." Cosmetic.

## Still open from V01 (builder-acknowledged, LOW)
- F4: failed-move target/last reading, head key names (`head_pan_deg` vs `pan_deg`), header line.
- F5: turntable (HeadONE) battery, and no battery check in `home`.
- F7: unit busy through the fake SDK.
- F8: Pause while busy; L2 resume to the end.
- F9: Stop on the last capture gives STOPPED; stale `_rejoin`.
- F10: Pause-key note.

## Note
This file is not committed by me.

## Builder response (V02)
- **N1 fixed.** The reconnect path now catches any exception, latches the rig with `_refuse_recover` (code `reconnect_failed` when the exception has none) and re-raises. Test: `test_an_unexpected_error_while_reconnecting_leaves_the_rig_latched` (an OSError on connect leaves the rig in FAULT `reconnect_failed`).
- **N2 fixed.**
  - `sdk_already_connected` now reads "Close it, then Recover."
  - `position_not_trusted` now reads "Home it in the edelkrone app, close the app, then Recover." (to be confirmed on the rig in PL-0533).
  - TR texts updated to match, all ending "sonra Kurtar'a basın."
- **N3 fixed.** The rig's own `move` records are left out of the audit; each move is audited once, by the runner. The same test asserts there is no `rig_move`.
- **Real-app check, 2026-12-16.** Real Qt windows (`QT_QPA_PLATFORM=windows`), EN and TR, with LOCALAPPDATA/APPDATA redirected to scratch and a simulated rig.
  - Sequence and results:
    - link drop on the 3rd arm move: FAULT `not_connected`; the help text is shown in both languages and one shot is marked failed;
    - Recover;
    - pause after 3 more shots;
    - on Model Viewer the red status-bar button ("Stop station" / "İstasyonu durdur") is visible; clicked: rig ESTOP_LATCHED, run estop;
    - Recover, then resume: 81/81 shots, none failed;
    - Pause key while idle: rig ESTOP_LATCHED.
  - Audit log: 207 lines, 98 moves, both e-stops, 16 rig records. Order: fault, recovered, run_paused, emergency_stop, recovered, run_complete, emergency_stop.
  - No new files in the owner's %LOCALAPPDATA%\PackLab; HKCU\Software\PackLab unchanged.
  - **Found and fixed:** with no diagnostics root, the station runs folder fell back to the working folder. In the installed app the working folder is Documents, because of `enter_documents_folder`. Runs now go to `<app data>/station-runs`, derived from the default project root (`shell._station_runs_root`, with a test).

## V02 addendum - delta fbe334ff..c7b0b07e (reviewer, 2026-12-16)
- Verdict for the delta: **PASS**. The overall PL-0532 code review is **PASS_WITH_FOLLOWUPS**: the LOW V01 items F4 (rest), F5 (turntable/home), F7, F8 (rest), F9, F10 and the INFO notes N4/N5 stay open. PL-0532 stays `[ ]` (physical power-cut test and real-rig behaviour: PL-0533/PL-0534).
- Tests run by me at c7b0b07e: `tests/core/test_station_faults.py` and `tests/studio/test_capture_station_view.py`, **33 passed in 53.4 s**. Basetemp `.claude/scratch/rv532c` deleted. I did not check CI. I did not repeat the builder's real-app check; it is the builder's report, not my evidence.

### Checks
- **N1, fixed** (`station_run.py:315-317`):
  - `except Exception` → `_refuse_recover(str(getattr(error, "code", "reconnect_failed")), None)`, then `raise`.
  - `BaseException` (e.g. KeyboardInterrupt) still passes through, which is fine.
  - The new test makes `SimulatedArm.connect` raise `OSError` and checks rig FAULT `reconnect_failed`, then resumes to the end. It would fail on fbe334ff.
- **N2, fixed:**
  - `sdk_already_connected` now says "Close it, then Recover."
  - `position_not_trusted` now says "Home it in the edelkrone app, close the app, then Recover." That matches the real flow: a held unit refuses the connect, and Recover never restores the unit's trust in its position. The app-homing step is still to be confirmed on the rig (PL-0533).
  - The Turkish texts are correct and now consistently end "sonra Kurtar'a basın."
  - The TR completeness test passes.
- **N3, fixed** (`station_run.py:165-178`): rig `move` records are skipped, so each move is audited once, by the runner with its timing. The new test asserts there is no `rig_move`. The other rig records still carry their flush time as `at` (INFO, unchanged).
- **Station runs root** (`shell.py:163-172`, `:307`):
  - The app passes `default_project_root = <AppLocalData>/projects/default` (`app.py:205-206`), so runs and their `<run>.audit.jsonl` now go to `<AppLocalData>/station-runs`, not to Documents (the working folder after `enter_documents_folder`). Good: no private photos or audits are left in a user-visible working folder by accident.
  - Tests with a diagnostics root still go beside it.
  - With neither root, `None` → the view falls back to `Path.cwd()/station-runs` (`capture_station_view.py` `_runs_root`). Only bare test windows reach that (INFO).
  - The unit test covers all three branches.
- **Builder response:** it matches the diff. No new safety-relevant path. The latch, home and transit guards are unchanged.

### New findings
None above INFO.
