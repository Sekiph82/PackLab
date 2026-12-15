# CLAUDE_PEER_REVIEW PL-0528 camera backends V01

- Reviewer: independent Claude peer reviewer (did not author the implementation or TASKS.md).
- Diff reviewed: `c903b36b..33154ff5` on branch `pl0525-station-setup` (base origin/main e759fdfb).
- Files: `core/src/packlab_core/camera_backend.py` (new, 397 lines),
  `tests/core/test_camera_backend.py` (new, 204), plus an 8-line as-built note in
  `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md`.
- Acceptance sources: `TASKS.md:1033` (PL-0528) and the plan section "PL-0528 Camera backends (iPhone
  and cameras)", including its as-built note. Related code: PL-0429
  `apps/windows-studio/src/packlab_studio/remote_control.py`.

## Verdict: FAIL (CHANGES_REQUIRED) at 33154ff5

FakeCamera, the triggers and PhoneRemoteCamera are sound. HotFolderCamera, one of the two
backends to be accepted without hardware, has these problems:
- It can silently pair the wrong file to a shot (C1).
- It accepts zero-byte or half-written files as finished photos (C2).
- It overwrites earlier run files when it is prepared again into the same run folder (C3).

C1 defeats the plan's own rule "a missing or extra file stops the run". Re-review after C1-C3 are
fixed. The remaining items can be followups.

## Commands run by this reviewer
- Pytest (same command as the V02 rig review, five test files): 84 passed in 1.90 s. Basetemp
  `.claude/scratch/rv528` deleted.
- `ruff check` / `ruff format --check` on the changed .py files: all checks passed, already formatted.
- Probes (scratch, not committed):
  - `probe528.py`: HotFolderCamera with a virtual clock on real temp files, and FakeCamera.
  - `probe528phone.py`: PhoneRemoteCamera against the REAL `RemoteControlHub` (PL-0429), with a
    simulated phone thread that long-polls `next_command` and `report`s results.
- SDK name check (text only, wheel not installed): `edelkrone/api/settings.py:105
  def fire_shutter(self)`. README: "`fire_shutter()` ... are not acknowledged, and return once the
  command has been sent". That matches `edelkrone_shutter_trigger` and its docstring.

## Findings

### C1 HIGH (data integrity, reproduced): a stray or late image is paired silently to the next shot when the camera misfires
- `shoot()` checks only that the folder exists before it fires (`camera_backend.py:213`). It does
  not check for unseen images already in the folder.
- After the trigger, any unseen image counts as "the" new photo (`:225-235`).
- Probe H1:
  1. Shot 1 pairs `IMG_0001.JPG`.
  2. A second image `IMG_0002.JPG` arrives after that pairing (a double fire, a late burst frame,
     or a file the operator drops in).
  3. On shot 2 the camera misfires and writes no file.
  4. Result: shot 2 succeeds with `IMG_0002.JPG`, the content from shot 1.
- The photo is recorded at the wrong platter/arm pose with no error. That breaks the plan rule
  (plan PL-0528 item 3: "a missing or extra file stops the run"): here a missing file and an extra
  file cancel each other out.
- The as-built note says "watched folder checked before each trigger". At present that is only an
  existence check.
- Fix:
  - Before the trigger, list the folder and refuse (`unexpected_photo_before_trigger`) if any
    unseen image or RAW exists.
  - Optionally, require that the new file's mtime falls after the trigger time.
  - The plan's "by order and EXIF time" cross-check is not implemented (see C6).
  - Add a test for exactly this sequence.

### C2 MEDIUM (reproduced): zero-byte and stalled partial files are accepted as complete photos
- A photo counts as finished when the name+size listing has been unchanged for `stable_polls`=2
  polls of 0.2 s (`:229-235`). There is no minimum size and no completeness check.
- Probe H2: a 0-byte `IMG_0001.JPG` is paired. `size_bytes` is 0 and the sha256 is that of the
  empty file.
- Probe H13: a JPEG written in two parts with a 0.5 s stall in between (normal for Wi-Fi/FTP or a
  card reader). The first half (`FF D8 ...`, no `FF D9`) is copied and hashed as the shot.
- The copy itself is not checked against the source: if the source changes during `copy2`, the
  recorded sha is that of whatever got copied.
- Fix:
  - Refuse 0-byte files.
  - For JPEG, require the SOI/EOI markers. For PNG/HEIC, check the header and, where cheap, the
    trailer.
  - Make the stability window time-based and configurable (for example at least 1 s).
  - Try an exclusive open on Windows, which fails while the writer still holds the file.
  - Hash the source again after the copy and compare.
  - Ignore known temporary names, which is already the case for `.tmp`/`.part` because they are not
    in the extension list. Add a test for this.

