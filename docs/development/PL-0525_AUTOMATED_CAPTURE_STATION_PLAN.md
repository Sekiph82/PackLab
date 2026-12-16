# PL-0525 Automated capture station plan (edelkrone rig, iPhone and cameras)

Status: PLAN ONLY (2026-12-14). Nothing here is implemented or hardware-validated. The rig has
not been bought. The vendor answered the technical questions in writing (2026-12-14; see
"Vendor questions"); nothing has been tried on a real unit.
Owner use: internal, inside the owner's own factory.

## 1. Goal

One Studio page drives a motorized rig and a camera through a full capture of one part with no
hand on the equipment, and hands the result to the existing Capture Inbox and Build pipeline.

- Rig: edelkrone PackShot MASTER layout. A jib arm (`jib_pan`, `jib_tilt`) carries a pan/tilt
  head (`pan`, `tilt`) that holds the camera. A second unit (HeadONE) turns the Turntable Module.
- Recipe (owner, unchanged): 5 rings at camera elevation 10/20/30/40/50 deg x 16 platter
  stops of 22.5 deg, plus 1 top-down (90 deg) shot = 81 photos.
- Products: up to about 3.5 kg and 40 cm tall (largest: about 3 L bottle; 10 and 20 kg/L packs
  are out of scope for this station).
- Camera: the owner's iPhone (existing PackLab capture app) OR a dedicated camera
  (DSLR/mirrorless). The station must not assume an iPhone.

Out of scope: smooth video moves, point tracking, the edelkrone app's Motion Chains (12-position
limit), the 10/20 kg/L packs, physical accuracy claims before calibration on real hardware.

## 2. What already exists (reuse, do not replace)

| Piece | Where | State |
|---|---|---|
| Turntable driver: safety state machine, software e-stop latch, settle rule, anti-backlash, simulated transport | `core/src/packlab_core/turntable_driver.py` (PL-0425) | simulated only, flag `PACKLAB_TURNTABLE_DRIVER_ENABLED` |
| Angle events bound to photos, PackScan turntable parameters, virtual-camera transform | `core/src/packlab_core/turntable_sync.py` (PL-0426) | done; used by `turntable_driver.run_turntable_capture_plan`, no Studio caller |
| Declarative multi-ring recipe | `core/src/packlab_core/multi_ring_capture_recipe.py` (PL-0427) | height fractions, not elevation angles |
| Studio -> iPhone "tap Manual Capture" over pinned TLS, phone applies its gates | `apps/windows-studio/src/packlab_studio/remote_control.py`, `receiver.py` (PL-0429) | done |
| Capture Inbox import, Build 3D Model (COLMAP), ring detection, pose priors table | `capture_inbox.py`, `build_model.py` | iPhone packages only |
| PackScan manifest: `turntable_mode`, camera intrinsics, object mask schemas | `schemas/packscan/` | `device.platform` is `const "iOS"` |
| Vendor SDK facts and open issues EDK-01..EDK-10 | `docs/development/EDELKRONE_HARDWARE_INTEGRATION_REFERENCES.md` | references only |

Vendor SDK facts relied on here (edelkrone README of 0.1.5 and 0.1.6, MIT licence, wheels kept
outside Git under `.local-data/vendor/`, not installed; updated with the vendor's written
answers of 2026-12-14). Target SDK release: 0.1.6, downloaded from PyPI 2026-12-14 with the
owner's approval (`edelkrone-0.1.6-py3-none-any.whl`, 2,837,367 bytes, SHA-256 `c496d70d…5cf2fa`,
MIT licence text unchanged from 0.1.5). Read as source only, not installed or run:
- 0.1.6 vs 0.1.5: every head keeps 12 pose slots (was 16), `estimated_duration()` for a planned
  move, a refined rule for starting a move while a planned move runs, gimbal auto-lock, a BLE
  advertisement fix for one other model, de-duplicated parser-error logging. The HeadONE
  `move.to(pan_deg=)` path the vendor named reads the same as in 0.1.5; the README still lists
  "a turntable connected to the head" as not in this release (the station uses a HeadONE on its
  own, so this does not block it).
- `connect()` returns only after the unit's identity and a first reading, so the adapter's
  stop-and-idle check on connect has a reading to look at; `is_moving` is `None` only before it.
- The BLE address is matched case-insensitively (`address.upper()` on both sides), so the
  adapter's upper-cased addresses match.
- Fourth-generation jibs (JibONE V4, JibPLUS V4, JibPLUS PRO V4) are supported on their own
  (layout `JIB_PLUS_ONLY`, axes `jib_pan`/`jib_tilt`) and not under a head in release 0.1. Which
  SDK model name the shop's "JibPLUS v2" reports is seen only on the real unit (PL-0533).
- `stop()` cannot reach a unit after the link is lost until the program connects again; hence
  stop before every disconnect and stop on reconnect.
- Windows BLE via `bleak`; `edelkrone.connect()`, `device.move.to(pan_deg=, tilt_deg=,
  jib_pan_deg=, jib_tilt_deg=)` absolute moves, `wait_until_idle()`, `device.move.stop()`,
  `device.status` readings.
