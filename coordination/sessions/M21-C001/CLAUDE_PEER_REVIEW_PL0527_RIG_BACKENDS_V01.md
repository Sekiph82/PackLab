# CLAUDE_PEER_REVIEW PL-0527 rig backends (simulated + edelkrone adapter) V01

- Reviewer: independent Claude peer reviewer. I did not write the implementation or TASKS.md.
- Diff reviewed: `ab8ec945..c903b36b` on branch `pl0525-station-setup` (base origin/main e759fdfb)
- Files: `core/src/packlab_core/rig_backend.py` (new, 437 lines),
  `core/src/packlab_core/edelkrone_rig.py` (new, 254),
  `tests/core/test_rig_backend.py` (142), `tests/core/test_edelkrone_rig.py` (209), and one new
  row in `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md`
- Acceptance sources: `TASKS.md:1032` (PL-0527) and the plan section "PL-0527 Rig backend:
  simulated and edelkrone" (`docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md:129-151`)

## Verdict: FAIL (CHANGES_REQUIRED) at c903b36b

The structure is good:
- The PL-0425 `TurntableDriver` is reused rather than replaced.
- The SDK is imported lazily, behind a strict flag.
- The layout is checked on every reading.
- The adapter's SDK names match the vendor sources.

However, three safety-logic defects were reproduced in the software latch. These are the
behaviours this task is accepted on:
- An e-stop request is not honoured during platter moves (H1).
- The FAULT latch can be cleared by disconnect and connect without an acknowledgement (H2).
- Exceptions that are not `RigError` leave the rig in MOVING with no stop sent (M1).

Separately, the turntable connect fails against any real BLE connect that takes more than about
2 s (M2). There are also acceptance-scope gaps against TASKS (M5). Re-review after H1, H2, M1
and M2 are fixed and M3-M5 are fixed or explicitly deferred.

## Commands run by this reviewer
- `PYTHONPATH="core/src;tests/core" python -m pytest -q -p no:cacheprovider
  tests/core/test_rig_kinematics.py tests/core/test_rig_backend.py
  tests/core/test_edelkrone_rig.py tests/core/test_turntable_driver.py
  tests/core/test_station_recipe.py`: 94 passed in 1.89 s
- `ruff check` on the 6 changed or related .py files: all checks passed. `ruff format --check`:
  6 files already formatted.
- Two of my own probe scripts in a scratch directory (not committed):
  - `probe527.py` uses `SimulatedArm` with `SimulatedTurntableTransport`.
  - `probe527b.py` uses the test file's `FakeSdk` with a virtual clock.
- SDK check: I read `edelkrone-0.1.5-py3-none-any.whl` with `python -I` + `zipfile`. I extracted
  the `.py` and `.md` text only. I did not install it, import it or run it.

## SDK name check (adapter vs vendor source 0.1.5)
These names were confirmed in the vendor source:
- `edelkrone.connect(name=None, mac=None, *, with_modules=None, timeout=20, ...)` (api/connect.py:261).
- `Device.refresh()` raises `edelkrone.Error` (api/device.py:382).
- `Device.info.layout` is an `EdlSetup` and `info.axes` is a `list[RigAxis]` (api/info.py).
- `EdlSetup.PAN_TILT_AND_JIB_PLUS = 19` (protocol/_generated/moco.py:83).
- `RigAxis` names PAN/TILT/JIB_PAN/JIB_TILT lower-case to the strings the adapter compares.
- `DeviceStatus.pose / layout / modules_responding / position_is_trusted` (api/status.py:55-82).
- `RigPose.pan_deg/tilt_deg/jib_pan_deg/jib_tilt_deg`.
- `move.to(*, pan_deg, tilt_deg, slide_cm, jib_pan_deg, jib_tilt_deg)` returns once the commands
  are sent (api/move.py:91).
- `move.stop(*, settle=2.0)` does not raise (move.py:148).
- `move.is_moving` returns `bool | None` (`None` before the first reading) (move.py:171).
- `Error.reason` / `Error.message` (api/errors.py:12).

Vendor facts that the adapter does not account for are listed as findings below (M2, M4, L3).
The README documents NO turntable mode. It says that a HeadONE on its own has one axis, "PAN
or TILT as it is mounted", and that "this release is used without a turntable" (point mode).
The plan already states this assumption. It stays an open vendor question (EDK / question 3).

## Findings

### H1 HIGH (safety, reproduced): the cross-thread e-stop request is ignored during platter moves, and a pending request still lets an arm move start
- `rig_backend.py:254-256`: `request_emergency_stop` only sets `_estop_request`.
- The only place it is checked is inside the arm poll loop (`:217-219`), and that check runs
  *after* `self.arm.send_to(targets)` (`:212`).
