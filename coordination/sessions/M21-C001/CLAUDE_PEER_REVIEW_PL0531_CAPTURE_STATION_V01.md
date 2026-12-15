# CLAUDE_PEER_REVIEW PL-0531 Capture Station page - V01

- Reviewer: independent Claude reviewer subagent (did not write the code or TASKS.md)
- Scope: `git diff 1f5392dd c661e72e` (branch pl0531-station-page, commit c661e72e)
- Date: 2026-12-15
- Verdict: **CHANGES_REQUIRED** (F1 is a real safety bypass in the run controller; small fix. F2-F4 should go in the same pass; the rest can be follow-ups)

## Evidence I gathered myself
- Focused tests, run by me: `tests/core/test_station_run.py tests/studio/test_capture_station_view.py tests/core/test_station_package.py tests/core/test_station_build.py`, offscreen Qt, project venv: **41 passed in 73.38 s**. Basetemp `.claude/scratch/rv531` deleted afterwards.
- Probe scripts I wrote (same scratch folder, deleted) against c661e72e confirmed F1, F2, F3 and F4 below.
- I looked at the builder's screenshots in `.claude/scratch/pl0531app` (`5_estop.png`: e-stop latched at 41/81, only Recover enabled; `8_inbox.png`: 81-photo station scan in Capture Inbox). They match the described flow. They are the builder's evidence. I did not re-run the app.
- Privacy grep of the diff (owner name, local paths, UUIDs, e-mail, tokens): nothing found.

## Findings