### C3 MEDIUM (reproduced, provenance): re-preparing into an existing run folder overwrites earlier evidence
- `prepare` resets `_count` to 0 (`:208`, FakeCamera `:136`). Targets are named
  `{count:03d}_{shot}` and written with `shutil.copy2` / `write_bytes`, which overwrite. There is no
  existence check.
- Probe H5: shot `s1`, `prepare` again on the same `run_dir`, shot `s1`. The result has the same
  target path and the first photo's bytes are replaced (`j11` -> `j12`). FakeCamera behaves the same.
- A resumed run (PL-0532 "resumable runs") would silently overwrite photos that an earlier
  manifest already hashed.
- Fix: refuse when the target exists (`run_file_exists`), or open with exclusive create. Let a
  resume start the counter after the existing files. Add a test.

### C4 MEDIUM (scope against TASKS.md:1033 / plan): plan items not done and not deferred
- `TetheredCamera` (TASKS) was not built as a backend. What exists is `digicamcontrol_trigger`
  feeding `HotFolderCamera`. That is a reasonable design, but TASKS or the evidence must say so
  at check-off. The tethered path is unaccepted anyway, because it needs a camera.
- CapturedPhoto per plan: "EXIF/intrinsics ... and the backend's quality verdict".
  - EXIF/intrinsics are deferred to PL-0529 by the as-built note.
  - The **quality verdict** is not mentioned anywhere. Add it to the deferral or implement it.
- Phone: the plan says Studio waits for "the phone's status report naming the accepted photo
  sequence".
  - The PL-0429 `CommandResult` carries no photo id. PhoneRemoteCamera records only `command_id`
    (`:359-363`).
  - PL-0529 will then have no key to match the photos in the phone package to shot ids.
  - Record this as a PL-0535 protocol requirement: the result must carry a photo sequence or id,
    plus the Studio-supplied ring/angle echo.
- "a missing or extra file stops the run" is implemented except for the C1 case.
- Pairing "by order and EXIF time" is order only. See C6.

### C5 LOW (reproduced): HotFolder robustness gaps (all fail safe, as refusals)
- A RAW that arrives after its JPEG has been paired gives `extra_photo: IMG_0001.CR3` on the next
  shot (probe H3). Many tether tools write JPEG and RAW as separate transfers. A per-stem wait for
  the RAW (when the session says RAW+JPEG) would avoid needless stopped runs.
- A RAW whose stem differs only in case (`IMG_0001.JPG` + `img_0001.cr3`) gives `extra_photo` (H8).
  Compare stems with `casefold()`.
- macOS AppleDouble `._IMG_0001.JPG` (SMB or card copies) gives `extra_photo` (H7). Ignore
  dotfiles.
- Two RAWs for one stem (`.CR3` + `.DNG`): one is copied, the other is silently dropped and
  marked seen. `raws[0]` follows `iterdir` order, so which one is kept is not deterministic (H9).
  Refuse the shot or keep both.
- RAW-only capture, or a `.tif`, waits for the full timeout and gives `photo_missing` (H9b, H9c).
  The message is misleading. Consider `raw_without_image` / `unsupported_format`.
- `run_dir` equal to or inside `watch_dir` is not refused. The copy is then seen as a new file
  and the next shot fails with `extra_photo: 001_s1.jpg,...` (H6). Refuse it in `prepare`.
- `entry.is_file()` follows symlinks (`:202`), so a link in the watch folder would copy its target.
  Consider `is_symlink()` refusal. INFO on a factory PC.
- `_seen` is keyed by name only. A camera counter wrap or a reused name that overwrites an old
  file is ignored and gives `photo_missing`. That fails safe.

### C6 LOW: no EXIF-time cross-check; `captured_at` is the pairing wall time
- `captured_at=time.time()` (`:261`, `:165`, `:358`) is when PackLab paired or wrote the file, not
  when the camera took it.
- Name the field to match (for example `paired_at`), or document it in the contract.
- When PL-0529 reads EXIF, add a check that EXIF DateTimeOriginal is monotonic across shots (this
  catches C1-type mispairs even with skewed camera clocks).

### C7 LOW (reproduced): non-finite timeout gives an endless wait
- `deadline = clock() + timeout_s` with `timeout_s = nan` never expires (`:221`, `:236`; the phone
  path has the same pattern at `:345`, `:365`).
- Probe H4: more than 5000 polls with no refusal. My probe stopped it.
- A negative timeout gives an immediate `photo_missing` (fine).
- Validate `0 < timeout_s <= limit` and finiteness.

### C8 LOW: digiCamControl trigger hardening and licence record
- `remote_cmd_exe` can be a relative path (`:277`). Windows CreateProcess then searches the
  application directory, the CWD and PATH. Require an absolute path that ends in
  `CameraControlRemoteCmd.exe`.
- `OSError` other than `FileNotFoundError` (for example `PermissionError`) escapes `fire()`. Through
  HotFolder it becomes `trigger_failed`. Used on its own, it is not a `CameraRefusal`.