- `_move_platter` (`:184-201`), `home` (`:163-173`) and `execute`/`_require_idle` (`:176-177`,
  `:310-314`) never look at it. It is also not forwarded to the driver's own thread-safe
  `TurntableDriver.request_emergency_stop()`.
- In an 81-shot plan about 81 of the ~94 steps are platter steps. So an e-stop pressed
  mid-ring is honoured only at the next arm move, up to 16 platter moves later.
- Probe:
  - With a request pending, `execute(platter 22.5)` completes (state IDLE, request still set).
  - With a request pending, `execute(jib)` first sends the arm command (`arm.commands` has 1
    entry), then latches.
- The existing test (`test_rig_backend.py:99-105`) passes only because the request is checked
  after the send. It does not show that motion is prevented.
- Fix:
  - Check the event in `_require_idle`, `home` and `execute` before any command is sent.
  - Forward `request_emergency_stop` to `self.turntable.request_emergency_stop()` so the driver
    aborts at its next poll.
  - Latch first, then send the stops (the driver's `emergency_stop` latches before it sends;
    `StationRig.emergency_stop` at `:258-266` sets ESTOP_LATCHED only after `stop()` and the
    turntable ESTOP have returned, which takes about 2-3 s on edelkrone).
  - Add tests for a pending request on a platter step and on a home.

### H2 HIGH (safety, reproduced): the FAULT latch is cleared by disconnect and then connect, with no operator acknowledgement
- `disconnect()` (`:155-161`) sets DISCONNECTED unless the state is ESTOP_LATCHED. FAULT is
  therefore dropped, and `connect()` (`:135-153`) then gives IDLE.
- Probe: `layout_lost` fault, then `disconnect()` (state DISCONNECTED, `fault_code` still
  `layout_lost`), then `connect()`, `home()`, `execute(jib)`. The move succeeds and no
  `acknowledge`/`reset` happened.
- The module docstring (`:10-12`) and the plan (PL-0532) say that a latch refuses all motion
  until an operator acknowledges it.
- The turntable driver gets this right: FAULT -> DISCONNECTED is allowed there, but a FAULT
  raised by the arm never reaches the driver.
- The test at `test_rig_backend.py:88-96` resets *before* it reconnects, so it never covers
  the bypass.
- Fix: keep FAULT (like ESTOP) across `disconnect`. Let `connect` restore the latched state,
  or refuse while `fault_code` is set. Add a test for the bypass.

### M1 MEDIUM (safety, reproduced): exceptions that are not `RigError` leave the rig in MOVING with no stop sent
- `_move_arm` catches only `RigError` (`:213`, `_read_arm` `:296-299`). `_move_platter` does
  not catch the driver's `TurntableDriverError` subclasses at all (`:187`).
- Probe 1, an arm `read()` that raises `OSError` mid-move:
  - The `OSError` propagates.
  - The rig stays in `MOVING`.
  - The arm queue still holds the move, because `stop()` was never called.
- Probe 2, a turntable latched by its own e-stop while the rig is IDLE and homed:
  - `execute(platter)` raises `MotionRefusedError`.
  - The rig is stuck in `MOVING`.
  - `acknowledge` refuses (`nothing_to_acknowledge`), so the only way out is `disconnect`, which
    with H2 also clears everything.
- On real equipment the edelkrone adapter wraps only `sdk.Error`. Anything else, for example a
  bleak/WinRT error that escapes, or a `TypeError` from a `None` status field, takes this path.
- Fix: wrap every unit call in `execute`/`home` with `except Exception` -> `_fault(...)`, which
  calls `stop()`. Map driver exceptions to `RigError` codes. Add a test for each case.

### M2 MEDIUM (reproduced against the fake SDK with a virtual clock): the turntable connect has a fixed 2 s budget, so a real BLE connect fails
- `StationRig.connect` calls `self.turntable.connect()` with the driver default `timeout_s=2.0`
  (`:148`, `turntable_driver.py:286`). The `timeout_s` the caller passes (30 s) goes to the arm
  only.
- `EdelkroneTurntableTransport.open` blocks in `sdk.connect` (`edelkrone_rig.py:162-166`). The
  README says a found unit can take up to three attempts of 20 s.
- After it returns, the driver's `_await_report` deadline has already passed. The result is
  `status_timeout`, the connect fails and the transport is closed.
- Probe: a `FakeSdk.connect` that takes 3 s gives `RigError turntable_status_timeout`. The
  committed fake connects instantly, so CI cannot see this.