- HeadONE on its own is a one-axis unit (`pan`), so a HeadONE driving the Turntable Module is
  addressed as `pan_deg`. The SDK has no "turntable" device type.
- Release 0.1 does NOT support a fourth-generation jib paired under a head as one set; the
  vendor confirmed JibPLUS v2 is such a jib. JibPLUS v2, HeadPLUS v3 and HeadONE v2 are each
  controllable from Windows over BLE as standalone units, so the station connects the three
  units separately (one `edelkrone.connect(mac=...)` each, the BLE address given because several
  units of one model can be in range) and sequences them. A jib+head set in the SDK is a future
  release without a date (EDK-02 answered).
- No auto-reconnect; a move to a stored pose or to angles CONTINUES TO COMPLETION after the BLE
  link is lost (vendor confirmed), a joystick move stops. So every unit gets `move.stop()` in a
  `finally` before it is disconnected (safe when already disconnected), and on (re)connect the
  unit's status is read and a unit still moving is stopped first. Units also have a physical
  stop button.
  The edelkrone app holding a unit blocks the SDK from connecting.
- Units connected separately are not kept in step (fine for stop-then-shoot), and axes start
  one after another. Jib angles: `jib_pan_deg`/`jib_tilt_deg` on the jib; head angles:
  `pan_deg`/`tilt_deg` on the head; each unit also has 12 pose slots (not used: stored poses
  are never relied on). A layout
  dissolves when a module is silent about 5 s (its stored poses are deleted; later moves are
  refused naming the change). A different layout needs all units switched off and on.
- `stop()` in a layout takes about 0.6-1.3 s, so the software stop is not instantaneous.

## 3. Architecture

```
Studio "Capture Station" page
   |-- StationSession (packlab_studio/capture_station.py)  <- Qt, JobManager job, UI state
         |-- CaptureRunner (packlab_core/capture_station/runner.py)  <- pure Python, no Qt
               |-- RigBackend      (protocol)  -> SimulatedRig | EdelkroneRig
               |-- CameraBackend   (protocol)  -> PhoneRemoteCamera | TetheredCamera | HotFolderCamera | FakeCamera
               |-- StationPlan     (recipe -> per-shot rig targets)
               |-- StationLog      (append-only JSONL audit, one line per step)
         -> StationPackageWriter -> PackScan-compatible package -> Capture Inbox -> Build
```

Rules kept from the existing code:
- Stationary step-and-shoot only: move, wait for settle, verify position, shoot, confirm the
  photo, next. Never shoot while anything moves; never advance on a refused or missing photo.
- Absolute `move.to` targets only; no stored-pose moves (they keep running after a disconnect).
- Every wait has a timeout; every failure leaves the rig stopped and the run resumable.
- Nothing here carries measurement or Scan Master authority; scale still comes from the A4 mat /
  existing scale gates.

## 4. Work packages (proposed PL tasks)

### PL-0525 Station plan, contracts and recipe angles (this document + code)
- `StationPlan`: turn the owner recipe into 81 ordered shots, each with ring, platter angle and
  camera elevation. Extend `multi_ring_capture_recipe` with an elevation-angle recipe (keep the
  existing height-fraction contract v1 unchanged; add contract v2).
- Shot order: ring by ring (10 -> 50 deg), platter 0 -> 337.5 deg clockwise within a ring (one
  approach direction for backlash), top-down last. Same order rule as the phone (PL-0481).
- Tests: count 81, order, angles, digest stability, refusal of bad recipes.

- Code: `core/src/packlab_core/station_recipe.py`, contract `packlab.multi-ring-capture-recipe.v2`
  (elevation angles); `multi_ring_capture_recipe.py` (v1, height fractions) is unchanged.

### PL-0536 Station capture formats and supported cameras (owner request 2026-12-14)
- One automatic capture format per device kind, used by the run and shown in the setup guide:
  iPhone (main 1x lens, focus/exposure/white balance locked after the first shot, settle time
  after each move) and camera (manual exposure, fixed aperture, ISO and white balance, manual
  focus, shutter-signal hold for the edelkrone `fire_shutter()` fallback, settle time).
- Supported cameras: the digiCamControl list (Canon and Nikon over USB, Sony over Wi-Fi only),
  with source URL and retrieval date. Listed means listed by digiCamControl, not tested by PackLab.
- Tests: formats complete for both kinds; list has no duplicates; every entry has a connection.
- As built (`station_formats.py`): `IPHONE_FORMAT` (main 1x, focus/exposure/white balance
  locked after the first shot, JPEG, 1.0 s settle) and `CAMERA_FORMAT` (manual exposure ISO 100,
  1/125 s, f/8, 5500 K, manual focus set once, JPEG+RAW, 1.5 s settle, 0.3 s shutter hold). These
  are starting defaults for a first test shot, not measured; `as_settings()` feeds the run
  record (keys match `station_package`, recorded as operator values). 132 cameras from
  digiCamControl (source URL, retrieved 2026-12-14; one duplicate in the source dropped) with
  its Control/Live view/Bulb/Record video columns; Sony = Wi-Fi, Canon/Nikon = USB.