- A return code of 0 does not prove the camera fired (the tool needs the digiCamControl app running,
  and its stdout is not read). HotFolder's `photo_missing` covers that. The module docstring
  honestly marks the command as unverified.
- No `DEPENDENCY_LICENSE_REGISTER.md` row or note for digiCamControl. The plan says "licence and
  exact camera list to verify before use". It runs as an external process and is not bundled, so
  PL-0536 can carry it. Record that explicitly.

### C9 LOW (tests): tests that cannot fail on the claimed rule
- `test_phone_remote_camera_waits_for_the_result_of_its_own_command`: the FakeHub sets
  `last_result` synchronously for the new command and never presents a stale result with a
  different `command_id`, so the "own command" rule is not tested. My probe with the real hub covers
  it (see below). Add a stale-result case.
- HotFolder tests do not check:
  - that pre-existing files are never paired (`OLD_0001.JPG` is created but no assertion uses it);
  - that originals keep their bytes and sha;
  - stability or partial writes;
  - the C1 sequence;
  - case handling;
  - two RAWs.
- `FakeHub` is a `SimpleNamespace`, so API drift against `RemoteControlHub` would not be caught.
  Add one test against the real hub (the core test would need the studio path or a contract stub).

## Checks that passed
- **Originals never moved or deleted.** Only `shutil.copy2` is used, and there is no `unlink`,
  `rename` or `move` in the module. Probe H10: after pairing, the source exists and its sha equals
  the copy's sha.
- **Path traversal.** Watch-folder names come from `iterdir()` entries (basenames only). Targets
  are `run_dir / f"{n:03d}_{_safe_stem(shot_id)}" + suffix`, where the suffix is limited to the
  allowed extension list. Probe: shot id `../../etc/passwd\u202e` gives
  `001_______etc_passwd_.jpg` inside run_dir. The camera name `IMG ü (1);rm.JPG` is copied safely,
  and only its name is recorded in `detail.source_file`. The FakeCamera id `../x` gives
  `001____x.png` inside the run dir.
- **Extension case.** `.JPG`/`.CR3` are matched with `suffix.lower()`, and targets are lower-cased.
- **Pre-existing files.** These are snapshotted in `prepare` and never paired (verified by the
  first-shot pairing in the test and by my probes).
- **Refusal codes.**
  - `camera_not_prepared`, `watch_folder_missing`, `trigger_failed`, `extra_photo`,
    `photo_missing`;
  - `digicamcontrol_not_found|timeout|failed`;
  - `phone_not_connected`, `phone_control_not_enabled`, `phone_result_timeout`;
  - `phone_<outcome>` for non-captured outcomes;
  - the RemoteControlError `code` passed through (`command_pending`, `device_not_connected`,
    `device_revoked`).
  - No retry loops.
- **Phone result matching against the real PL-0429 hub** (`probe528phone.py`):
  - `captured` -> CapturedPhoto with the matching 32-hex `command_id`, `path=None`,
    `file: arrives_with_phone_package`;
  - `refused` -> `phone_refused: not_sharp`;
  - `failed` -> `phone_failed: not_sharp`;
  - with a stale `last_result` (previous command) still in the hub status and the phone not
    answering the new command -> `phone_result_timeout`. The stale result is correctly not
    accepted.
  - Outcomes map onto `remote_control.OUTCOMES = ("captured","refused","finished","failed")`. The
    hub itself rejects results for unknown commands or mismatched actions.
  - Residual (INFO for PL-0532): after `phone_result_timeout`, a late "captured" can still happen
    on the phone, leaving a photo in the package with no shot record. PL-0529 must refuse
    unmatched phone photos.
- **Honesty labels.**
  - FakeCamera writes a valid 8-bit greyscale PNG with a `tEXt` `Comment` chunk
    `SYNTHETIC PackLab FakeCamera seed=... shot=...`, and sets `synthetic=True`. The manifest
    `synthetic` is true if any photo is synthetic. 81 distinct hashes over the owner recipe.
  - The digiCamControl command is labelled "NOT yet checked on a real camera" in the module
    docstring and the plan note.
  - The phone and tethered backends are stated as not accepted without hardware.
- **Public-repo hygiene.** No owner paths, names, emails, supplier data or secrets. The test uses a
  generic `C:/Tools/CameraControlRemoteCmd.exe`. No real images are committed (fixtures are
  generated into tmp).
- **Authority.** No PackScan, Scan Master or Design Model code or schema is touched by this commit.

## Limits
- No camera, phone, digiCamControl install or edelkrone unit was used.
- HotFolder timing was exercised with a virtual clock on real files. Real Windows file-system
  behaviour of tether tools (pre-allocation, locking, rename-on-complete) is not verified.
- I did not observe a CI run for 33154ff5.
