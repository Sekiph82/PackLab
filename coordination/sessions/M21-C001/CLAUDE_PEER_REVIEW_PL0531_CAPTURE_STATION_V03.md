# CLAUDE_PEER_REVIEW PL-0531 Capture Station page - V03

- Reviewer: independent Claude reviewer subagent (did not write the code or TASKS.md)
- Scope: `git diff 742a2a7b dbf914c4` (V02 N1/N2 fixes: rejoin moves after recover, pending e-stop line); a short safety-focused re-check
- Date: 2026-12-15
- Verdict: **PASS_WITH_FOLLOWUPS** (the rejoin is safe and correct for the cases checked; two Low follow-ups)

## Evidence I gathered myself
- Focused tests at dbf914c4, run by me (`test_station_run`, `test_capture_station_view`, `test_station_package`, `test_station_build`; offscreen Qt; project venv): **46 passed in 111 s**. Basetemp `.claude/scratch/rv531` deleted afterwards.
- I ran a probe on the SMALL recipe (2 rings x 4 + top) with the simulated rig. Each case: e-stop after shot 1, jib moved by hand by +25 deg, recover, then one of the actions below. To fire actions during a rejoin move I hooked `arm.send_to`.

| Case | Result |
|---|---|
| Rejoin moves | `jib -> {-62.53, pan 0}` then `head -> {-20, pan 0}`: the last planned jib and head of ring 0, jib first, as in the plan |
| E-stop during the rejoin jib move | `run()` returns `estop`, rig `ESTOP_LATCHED`, `_rejoin` kept (`jib, head`), done stays 1. A second `recover` re-checks the swing from the new reading and rebuilds the rejoin; the run then completes 9/9 |
| Stop requested before resume | `stopped`, no move (the rejoin loop breaks, then the main loop calls `rig.stop()`) |
| Stop during the rejoin jib move | `stopped` after that move; the head is still pending; no photo taken |
| Pause during the rejoin | The rejoin finishes, then `paused` (pause is honoured between plan steps only); resume completes 9/9 |

## Re-check
1. **Move order.** Jib, then head, using the last executed planned step of each unit (`plan.steps[:cursor]`). This is the same order as the plan (jib transit, then head tilt). The jib arc is the only one checked against the product, both in the plan and here, so the head never moves before the jib has reached a checked position. OK.
2. **Transit check.** `check_transit(reading -> last planned jib)` runs before acknowledge/reset; a refusal keeps the latch. From the last planned jib onward, the remaining jib transits are the plan's own, which were already checked. When no jib step has run yet (`cursor` before the first jib), the swing to the next jib target is checked and step 0 itself moves there. OK.
3. **Stop and e-stop during the rejoin.** The flags are checked before each rejoin move. A latching rig error inside a move goes to `_rig_stopped` (ESTOP or FAULT), and the untried rejoin moves are kept, then recomputed by the next `recover`. A requested e-stop latches through the main loop. Confirmed by the probe.
4. **Rejoin applies only to the next run.** `_rejoin` is set only in `recover()`, consumed at the start of the next `run()`, and overwritten by any later `recover()`. If a run is stopped with rejoin moves left, they stay on a STOPPED runner. That runner cannot `run()` again (`run_refused`), and `retry()` does not use `_rejoin`: it does its own transit check from the reading. A new Home creates a new runner. So stale rejoin moves cannot fire. OK.
5. **N1 data integrity.** After the rejoin, `_joints` holds the rejoin's fresh readings. New test `test_resume_after_recover_returns_to_the_planned_ring_first` reads the arm at shoot time and checks that the recorded `joints_reported` jib matches the planned ring (abs 0.5). The test is not tautological: the arm was moved 25 deg off first.
6. **N2.** While the worker is busy and an e-stop is pending, the page shows "Emergency stop requested: waiting for the current step to end." It has a Turkish entry and the AST i18n test passes.

