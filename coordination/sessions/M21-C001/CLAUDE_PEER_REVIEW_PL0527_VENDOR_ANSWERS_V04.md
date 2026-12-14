# CLAUDE_PEER_REVIEW - PL-0527 / PL-0525 / PL-0537 vendor answers fold-in (V04)

Reviewer: independent Claude Code source reviewer (did not author the change).
Commit reviewed: `b0c1d8d4` ("PL-0527/PL-0525/PL-0537: fold in the vendor's written answers"),
diff `b0c1d8d4~1..b0c1d8d4`, PR #186 (branch `pl0525-station-setup`). Read-only review; no source edited.

## Verdict: CHANGES_REQUIRED

One medium finding (F1) breaks the stop-before-disconnect guarantee that this commit exists to add.
Small fix. Everything else is PASS or a follow-up.

## Tests run by the reviewer

- `pytest tests/core/test_edelkrone_rig.py tests/core/test_rig_backend.py`: 28 passed.
- `QT_QPA_PLATFORM=offscreen pytest tests/studio/test_studio_setup_view.py`: 6 passed.
- Reviewer probe against the test fake SDK (scratch script, not committed): if `jib.disconnect()`
  raises, `EdelkroneArm.disconnect()` propagates the error and the HEAD is neither stopped nor
  disconnected (`head.move.calls == []`, `head.connected is True`, `arm._head` still set). Confirms F1.
- Basetemp deleted afterwards. No hardware, no real SDK, no CI run inspected for this commit.

## Findings

### F1 (MEDIUM, must fix) - one unit's disconnect failure skips the other unit's stop
`core/src/packlab_core/edelkrone_rig.py:129-140`. The loop stops and disconnects the jib first; the
inner `try/finally` re-raises a `device.disconnect()` exception, which leaves the `for` loop, so the
head gets no `move.stop()` and its link stays open. Vendor guidance is to call `move.stop()` on
every unit in `finally`; a disconnect error on a dropped link is plausible. Paths affected:
`EdelkroneArm.disconnect()`, the `connect()` cleanup (`:112-114`), and `StationRig.disconnect()`
(`rig_backend.py:172-174` stops first, so the head is stopped there, but its link stays open and
`_linked` is not cleared). Fix: stop every unit first, then disconnect each in its own `try`,
clear every attribute, and re-raise the first error at the end. Add a test where `jib.disconnect`
raises and assert the head was stopped and disconnected. The existing
`test_stop_failure_does_not_keep_a_link_open` covers only a failing `stop`.

