# CLAUDE_PEER_REVIEW PL-0535 iPhone station mode (software half) - V02

- Reviewer: independent Claude reviewer subagent. I did not write the code or TASKS.md. I also wrote V01.
- Scope: `git diff 429cb900..850227a3` (fixes for V01), re-read against the full PL-0535 diff `c789753e..850227a3`
- Date: 2026-12-16
- Verdict: **PASS_WITH_FOLLOWUPS** for the source. F1 and F2 are fixed as asked, and F3-F6 are addressed. **The Swift side is still NOT_VERIFIED**: PR #193's "Unsigned iOS Simulator build and XCTest" job was QUEUED at head 850227a3 when I checked. Merge should wait for that job to pass at this head.

## Evidence I gathered myself
- Python, run by me: `tests/core/test_station_phone_fields.py tests/transfer/test_remote_control_station.py tests/transfer/test_remote_control.py tests/core/test_camera_backend.py tests/core/test_station_run.py`: **66 passed in 15.49 s**. I deleted the basetemp `.claude/scratch/rv535` afterwards. `ruff check` is clean on the changed Python files.
- XCTest count at 850227a3: `grep -cE "func test"` = **254**, which still matches `expected=254` in the workflow. The fixes extended existing tests and added no new test functions.
- PR #193 checks at 850227a3: signing scan SUCCESS; device archive IN_PROGRESS; Simulator build/XCTest and the e2e QUEUED.
- Commit 850227a3 also adds my V01 file to the branch. That was the coordinator's choice, and the content is unchanged.

## V01 findings, checked against the source
- **F1 (lock state): FIXED.**
  - `CameraFoundation.swift:1347` `lockForStation` locks focus first and returns `.failed` before touching exposure. It locks exposure only when focus is `.locked`. If exposure then fails, it calls `configureFocus()`, which puts focus back on continuous auto, so the device is never half locked.
  - The state is renamed `lock_applied` and documented as the applied state, not read back from the device (`M04CaptureEngine.swift`, `StationCameraLockState` doc). The plan text says the same. The false "or later" claim is gone.
  - A failed lock is retried after every later accepted shot (`M04CaptureEngine.swift:301`). `.unavailable` is correctly not retried.
  - The observation skip (`ContentView.swift:1077`) and the re-lock on AR restart (`:1062`) use `.lockApplied`.
  - The stale AR comment is updated (`:1036-1040`). The restart path sets a station-specific message.
  - XCTest checks all three cases: focus fails → exposure not `.locked`; exposure unsupported → `.failed` and focus back on `.continuousAutoFocus`; success → `.lockApplied`.
  - No stale `StationCameraLockState.locked` references remain. The remaining `.locked` hits are the unrelated FocusState and ExposureState values.
- **F2 (stale frame): FIXED.**
  - In station mode `performManualCapture` runs `analyzeLiveCandidateFrame()` when the request arrives (`ContentView.swift:656`). The age limit is `StationCaptureMode.maximumFrameAge = 0.5` s in station mode and 2 s hand-held (`:661`).
  - The request timestamp is `systemUptime` at entry, and the frame timestamps (ARFrame) are in the same uptime clock. A frame newer than the request gives a negative age, which passes, as it should.
  - If no frame source exists (nil), the older live-loop evaluation is judged and refused as `live_frame_stale`.
  - `StationShotRecord.sharpnessFrameTimestamp` records which frame was judged, and the `sharpness` doc now says it is the preview frame's value, not the still's.
  - The XCTest adds a 1 s old frame → `["live_frame_stale"]` and asserts the stored frame timestamp 19.9.
  - Hand-held behaviour is unchanged: both new branches are guarded by `stationMode.isActive`.
- **F3 (older app): DOCUMENTED** in the plan's "Known limit" bullet, including why a capability flag cannot be added.
- **F4 (mismatched echo): FIXED.** The hub records `rejected_result` with `reason="shot_mismatch"` before raising (`remote_control.py:374-381`), and the test asserts the log entry.
- **F5 (toast): FIXED** for the setting. `setStationModeSetting` shows the toast only on a real off→on change (`:617-619`). Part (a), the entry toast being replaced by the result toast, is unchanged. That is acceptable because the persistent indicator carries the mode.
- **F6 (re-lock after restart): DOCUMENTED.** The comment and plan say the first shot's focus is not restored and the retry usually records `failed`. The restart sets an on-screen message with the result.

## Remaining findings (follow-ups, none blocking)

### N1 - LOW - The station gate reads `m04Evaluation`, not the evaluation it just requested
`ContentView.swift:656-658`. The fresh analysis's return value is discarded, and `guard let evaluation = m04Evaluation` reads the shared property after an `await`. A live-loop tick that started just before this request can finish after it and overwrite `m04Evaluation`. Its frame would be only milliseconds older, and the 0.5 s age check still applies, so this is benign. Using the returned evaluation (with `?? m04Evaluation`) would make it exact.

### N2 - LOW - The menu label does not show a mode that a station command started
`ContentView.swift` menu button. The label comes from `stationModeSetting` only. While a station command has the mode on, the menu offers "Station mode (fixed phone, turntable)" even though the mode is already active. The orange indicator is correct. This is cosmetic.

### N3 - INFO
- Retrying a failed lock after later shots means the lock, when it finally applies, holds the focus of a later shot, not the first one. The per-photo `cameraLock` makes this traceable (`failed` on the earlier photos, `lock_applied` afterwards).
- Whether the 0.5 s window is right for the real platter settle, and whether ARKit keeps the AVFoundation lock, can only be shown on the rig and device (PL-0533). The plan says so.

## Swift compile, by reading only (Swift 6, complete concurrency, warnings as errors)
I found nothing that should fail to compile in the new code:
- `_ = await analyzeLiveCandidateFrame()` (the method is `@discardableResult`; explicit discard is fine);
- the ternary `TimeInterval`;
- `stationSharpness == nil ? nil : evaluation.input.monotonicTimestamp` passed to a `Double?` parameter;
- the `guard ... else { configureFocus(); return .failed }` in a `@MainActor` class method;
- the enum case `lockApplied = "lock_applied"`;
- the new `StationShotRecord` field with a defaulted init parameter, so existing call sites still compile;
- the `feed(... at timestamp:)` default argument in a local func, with a closure capturing `timestamp`;
- `FakeCameraDeviceControlDriver.supportsLockedExposure` is a `var`, so the assignment in the test is valid.

Only the macOS job can confirm all of this.

## Acceptance note
PL-0535 should stay `[ ]`. It needs green iOS CI at this head, an owner device install and a run on the real rig (PL-0533). The station sharpness thresholds are placeholders and are labelled as such.
