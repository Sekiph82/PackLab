# CLAUDE_PEER_REVIEW - PL-0530 follow-up (Mask Correction saves station masks into the project) - V01

Reviewer: independent Claude Code source reviewer (not the builder, not a CHATGPT_AUDIT / CODEX_PEER_REVIEW).
Scope: `git diff 8e38dd33..7e9cc58a`, branch `pl0530-mask-correction`, one commit `7e9cc58a`
(base `8e38dd33` = origin/main). Date 2026-12-16.

## Verdict: PASS_WITH_FOLLOWUPS

Mask precedence (correction > package > made), the SHA-256 checks at build start and again at
mask-write time, digest/path validation and the record/log additions are correct and fail closed.
A corrected mask cannot silently reach COLMAP with a wrong size for JPEG/PNG/TIFF photos
(`_same_size`), and orientation is consistent (editor and build both decode stored pixels with
`IMREAD_IGNORE_ORIENTATION`). No blocking defect. The follow-ups are an operator dead end when a
correction no longer matches its digest (verified), silent loss of unsaved strokes on reopen
(verified), HEIC (iPhone station) photos being uncorrectable, and test gaps on precedence and size.

## Evidence I produced (my own, not the builder's)

- Focused tests (brief's command, this worktree): `23 passed in 8.63s`
  (tests/core/test_station_mask_corrections.py, tests/studio/test_station_mask_correction.py,
  tests/studio/test_scan_delete.py). Basetemp `.claude/scratch/rv530mc` deleted.
- Offscreen probe of `StationMaskEditor` against the tests' synthetic station package
  (`.claude/scratch/rv530mc_probe`, deleted afterwards):
  - save, then append one byte to the saved PNG, reselect the photo ->
    status "This photo cannot be opened: the corrected mask changed since it was saved",
    `remove_button.isEnabled() == False`, `_image is None` (finding 1).
  - paint a stroke (dirty True), call `open_scan` again with `confirm_discard` returning False ->
    dirty False, `confirm_discard` never called (finding 2).
- `cv2.imdecode` on an empty buffer raises `cv2.error` (MRO: cv2.error, Exception), and returns
  None for a HEIF-branded buffer with this venv's OpenCV (findings 3, 6).
- i18n: every new editor/build string has a TR entry (incl. "Brush", "Erase to background", "Undo",
  "Close" pre-existing); no duplicate keys in `TURKISH`.
- Plan doc: the changed sentence "A mask that cannot be warped stops the build" matches
  `build_model.py:1193` (introduced by the previous PL-0530 review fix); the new Mask Correction
  paragraph matches code except the HEIC limit (finding 3) and the record counts (finding 7).
- Read-only: no files changed besides this review; no commit/push.

## Findings

1. MEDIUM - unrecoverable state when a saved correction no longer matches its SHA-256.
   `core/src/packlab_core/station_mask_corrections.py:162-177` writes the mask file first, then the
   manifest (two separate atomic replaces). If the manifest replace fails (Windows `os.replace`
   PermissionError while AV/indexer holds `corrections.json`, disk full, crash) the new PNG is in
   place with the old manifest digest; the same happens after any outside edit. Then:
   build start refuses (`build_model.py:1462-1477`, correct), the editor cannot open the photo
   (`station_mask_editor.py:316-318` -> `_image=None`, `:340`), and "Use automatic mask" is disabled
   (`:446` needs `_image`). Also, because the refusal happens in `build()` before a job/result
   exists, the "Correct station masks" button (`build_model.py:1938`) is only reachable if a prior
   result in this session exists. Operator's only way out is deleting files under
   `derived/station-masks/<sha>` by hand. Same dead end for a damaged `corrections.json`
   (`open_scan` -> `_refresh_labels` -> StationMaskError -> page never opens).
   Fix: on a digest mismatch, open the photo from the package/made base and offer
   remove/replace (keep the refusal in the build); or write content-addressed mask files
   (`<stem>.<sha8>.png`) so a failed manifest replace leaves the old pair intact; allow
   "Use automatic mask" by image key even when the photo cannot be opened. Add a test.
2. MEDIUM - unsaved strokes are dropped without asking on reopen and are silently not used by
   "Build again". `station_mask_editor.py:265-281`: `open_scan` clears the list with signals
   blocked, then `setCurrentRow` emits `currentItemChanged(current, None)`; `_selected` (`:306`)
   only asks when `previous is not None`, so the dirty mask is replaced (verified). Reachable by
   leaving the page and pressing "Correct station masks" again. `:234-236` "Build again" emits
   with a dirty mask and no prompt, so the build runs without the strokes the operator sees on
   screen; `MaskCorrectionView.begin` (`mask_correction.py:172-173`) also hides a dirty editor.
   Fix: check `dirty` in `open_scan`, before `build_requested` (offer save / discard / cancel) and in
   `begin`.
3. MEDIUM (scope/doc) - HEIC station photos cannot be corrected, and the build does not size-check a
   corrected HEIC mask. PL-0535's iPhone station mode stores `<id>.heic`. Such photos without a
   package mask are flagged by the build ("HEIC photos need a mask in the package",
   `build_model.py:950-951`) and listed first in the editor, but `_decode`
   (`station_mask_editor.py:54-58`) uses `cv2.imdecode`, which does not decode HEIF here -> "This
   photo cannot be opened" for every flagged photo. In the build, a correction for a HEIC photo
   skips `_same_size` (`build_model.py:939`) and is written for COLMAP feature extraction unchecked;
   only `undistort_masks` later refuses a size mismatch before OpenMVS (COLMAP 4.2.1's own reaction
   to a wrong-size mask in feature extraction: NOT_VERIFIED). Orientation of ffmpeg-decoded HEIC vs
   stored pixels is also not established for corrected masks. Fix: either refuse saving/using
   corrections for HEIC photos with a clear message and state the limit in the plan doc, or decode
   HEIC via the same ffmpeg path in the editor and size-check after decode in the build.
4. LOW - tests would not catch key regressions.
   - Precedence over the package mask is untested: `tests/studio/test_station_mask_correction.py:194`
     uses `_station_facts` with `station_masks: {}` (`tests/studio/test_build_station.py:236`), so
     moving the correction branch after the package branch (`build_model.py:934-949`) still passes.
   - The `_same_size` call on the correction path (`build_model.py:939-940`) is untested; deleting it
     passes all tests. Add a wrong-size correction case.
   - `:202-203` loops over `mask_dir.glob("*.png")` without asserting the count (vacuous if none are
     written; partly covered by the "3 corrected" stdout check).
   - The build-start "is not a photo of this run" refusal (`build_model.py:1467-1468`) and
     `StationMaskCanvas.to_photo` coordinate mapping (strokes are injected in photo pixels at
     `:259`) are untested; the dead end and silent discard (findings 1-2) are untested.
5. LOW - uncaught `cv2.error` in the editor. `_decode` (`station_mask_editor.py:55`) and
   `backdrop_mask` can raise `cv2.error` (verified for an empty buffer); `_selected` catches
   `(OSError, KeyError, BadZipFile, StationMaskError, ValueError)` only (`:338`). An empty photo or
   mask entry escapes the Qt slot, leaving the list selection on the new photo while `_image`,
   canvas and status still show the previous one. Wrap `cv2.error` as StationMaskError in `_decode`.
6. LOW - broadened catch turns infrastructure errors into "unmaskable photo".
   `build_model.py:954` now catches `OSError` for the whole branch, including
   `target.write_bytes` / `write_mask_png` into the workspace. A disk-full or locked workspace file
   is reported as `station_masks_required` and sends the operator to Mask Correction. Catch
   `OSError` only around reading the correction file.
7. LOW - record counts are not adjusted for corrections. The run record still carries
   `station_masks_from_package` / `station_masks_to_make` from `check_station_build`
   (`core/src/packlab_core/station_build.py:227-228`) next to `station_mask_corrections`; with
   corrections that override package masks the record says N from the package while the stage log
   says fewer. Per-photo origin/base of the correction is only in the mutable `corrections.json`
   (manifest digest recorded, contents not snapshotted into the workspace). Record the per-photo
   correction digests (or copy the manifest into the workspace) and adjust/clarify the counts.
8. INFO - `editor_id` is the constant `"studio-operator"` (`station_mask_editor.py:49`): the record
   names an editor role, not a person. Acceptable as stated ("editor label"); do not present it as
   operator identity.
9. INFO - path safety: `_IMAGE` (`station_mask_corrections.py:38`) excludes `/` and `\`, the stem is
   joined with `.png`, the digest is `^[0-9a-f]{64}$`, so no escape from
   `derived/station-masks/<sha>`. A `:` in a package image name would map to an NTFS alternate data
   stream inside the same folder (contained, cosmetic); consider excluding `:` and control chars.
   Station-writer names are `NNNN_label`, so stem collisions (a.jpg/a.png) do not arise in practice;
   a collision would fail closed (digest mismatch), not mix masks.
10. INFO - `_station_corrections` (`build_model.py:1484`) is popped only in `_work`; a job cancelled
   while queued leaves its entry (small leak). Saving in the editor after "Delete scan" recreates an
   orphan `derived/station-masks/<sha>` folder (the editor keeps the deleted scan open).
11. INFO - editor memory/speed is reasonable for 12 MP: photo BGR ~36 MB + pixmap, mask 12 MB,
   undo capped at 5 copies (60 MB); each stroke step resizes the full mask to the canvas (nearest),
   cheap. Brush size is in photo pixels (2-400), so at fit-to-window scale a 30 px brush is a few
   screen pixels; consider a screen-pixel brush or a hint.

## Answers to the brief

- Precedence and SHA checks: correct (start: `read_corrected_mask` per entry + run-membership;
  write time: bytes re-read and re-hashed, the same in-memory bytes written, no TOCTOU). Path
  safety: correct (finding 9). Atomic writes: each file is atomic; the pair is not (finding 1).
- Wrong size/orientation reaching COLMAP: not for JPEG/PNG/TIFF (size checked against the copied
  photo; editor always saves at photo size, resizing a mis-sized package mask with nearest, and
  both sides ignore EXIF orientation). HEIC: possible in principle, though not producible from
  the editor (finding 3).
- Editor: mapping correct (letterbox offset and per-axis scale, out-of-photo points ignored);
  brush/undo fine; unsaved-change handling incomplete (finding 2); exceptions (finding 5).
- Traceability: stage log counts + digest, record keeps count + manifest SHA-256 (finding 7).
  Scan deletion removes only `derived/station-masks/<that sha>` (tested, other scan kept) through
  the existing root-guarded `_remove`. Translations complete. Plan doc accurate except HEIC.
- Tests: meaningful but miss precedence, size check and failure-recovery paths (finding 4).

Scratch: `C:/Users/sekip/Desktop/PackLab/.claude/scratch/rv530mc*` (removed after the review).

## Builder response (V01)
- **F1 fixed.** A correction that fails its SHA-256 check now opens from its origin mask, with a note; Save replaces it and "Use automatic mask" removes it. A damaged `corrections.json` no longer blocks the editor: the photos open, and "Use automatic mask" clears the scan's corrections (`reset_corrections`). A `station_masks_required` refusal at build start now opens Mask Correction for the scan (`shell.start_build`).
- **F2 fixed.** Unsaved strokes are dropped only after a yes, when you open another scan (`open_scan`) or press Build again. `MaskCorrectionView.begin`, which hides the editor, is not guarded; it is only reached from a pixel-mask session, so this is a follow-up.
- **F3: refused clearly, and documented.** The editor names HEIC photos as not correctable here, because the package must bring their masks. The plan doc now states the HEIC limit, including the deferred size check for HEIC package or corrected masks.
- **F4 fixed.** New tests cover:
  - a correction taking precedence over a package mask, with an exact file count;
  - a wrong-size correction being refused;
  - the refusal for a photo not in the run, which lands on Mask Correction;
  - `to_photo` mapping;
  - F1 and F2.
- **F5 fixed.** `cv2.error` is caught in `_selected`.
- **F6 fixed.** The branch catches only `StationMaskError` again. A missing correction file is turned into a `StationMaskError`.
- **F7 fixed.** The `station_masks_from_package` and `station_masks_to_make` record counts no longer include corrected photos. The per-photo details stay in the manifest, whose SHA-256 is recorded (accepted).
- **F9 fixed.** `:` is excluded from image names.
- **F8, F10 and F11 accepted as INFO.**
- **Real-window check** (EN and TR, SYNTHETIC package, fake engine, scratch AppData, registry unchanged): the button row was wider than the page and cut off two buttons. It is now split into two rows (865d4d24).
