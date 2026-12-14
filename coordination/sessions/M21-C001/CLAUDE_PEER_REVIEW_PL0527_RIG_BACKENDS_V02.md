# CLAUDE_PEER_REVIEW PL-0527 rig backends V02 (re-review of 1804e89c)

- Reviewer: independent Claude peer reviewer (did not author the implementation or TASKS.md).
- Diff reviewed: `33154ff5..1804e89c` (fix commit on branch `pl0525-station-setup`, base origin/main
  e759fdfb), against my V01 findings in `CLAUDE_PEER_REVIEW_PL0527_RIG_BACKENDS_V01.md`.
- Files: `core/src/packlab_core/rig_backend.py`, `core/src/packlab_core/edelkrone_rig.py`,
  `tests/core/test_rig_backend.py`, `tests/core/test_edelkrone_rig.py`,
  `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md` (as-built + deferred block).

## Verdict: PASS_WITH_FOLLOWUPS at 1804e89c

H1, H2, M1 and M2 are fixed and re-probed. M5 and L1 are documented in the plan. L2 and L4 are fixed.
In every probe the rig never moves when it should not. The followups below are a residual e-stop path
in `home()` that is fail-safe but mislabelled and leaves a stale request (R1), M3/M4 only partly
closed (R2, R3), L3 partly closed (R4), and the TASKS wording at check-off (R5). R1 is a cheap fix
and I recommend it before PL-0531/PL-0532 build on this API.

## Commands run by this reviewer
- `PYTHONPATH="core/src;tests/core" .venv python -m pytest -q -p no:cacheprovider --basetemp
  .claude/scratch/rv528 tests/core/test_rig_backend.py tests/core/test_edelkrone_rig.py
  tests/core/test_camera_backend.py tests/core/test_turntable_driver.py
  tests/core/test_rig_kinematics.py`: 84 passed in 1.90 s (basetemp deleted afterwards).
- `ruff check` and `ruff format --check` on the 6 changed .py files of 1804e89c and 33154ff5:
  all checks passed, 6 files already formatted.
- My own probes (scratch, not committed): `probe527v2.py` (SimulatedArm + SimulatedTurntableTransport)
  and `probe527m2.py` (test-file FakeSdk with a virtual clock and injected connect/stop latency).
- The SDK 0.1.5 wheel was read as text only (`python -I` + `zipfile`), not installed or imported.

## V01 findings re-checked
| V01 | Status | Evidence |
|---|---|---|
| H1 e-stop during platter moves | FIXED for execute | `rig_backend.py:200` checks before any step, `:212` after `rotate_to`, `:242` each arm poll; `:289` forwards to the driver. Probes: request pending before platter step -> ESTOP_LATCHED on both, no command; before arm step -> `arm.commands == []`; request injected on the 3rd transport receive DURING a platter move -> driver aborts, rig and driver ESTOP_LATCHED, both request flags cleared, one reset returns IDLE. Latch is now set before stopping (`:292`). Residual in `home()`: R1. |
| H2 FAULT cleared by disconnect | FIXED | `:171` keeps FAULT/ESTOP; `:149-150` refuses connect while latched. Probe: layout_lost -> disconnect -> state FAULT -> connect raises `motion_refused: FAULT`. Test `test_rig_backend.py:171-183`. |
| M1 unexpected exceptions | FIXED | `_guard` (`:330-338`) wraps `home` and `execute`. Probes: `OSError` on the 3rd arm read -> FAULT `unexpected_OSError`, arm queue cleared (stop sent); turntable self-latched while rig homed -> FAULT `unexpected_MotionRefusedError`, acknowledge+reset -> IDLE. Malformed platter step (missing key, 360 deg) now latches FAULT instead of escaping (fail-closed, acceptable). |
| M2 turntable connect/stop budgets | FIXED (for documented latencies) | `:158` passes `timeout_s`; `:126` 3.0 s stop budget used in `stop` (`:277`) and `emergency_stop` (`:297`). Probe with FakeSdk + virtual clock: HeadONE connect 3.0 s and 29.9 s -> connect OK; SDK stop 1.3 s -> stop and estop ok. Stop at 3.5 s -> ack_timeout/FAULT (outside the documented range; fine). |
| M3 park pose | PARTIAL | `home(park=...)` (`:176-193`) checks within max(1.0, tol). See R2. |
| M4 settle rule | PARTIAL | `is_moving None` counts as moving (`edelkrone_rig.py:119`, `:211`); tolerance 0.4 deg; `start_grace_s` 1.0 (`:125`, `:252-256`). See R3. |
| M5 as-built/deferred docs | FIXED in plan | Plan lines 153-165: as-built names, deferred manual-elevation fallback, hash lock, Studio import test (PL-0531), HOME semantics. TASKS wording: R5. |
| L1 HOME semantics | DOCUMENTED | Plan deferred block; unwind/anti-backlash moved to PL-0533. |
| L2 HeadONE pan axis / lost link | FIXED | `edelkrone_rig.py:167-170` refuses a unit without `pan`; `:190-192` maps `not_connected`/`dropped` to a disconnect. Test `test_edelkrone_rig.py:212-227`. |
| L3 operator id | PARTIAL | See R4. |
| L4 reset after disconnect | FIXED | `:321` returns DISCONNECTED when unlinked (test `:181`). |