### PL-0537 Studio Automated Studio Setup page (owner request 2026-12-14)
- A guide page in the SCAN group, before Capture Station: iPhone or camera choice, shopping list
  (edelkrone and other items; open vendor questions marked), connection list, setup steps,
  searchable supported-camera table, the 81-shot recipe and capture format for the choice.
- Guide only: no device control (that is PL-0531). Every text TR/EN.
- As built (`packlab_studio/studio_setup_view.py`, route `studio-setup`, nav title "Studio Setup" / "Stüdyo Kurulumu" (the longer title widened the nav and overflowed 1280x720), first in SCAN):
  iPhone/Camera choice; tabs Shopping list (open vendor questions marked "To confirm"),
  Connections, numbered Setup steps (per choice), Recipe and capture format (from
  `owner_recipe()` and `station_formats.capture_format`), Supported cameras (search + table with
  source and retrieval date). Strings in `i18n.TURKISH`; tests for routing, choice, search and
  Turkish entries. Owner real-app check pending.

### PL-0526 Rig kinematics and safe motion envelope
- `rig_kinematics.py`: from jib geometry (pivot height, arm length, head offset; all measured
  on the real rig, entered once in a station profile) compute `jib_tilt`, `jib_pan`, head
  `tilt`/`pan` so the camera sits at elevation e and distance d from the platter centre and
  looks at a target height (half the product height). Top-down: camera over the axis, head
  tilt -90 deg, if reachable.
- Reachability check per shot (joint limits, minimum clearance to the product cylinder, floor,
  turntable rim). Unreachable shots are refused at plan time, never at run time.
- Distance policy (corrected in PL-0526): a fixed-length jib keeps the camera on a sphere around
  its pivot, so the camera-to-target distance cannot stay constant across rings. Each ring gets
  its own distance, and every shot is checked to fit the product in the frame for the lens in
  use. On a synthetic rig, reaching both the 10 deg ring and the top-down shot needed a high pivot
  (about 1.4 m) with the arm tilted steeply down; the real JibPLUS geometry decides (PL-0533).
- Code: `core/src/packlab_core/rig_kinematics.py` (planning only, `mm_unverified`).
- As built: the jib pan stays 0, so a ring change is one jib arc in the vertical plane, checked
  every 0.5 deg (arm, head riser and camera against the product, the platter and the table
  surface `table_z_mm`) and past its end by the late-stop overshoot; this replaces the separate
  lift/move/lower legs. Follow-ups: overshoot past a joint limit is clamped, which is safe only
  if the limits are hard mechanical stops (check on the rig, PL-0533); the park pose itself and
  the ~3.5 kg payload are not modelled (PL-0527/PL-0533).
- Transit safety: the SDK does not keep axes or units in step, so the plan, not the device,
  orders every move. The platter never turns while the arm is moving; between rings the arm
  moves along a path checked against the product and table (as built: one checked jib arc,
  see below). Every intermediate point is checked against the envelope, with a margin
  for the stop latency (about 0.6-1.3 s of travel at the configured speed).
- Tests: synthetic geometry, round-trip forward/inverse kinematics, refusals, transit paths.

### PL-0527 Rig backend: simulated and edelkrone
- `RigBackend` protocol: `connect`, `home`, `move_to(RigTarget)`, `wait_settled(timeout)`,
  `position()`, `stop()`, `emergency_stop()`, `disconnect`; typed errors.
- `SimulatedRig`: two units (arm+head, turntable) on a virtual clock; reuse the turntable
  driver's simulated transport model (quantisation, backlash, settle ringing, faults).
- `EdelkroneRig`: adapter over the edelkrone SDK. Turntable unit through the existing
  `TurntableDriver` state machine (new `EdelkroneTurntableTransport` mapping HOME/MOVE/STOP/
  ESTOP frames to `move.to(pan_deg=)` / `stop()`), head and jib as two more `Device`s behind
  one `ArmUnit`.
  Settle = device idle AND position within tolerance for N consecutive readings (PL-0425 rule).
- Optional dependency: `edelkrone` + `bleak` behind flag `PACKLAB_CAPTURE_STATION_ENABLED`,
  pinned in a separate optional lock so Studio without the rig is unchanged. Add to the
  OwnerDev dependency lock only after vendor confirmation.
- Fallback if the jib cannot be driven by the SDK (vendor answer "no"): the plan supports a
  manual-elevation mode: the operator sets each ring's height and head angle by hand (5 prompts
  + top-down), the turntable and camera stay automatic.
- Unit handling (revised after the vendor answer): head, jib and turntable are three separate
  SDK connections, each stopped and shown idle on connect (else refused), then checked for the axes it must have (head pan/tilt, jib
  jib_pan/jib_tilt, HeadONE pan); a wrong unit at an address closes the links already opened.
  After a lost link the run stops and latches FAULT, the other units are stopped, and the rig
  is re-homed before the run resumes. Stored poses are never relied on.
- Dependencies: licence register entries (edelkrone MIT, bleak MIT), hash-pinned optional lock,
  and a test that Studio starts and imports with the flag off and the packages absent.
