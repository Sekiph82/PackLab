# CLAUDE_PEER_REVIEW PL-0525 capture station plan V01

Reviewer: independent Claude peer reviewer (own findings; not a CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Scope: `git diff origin/main...HEAD` at 962919d1 (TASKS.md +12, plan doc +219). Read-only; SDK README read from the wheel with `python -I` (not installed, not imported).

## Verdict: PASS_WITH_FOLLOWUPS

Diff hygiene: TASKS.md numstat 12/0, no CR bytes in the diff, file ends with LF. No personal names, company names, supplier data or local user paths in the plan or the TASKS lines (grep clean; the wheel path is given only as `.local-data/vendor/...`).

## Verified claims (true)
- turntable_driver.py: PL-0425 state machine, ESTOP latch, settle/backlash, simulated transport, flag `PACKLAB_TURNTABLE_DRIVER_ENABLED` (lines 6-32, 56, 94-107).
- multi_ring_capture_recipe.py: contract `...v1`, height fractions only (lines 10, 45, 51-67).
- remote_control.py: capture/finish one-shot commands over pinned TLS (lines 5, 27).
- manifest.schema.json:19 `"platform": {"const": "iOS"}`; `turntable_mode` def at :104 (and referenced :30). Swift mirror comment at PackLabCaptureTests.swift:1118 exists.
- build_model.py: rings from ARKit azimuths, RING_SIZE=16 fallback (lines 77-88); line 267 already notes a fixed camera/turntable puts all photos in one ring, supporting the plan's PL-0530 point.
- SDK README: Windows/BLE via bleak; `move.to(pan_deg, tilt_deg, jib_pan_deg, jib_tilt_deg)` (README "move.to" row); `wait_until_idle`; `stop`; V4 jibs unsupported under a head, supported alone (README "Not included in release 0.1"); stored-pose moves continue after disconnect, joystick stops; no auto reconnect; HeadONE single axis; MIT in wheel METADATA.

## Findings

MEDIUM
1. Plan section 2 table, turntable_sync row: "done, no caller" is wrong. turntable_driver.py:53 imports `TurntableAngleEvent` and turntable_driver.py:13 uses it (tests also exercise it). Correct wording: "no production caller of `virtual_camera_to_world` / `synchronize_turntable_angles` outside the simulated driver". Verify before PL-0529 relies on it.
2. Plan section 2 (lines 44-45) cites "EDK-04, vendor question 1" for the V4-jib question. In EDELKRONE_HARDWARE_INTEGRATION_REFERENCES.md:36 EDK-04 is coordinated axis control / point-mode limits; the jib/head compatibility is EDK-02 (:34). Fix the cross-reference.
3. Recipe conflict not reconciled: the reference doc (lines 3, 22, 38, 42) says target 91 captures and the extra ten poses are owner-undefined (EDK-06, EDK-10); the plan fixes 81 ("owner, unchanged"). PL-0525 or PL-0534 must update EDK-06/EDK-10 (or record the owner decision) so two docs do not carry different counts. PL-0481 says "80", real captures 81-83; the plan's 81 is fine but should say so.
4. Motion-path safety gap (section 3, PL-0526/0532). SDK README: `move.to` "each axis starts on its own and is not kept in step", and separately connected units are not kept in step (README section 2, "Units connected separately"). The plan's reachability check covers only target poses. It needs per-move axis ordering / intermediate waypoints (e.g. raise jib before head tilt, jib clear before platter turns with a product) and transit-clearance checks, otherwise a collision-free target pair can still collide in transit. Add to PL-0526 acceptance.
5. SDK layout dissolution not planned. README: a layout dissolves when a module is silent ~5 s and the head's stored poses are deleted; a refused move then names the change (`layout_changes`, `layout_refused`). PL-0532 fault list lacks "layout lost" and PL-0527 lacks `with_modules` layout formation / "switch all units off and on before forming a different layout". Also stop() takes ~0.6-1.3 s in a layout (README `stop`) - the software e-stop is not instantaneous; PL-0532 should state the stop latency and keep the physical power cut as the primary safety.

LOW / follow-ups
6. Dependency governance missing from PL-0527: no mention of `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md`, `tools/packaging/windows_component_license_registry.json`, bleak (and its Windows BLE transitive deps) licence entries, hash-pinned lock, or OwnerDev packaging impact (frozen build must not import the optional extra; a test that the flag-off Studio imports no `edelkrone`/`bleak`). The plan says "separate optional lock"; make registry + OwnerDev build check explicit acceptance. Also EDK-01 says SDK licence "unverified"; plan states MIT "from the README" but the MIT claim is from wheel METADATA/LICENSE, not the README - reword and close EDK-01 explicitly.
7. Phone-side "station mode" (PL-0528 item 1) is an iOS change needing iOS CI, schema mirror and device install, but has no PL ID in TASKS.md; PL-0528 is a Python task. Add an iOS PL (or state it under PL-0528 with its CI/device gates). iphone-main-camera-calibration.schema.json:23 also has `platform` const "iOS"; PL-0529 should state whether calibration schemas change (camera packages need a non-iPhone intrinsics path) and add a Python/Swift schema-mirror parity test, plus a `capture_inbox` negative test (non-iOS rejected before the revision).
8. TASKS.md lines carry no dependency or gate markers. PL-0532 ("documented, tested" physical power cut), PL-0527 EdelkroneRig, PL-0528 PhoneRemote/Tethered and PL-0531 imply hardware behaviour; only PL-0533/0534 are labelled "Hardware-gated". Add "software half only; physical EXTERNAL_PENDING until PL-0533/0534" to PL-0527, 0528, 0532 so none can be closed on simulation. Add explicit dependencies (0525->0526->0527; 0529 before 0530; 0531 after 0527/0528/0529).
9. i18n/tests are mentioned only for PL-0531. Add the TR/EN key-parity test, and a no-network/no-BLE-in-CI guard, to acceptance (PL-0531/0527).
10. Pose priors (PL-0529/0530): turntable_sync documents a z-up station frame (docstring: ARKit y-up must be converted); plan should name the frame conversion and that priors from kinematics are unverified until PL-0533 (stated partly in section 3; make a test requirement).
11. PL-0525 TASKS text says "multi-ring recipe contract v2 with elevation angles"; the plan header says "PLAN ONLY" while the section says "this document + code". Clarify that the PL-0525 flip needs the code, not just this document.

## Gates
No hardware claim in the plan is presented as verified (status line says plan only, vendor answers pending, section 5 forbids simulation-only closure). TASKS.md wording in items above should mirror that.

## Not checked
Did not run tests (docs only); did not verify vendor behaviour on hardware.
