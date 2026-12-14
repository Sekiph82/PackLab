# CLAUDE_PEER_REVIEW PL-0528 camera backends V02 (re-review of 7006c660)

- Reviewer: independent Claude peer reviewer (did not author the implementation or TASKS.md).
- Diff reviewed: `4e9ddd98..7006c660`. Files:
  - `core/src/packlab_core/camera_backend.py` (+64)
  - `tests/core/test_camera_backend.py` (+75)
  - `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md` (+1 digiCamControl row)
  - `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md` (+9 review-fix and deferral note)

  These were checked against my V01 findings C1-C9.

## Verdict: PASS_WITH_FOLLOWUPS at 7006c660

The three blocking findings are fixed for the sequences I reported, and re-probed:
- C1 (stray file before trigger),
- C2 (0-byte / half-written JPEG),
- C3 (run folder reuse).

C5, C7 and C8 are mostly fixed. C4 and C6 are documented as deferred in the plan. C9 (stale phone
result test) is not added, as the coordinator noted. What remains are narrower residuals, listed
below. They are LOW or LOW-MEDIUM, and the main one (F1) falls under the documented EXIF-time
deferral.

## Commands run by this reviewer
- The pytest set from the V03 rig review, plus `tests/core/test_station_package.py`: 96 passed in
  3.91 s (basetemp deleted).
- `ruff check` / `ruff format --check` on camera_backend.py and test_camera_backend.py (and the rig
  files): passed, formatted.
- Scratch probes, not committed:
  - `probe528v2.py`: HotFolder on real temp files with a virtual clock, plus FakeCamera, the phone
    timeout and digiCamControl.
  - `probe528phone.py`: against the real PL-0429 `RemoteControlHub`, re-run unchanged.

## V01 findings
| ID | Status | Evidence |
|---|---|---|
| C1 HIGH stray/late file mispaired | FIXED for the reported sequence | `camera_backend.py:252-255` refuses before firing. Probe: late `IMG_0002.JPG` after shot 1, misfire on shot 2 -> `unexpected_photo_before_trigger: IMG_0002.JPG`, trigger not fired (test `test_hot_folder_refuses_a_stray_file_before_firing` asserts `fired == []`). Residual window: F1. |
| C2 MEDIUM 0-byte / partial | FIXED for JPEG/PNG | `_image_complete` (`:117-131`) + `:276`; copy re-hash `:292-296`. Probes: 0-byte -> `photo_missing`; half-written JPEG with a stall -> waits, pairs the complete file; zero-padded pre-allocated JPEG without EOI -> `photo_missing`; source changed during copy -> `copy_mismatch`. Residuals: F2, F3. |
| C3 MEDIUM run folder overwrite | FIXED | `_prepare_run_dir` (`:108-114`) used by Fake and HotFolder. Probe: re-prepare HotFolder or Fake into a used folder -> `run_folder_not_empty`. |
| C4 MEDIUM scope | DOCUMENTED | Plan note (lines 199-207): TetheredCamera = digiCamControl trigger + HotFolder; order-only pairing; quality verdict -> PL-0530; phone photo id -> PL-0535 protocol. TASKS.md:1033 wording still says "TetheredCamera" (F6). |
| C5 LOW robustness | MOSTLY FIXED | `._` files ignored (probe ok); two RAWs -> `extra_photo` (probe); run == watch refused, also via `watch/../watch` (probe). Still open, fail-safe: RAW stem case mismatch -> `extra_photo` (probe); late RAW -> next shot `unexpected_photo_before_trigger`; symlinks followed. |
| C6 LOW captured_at | DOCUMENTED | `detail.captured_at_is = "pairing_time"` (`:311`) and plan note. FakeCamera and phone photos do not carry the marker (F5). |
| C7 LOW non-finite timeout | FIXED | `_timeout` (`:100-105`). Probe: nan, inf, 0, -1, True, 601 -> `timeout_invalid` in HotFolder. Phone ordering: F4. |
| C8 LOW digiCamControl | MOSTLY FIXED | Absolute path required (`:326-327`; `x.exe` and drive-less `/Tools/x.exe` refused on Windows). Register row added: external process, not bundled, MIT per public repo, LOW ATTENTION to confirm on the installed version (honest). Still open: `PermissionError` (any `OSError` but `FileNotFoundError`) escapes `fire()` when used on its own (probe); through HotFolder it becomes `trigger_failed`. |
| C9 LOW stale phone result test | NOT DONE | As the coordinator noted. My real-hub probe still shows stale results are not accepted (`phone_result_timeout`). Remains a test-coverage followup. |