- Tests: simulated rig only in CI; the edelkrone adapter is tested against a fake SDK module.
  Real-device behaviour (BLE, settle, accuracy) stays open until PL-0533/PL-0534.

- As built (`rig_backend.py`, `edelkrone_rig.py`): the protocol is `StationRig` (connect, home
  with a park-pose check, `execute(MotionStep)`, stop, emergency stop, acknowledge, reset) over
  an `ArmUnit` (`SimulatedArm`, `EdelkroneArm`) and the PL-0425 `TurntableDriver`
  (`EdelkroneTurntableTransport`). An e-stop request is forwarded to the turntable driver and
  checked before every step and arm poll; FAULT and ESTOP latches survive a disconnect; any
  unexpected exception stops both units and latches FAULT. Settle tolerance 0.4 deg (the SDK's
  own jib arrival check), with a start grace before an idle-but-off-target reading counts.
- Revised 2026-12-14 after the vendor answer: `EdelkroneArm` now holds two connections (head,
  jib) instead of a jib-under-head set; targets are split per unit; every unit is stopped
  before it is disconnected and stopped on connect if still moving (fake SDK tests only).
- Deferred, not done: the manual-elevation fallback (no longer expected: the vendor says the
  jib is SDK-controllable on its own); the optional lock is now `tools/packaging/edelkrone-sdk-win-amd64-cp312.lock.txt`
  (hash-pinned, licences reviewed 2026-12-16: edelkrone, bleak 3.1.0, winrt-* MIT; typing-extensions
  PSF-2.0; bleak 3.1.0 with SDK 0.1.6 is still to be confirmed on the rig); Studio does
  not import the adapter yet (PL-0531 adds the page and its flag-off import test). HOME is the
  HeadONE's own pan 0, not a reference sensor; continuous targets add up over a run, so the
  next HOME unwinds several turns and approaches from the other side: check on the rig and add
  an unwind-then-clockwise approach or a reference mark in PL-0533.

### PL-0528 Camera backends (iPhone and cameras)
`CameraBackend` protocol: `prepare(session)`, `shoot(shot_id, timeout) -> CapturedPhoto | Refusal`,
`finish()`. A `CapturedPhoto` carries the file, sha256, capture time, EXIF/intrinsics
(focal length, sensor/pixel size when known) and the backend's quality verdict.

1. `PhoneRemoteCamera`: wraps PL-0429. Studio issues `capture`, waits for the phone's status
   report naming the accepted photo sequence; a phone refusal (sharpness/out-of-order gate)
   is a refusal, not a retry loop. Needs a phone-side "station mode": turntable capture mode
   with ring/angle supplied by Studio, ARKit coverage gate off (the phone is fixed, the object
   turns), manual focus/exposure lock. Phone-side change = iOS task PL-0535, iOS CI + device install.
2. `TetheredCamera`: camera over USB. Windows has no single standard API; plan in two steps:
   - a) digiCamControl (open source, Windows, covers many Canon/Nikon/Sony bodies) driven
     through its command-line/remote interface; licence and exact camera list to verify
     before use.
   - b) only if needed, a vendor SDK adapter (Canon EDSDK / Sony Camera Remote SDK / Nikon SDK)
     for the specific body the owner buys; each needs its own licence review.