- Related, a LOW item in the same driver timing (probe):
  - The SDK documents `stop(settle=0)` as about 0.6 s on a unit on its own.
  - `driver.emergency_stop` (0.5 s budget) therefore always returns `ack_timeout`, and it
    sends a second STOP.
  - An ordinary `driver.stop` (1.0 s budget) whose SDK stop takes more than 1.0 s puts the
    turntable into FAULT. `StationRig.stop()` calls it on every disconnect and fault.
- Fix:
  - Pass the connect timeout through.
  - Give the driver timeouts for the edelkrone transport that cover the documented 0.6-1.3 s
    stop.
  - Add fake-SDK tests with latency.

### M3 MEDIUM (safety assumption): the rig never checks that the arm starts at the planned park pose
- PL-0526 checks the first jib transit from `park_jib_tilt_deg` (`rig_kinematics.py:376-381`).
- `StationRig.home()` (`rig_backend.py:163-173`) only checks that `jib_tilt_deg`/`tilt_deg`
  are not `None`. It neither moves the arm to park nor checks that it is within tolerance of park.
- After a fault, a manual move or a reconnect, the first arm step can start from an unchecked
  angle, and that transit was never checked for clearance. The head tilt is also not checked.
- Fix: `home` should require the arm to be within tolerance of the plan's park pose (or take a
  checked park move), and refuse otherwise.

### M4 MEDIUM (real-device behaviour that does not match the vendor documentation): arm settle rule against SDK start latency and jib accuracy
- `_move_arm` (`:229-236`) faults with `position_error` after `settle_samples` (5)
  consecutive not-moving, off-target readings. That happens immediately after `send_to`.
- The SDK says `move.to` "returns once the commands are sent". `is_moving` reflects the
  latest reading, and is `None` before the first one. The adapter turns that `None` into `False`
  at `edelkrone_rig.py:119` and `:205`.
- Stored-pose moves are documented to start 0.6-1.8 s after the command. A move that has not
  started yet therefore looks like a stall, which is a likely false `position_error`.
- The 0.2 deg tolerance is also tighter than the SDK's own arrival check for a jib (0.4 deg) and
  its "may stop up to 0.35 deg short on tilt".
- `SimulatedArm` reports `moving=True` as soon as a command is queued (`:392`), so it cannot
  show this.
- Fix: require seen motion or a start-grace period before counting `still_off`. Use per-axis
  tolerances (from the station profile). Treat `None` as unknown, not as idle. Add a simulator
  option for start latency. Final values are owner/rig work (PL-0533).

### M5 MEDIUM (acceptance scope against TASKS.md:1032 and plan :129-151): items not done and not documented as built
- `RigBackend` protocol, `SimulatedRig`, `EdelkroneRig` (TASKS wording) and plan API
  `move_to(RigTarget)`, `wait_settled(timeout)`, `position()`: what was built is
  `StationRig.execute(MotionStep)` with move and settle combined, plus `ArmUnit` +
  `SimulatedArm`/`EdelkroneArm`. There is no `position()` query.
  This is an acceptable design, but TASKS and the plan must be updated as built (or the API
  added) before the task is checked.
- Manual-elevation fallback (in the TASKS line): not done. The plan §5 makes it conditional on
  the vendor's answer. Either defer it explicitly in TASKS (for example to a new PL ID or
  "after vendor answer") or implement the mode.
- Hash-pinned optional lock (plan :139, :148): not done. The register row honestly says that it
  is added only after vendor confirmation. Acceptable if TASKS/plan record the deferral.
- "A test that Studio starts and imports with the flag off and the packages absent" (plan
  :149): only the core adapter import is tested (`test_edelkrone_rig.py:116-125`). Studio does
  not import the adapter yet, so this is LOW. Record it for PL-0531.
- `layout_changes` subscription (plan :145): replaced by a layout check on every reading
  (`rig_backend.py:303-308`). That is a fair equivalent between polls, but it is not checked
  while the rig is idle. Document it.

### L1 LOW: turntable HOME semantics differ from the PL-0425 model
- `edelkrone_rig.py:178-179`: HOME is `move.to(pan_deg=0)`. That is the HeadONE's own pan zero,
  not a reference sensor.
- The simulator's HOME turns clockwise to the next index (`turntable_driver.py:743-745`).
- On edelkrone the driver's continuous targets grow by 360 deg per ring (about 1800 deg after an
  81-shot run). HOME then unwinds about 5 turns counter-clockwise. That risks the 30 s home
  timeout, and the 0 deg shot is then taken with the backlash from the opposite direction (the
  first `rotate_to(0)` after home has delta 0).
