# CLAUDE_PEER_REVIEW PL-0527 rig backends V03 (re-review of 4e9ddd98)

- Reviewer: independent Claude peer reviewer (did not author the implementation or TASKS.md).
- Diff reviewed: `8d35e182..4e9ddd98` on branch `pl0525-station-setup`, specifically
  `core/src/packlab_core/rig_backend.py` (+19/-5) and `tests/core/test_rig_backend.py` (+25/-1). It
  was checked against my V02 followups R1-R4. The commit also adds my V02 and PL-0528 V01 files
  unchanged.

## Verdict: PASS at 4e9ddd98

All four V02 followups are fixed and re-probed. Every V01 fix still holds (no regressions in my
probes). The remaining items are INFO for PL-0529/PL-0531/PL-0532 and do not block.

## Commands run by this reviewer
- `pytest -q -p no:cacheprovider --basetemp .claude/scratch/rv528` on test_rig_backend,
  test_edelkrone_rig, test_camera_backend, test_turntable_driver, test_rig_kinematics and
  test_station_package: 96 passed in 3.91 s (basetemp deleted).
- `ruff check` and `ruff format --check` on rig_backend.py, test_rig_backend.py, camera_backend.py
  and test_camera_backend.py: passed, already formatted.
- My scratch probes `probe527v2.py` and `probe527m2.py` were re-run unchanged. They were not
  committed.

## V02 followups
| ID | Status | Evidence |
|---|---|---|
| R1 home ignores pending e-stop; stale request | FIXED | `rig_backend.py:187` `_honour_estop()` in `home`; `:330` `reset` clears the request. Probe P2: pending request -> `home` raises `emergency_stop`, rig and driver ESTOP_LATCHED (not FAULT), rig request cleared; acknowledge/reset -> IDLE; home + platter execute succeed (no spurious e-stop). Test `test_a_pending_request_blocks_home_and_reset_clears_it`. |
| R2 park NaN | FIXED (finite check) | `:197-202`. Probe: NaN, inf and unknown keys -> `arm_not_at_park`. Test `test_park_nan_and_control_characters_are_refused`. Park is still optional: INFO-1. |
| R3 start grace | FIXED | `:129` 3.5 s with the SDK README citation. Probe P8: 1.5 s start latency settles; stall detection still faults (`position_error` in P10 stall setup). |
| R4 operator id | FIXED | `:67` `_OPERATOR` identical to the driver pattern; `:315`. Probe: `"a b"`, `"\n x"`, `"x\u202e"` refused; 64 chars accepted. |

## Regression re-probe of V01 fixes (all still pass)
- **H1:** a request pending before a platter step or an arm step sends no command. Injected
  mid-move on the 3rd receive, it latches both units, and one reset returns IDLE.
- **H2:** after disconnect the state stays FAULT and `connect` gives `motion_refused: FAULT`.
- **M1:** `OSError` gives FAULT `unexpected_OSError` with the arm queue cleared.
  `MotionRefusedError` gives FAULT and recovers after reset.
- **M2:** FakeSdk HeadONE connect at 3.0 s and 29.9 s connects. An SDK stop of 1.3 s is ok for
  stop and estop.

## INFO (non-blocking, my findings)
- **INFO-1:** `home(park=None)` still skips the park check (probe P7: an arm at jib 55 deg / tilt
  70 deg homes). The orchestrator (PL-0531/PL-0532) must always pass `plan.park`. Consider making
  it required when the run is wired.
- **INFO-2:** `reset()` clears `_estop_request` after `turntable.reset_fault`. A cross-thread
  request that arrives exactly inside that window is dropped for the arm. The driver keeps its own
  forwarded flag, so the platter would still latch. This is a narrow race in a software latch whose
  primary safety is the physical power cut. Note it for PL-0532: clear the flag before the
  turntable reset, or compare a request counter.
- **INFO-3:** TASKS.md:1032 wording (RigBackend/SimulatedRig/EdelkroneRig, manual fallback) has to
  be reconciled with the plan's as-built and deferred block when the task is checked off.

## Limits
No real edelkrone device, BLE or installed SDK was used. I did not observe a CI run for 4e9ddd98.