3. `HotFolderCamera`: vendor-neutral fallback. The camera is triggered by the edelkrone
   shutter cable (or the camera's own intervalometer/Wi-Fi app) and saves into a watched
   folder (tether software, FTP, card reader). PackLab pairs each new file to the shot it
   triggered by order and EXIF time; a missing or extra file stops the run.
4. `FakeCamera`: renders synthetic images (reuse `synthetic_part_scans` geometry) for CI.

Only Fake and HotFolder can be accepted without hardware; the tethered and phone backends
need the owner's camera/phone on the real rig before they are accepted.

As built (`core/src/packlab_core/camera_backend.py`): Fake (synthetic PNG with a SYNTHETIC
text chunk), HotFolder (watched folder checked before each trigger; one new image per shot, a
same-name RAW kept beside it, copied never moved), triggers for the edelkrone shutter signal and
for digiCamControl's `CameraControlRemoteCmd.exe /c capture` (command from its documentation,
not yet run on a camera), and PhoneRemote over PL-0429 (no file: the photo arrives with the
phone package). EXIF/intrinsics reading and the per-run settings record move to PL-0529 (the
package writer reads them from the files it writes).
Review fixes: HotFolder refuses to fire while any unseen image is in the folder, waits for a
complete file (JPEG/PNG end markers; HEIC by size and stable polls), re-hashes the copy against
the source, refuses two RAWs, ignores macOS `._` files, and every backend refuses a run folder
that already holds photos (resume is PL-0532's job) or equals the watch folder. Not done, by
design or deferred: "TetheredCamera" is digiCamControl as a trigger plus HotFolder, not its own
backend; pairing is by order with missing/extra refusals, not by EXIF time; `captured_at` is the
pairing time (`detail.captured_at_is`); the per-shot quality verdict moves to PL-0530 (build
checks); the phone result has no photo id, so matching phone photos to shots needs a photo id
or sequence in the PL-0535 result protocol.

PL-0535 as built (software half; not yet on a device or the rig):
- Protocol: a `capture` command may carry `station` = {`shot_id`, `ring_index`, `stop_index`,
  `platter_deg`, `top_down`}; Studio sends it only from a station run
  (`StationRunner._capture` -> `PhoneRemoteCamera.set_station_shot` -> `RemoteControlHub.issue`),
  using the platter angle the rig reported (the planned one for top-down). Bounds are checked
  by the hub before queueing and again on the phone. A command without `station` is the
  PL-0429 command unchanged; an older app ignores the key.
- The phone answers a station command with `shot_id` echoed and `photo_id` (its capture id) on
  a captured photo; other results keep the five PL-0429 keys. Studio refuses a captured result
  without the echo (`phone_station_mode_unsupported`: the app has no station mode) and an echo
  of another shot. This closes the photo-id gap noted under PL-0528.
- Station mode on the phone: entered only by a station command or the operator's "Station
  mode" setting (never persisted), shown on screen while on, ended with the scan. It turns off
  the ARKit coverage gate (object centre, view angle, strict-order wedge, AR pose evidence),
  locks focus and then exposure through AVFoundation after the first accepted shot (on the
  device ARKit drives; never half locked: a failure leaves both on auto, is recorded and is
  retried after the next accepted shot; `lock_applied` is the applied state, not read back
  from the device; after an AR camera restart the lock is tried again and usually records
  `failed` while focus re-settles), and blocks a shot whose preview frame the station
  sharpness band rejects. That frame is analysed when the request arrives and may be at most
  0.5 s old (hand-held: 2 s), so a frame from mid-turn is not judged. Each photo's accepted
  record carries `stationShot` (Studio's fields, entry, lock state, the preview frame's
  sharpness and timestamp, and the threshold status).
- Station sharpness bands (accept 0.012, warn 0.004) come from `SharpnessCalibrationHarness`
  with placeholder labels: provisional and uncalibrated (PL-0481 F1,
  `provisional_uncalibrated_pl0481_f1`), to be replaced by labelled rig photos (PL-0533).
- Known limit: an app without station mode that receives a station command takes the photo
  (it ignores the fields) before Studio refuses it for the missing echo, so that phone package
  holds a photo without station fields; update the app before a station run. A capability
  flag in the status is not possible: a PL-0429 Studio refuses unknown status keys.
- Open (owner gates): device install and a run on the real rig; whether ARKit keeps the
  AVFoundation lock on the owner's iPhone is unverified.

Camera settings recorded per run (all backends): lens, focal length, aperture, ISO, shutter,
white balance, focus mode (manual, locked after the first ring), image format (JPEG/HEIC for
Build; RAW kept beside it if the camera writes both).

### PL-0529 Station package writer and schema extension
- PackScan `device.platform` is `const "iOS"`; add an additive schema revision with
  `platform` in {"iOS", "camera"} and camera fields (make, model, lens, serial optional),
  plus `rig` provenance (vendor, units, firmware, station profile id). Keep iOS packages valid
  unchanged; version the schema and the Swift mirror (`PackLabCaptureTests.swift`) together.
  `calibration-profile.schema.json` also has `platform` const "iOS"; extend it the same way.
  Add a parity test that the Python schema and the Swift mirror accept the same platforms.
- One package per run: images/, metadata/photos.json (sequence, ring, platter angle, commanded
  and measured rig joints), per-photo `turntable_mode` parameters from `turntable_sync`,
  camera intrinsics (EXIF-derived first guess, marked unverified), station log, checksums.
- Pose priors: station camera pose from kinematics, turned into the object frame with
  `turntable_sync.virtual_camera_to_world`; written as priors, never as ground truth.

- As built (`station_package.py`, `manifest.schema.json`): schema stays 1.0.0 (additive:
  every earlier package is still valid). `device.platform` is `iOS` (needs `os_version`, no
  `make`/`firmware`) or `camera` (needs `make`, no `os_version`); new `station` capture mode
  (recipe contract v2, recipe id, shot count) pointing at `metadata/station.json`, which holds
  per photo: ring/stop, planned elevation, commanded and reported platter angle and joints, the
  `turntable_sync` parameters, the camera backend, the RAW file name kept outside the package
  and a pose prior (`PRIOR_FROM_PLANNED_KINEMATICS`, `mm_unverified`). `rig` is a free-form
  provenance record supplied by the caller. Incomplete, out-of-order or changed-since-capture
  runs are refused. Parity test: the Swift mirror's iPhone device keys validate against the
  revised schema (the iPhone keeps writing `iOS`; no Swift change needed).
- Deferred, not done: EXIF reading (focal length, exposure, ISO, white balance come from the
  capture format as `operator` values or are `not_recorded`; intrinsics first guess moves to
  PL-0530 with the build); `iphone-main-camera-calibration.schema.json` stays iPhone-only
  (`calibration-profile.schema.json` has no platform field); a camera calibration profile is
  a later task with real camera evidence.

### PL-0530 Build pipeline for station packages
- Accept `platform: camera` packages in Capture Inbox (validation, role, part summary).
- Build: rings from the package's ring field (not the 16-per-ring guess, not ARKit); pose
  priors from the station; background removal required (fixed camera + rotating object makes
  the static background match itself): matte/backlit background + object masks (existing
  object-mask schema, Mask Correction page) before matching.
- Refuse a build when the station log shows a skipped/failed shot, unless the operator accepts
  a partial set explicitly (recorded).

- As built, first slice (`station_build.py`, `build_model.py`): a package with capture mode
  `station` is built from its record. Fast pairs are capture order plus the recipe's rings and
  stops (two neighbouring stops each way round the platter, same and neighbouring stop in the
  ring above, the top-down shot with the whole top ring); High quality stays exhaustive. The
  station writer takes optional object masks (8-bit grayscale PNG, photo size,
  `masks/<image stem>.png`, payload kind `mask`, derived) and the build hands them to COLMAP
  feature extraction (`--ImageReader.mask_path`; 0 = ignored). Refusals before any work:
  `station_masks_required` (no override), `station_run_incomplete` (missing shots, or a
  `run_log` entry `shot_failed`/`shot_skipped`; Studio asks, a yes is recorded as
  `station_partial_accepted`), `station_record_invalid` (never falls back to guessed rings).
  Capture Inbox shows the camera as make + model; the import report keeps make and lens.
- As built, second slice (`station_masks.py`, `station_build.py`, `build_model.py`):
  - Masks: a photo with a package mask keeps it; every other station photo gets one made in
    the build by keying out the plain backdrop (`station_backdrop_key_v1`: the eight edge
    half-sides that are near-uniform give backdrop/table colours in CIE Lab, regions of
    those colours joined to the edge are background, the rest is the object with its
    platter; specks opened, holes filled, grown by 1 % of the short side). A photo where no
    backdrop or no object is found stops the build before COLMAP runs
    (`station_masks_required`, naming up to five photos and the reason); there is still no
    unmasked station build. HEIC station photos need package masks. The feature stage log
    records how many masks came from the package and the SHA-256 of the made ones.
  - Pose priors: when every photo's record has a `camera_pose_prior`, its camera centre
    (translation of the row-major camera-to-object matrix, mm) is stored after feature
    extraction as a COLMAP 4.2.1 Cartesian position prior (little-endian doubles, gravity
    unknown) and the model is solved with `pose_prior_mapper` (std 20 mm, robust loss), so
    it comes out in the station's object frame (z up, origin on the platter axis) in mm. A
    position prior needs no camera intrinsics. A prior that is present but malformed makes
    the record invalid; a run where some photos lack priors uses the plain mapper.
  - Checked against the real COLMAP 4.2.1 engine on a SYNTHETIC render (80 photos, 5 rings x
    16 stops, textured cylinder on a textured platter, plain backdrop and table, priors =
    true centres + 8 mm noise); the numbers are in the PR. This is not physical accuracy:
    the priors are planned kinematics until PL-0533 measures the rig.
- Masks in OpenMVS (follow-up slice): after `image_undistorter` the masks COLMAP used are
  warped with the same camera model (OpenCV `initUndistortRectifyMap`, nearest neighbour, COLMAP's
  +0.5 pixel centre) into `<image stem>.mask.png` and passed to DensifyPointCloud as
  `--mask-path ... --ignore-mask-label 0` (OpenMVS 2.4.0 ignores the pixels equal to the label;
  file name `<folder>/<stem>.mask.png` per its source). Against real COLMAP 4.2.1 undistorting the
  same mask as a photo (OPENCV k1 -0.18, 1200x800 -> 900x579): 50 of 521,100 pixels differ, all
  on the 1-pixel edge (COLMAP interpolates bilinearly). A mask that cannot be warped stops the
  build (`station_masks_required`): the record says the build is masked. The made-mask digest is recorded with the
  feature-extraction stage result in the run manifest.
- Mask Correction for station photos (follow-up slice, `station_mask_corrections.py`,
  `station_mask_editor.py`): a station build's result offers "Correct station masks"
  (Reconstruction page); the Mask Correction page lists the scan's photos, the ones the build
  could not mask first, each with where its mask comes from. The operator paints the object or
  erases to the background with a round brush on the full-size mask (undo, 5 steps) and saves
  it into the project: `derived/station-masks/<package sha256>/<image stem>.png` plus
  `corrections.json` (schema `packlab.station-mask-corrections.v1`: mask SHA-256 and size,
  origin `package`/`made`/`blank` with its SHA-256, editor label, time). The package is never
  changed. The next build uses a correction before the package's mask and before a made one;
  the corrections are checked when the build starts (a file that no longer matches its
  SHA-256, or a photo not in the run, refuses the build with `station_masks_required`) and
  again when the masks are written; the feature stage log counts them with a digest and the
  run record keeps `station_mask_corrections`, the manifest's SHA-256 and package/made counts
  net of the corrections. A refusal at build start opens Mask Correction; a correction that no
  longer matches its SHA-256 opens from its origin mask and is replaced by Save or dropped by
  "Use automatic mask", which also clears (after a yes) a damaged manifest or one naming a
  photo outside the run. Unsaved strokes are dropped after a yes when another photo or scan is
  opened or Build again is pressed (not when a pixel-mask session replaces the page). Deleting the scan deletes its
  corrections.
- Limit: HEIC station photos (the iPhone, PL-0535) cannot be opened in the editor (no HEIF
  decoder in the bundled OpenCV): their masks must come in the package. Their package masks
  are size-checked only when OpenMVS masks are prepared, not before COLMAP feature extraction.
- Still not done: real backdrop, camera and rig evidence (PL-0533/PL-0534); the corrected
  masks are SYNTHETIC-tested only.

### PL-0531 Studio "Capture Station" page
- New route under SCAN, before Capture Inbox. Panels:
  - Devices: rig units found/connected, battery/power, firmware OK; camera backend choice and
    status; one "Connect" button each; clear message when the edelkrone app holds a unit.
  - Setup: product (part role, approximate height), station profile, recipe preview (81 cells
    in a 5x16 grid + top), reachability check result.
  - Run: Home, Dry run (moves without shooting), Start, Pause, Resume, Stop, large red
    Emergency stop (also Esc/space), progress grid with per-shot state, live last photo,
    retry of one failed shot, Finish -> package -> Capture Inbox.
- Long-running work in a JobManager job; UI never blocks; every string in i18n (TR/EN), with a
  test that every new UI string has a Turkish entry.
- Owner real-app check (screenshots) is part of acceptance.
- As built (`station_run.py`, `capture_station_view.py`):
  - `StationRunner` drives a `StationRig` and a camera through a `KinematicPlan`: home (jib at
    park), run with pause/stop between steps, a latched emergency stop (checked first; cleared
    only by `recover`, which acknowledges, resets and re-homes), per-shot state, retry of a
    failed shot (transit-checked from the current jib position), and finish to a station
    package. A dry run moves without a camera and cannot be finished.
  - Gaps: a stopped or partly failed run may be finished only after the operator agrees; the
    package lists each missing shot as `shot_failed`/`shot_skipped` in its run log and must
    keep recipe order (`write_station_package(allow_gaps=True)`); the build still sees it as
    partial and asks again (PL-0530).
  - The page runs the work on a background thread (not JobManager: one run at a time, its
    own stop paths) and repaints from a Qt signal. Only the simulated station (SYNTHETIC rig
    profile) connects; the edelkrone rig stays off until its measured profile exists
    (PL-0533). Camera: simulated, or digiCamControl's photo folder. Esc/Space and the red
    button latch the e-stop at once when idle. Closing Studio stops the units.
  - Finish hands the package to Capture Inbox (`CaptureInboxView.import_path`).

### PL-0532 Safety and fault handling
- Software e-stop on every screen state. It is not instantaneous (SDK `stop()` about 0.6-1.3 s
  in a layout), so the PRIMARY safety is the owner-accessible physical power cut on the rig
  supply (documented, tested); no unattended run before the physical stop test.
- Faults injected in the simulator and the fake SDK: BLE drop mid-move, unit busy (app holds
  it), timeout before settle, position error after settle, camera refusal, missing file,
  low battery, stop during move, layout lost/refused. Expected behaviour: stop all units, mark the shot failed,
  keep the run resumable from the last good shot.
- Run audit log (JSONL): command, target, reported position, settle time, photo hash.
- Software half only; behaviour on the real rig is accepted in PL-0533/PL-0534.
- As built (software half; `rig_backend.py`, `station_run.py`, `edelkrone_rig.py`, Studio):
  - Faults injected in the simulator (`SimulatedArmFaults`: link drop, stuck moving, stall,
    layout lost, low battery from move N, unit held by another program on connect;
    turntable `SimulatedFaults`: jam) and the hot-folder camera (photo missing). Each motion
    fault stops every unit, latches FAULT, marks the shot being worked on failed and keeps the
    run resumable: Recover reconnects a lost link or layout, checks the jib swing, re-homes,
    returns the jib and head to the last planned position and the run continues; the failed
    shot is taken again. A camera refusal or missing photo fails that shot only (Retry).
    A Recover that cannot read the arm, cannot reconnect or finds the jib swing unsafe latches
    the rig (FAULT) again, so no caller can move it before the next checked Recover.
  - Low battery: `ArmReading.battery_percent` (edelkrone SDK 0.1.6 `status.battery_percent`,
    lowest unit; None on mains); no step starts below 20 % (`battery_low`). What a unit on an
    adapter or LP-E6 dummy battery reports is checked on the rig (PL-0533).
  - A unit held by another program: the SDK's `already_connected`/`not_found` reasons map to
    `sdk_*` codes; the page tells the operator what to do for each fault code.
  - Audit log: `<run>.audit.jsonl` beside the run folder: every runner event, every move
    (unit, target, reported position, settle time, samples) and every photo (SHA-256, size).
    The rig's own records (connect, stop, e-stop, fault, acknowledge, reset), the operator's
    e-stop while nothing runs and the gaps written at Finish are in it too; each line is synced
    to disk.
    A write failure is shown and logged but does not stop the units mid-run.
  - Stop: an e-stop or stop asked after the last step, or while rejoining, is still honoured
    (V03 L1); a first ring shot from park is rejoined at park (V03 L2).
  - Every screen: once a station is connected the status bar shows a red "Stop station" button
    on every page, and the Pause key stops it from any page (Esc/Space on its own page).
  - Physical stop: Studio Setup now says to feed every unit through one switched power strip
    within reach, and to test the power cut (start a move, switch off, every unit stops)
    before the first real run; no unattended run before that test. The test itself is the
    owner's, on the real rig (PL-0533/PL-0534).

### PL-0533 Station calibration (needs the real rig)
- Measure jib/head geometry into the station profile; teach the platter centre (camera over
  the axis, A4 mat markers); verify each ring's real elevation from mat marker observations
  (existing calibration-marker schemas) within a stated tolerance; measure platter angle
  repeatability over 16 stops x 3 laps.
- Output: signed-off station profile; keeps METRIC_UNVERIFIED until physical evidence.

### PL-0534 Physical acceptance (owner + real equipment)
- Full 81-shot runs on real products (1 L bottle, 1 kg pouch, 3 L bottle) with the iPhone and,
  if bought, a camera; all shots accepted, no manual motor control, Build registers all
  photos, run log complete. Closes EDK-02..EDK-10 that apply.

## 5. Order and gates

1. Now, no hardware: PL-0525, PL-0526, PL-0527 (simulated + fake SDK), PL-0528 (Fake,
   HotFolder; PhoneRemote Studio side), PL-0529, PL-0530, PL-0531, PL-0532 (software).
   Everything runs end-to-end on SimulatedRig + FakeCamera with synthetic images.
2. Vendor answers received 2026-12-14: PL-0527 adapted to three separate connections (done in
   code, fake SDK only). SDK 0.1.6 downloaded and read (not installed). Still to do: the
   hash-pinned optional lock with bleak's Windows dependencies (licence review), decide the
   camera backend for the owner's camera.
3. After purchase: PL-0533, iOS station mode on the owner's device, PL-0534.

No task here may be marked done on simulation alone where it claims hardware behaviour.

Dependencies: PL-0526 and PL-0527 need PL-0525; PL-0528 needs PL-0525; PL-0529 needs PL-0528;
PL-0530 needs PL-0529; PL-0531 needs PL-0527..PL-0529; PL-0532 runs alongside PL-0527/PL-0531;
PL-0535 needs PL-0528; PL-0536 needs PL-0525; PL-0537 needs PL-0536; PL-0533 needs the rig and
PL-0527; PL-0534 needs all of them.

## 6. Vendor questions (answered in writing 2026-12-14; not yet tried on a unit)

1. SDK control from Windows: yes, JibPLUS v2, HeadPLUS v3 and HeadONE v2 each over BLE.
   JibPLUS v2 is fourth generation, so not as one set under a head in 0.1: connect separately.
2. Top-down: the jib can put the camera over a ~40 cm product and HeadPLUS tilts 90 deg down.
   A fixed distance across 10-50 deg is possible with direct jib and head angles (or 12 pose
   slots per unit). Exact reach on the owner's table stays to be measured (PL-0533).
3. Turntable: SDK 0.1.6 drives HeadONE `move.to(pan_deg=)` then `move.wait_until_idle()`;
   smallest step 0.00061 deg (resolution, not a repeatability figure: repeatability is still to
   be measured in PL-0533). With HeadONE v2 the Turntable Module carries up to 9 kg; Medium is
   enough for 3.5 kg; keep heavy products centred.
4. Several BLE units from one PC: yes, one connection per unit, BLE address given when several
   units of the same name are in range; separately connected units are not motion-synchronised.
5. Wired: the Link Module is not released (expected Q1 2027, to work with the SDK). The Link
   Cable jib+head pairing works only in the edelkrone app today.
6. Power: AC/DC Adapter PLUS (9 V 6 A); a Power Module (V-Mount / Gold Mount) feeds up to 4
   devices and one input can be the AC adapter; an LP-E6 dummy battery lets HeadONE v2 run from
   it. Tripod: Tripod X PRO or Tripod X Rapid. Safe stop: see the SDK facts above (moves continue
   after a lost link; stop in `finally`, stop on reconnect; physical stop button). This confirms
   the physical power cut as the primary E-stop.
7. Delivery and price: answered to the owner; not recorded in this public repository.

## 7. Risks

- SDK drives the jib only as a separate unit (release 0.1 rule, vendor confirmed) -> three
  connections, sequenced; units are not motion-synchronised, so the station never shoots while
  any unit moves.
- Fixed camera + rotating object breaks feature matching without masking -> background and
  masks are part of PL-0530, not optional.
- iPhone gates were tuned for hand-held capture (PL-0481 F1: sharpness gate rejected good
  photos) -> station mode must recalibrate them.
- Camera SDK licences differ per vendor -> licence review before adding any of them.
- BLE reliability in the factory -> wired adapter when available; run resumable by design.
