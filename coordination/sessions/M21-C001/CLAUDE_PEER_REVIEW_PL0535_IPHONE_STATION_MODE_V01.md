# CLAUDE_PEER_REVIEW PL-0535 iPhone station mode (software half) - V01

- Reviewer: independent Claude reviewer subagent. I did not write the code or TASKS.md.
- Scope: `git diff c789753e..429cb900` (PR #193, branch claude/cranky-hodgkin-f748e9, 13 files, +1072/-48)
- Date: 2026-12-16
- Verdict: **CHANGES_REQUIRED**. F1 and F2 are small. They concern what the phone records about each photo and what the station gate actually measures. Both should be fixed before merge. The rest can be follow-ups. The Swift side is **NOT_VERIFIED**: I found no compile errors by reading, but the macOS Simulator build and XCTest job was still QUEUED when I checked.

## Evidence I gathered myself
- Python tests, run by me in the project venv: `tests/core/test_station_phone_fields.py tests/transfer/test_remote_control_station.py tests/transfer/test_remote_control.py tests/core/test_camera_backend.py tests/core/test_station_run.py tests/core/test_station_recipe.py tests/core/test_station_package.py`: **106 passed in 15.89 s**. I deleted the basetemp `.claude/scratch/rv535` afterwards.
- `ruff check` and `ruff format --check` on the 5 changed Python files: clean. `mypy` on `camera_backend.py`, `station_run.py` and `remote_control.py`: no issues.
- XCTest count: `grep -cE "func test"` in `PackLabCaptureTests.swift` gives 247 at c789753e and 254 at HEAD (+7 PL-0535 tests). That matches `expected=254` in `.github/workflows/packlab-capture-macos.yml:611`. No other hard-coded count found.
- PR #193 checks when I looked: signing scan SUCCESS; Locked Python quality and the device archive IN_PROGRESS; Simulator build/XCTest and the simulator e2e QUEUED. I have seen no Swift compiler output.
- Build settings: Swift 6.0, `SWIFT_STRICT_CONCURRENCY = complete`, `SWIFT_TREAT_WARNINGS_AS_ERRORS = YES`, iOS 17. I read the Swift diff against those settings (see "Areas checked").

## Findings

### F1 - MEDIUM - The station camera-lock state recorded with each photo is not what the device is doing
`apps/ios-capture/PackLabCapture/Services/CameraFoundation.swift:1344-1349` (`lockForStation`), `apps/ios-capture/PackLabCapture/ContentView.swift:1066` (`observeCameraControlsIfDue` skipped while locked), `ContentView.swift:1054`, `Services/M04CaptureEngine.swift:287-291`.
- **Partial lock reported as "failed".** `lockForStation` runs `observeFocus(); lockFocus(); lockExposure()` with no dependency between the steps. If focus is still adjusting, `lockFocus` throws `stabilizationRequired` and the focus state becomes `.failed`, but `lockExposure` still sets `exposureMode = .locked`. The XCTest shows it: in `testPL0535StationLockUsesAVFoundationFocusAndExposureLock` the `busy` driver ends with `exposureMode == .locked`; only focus is asserted. Every later photo then records `cameraLock: failed`. The `StationCameraLockState` doc ("the lock failed ... capture continues on auto") and the plan text ("a failed or missing lock is recorded, capture continues") are false for exposure, which stays locked at the first shot's metering. `recordAcceptedShot` returns true only once (`acceptedShots == 1`), so the lock is never retried.
- **"locked" is never checked.** The doc comment on `lockForStation` says "a lock it does not keep shows up as `failed` here or later". There is no "later". While the state is `.locked`, `observeCameraControlsIfDue` returns early (`stationMode.cameraLock != .locked`), and nothing reads back `device.focusMode`/`exposureMode`. ARKit drives this device and `isAutoFocusEnabled` is never set to false (no match in the app), so ARKit could put it back on auto while every photo still records `locked`. The plan says this is unverified on a device, which is fair. But the per-photo field presents a requested state as an observed one.
- The stale comment at `ContentView.swift:1032-1034` and the on-screen message at `:1052` ("locks not applied during AR tracking") now contradict station mode.
Fix (small):
- (a) Lock exposure only after focus locked, or put exposure back to continuous when focus fails, so `failed` really means "on auto".
- (b) While station-locked, keep a cheap read-back (add `focusMode`/`exposureMode` getters to `CameraDeviceControlDriver`) and downgrade to `failed` when the device is not locked. Or rename the recorded value to something like `lock_requested` and drop the "or later" claim.
- (c) Optionally set `isAutoFocusEnabled = false` on the AR configuration in station mode.
- Extend the XCTest to assert the exposure mode in the failed case.

### F2 - MEDIUM - The station sharpness gate measures a live preview frame that can be up to 2 s old, not the photo it is stored with
`ContentView.swift:656-659` (`maximumLiveEvidenceAge = 2.0`, line 108) and `:675-683`.
In station mode the gate runs `SharpnessAnalyzer.analyze(evaluation.input.frame, ...)` on the latest live-loop evaluation. That loop runs at about 2 Hz on a 64x48 preview sample, and the evaluation is accepted if it is up to 2.0 s old. Studio sends `capture` right after the platter step reports done (`station_run.py:285-286`). So the frame being judged was most likely taken while the platter was still turning, which gives a false `station_sharpness_reject` and a FAILED shot. It may also come from before the move (the previous stop), which would pass a still that was never measured. The value is then written into `StationShotRecord.sharpness` as if it belonged to the photo.
The tests cannot show this because they inject a fixed frame with timestamp 19.9 and capture at 20.0.
Fix (small):
- In station mode, require an evaluation taken after the command arrived (for example, wait up to about 1 s for the next live tick with `input.monotonicTimestamp >=` the receipt time, else refuse `live_frame_stale`). Or analyse the still that was captured.
- Store the frame timestamp, or name the field `liveFrameSharpness`, so the record says what was measured.
- Add a test where the evaluation predates the request.

### F3 - LOW - Older app plus new Studio: the photo is taken before Studio can refuse it
`core/src/packlab_core/camera_backend.py:485-488`.
An app without station mode ignores the `station` key and runs a normal Manual Capture. That is usually refused with `object_center_unset`. With the turntable preset it can be saved, and then Studio raises `phone_station_mode_unsupported` after the fact. The phone package then holds a photo with no station fields. A Studio retry takes another one. This is documented and acceptable. Two notes:
- a capability flag in the phone status would avoid it, but the PL-0429 Studio parser refuses unknown status keys (`parse_status`, `remote_control.py:155`), so adding one would break old Studios. Keep the current design and state in the plan that the phone package may contain orphan photos in this case.
- the run log should say so for the operator.

### F4 - LOW - A mismatched echo shows up as a result timeout, and status stays frozen until the next command
`apps/windows-studio/src/packlab_studio/remote_control.py:373-375`.
"result shot does not match" rejects the whole status report (HTTP 400). Studio then keeps no status from that phone until its `last_result` changes. The camera sees `phone_result_timeout` instead of a named refusal. The event is not logged either: `rejected_result` is recorded only for unknown commands. This only happens with a buggy or hostile phone, so it is not a safety issue. I suggest `self._record("rejected_result", ..., reason="shot_mismatch")` before raising.

### F5 - LOW - Station-mode messages on screen
`ContentView.swift:596-598`, `:609`, `:615-619`.
- (a) The "Station mode on" toast is replaced by the capture-result toast in the same `requestManualCapture` call, after one `await`, so it is barely visible. The orange `stationModeIndicator` stays on, so the mode is never silent, and requirement 2 is met through the indicator.
- (b) `setStationModeSetting(false)` while a station-command mode is active shows "Station mode on" again, right after the operator chose "Turn off station mode". The menu button then says "Station mode (fixed phone, turntable)" while the mode is still on. Suggest a distinct message, for example "station mode stays on until this scan ends (started by PackLab)".

### F6 - LOW - Re-lock after an AR camera restart locks at a focus that has not settled
`ContentView.swift:1049-1054`.
`configureARCameraControls` first puts focus and exposure back on continuous auto, then calls `lockForStation()` straight away. Focus will usually be adjusting, so the result is `failed` (honest, apart from F1's exposure point). When it does succeed, the lock is at the new auto values, not "where they settled for the first shot". This is acceptable for now. Note it in the plan's open items for PL-0533.

### F7 - INFO
- Station mode lasts for the rest of the scan once a station command has entered it. Later plain remote captures and hand-held taps in that scan also skip the AR coverage gate and are recorded with `entry: station_command, shot: nil`. This is the intended design and the indicator shows it. The status `coverage_captured` and `instruction` sent to Studio stay orbit-based and mean nothing on the station.
- Thresholds: accept 0.012 / warn 0.004 come out of `SharpnessCalibrationHarness.suggestThresholds` with `ownerDeviceVerified: false`. The harness status is `provisional_test_calibrated` and every record carries `provisional_uncalibrated_pl0481_f1`. Nothing claims owner or device measurement, so the labelling meets PL-0481 F1. Two notes:
  - the `.usable` placeholder (0.008) has no effect, because the harness uses the sharp minimum and the blurred maximum.
  - the effective block is below 0.004, so a value equal to the "blurred" placeholder (0.004) is accepted as warn. The band is not recorded, only the raw value.
- Status size: a station result adds at most about 250 bytes (`shot_id` 96 chars, `photo_id` 128 chars, no JSON escaping needed for either character set). Typical status bodies stay far below `MAX_STATUS_BYTES = 4096`. The theoretical worst case was already close before this PR (escaped control characters in `message`, `scan_name` and `instruction`). The 4 KB limit is not changed.
- A `"station": null` from Studio is refused as malformed. Studio never sends null, so this is strict but consistent.

## Areas checked and found correct
- **Compatibility in both directions.**
  - A plain command's wire is unchanged: `RemoteCommand.wire` adds `station` only when it is set (Python test `test_plain_command_wire_is_unchanged`).
  - The phone's plain result keeps exactly the five PL-0429 keys. `answering()` drops `shot_id`/`photo_id` unless the command carried usable station fields, and nil optionals are not encoded (`testPL0535ResultEchoesShotOnlyForStationCommands`). So an old Studio's strict `set(result) != _RESULT_KEYS` parse still accepts a new phone.
  - An old phone ignores the unknown `station` key (synthesized decoding).
  - A new Studio accepts an old phone's five-key result (`_RESULT_KEYS <= keys <= +optional`).
  - `PhoneRemoteCamera` calls `issue(device, "capture")` with no keyword for plain shots, so the PL-0429 hub signature still works (`test_plain_command_keeps_the_pl0429_call`).
- **Strict parsing and bounds.** The hub checks:
  - exact key set; `shot_id` matching `^[a-z0-9][a-z0-9_.:-]{0,95}$`;
  - `ring_index` 0..64 and `stop_index` 0..1023, with bool refused;
  - `platter_deg` finite and in [0, 360); `top_down` a real bool;
  - station fields only with `capture`, all before anything is queued.

  The phone repeats the same bounds (`RemoteStationShot.isValid`). A station value that does not decode is flagged (`stationMalformed`), not allowed to fail the long-poll decode. It is refused as `station_fields_invalid` before `perform`, and the command id is not consumed. `isPhotoID` matches the hub regex exactly. Recipe shot ids (`station-shot:` + 64 hex = 77 chars), the 12-ring and 128-stop limits fit inside the bounds.
- **One-shot station fields.** `PhoneRemoteCamera.shoot` clears `_station` before anything else, including the not-prepared and refusal paths. It refuses fields for another shot before issuing (`station_shot_mismatch`). It refuses a captured result with no echo or a different echo. The hub refuses a `shot_id` on a plain command.
- **Platter angle.** `from_shot` uses the reported angle only for ring shots and only when it is finite. It wraps negative and near-360 values to [0, 360) (359.99999999 gives 0.0). Top-down uses the plan. `retry()` goes through the same `_capture`.
- **Hand-held capture is unchanged** when station mode is off:
  - every new branch is guarded by `stationMode.appliesARCoverageGate` (true when inactive) or `stationMode.isActive`;
  - `orbit:` evaluates as before;
  - `stationShot` is nil and not encoded, so records are byte-identical (the test decodes a legacy record);
  - the e2e XCTest checks that a plain tap on a matte-HDPE scan is still refused with `object_center_unset`.
- **Entry only by a station command or the explicit setting.** `enter(stationCommand: false, operatorSetting: false)` returns false. The setting is not persisted, and the mode ends in `configureM04QualityRuntime` and `endActiveSession`. Station records travel to Studio in `metadata/accepted-records/` (`SessionFoundation.swift:346`). The only Studio reader of those records (`build_model.py:393`) is lenient about extra keys.
- **Manual coordinator.** Quality reasons are only warnings for manual capture (`ManualCaptureCoordinator.evaluate`), so the station band (and not the hand-held 0.018/0.006) really is the effective sharpness block in station mode.
- **`photo_id` equals the capture id**, which is also `photos.json` `photo_id` and the `<id>.heic` filename. That closes the photo-id gap noted under PL-0528.
- **Swift compile, by reading only** (Swift 6, complete concurrency, warnings as errors):
  - custom `init(from:)`/`encode(to:)` with a property that is not encoded;
  - `try?` decode of the nested key;
  - `Set<UInt8>` static lets on Sendable types;
  - `@discardableResult` on `enter` (its result is used or discarded correctly);
  - `#if canImport(AVFoundation)` around the composition access;
  - raw-string interpolation `\#(...)` with nested string literals;
  - the local `@MainActor final class` captured by a `@MainActor` closure;
  - `Optional` implicit-member comparisons with the fake driver;
  - `removeValue(forKey:)` (discardable).

  The test helpers used (`makeLumaPixelBuffer`, `LiveQualityFrameSampler.qualityFrame(from:)`, `NewScanDraft(... presetID:)`, `layout.photoRecords`, `FakeCameraDeviceControlDriver.focusMode/exposureMode/configurationDepth/isAdjustingFocus`, `QualityImageFrame.unavailable`) exist with those signatures. I found nothing that should fail to compile, but only the macOS job can confirm it.
- **Tests are not tautological.** Python covers bounds, wrap, one-shot, echo refusal, the mismatch-before-issue check, a receiver round-trip with log, and a whole SYNTHETIC station run through hub and simulated phone. Swift covers old/new decode, malformed refusal before `perform`, gating, threshold labelling, the AVFoundation lock and the view-model e2e. Gaps: F1's exposure-on-failure, F2's stale frame, and no retry-path test with station fields.

## Acceptance note
PL-0535 needs iOS CI, an owner device install and a run on the real rig (PL-0533). None of these exist yet. The Swift code is unverified until the macOS Simulator/XCTest job passes at this head. The station thresholds are placeholders and correctly labelled as such. PL-0535 should stay `[ ]`. F1 and F2 should be fixed, and the macOS run should be green, before merge.