### F2 (LOW, follow-up) - stop on connect does not wait, and `home()` does not check motion
`edelkrone_rig.py:71,83-84` stops a unit that is still moving with `settle=0`, then connect goes on.
`StationRig.home()` (`rig_backend.py:192-203`) reads the arm pose but never checks
`reading.moving`, so a unit still slowing down after the on-connect stop can pass the park check,
and the platter can be homed at the same time. Suggested: on connect, after a stop, wait until
`is_moving is False` within a timeout (or use the SDK's default settle), or make `home()` refuse
while `reading.moving`.

### F3 (LOW, follow-up) - the layout check is now tautological for the real adapter
`edelkrone_rig.py:170-172` always returns `layout=EDELKRONE_ARM_LAYOUT, modules_responding=True`,
so `StationRig._check_layout` (`rig_backend.py:365-370`) can never fire for edelkrone and
`layout_lost` cannot happen. This is acceptable: with three separate links, a lost unit now shows up
as a `refresh()` SDK error and becomes `sdk_*` FAULT, which the updated test covers. Unit identity is
checked only at connect (axes). Either note in `ArmUnit` / `_check_layout` that the edelkrone arm
reports a fixed layout, or have `read()` re-check `info.axes` per unit so the check means something.
The `rig_backend.py` docstrings are stale: line 5 and line 96 say "one layout", line 16 says "a
move to a stored pose continues" (the vendor says pose OR angle), and `LIMITATIONS` line 43 says
"stop ... in a layout".

### F4 (LOW) - BLE address checks are case-sensitive
`edelkrone_rig.py:101` and `:301` compare raw strings. `"a4:c1:..."` and `"A4:C1:..."` for the same
unit pass as distinct (the reviewer probe confirmed). Normalise (upper-case, strip) before the
uniqueness check; also reject an empty `headone_mac` explicitly.

### F5 (LOW) - an exception inside `_open` before it returns leaks an unstopped link
`edelkrone_rig.py:121-127`. The device is not stored on `self` until `_open` returns, so a non-SDK
exception (for example from `device.info`) after `sdk.connect` leaves the link open, and the
`connect()` cleanup cannot see it. Also `:125` `device.disconnect()` is not in a `finally`. Wrap the
body after connect in `try/except BaseException: stop + disconnect; raise`.

### F6 (LOW, docs) - possible over-attribution to the vendor
- `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md:340-341`: "A fixed distance across
  10-50 deg is possible with direct jib and head angles (or 12 pose slots per unit)". The vendor
  summary given to this reviewer says reach over about 40 cm, 90 deg tilt, the `move.to` axis
  names and 12 pose slots, not constant distance. If the vendor did not say it, phrase it as
  PackLab's inference, to be measured in PL-0533.
- `PL-0525...md:345` and `apps/windows-studio/src/packlab_studio/studio_setup_view.py:62`:
  "keep heavy products centred" sits inside a "Vendor:" statement. If this is PackLab's advice and
  not the vendor's, move it out of the attributed clause.
- The power and tripod item names (Adapter PLUS 9 V 6 A, Power Module for 4 devices, LP-E6 dummy,
  Tripod X PRO/Rapid) could not be checked against the reviewer's summary: NOT_VERIFIED.
- `PL-0525...md:192`: "hash-pinned optional lock (after the vendor answer)" is stale now that the
  answer has arrived; it is now gated on the owner approving the SDK 0.1.6 download.

### F7 (INFO) - splitting targets per unit is consistent with StationRig
Every `MotionStep` from `rig_kinematics.py:383-403` targets one unit only (jib: jib axes; head:
head axes). `send_to` (`:147-154`) splits correctly and skips an empty part. Settle uses `moving` =
OR over both units and pose from both, so a jib step also waits for the head to be idle
(conservative). A failing `move.to` on either unit becomes a FAULT, and `StationRig._fault` stops
both. If one step ever carried both units' axes, the two moves would run unsynchronised at the same
time. The plan never does this today; `StationRig._move_arm` does not check that the target keys
match `step.unit` (pre-existing).

## Checks that PASS

- Partial connect cleanup: if the head is OK and the jib is wrong or missing, the head is stopped
  and disconnected (tested). Double `disconnect()` is a no-op. `stop()` with no links is safe.
- Link-drop fault path: a jib `refresh` error becomes `sdk_not_connected` FAULT, and the head is
  stopped (tested). The docs say correctly that a lost unit finishes its move anyway and that the
  physical power cut stays the primary E-stop.
- Stop on connect for head, jib and HeadONE, and stop before disconnect / close, are tested. An
  unknown motion state (`None`) counts as moving.
- Turntable `close()` is stop-then-disconnect with nested `finally`. It is a single device, so
  F1 does not apply.
- Docs and Studio text say "vendor's word, not tested" and do not claim hardware validation.
  EDK issues are "narrowed, not closed". The Studio test checks that attribution and the
  "nothing has been tried" note.
- Turkish strings: the new entries are correct and natural. The page's Turkish-coverage test
  passes.
- Privacy: the diff has no vendor contact names, email addresses, quoted prices or delivery terms
  from the vendor's answer. Item 7 says only "answered to the owner; not recorded". The remaining
  "$23/$29" trigger price is a pre-existing public website price, not taken from the email.

## Not verified

The real SDK 0.1.6 behaviour (whether `disconnect()` raises after a drop, `stop(settle=0)` delivery
before disconnect, `info.axes` naming for a standalone JibPLUS v2) and all hardware behaviour.