## Followups (my findings)

### R1 MEDIUM (residual H1, reproduced, fail-safe): `home()` does not honour a pending e-stop request
- `home()` (`rig_backend.py:176-195`) calls `_require_idle` but not `_honour_estop()`. V01 asked for
  the check in `home` as well.
- Probe P2: `connect()`, `request_emergency_stop()`, `home()`:
  - The driver aborts at the start of its `_run` and latches ESTOP. No platter command is sent.
  - The rig latches **FAULT** `turntable_operator_software_estop`, not ESTOP_LATCHED.
  - The rig's own `_estop_request` stays **set**. `reset()` does not clear it.
  - After acknowledge, reset and `home()`, the next `execute()` trips a stale e-stop
    (ESTOP_LATCHED) that the operator did not press again.
- Safety direction: no motion happens in any of these steps. The problems are a wrong latch class,
  which matters for the PL-0532 audit, and a spurious stop later.
- Fix:
  - Call `self._honour_estop()` in `home()` after `_require_idle`.
  - Clear `_estop_request` in `reset()`, or clear it whenever any latch is set.
  - Add a test for a request that is pending at `home`.
- Test note: `test_emergency_stop_requested_during_a_platter_move_latches_both_units`
  (`test_rig_backend.py:148-160`) sets the request before `rotate_to` starts its `_run`. It
  therefore exercises "before the move", not "during" it. My P3 probe covers the real mid-move
  case. Consider a test that injects the request from the transport.

### R2 LOW-MEDIUM (M3 partial): the park check is optional and accepts NaN
- `park` defaults to `None`, and then no park check is made at all.
  - Probe P7: an arm starting at jib_tilt 55 deg / tilt 70 deg homes fine with `home()`.
  - The PL-0529/PL-0531 orchestrator must pass `plan.park` every time. Consider making the
    argument required, or storing park on the rig at plan load.
- `abs(got - float(wanted)) > 1.0` is False for NaN (`:192`). Probe: `park={"jib_tilt_deg": nan}`
  -> homed. Refuse non-finite park values.
- Good: unknown keys and inf are refused (`arm_not_at_park`).

### R3 LOW-MEDIUM (M4 partial, real-device): start grace 1.0 s is below the SDK's own measured start latency
- The SDK README (0.1.5, settings table, `stable_start`) says: "Measured on a HeadPLUS V3: a move
  started 1.4 s after the command with it off and 3.2 s with it on".
- Probe P8 (an arm that reports idle and off target until it starts):
  - latency 0.8 s -> settles;
  - grace 0 -> `position_error`;
  - latency 1.5 s with the default grace 1.0 -> false `position_error`.
- That figure is for stored-pose moves. The start latency of absolute `move.to` is not documented.
  It fails safe (FAULT), but it would stop runs.
- Fix (PL-0533 tuning is acceptable): either require that motion has been seen once before
  `still_off` counts, or set the grace to at least 2 s, or 3.5 s if Stable Start may be on. Also
  record in LIMITATIONS that Stable Start must be off or the grace raised.
- Per-axis tolerances from the station profile remain open (tolerance 0.4 deg is global).

### R4 LOW (L3 partial): operator id accepts control and bidi characters
- `acknowledge` (`:305`) now refuses blank ids. Probe: `"\n x"`, `"a b"` and `"x\u202e"` are
  accepted and logged after `strip()`.
- Reuse the driver's `_OPERATOR` pattern `[A-Za-z0-9][A-Za-z0-9._:-]{0,63}`, as V01 asked.

### R5 INFO (check-off hygiene)
- TASKS.md:1032 still names `RigBackend`, `SimulatedRig`, `EdelkroneRig` and the manual-elevation
  fallback. When it is checked off, the evidence or the line must say: as built `StationRig` +
  `ArmUnit`; fallback deferred (plan line 160).
- `connect_edelkrone_station` builds `TurntableDriver(transport)` with the default 0.25 s
  ack/status timeouts. That is acceptable for the synchronous adapter, because the Ack is queued
  before `_await_ack` starts. Real BLE refresh latency is still owner-rig work (PL-0533).
- Working tree note: during this review the builder committed `8d35e182` (PL-0529 station package
  writer, schema revision) on top of 1804e89c. It is outside this review; I did not touch or review it.

## Checks that passed
- No unwanted motion in any probe. ESTOP and FAULT latches survive disconnect. Reset needs the
  token (`secrets.compare_digest`) and a new home.
- `stop()` never raises. It now sends the turntable STOP only when the turntable is moving or
  homing, so it no longer FAULTs an idle driver on every disconnect.
- Public-repo hygiene of the fix diff: no paths, names, MACs other than the synthetic test MACs, and
  no secrets.

## Limits
No real edelkrone device, BLE stack or installed SDK was used. The behaviour checks run against
`SimulatedArm`, `SimulatedTurntableTransport` and the test `FakeSdk`. I did not observe a CI run for
1804e89c.
