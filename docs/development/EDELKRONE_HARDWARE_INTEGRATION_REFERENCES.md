# Edelkrone hardware integration references

Owner scope (2026-12-07): PackLab controls motorized turntable, phone height and angle, and triggers the existing iPhone capture protocol. Target 91 captures; exact additional ten poses remain owner-defined (previous recipe 5 × 16 + 1 overhead = 81). Do not replace existing iOS, CPU or reconstruction modules.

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
- Validate physical reach at 10,20,30,40,50,90 degrees, collision clearance, camera distance and target framing. Exact 91-pose recipe pending owner confirmation.
- SDK does not auto-reconnect; stored-pose moves may continue after disconnect. Independent physical power cut/emergency stop required; test before unattended operation.
- Reuse iPhone capture result and quality gates, never advance on refusal or timeout. Physical hardware and iPhone tests remain required. Verify SDK commercial-use terms and exact supported hardware before procurement.

Documentation only; no implementation or hardware validation claimed.
