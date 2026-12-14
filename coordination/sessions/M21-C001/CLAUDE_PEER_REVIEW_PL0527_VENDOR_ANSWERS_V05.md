# CLAUDE_PEER_REVIEW - PL-0527 / PL-0525 / PL-0537 vendor answers, re-review of V04 fixes (V05)

Reviewer: independent Claude Code source reviewer (did not author the change).
Commit reviewed: `905efb15` ("PL-0527: address review V04"), diff `b0c1d8d4..905efb15`, PR #186
(branch `pl0525-station-setup`). Read-only review; no source edited.

## Verdict: PASS_WITH_FOLLOWUPS

The must-fix finding F1 is resolved correctly, and so are F2 (connect part), F4 and F5. F3 and F6
were handled as docs changes. The remaining items are LOW and do not block.

## Tests run by the reviewer

- `pytest tests/core/test_edelkrone_rig.py tests/core/test_rig_backend.py`: 32 passed (28 in V04
  plus 4 new tests).
- `mypy core/src/packlab_core/edelkrone_rig.py core/src/packlab_core/rig_backend.py`: no issues
  in 2 source files.
- Basetemp deleted afterwards. No hardware, no real SDK, no CI run inspected for this commit.

## Status of the V04 findings

- **F1 (MEDIUM) - RESOLVED.** `core/src/packlab_core/edelkrone_rig.py:119-134` `_release()` calls
  `_stop_quietly` on every device first, then calls `disconnect()` on each in its own `try`
  (catching `BaseException`), keeps the first error and re-raises it after every link is closed.
  `EdelkroneArm.disconnect()` clears `_jib`/`_head` before releasing, so a second call does
  nothing and `read()` gives `not_connected`. The `connect()` cleanup, `_open()` and the turntable
  `close()` all use `_release`. New test `test_a_failing_jib_close_still_stops_and_closes_the_head`
  fails on the V04 code (the head was not stopped) and passes now.
- **F2 (LOW) - RESOLVED for connect; `home()` part not changed.** `_stop_if_still_moving`
  (`:87-116`) now stops a moving unit and polls `refresh()`/`is_moving` every 0.1 s until
  `STOP_ON_CONNECT_TIMEOUT_S = 3.0`, and returns False if it cannot show the unit idle. Arm
  (`:174-175`) and turntable (`:268-269`) then refuse with `unit_not_idle_on_connect` and release
  the link. The wait is bounded by the injected clock (test checks 2.9 to 3.5 s).
  `StationRig.home()` (`rig_backend.py:183-205`) still does not check `reading.moving`; with the
  idle-on-connect wait this matters much less. Kept as a follow-up.
- **F3 (LOW) - RESOLVED as docs.** `rig_backend.py:5-6,11-12,18-19,46,99` no longer say "one
  layout" and say "pose or angle continues to completion (vendor confirmed)". The layout check
  stays fixed for the edelkrone adapter, as V04 accepted.
- **F4 (LOW) - RESOLVED.** `unit_address()` (`:79-84`) trims and upper-cases, and refuses empty or
  `None`. It is used in `EdelkroneArm.__init__`, `EdelkroneTurntableTransport.__init__` and in the
  three-address uniqueness check in `connect_edelkrone_station`. Tested with a lower-case duplicate
  and a blank HeadONE address.
- **F5 (LOW) - RESOLVED.** `_open()` (`:170-181`) and the turntable `open()` (`:262-273`) wrap
  everything after `sdk.connect` in `try/except BaseException: release; raise`. Test
  `test_unexpected_error_after_connect_releases_the_link` (a `RuntimeError` from `info.axes`) checks
  that the jib is stopped and both links are closed. `StationRig.connect` catches only `RigError`,
  but the adapter has already released its links, so a non-RigError leaves no open link.
- **F6 (LOW, docs) - RESOLVED.** The coordinator relayed that the vendor's written answer does
  include the fixed-distance/12-pose-slot, "Medium for 3.5 kg, keep heavy items centred",
  power-module and tripod statements, so those attributions stand. I cannot check this myself
  (NOT_VERIFIED against the original email). The stale lock wording at
  `PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md:192` now says it waits for the owner to approve the
  SDK 0.1.6 download.
- **F7 (INFO)** unchanged; still consistent.

## New findings (all LOW)

### N1 (LOW) - behaviour change: a fresh link with no reading is now refused; comment is stale
`edelkrone_rig.py:99-103`. If the first `refresh()` after connect raises, the unit is stopped and
the function returns False, so the connection is refused. Before, this was accepted. Refusing is
the safer choice, but the comment at `:101` still says "a fresh link without a reading is still
stopped". Also, an `is_moving` that stays `None` after `refresh()` now causes a 3 s wait and then a
refusal. If the real SDK 0.1.6 reports `None` or raises on the first refresh, no unit could ever
connect. Fix the comment, and check this against the real SDK in PL-0533. No test covers a first
refresh that raises.

### N2 (LOW) - a close error during connect cleanup hides the original reason
`edelkrone_rig.py:178-180` and `:270-272`: if `_release([device])` / `self.close()` raises inside
the `except BaseException` block, the cleanup error replaces the refusal reason (for example
`unit_not_idle_on_connect` or `layout_refused`). The original stays only as `__context__`. The
same applies in `EdelkroneArm.connect()` when `self.disconnect()` raises. Links are still closed,
so this affects only diagnostics. Suggested: release in a nested `try` and suppress or log the
close error while re-raising the original.

### N3 (LOW, test quality)
- `tests/core/test_edelkrone_rig.py:305-306` creates an unused `sdk` / `moving_on_connect`. This is
  dead code; the test uses `stuck`.
- The F1 test proves that both units are stopped and the head is closed. It does not prove that
  every stop happens before the first close: a stop-then-close per unit with `continue` on error
  would also pass. The order is right in the code (`:125-127`). An order-recording fake would lock
  it in.
- The `FakeMove.stop()` fake now sets `is_moving = False`, so the older test
  `test_units_left_moving_are_stopped_on_connect_and_stopped_before_disconnect` now goes through the
  wait path as well. That is fine. The turntable `unit_not_idle_on_connect` path and the turntable
  close-error path are not tested.

### N4 (INFO) - addresses are sent to the SDK upper-cased
`sdk.connect(mac=...)` now gets the normalised (upper-case) address. This is normal for BLE MACs.
Whether SDK 0.1.6 matches case-insensitively, and the platform address format (on macOS
CoreBluetooth gives UUIDs, not MACs), is NOT_VERIFIED.

## StationRig integration

`rig_backend.py` has only docstring and `LIMITATIONS` text changes; there is no logic change. The
`ArmUnit` protocol is unchanged. `StationRig.disconnect()` (`:173-181`) calls `stop()` and then
`arm.disconnect()`. A close error from the arm now comes after both links are closed. It still
propagates out of `StationRig.disconnect()` before `_linked = False` and the state update, so the
rig object keeps `_linked=True` while both links are closed (pre-existing; V04 noted it for the
head). A later `connect()` is then refused as `already_connected`. Follow-up: put the rig state
update in a `finally`. All 32 focused tests pass, and no existing StationRig test changed.

## Not verified

Real SDK 0.1.6 behaviour (first `refresh()` after connect, whether `is_moving` is `None`, whether
`disconnect()` raises after a drop, delivery of `stop(settle=0)` before disconnect, address case
handling) and all hardware behaviour. The vendor attributions rely on the answer relayed by the
coordinator.