### F1 - HIGH - Recover re-homes without the park check, so a resumed run can make an unchecked jib transit
`core/src/packlab_core/station_run.py:196-208` (`recover` calls `self.rig.home()` with no `park`, at line 204) together with `apps/windows-studio/src/packlab_studio/capture_station_view.py:407-420` (idle e-stop sets the runner to ESTOP) and `:396-398` (Resume).
`StationRunner.home()` passes `{"jib_tilt_deg": park}` and the rig refuses `arm_not_at_park`. `recover()` only checks that the arm position can be read, then sets `homed=True` and state PAUSED. `run()` then continues from `_cursor`. The plan's jib transits were checked only from the previous planned jib angle (step 0 from park).
Probe: arm jib set to 100 deg -> `runner.home()` refused `arm_not_at_park: jib_tilt_deg`. Then `rig.emergency_stop()` + ESTOP (the page's idle e-stop path) -> `recover("op")` -> state `paused`, `homed True`, jib 99.99, next step `jib -> -73.28`. That 173 deg arc was never passed to `check_transit`. The same applies after a FAULT (`position_error`, `settle_timeout`) where the arm stopped somewhere off-plan. The page's own test `test_emergency_stop_latches_blocks_start_and_recovers` uses this exact path (Home -> idle e-stop -> Recover -> Resume from step 0).
The simulated station is the only one that can connect today, so nothing physical is at risk yet. But this controller is the code that will drive the edelkrone rig in PL-0533, and `retry()` already does the right check (lines 287-291).
Fix: in `recover()`, read the jib angle. If the next step is a jib move, run `check_transit(reading -> step target)`. Otherwise require the reading to be within tolerance of the plan's current jib angle. When `_cursor == 0`, require park (`home(park)`). Add a negative test with the arm off park.

### F2 - MEDIUM - Connect discards an e-stop/fault latch
`capture_station_view.py:273-305` and `:494` (`connect_button` is enabled whenever not busy).
`connect_devices` replaces `self.rig` with a fresh `simulated_rig()` and sets `runner=None`, even while the current rig is `ESTOP_LATCHED` or FAULT. Probe: latched -> `connect enabled True` -> after Connect rig `IDLE`, runner None, Home enabled. The plan says a latch is "cleared only by `recover`" (acknowledge + reset). Connect gets around that without an operator acknowledgement.
Fix: disable or refuse Connect while `runner.state in {FAULT, ESTOP}` or `rig.state in {FAULT, ESTOP_LATCHED}`, and test it.

### F3 - MEDIUM - Final repaint can run while the worker thread is still alive, leaving all controls disabled
`capture_station_view.py:333-346` (`body()` emits `_changed` at line 341, then returns) and `_refresh` `:488` (`busy = self._busy()` uses `Thread.is_alive()`).
The queued `_refresh` can run before the thread has exited. Then `busy` is True, and Resume, Recover, Finish, Home and Start all stay disabled because no later signal arrives. Probe: a Thread subclass that lingers 0.2 s after its target returns (this simulates a GIL/scheduler delay). After Recover finished, waiting 1 s showed `busy False, resume enabled False`: the page is stuck until some unrelated repaint. The tests miss this because the worker normally dies within microseconds.
Fix: mark the work done before emitting (for example `self._worker = None`, or a `_running` flag cleared in `body` before `emit`), or repaint from a `QThread.finished`-style signal.

### F4 - MEDIUM - Idle e-stop raises when the rig is connected but the setup is unreachable
`capture_station_view.py:415-418`.
After Connect with a product that does not fit, `plan` is None. `_new_runner` then returns None, and `assert self.runner is not None` raises inside the Qt slot. With `-O` it would be an AttributeError instead. Probe (height 1000 mm, radius 300 mm -> `product_does_not_fit_frame`): `AssertionError`. The rig does latch first (`rig.state ESTOP_LATCHED`), so the units are safe. But the page still shows "Ready" with no ESTOP state or Recover. The latch only shows up later, through Home -> `motion_refused`.
Fix: the e-stop handler must never raise. Show ESTOP without needing a plan.

### F5 - MEDIUM - Package provenance read from live widgets at Finish, not from the connected devices
`capture_station_view.py:455-457`.
`rig_info["rig"]` comes from `rig_choice.currentData()` at Finish time. If the operator connects the simulated station and then switches the combo to edelkrone, the package records `rig: edelkrone, profile: SYNTHETIC`. Camera make/model are free text. The defaults say "PackLab / Simulated camera" even when the hot-folder camera is connected, and an operator could type "Canon" for FakeCamera images. Photo-level `synthetic` comes from `CapturedPhoto.synthetic` (`station_package.py:266`, `441`), so synthetic provenance is not lost. Only the rig/device labels can lie.
Fix: snapshot the rig kind, geometry source and camera kind at Connect. Prefill make/model per camera kind and fix it for the simulated camera.

### F6 - LOW - E-stop pressed while the worker is busy but not moving is not shown as latched
`capture_station_view.py:409-411`, `station_run.py` run loop.
If the request arrives during the last capture, during `home()` after the turntable homed, or during `finish()`, the run ends COMPLETE/READY/FINISHED. The page shows no ESTOP, while `rig._estop_request` (and `runner._estop`) stay set. The latch does fire on the next motion (`_honour_estop`), so nothing moves unexpectedly. The UI just does not match what the operator pressed. Suggest: after the worker returns, if `runner._estop` is set and the state is not ESTOP, latch it (`rig.emergency_stop()`, state ESTOP).

### F7 - LOW - A non-latching rig error leaves the runner in FAULT with no way to recover
`station_run.py` `_rig_stopped` + `recover`.
`rig.execute` can raise RigErrors that do not latch the rig (`motion_refused` from `_require_idle`, `arm_target_invalid`, `unit_unknown`). The runner becomes FAULT, but `recover()` -> `rig.acknowledge` raises `nothing_to_acknowledge` because the rig is IDLE. The only way out is Connect, which is the F2 path. Suggest: if the rig is not latched, `recover` should just require Home again.

### F8 - LOW - Retry kinematics refusal is shown as a bare class name
`capture_station_view.py:337-340`.
`RigKinematicsError` from `check_transit` in `retry()` is not in the caught tuple, so the operator sees "Failed: RigKinematicsError" instead of the code and shot. Add it to the tuple.

### F9 - LOW - Cross-thread e-stop test accepts STOPPED
`tests/core/test_station_run.py:146` asserts `state in {ESTOP, STOPPED}`. Nothing calls `stop()` there, so STOPPED would be a regression: an e-stop that did not latch. Assert ESTOP and `rig.state is ESTOP_LATCHED`.

### F10 - INFO
- Space/Esc shortcuts are `WidgetWithChildrenShortcut`, so they only work when focus is on this page. A focused QLineEdit/QDoubleSpinBox takes Space (ShortcutOverride), so Space does not stop from a text field. `SAFETY_NOTE` says "on this page"; the red button and power switch remain. Acceptable for PL-0531. PL-0532 should cover "e-stop on every screen state".
- `_refresh` (main thread) reads `runner.shots`, `state` and `log` while the worker mutates them. The list sizes are fixed or append-only and only scalars are swapped, so this is benign under the GIL. Updates go through a `Signal` emitted from the worker; with AutoConnection that is a queued connection to the GUI thread, which is correct.
- `shutdown()` on close: e-stop request, join 5 s, `rig.stop()`. OK. If the camera is mid-shoot (up to 60 s), the join times out, but the latch still fires on the next step of the daemon thread.
- `capture_station_enabled()` raises ConfigError on a malformed env value inside `_refresh` when edelkrone is selected (`:486`). Minor.

## Areas checked and found correct
- Real rig: `connect_devices` returns before building anything when the choice is not "simulated" (`:276-278`). `check_setup` always uses `SIMULATED_GEOMETRY` (source SYNTHETIC). There is no edelkrone code path. Tested by `test_the_real_rig_is_not_connected_without_its_profile`. **The edelkrone rig cannot be connected without a measured profile: confirmed.**
- Stop while paused: `stop()` sets the flag and runs `run()`, which returns STOPPED after `rig.stop()`. Pause is cleared at `run()` start, but a pending stop still wins (`station_run.py:216`). OK.
- E-stop is checked before stop/pause at each step and latches through `rig.emergency_stop()`. A mid-move request reaches the rig poll loop through `request_emergency_stop`. A mid-run e-stop works in the app screenshot and in `test_emergency_stop_during_a_run_stops_it`.
- Retry: allowed only from COMPLETE/STOPPED and not for a dry run. It checks the transit from the current jib reading to the ring and from the ring to park, then returns to park and restores the state. The record keeps the recipe position because records are collected in `self.shots` order.
- Gap package: `allow_gaps` requires recipe order, no duplicates, at least one photo, and every missing shot logged `shot_failed`/`shot_skipped`. Without it the old strict checks are unchanged. `read_station_run` reports `missing_shots`, `failed_shots` includes the skipped ones, and `check_station_build` still requires `accept_partial`. Tested in core and on the page (the Finish dialog asks, "no" writes nothing).
- Dry run: no camera, cannot be finished, writes no run dir, and the Finish button is disabled.
- Button states are consistent with the runner states, apart from F2/F3.
- Plan ends with a jib move to park, so starting a new run after COMPLETE/FINISHED without re-homing starts from park.
- i18n: every new literal and format string has a Turkish entry, and the AST test enforces it for the page.
- `CaptureInboxView.import_path` is a behaviour-preserving extraction of the file-dialog path. The shell wiring navigates to Capture Inbox and imports.
- `check_transit` alias: no change in behaviour.

## Acceptance note
TASKS PL-0531 needs the owner real-app check. The screenshots are builder evidence of a SYNTHETIC simulated run only. No hardware evidence exists or is claimed. PL-0531 should stay `[ ]` until F1-F4 are fixed and re-reviewed and the owner check is recorded.

## Builder response (Claude, main session)

- F1: `recover()` reads the jib and runs `check_transit` from the reading to the next planned jib target (park when none is left) before acknowledge/reset; a refusal keeps the latch. Test `test_recover_checks_the_swing_from_where_the_arm_stands` (the simulated geometry clears every swing, so the check is forced to refuse with a stub and its arguments are asserted).
- F2: Connect refuses while the runner or rig is latched ("Recover first"); test `test_connect_does_not_wipe_a_latched_stop`.
- F3: `_busy()` reads a `_working` flag the worker clears before its last repaint signal.
- F4: idle e-stop no longer needs a runner or plan; the rig latch alone shows the e-stop state and Recover (rig-only recover: acknowledge, reset, home at park, which refuses an arm off park); test `test_emergency_stop_without_a_reachable_setup_latches`.
- F5: camera device and rig are recorded as connected (simulated camera fixed as "PackLab / Simulated camera (SYNTHETIC)", rig always "simulated"); test `test_package_records_the_devices_as_connected`.
- F6: an e-stop pressed during capture/home/finish is marked pending and latched as soon as the work returns.
- F7: `recover()` acknowledges/resets only when the rig is latched; otherwise it re-homes after the transit check.
- F8: `RigKinematicsError` shown as "Refused: code shot".
- F9: cross-thread test now requires ESTOP.
- F10: malformed flag no longer raises during refresh (treated as off). Esc/Space focus scope left to PL-0532.
