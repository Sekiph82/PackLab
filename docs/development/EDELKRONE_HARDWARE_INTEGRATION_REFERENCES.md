# Edelkrone hardware integration references

Owner scope (2026-12-07): PackLab controls motorized turntable, phone height and angle, and triggers the existing iPhone capture protocol. Target 81 captures (owner, 2026-12-14): 5 rings × 16 + 1 overhead; the earlier 91-capture target is superseded. Plan: PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md. Do not replace existing iOS, CPU or reconstruction modules.

## Vendor SDK / driver references
- Python BLE SDK and user guide: https://pypi.org/project/edelkrone/
- Versioned SDK documentation: https://pypi.org/project/edelkrone/0.1.2/
- BLE transport dependency: https://github.com/hbldh/bleak (upstream dependency, not an Edelkrone-specific driver).
- Install: `pip install edelkrone` (Python >=3.11, Windows BLE). Examples: `python -m edelkrone.examples.read_device` and `python -m edelkrone.examples.store_and_return`.

SDK documents HeadPLUS V3 and JibPLUS layout axes pan, tilt, jib_pan, jib_tilt; JibONE uses slide. HeadONE has a single pan or tilt axis depending on mounting. Candidate HeadONE v2 turntable configuration requires actual device/firmware verification. No verified public vendor SDK GitHub source repository identified; use published package, do not assume open-source license.

## Integration points
- `core/src/packlab_core/turntable_driver.py` (PL-0425): existing transport abstraction, simulated only; implement vendor adapter without replacing safety state machine.
- `core/src/packlab_core/turntable_sync.py` (PL-0426).
- `core/src/packlab_core/multi_ring_capture_recipe.py`: existing declarative planner; currently height fractions, not physical elevation angles.
- `docs/development/PL-0429_REMOTE_CAPTURE_PROTOCOL.md`: existing Windows-to-iPhone capture/finish and result reporting; reuse.

## SDK limitations / acceptance gates
- SDK 0.1 documents discovery, connect, status/position polling, joystick, stored poses, stop and idle wait. Direct arbitrary coordinate moves are not documented as supported in 0.1.2. Validate exact 22.5-degree platter positioning using calibrated feedback or supported stored poses; do not claim precision before testing.
- Point mode is not supported with a turntable connected in the documented release. Investigate independent BLE connections for turntable and head+jib; separate units are not synchronized by SDK. PackLab can sequence stationary moves and capture only after verified settle.
- Validate physical reach at 10,20,30,40,50,90 degrees, collision clearance, camera distance and target framing. Recipe: 81 poses (5 × 16 + 1 overhead).
- SDK does not auto-reconnect; stored-pose moves may continue after disconnect. Independent physical power cut/emergency stop required; test before unattended operation.
- Reuse iPhone capture result and quality gates, never advance on refusal or timeout. Physical hardware and iPhone tests remain required. Verify SDK commercial-use terms and exact supported hardware before procurement.

Documentation only; no implementation or hardware validation claimed.


## Open issues register (all OPEN; not validated)

| ID | Unresolved issue | Required closure evidence |
|---|---|---|
| EDK-01 | Public vendor SDK source repository not located; commercial license and redistribution terms unverified | Vendor source link if available, written license confirmation and pinned package version |
| EDK-02 | Exact JibPLUS/JibONE, HeadPLUS V3, HeadONE V2 and turntable firmware compatibility | Vendor confirmation and real Windows BLE discovery/control logs for selected models |
| EDK-03 | Arbitrary absolute target positioning not documented in SDK 0.1.2 | Supported API or calibrated closed-loop/stored-pose approach; measured repeatability at all required platter positions |
| EDK-04 | Coordinated independent control of platter, phone height and phone tilt; point mode limitation with turntable | Demonstrate all axes controlled from PackLab without manual Edelkrone app intervention; verify connection topology and settling |
| EDK-05 | Mechanical reach at 10, 20, 30, 40, 50 and 90 degrees, including true overhead position | Physical rig measurements, framing, clearance, payload and collision checks across intended package sizes |
| EDK-06 | 81-image recipe exact pose distribution | Owner confirmed 2026-12-14: 10/20/30/40/50 deg × 16 platter stops of 22.5 deg + 1 overhead; verify physical reach on the rig |
| EDK-07 | BLE disconnect, timeout, reconnect, emergency stop and residual motion | Fault injection on real hardware; independent physical stop and safe re-home/recovery verified |
| EDK-08 | End-to-end automatic iPhone trigger and capture acknowledgement on physical iPhone | Reuse PL-0429; verify real LAN, quality gates, per-pose acknowledgement, retries without duplicates and final delivery |
| EDK-09 | Existing turntable transport is simulation-only; actual encoder semantics and calibration unknown | Implement vendor adapter; validate clockwise reference, homing, backlash, angle error and settled status against physical measurements |
| EDK-10 | Full unattended 81-capture run not demonstrated | Real hardware run with pose/angle/height/capture audit logs, 81 accepted unique images, no manual motor control and successful handoff to existing PackLab pipeline |

Vendor written answers (2026-12-14) narrow, but do not close, several issues: EDK-02 (JibPLUS v2, HeadPLUS v3, HeadONE v2 each SDK-controllable from Windows over BLE as separate units; no jib-under-head set in SDK 0.1), EDK-03 (SDK 0.1.6 adds HeadONE `move.to(pan_deg=)` plus `wait_until_idle()`; smallest step 0.00061 deg; repeatability not stated), EDK-04 (three separate connections addressed by BLE MAC, not motion-synchronised), EDK-05 (vendor states overhead over a ~40 cm product and 90 deg head tilt are reachable; Turntable Module rated 9 kg with HeadONE v2), EDK-07 (moves continue to completion after a lost link: stop in `finally`, stop on reconnect, physical stop button). Each still needs the closure evidence above on real hardware. Details: `PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md` section 6.

Resolve procurement-critical issues EDK-01 through EDK-05 and safety feasibility EDK-07 with vendor evidence before committing to hardware purchase where possible. Physical acceptance requires actual equipment. Do not mark any issue closed on simulation alone. No changes to existing iPhone integration, CPU optimization or reconstruction engine are requested. This register is documentation, not a claim of completed implementation.