- Whether HeadONE pan accepts continuous coordinates beyond +-360 is not documented in SDK
  0.1.5.
- Fix: state these assumptions in the docstring/LIMITATIONS. Consider a final clockwise
  anti-backlash approach after HOME. Add a vendor question (pan travel range and wrap).

### L2 LOW: the turntable transport does not check the HeadONE's axis at open
- The README says a HeadONE has "PAN or TILT as it is mounted". `open` (`:162-166`) does not
  check `info.axes` for `pan`.
- A tilt-mounted unit would refuse the first MOVE. The adapter turns that into
  `Ack(accepted=False)`, which gives `command_rejected_by_device`: safe, but the message is
  misleading.
- The same `Ack(False)` mapping (`:186-188`) turns a lost link at `move.to` into "rejected"
  rather than `TurntableTransportDisconnected`.

### L3 LOW: `acknowledge` operator id
`rig_backend.py:271` accepts any non-empty string up to 64 characters, including spaces only
(my probe: `"   "` is accepted). It is then logged. The PL-0425 driver uses
`[A-Za-z0-9][A-Za-z0-9._:-]{0,63}`. Reuse that rule.

### L4 LOW: `reset` after a disconnect sets IDLE with the arm unlinked
`reset` (`:277-287`) does not need a connected arm. Probe: e-stop, `disconnect`, `acknowledge`,
`reset` gives IDLE. Then `home` gives a `not_connected` fault. This is safe, but it is a
confusing state path. Restore DISCONNECTED when the arm link is down.

### I1 INFO
- `StationRig.log` is in memory and has no timestamps. The JSONL audit belongs to PL-0532.
- The payload (~3.5 kg) is still not modelled (carried from PL-0526 F7 to PL-0533).
- The flag is enforced in `load_edelkrone_sdk` and `connect_edelkrone_station`
  (`edelkrone_rig.py:217-240`) but not in `StationRig` itself, which is fine for the simulated
  arm. Document that real-device construction must go through `connect_edelkrone_station`.

## Checks that passed
- The adapter's frame mapping meets the driver's expectations:
  - `Ack(command_id, accepted)` is queued synchronously after the SDK call returns. Unmatched
    Acks are ignored by `_accept`.
  - `StatusReport` has a monotonic `report_seq`, a position in [0, 360) through
    `(sign*pan) % 360`, and `moving` from `is_moving`.
  - MOVE sends the driver's continuous target times `pan_sign`.
  - STOP/ESTOP use `move.stop(settle=0)`.
  - An untrusted or missing pan gives `None` (no report), so a silent device becomes the
    driver's `status_timeout` fault.
  - `pan_sign` is applied the same way both ways and is limited to +-1 (test
    `test_edelkrone_rig.py:195-209`).
- Layout: formed with `with_modules=[jib_mac]` and checked against `PAN_TILT_AND_JIB_PLUS` and
  all four axes at connect (`edelkrone_rig.py:76-89`). After that, `status.layout` and
  `modules_responding` are checked on every reading. A dissolved layout gives FAULT
  `layout_lost` (test `:156-176`).
- An untrusted position gives `position_not_trusted`. Stored poses are never used. Only
  absolute `move.to` is used, as the plan requires.
- `stop()` never raises (`rig_backend.py:245-252`), and the SDK `move.stop` is documented not to
  raise.
- An ESTOP latch survives `disconnect` (test `:106-107`). `reset` needs the acknowledgement token
  (`secrets.compare_digest`). After `reset` the rig must home again.
- SDK lazy import: importing the adapter does not import `edelkrone` (subprocess test). The flag
  is strict `true`/`false` and off by default.
- Licence register row: MIT for edelkrone (I confirmed `edelkrone/LICENSE` is in the wheel) and
  for bleak. It records the unreviewed winrt transitive licences, says not locked and not
  frozen, and gives the owner-local wheel hash (truncated). This is honest.
- Public-repo hygiene: the MAC addresses are synthetic (`A4:C1:38:00:00:0x` with zero device
  bytes). There are no personal names, local user paths, secrets or supplier pricing in the diff.
- Authority: no PackScan or Scan Master code is touched. `LIMITATIONS` states software e-stop
  only, SDK stop latency and that no real device was validated.

## Limits
No real edelkrone device, BLE stack or vendor SDK was run; the SDK was read as text only. All
behaviour claims are against `SimulatedArm`, `SimulatedTurntableTransport` and the test file's
`FakeSdk`. No CI run was observed for c903b36b.