## Findings (Low, follow-ups)
- **L1 - LOW - E-stop requested during the rejoin is lost when no plan steps are left.** `station_run.py` `run()`: the rejoin loop `break`s on `_estop`/`_stop` and relies on the main loop to latch. If `_cursor == len(plan.steps)`, the main loop is skipped and `run()` returns COMPLETE. This happens after an idle e-stop on a COMPLETE runner, then Recover, then Resume. Nothing moves afterwards: the rig-level request is still set, and the page's `_estop_pending` latches when the work returns. Suggest handling the e-stop and stop flags right after the rejoin loop as well.
- **L2 - LOW - No jib rejoin inside a first ring whose jib equals park.** The plan adds no jib step when the first ring's jib equals `park_jib_tilt_deg`. An interruption inside that ring then gives `last["jib"] is None`, so no jib rejoin is made and the arm reading is not compared with park. That is the N1 case again, limited to this geometry. It does not occur with the owner recipe on `SIMULATED_GEOMETRY` (first ring -73 deg vs park 0). Suggest treating park as the implicit last jib once `cursor > 0`.
- **Info.** `_capture()` still records `joints_reported` from the cached `_joints` rather than a fresh `arm.read()`. After the rejoin this is fresh, so N1 is closed. A fresh read at capture would also cover L2.

## Acceptance note
The code review of PL-0531 is PASS_WITH_FOLLOWUPS (L1 and L2 can go to PL-0532). The task still needs the owner's real-app check per TASKS. All runs here are SYNTHETIC/simulated; no hardware evidence is claimed. This file is not committed by me.

## V03 addendum - delta dbf914c4..3d25701a (reviewer, 2026-12-15)
- Verdict for the delta: **PASS** (layout and wording only; no behaviour or safety regression). Overall PL-0531 code review stays **PASS_WITH_FOLLOWUPS** (L1 and L2 above).
- Commits: b8aca0fd (TASKS entry and V03 file; PL-0531 stays `[ ]`), 973041e7 (fit 1280x720), 3d25701a (EMERGENCY STOP at the top).
- Tests run by me at 3d25701a: `tests/studio/test_capture_station_view.py`, `tests/core/test_station_run.py`, `tests/studio/test_studio_visual_polish.py::test_every_page_fits_1280x720_without_horizontal_overflow`: **23 passed in 46.5 s**. Basetemp deleted. I did not check the CI result myself; the coordinator reports it green.
- Behaviour:
  - The nine run buttons keep the same handlers in the same order (only `addWidget(button, index // 3, index % 3)` changed). The enable logic in `_refresh` is untouched.
  - The Devices/Setup stacking, the combo size policy and `QLabel` -> `WrapLabel` for the profile and recipe labels are presentation only.
  - No change in `station_run.py` or the core.
- Safety:
  - The e-stop button is still a child of the page, wired to `emergency_stop` with the same style. It now sits at layout index 1, right under the safety note, so it is visible without scrolling at 1280x720. That is an improvement over its previous place below the run buttons.
  - The Esc/Space shortcuts are still on the page (`WidgetWithChildrenShortcut`, parent `self`), so the move out of the Run group does not change their reach.
  - New test `test_emergency_stop_is_at_the_top_of_the_page` pins the position.
- TR texts:
  - "Finish to Capture Inbox" -> "Bitir, Inbox'a gönder" ("Finish, send to Inbox"): the same meaning. Other TR texts on this page keep "Capture Inbox", but the page name is clear in context. OK.
  - "Retry failed shot" -> "Çekimi yinele" ("Retry the shot"): this drops "failed". It is acceptable because the button is enabled only when a failed shot exists and only re-takes the selected failed shot. Optional: "Hatalı çekimi yinele" if it still fits.
- Info: the button grid puts EMERGENCY STOP apart from Stop/Pause. This is intended; the red button is the single e-stop affordance.