## Followups (my findings at 7006c660)

### F1 LOW-MEDIUM (reproduced): a late file arriving inside the wait window still mispairs when the camera misfires
- The pre-trigger check closes the gap between shots. Inside the wait loop (`:262-281`), though, any
  single unseen image is accepted as this shot's photo.
- Probe: the trigger misfires, and a late `IMG_0009.JPG` lands during the wait. The shot succeeds
  with that file.
- The plan deferral (pairing by order, not by EXIF time) covers this. A cheap partial guard is to
  require the file's mtime/ctime to be later than the trigger time, minus a small skew. Card
  readers and some tether tools preserve the camera time, so treat this as a heuristic only.
  EXIF-time monotonicity belongs in PL-0529/PL-0530.

### F2 LOW (reproduced): the JPEG end marker can be satisfied by an embedded EXIF thumbnail
- `_image_complete` checks for `FFD8` at the start and `FFD9` at the end only.
- Probe: a file truncated right after its APP1 thumbnail (`FFD8 FFE1 ... FFD8 thumb FFD9`, 21 bytes)
  is accepted as complete.
- The write would have to stall exactly at that boundary for this to happen. A size floor (for
  example several kB for camera JPEGs) or a check that an SOS (`FFDA`) segment exists outside APP1
  would close it.
- HEIC uses only `size >= 64` plus stable polls. That is documented.

### F3 LOW (reproduced): the RAW sidecar has no completeness check and is not re-hashed
- A truncated RAW written alongside a complete JPEG is copied (probe: `b"raw-part"`). The RAW copy
  is not compared to its source either (`:298-301`).
- The RAW is "kept beside" the JPEG and not used by Build, so the impact is low. Still, re-hash it
  like the image, and record the RAW sha in `CapturedPhoto`.

### F4 LOW (reproduced): `PhoneRemoteCamera` validates the timeout after issuing `capture`
- `:392-395`: `self._hub.issue(...)` runs before `_timeout(timeout_s)`.
- Probe: `shoot("s", nan)` raises `timeout_invalid`, but `capture` has already been queued to the
  phone. The phone takes a photo that has no shot record.
- Fix: validate before `issue`, as HotFolder does at `:251`.

### F5 INFO
- `captured_at_is` is set only for HotFolder. FakeCamera (`time.time()` at write) and the phone
  (time the result is seen) have the same meaning but no marker. Put the meaning in the contract or
  in `as_dict` for all backends.
- `_prepare_run_dir` only counts image/RAW extensions. A run folder holding only a manifest is
  treated as empty. That is fine as long as PL-0529 writes the manifest after the photos, or refuses
  to overwrite it.

### F6 INFO (check-off hygiene)
- TASKS.md:1033 still says "TetheredCamera". At check-off, the evidence needs to point to the plan
  as-built/deferral note.
- The phone and tethered backends remain unaccepted without hardware, as stated in TASKS and the
  plan.

## Checks that passed
- **Originals:** never moved, renamed or deleted. Only `shutil.copy2` is used, and the new test
  asserts that the source bytes are unchanged.
- **Path traversal:** none through camera names or shot ids (unchanged from V01).
- **Refusal codes:** coherent, and there are still no retry loops. New codes:
  - `unexpected_photo_before_trigger`
  - `run_folder_not_empty`
  - `run_folder_is_watch_folder`
  - `copy_mismatch`
  - `timeout_invalid`
  - `digicamcontrol_path_not_absolute`
- **Phone against the real hub:** captured, refused and failed map correctly onto `OUTCOMES`, and a
  stale result is not accepted.
- **Honesty labels:** SYNTHETIC PNG chunk and `synthetic=True`. The digiCamControl command is marked
  unverified in the module, the plan and the register.
- **Hygiene:** no owner paths or names, supplier data, secrets or real images. Test paths are
  generic `C:/Tools/...`.
- **Authority:** no PackScan, Scan Master or Design Model code is touched by this commit.

## Limits
- No camera, phone, digiCamControl install or edelkrone unit was used.
- Real Windows tether-tool write behaviour (pre-allocation, locking, rename-on-complete) is not
  verified.
- I did not observe a CI run for 7006c660.
