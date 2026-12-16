# CLAUDE_PEER_REVIEW - PL-0530 follow-up (Mask Correction saves station masks into the project) - V02

Reviewer: independent Claude Code source reviewer (not the builder, not a CHATGPT_AUDIT / CODEX_PEER_REVIEW).
Scope: delta `git diff 7e9cc58a..28541cd6`, branch `pl0530-mask-correction` (865d4d24 two-row
button layout and full short scan name; 28541cd6 V01 fixes). Builder response read in V01.
Date 2026-12-16.

## Verdict: PASS_WITH_FOLLOWUPS

All V01 findings F1-F7 and F9 are fixed as claimed or deferred honestly with documentation
(F3 HEIC). No blocking defect in the delta. Remaining items are LOW: one residual dead end
(a manifest entry for a photo outside the run), an unconfirmed scan-wide reset, untested
record-count and HEIC-refusal paths, and a plan-doc sentence that slightly overstates the
unsaved-stroke guard.

## Evidence I produced (my own, not the builder's)

- Focused tests (brief's command, this worktree, HEAD 28541cd6): `37 passed in 15.62s`
  (test_station_mask_correction.py, test_station_mask_corrections.py, test_build_station.py,
  test_scan_delete.py). Basetemp `.claude/scratch/rv530mc2` deleted.
- Code read of the full delta plus surrounding code: `station_mask_editor.py` `_saved`,
  `_selected`, `save`, `_build_again`, `remove`, `open_scan`, `_update_buttons`;
  `shell.start_build` / `open_station_masks`; `build_model.py` 905-975 and 1450-1490;
  `station_build.check_station_build`; `station_mask_corrections.save_correction` /
  `remove_correction` / `reset_corrections`; `mask_correction.py` `close_station` / `begin`.
- `StationMaskError` subclasses `ValueError` (`station_masks.py:52`), so `save()` on a damaged
  manifest is caught by `except (OSError, ValueError)` and shown in the status.
- `check_station_build` never raises `station_masks_required`; at build start only the
  correction check does (`build_model.py:1474-1480`), so the new shell redirect fires only for
  correction problems.
- No probe script run this round; no files changed besides this review; no commit/push.

## V01 findings re-checked

- F1 FIXED. A per-photo digest/missing failure now falls back to the package or made mask with
  a note (`station_mask_editor.py` `_selected`, inner `except StationMaskError`); Save replaces
  the entry (save_correction overwrites by image key); "Use automatic mask" is enabled
  (`_image` set, photo in `_corrected`). A damaged `corrections.json` reads as none via
  `_saved()` with `_damaged` set; photos open; remove calls `reset_corrections`. The build-start
  refusal now routes to Mask Correction with the real `package_sha256`
  (`shell.py:1084-1088`), removing the "only reachable with a prior result" gap. Tested
  (`test_a_damaged_correction_is_fixed_in_the_editor_and_unsaved_strokes_are_kept`). Residual: R1.
- F2 FIXED for `open_scan` and Build again (both ask; tested, `len(asked) == 2`, no job created).
  `MaskCorrectionView.begin` remains unguarded (builder-declared follow-up; only reached from a
  pixel-mask session). See R4 for the doc wording.
- F3 DEFERRED HONESTLY. The editor refuses HEIC/HEIF by suffix with a clear message; the plan doc
  states the limit and the deferred size check. The build still writes an externally placed HEIC
  correction without `_same_size` (`build_model.py:942-943`), but the editor cannot produce one.
  The HEIC refusal itself is untested (R3).
- F4 FIXED. New tests: correction beats package mask with exact file count `== 2` and content
  equality; wrong-size correction refused and listed in `station_unmaskable`; not-in-run refusal
  lands on Mask Correction; `to_photo` mapping incl. letterbox and outside point; F1/F2 paths.
  These would now fail if the correction branch moved after the package branch or `_same_size`
  were removed from the correction path.
- F5 FIXED. `cv2.error` added to the `_selected` catch tuple.
- F6 FIXED. The branch catches only `StationMaskError`; the correction read wraps `OSError` as
  "the corrected mask is missing". Workspace write/read OSErrors now fail the stage as
  infrastructure errors. (INFO: the `archive` ZipFile at `:910` is not closed when such an error
  escapes; pre-existing pattern, no `with`.)
- F7 FIXED. `station_masks_from_package = |masked - saved|`, `station_masks_to_make =
  |unmasked - saved|`, plus `station_mask_corrections`; the three now sum to the shot count and
  match the stage log. Keys are both `images/...`. Untested (R3).
- F9 FIXED. `_IMAGE` excludes `:`. (Control characters still allowed; INFO only.)
- F8, F10, F11: accepted as INFO; unchanged.

## New / residual findings

R1. LOW - a manifest entry for a photo that is not in the run is still an editor dead end.
   The build refuses ("... is not a photo of this run", `build_model.py:1467-1468`) and now lands
   on Mask Correction, but the editor lists only run photos, the manifest is valid so `_damaged`
   is None, and `remove()` needs `_image in _corrected`. The operator cannot clear the entry; the
   new test lands on the page but the entry is only cleared later by the damaged-manifest reset,
   not by any action available in that state. Not producible through the editor (outside edit
   or bug only). Fix: treat unknown entries like a damaged manifest (offer the reset) or let
   `remove` drop entries outside the run; assert in the test that a build after the fix starts.
R2. LOW - "Use automatic mask" on a damaged manifest deletes every correction of the scan
   (`reset_corrections`, all `*.png` + manifest in `derived/station-masks/<sha>`) with no
   confirmation, from a button whose label reads per-photo. The status note warns beforehand,
   but one click loses all intact correction PNGs. Add a `confirm_discard`-style question.
   The folder is per-scan and the deletion is limited to `MANIFEST` and `.png` files there, so it
   cannot touch other scans.
R3. LOW - untested new paths: F7 record counts (no assertion on `station_masks_from_package` /
   `station_masks_to_make` with corrections; existing asserts at
   `tests/studio/test_build_station.py:111-112` have none), the editor's HEIC refusal, and the
   shell redirect after the refusal not showing which photo/entry is wrong: the refusal text goes
   to the inbox status (`_inbox_note`), and Mask Correction opens with `flagged=()` on the first
   photo, so the operator must click through to find the note.
R4. INFO - plan doc (`PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md:389-390`) says unsaved strokes are
   only dropped after a yes; `MaskCorrectionView.begin` still hides a dirty editor without asking
   (builder acknowledged). Either guard `begin` or qualify the sentence. Rest of the new doc text
   matches code (refusal opens Mask Correction, origin fallback, reset, counts net of corrections,
   HEIC limit).
R5. INFO - `open_scan`: if the operator says yes and `read_station_run` then raises, `_dirty`
   stays True while the previous scan remains shown (harmless; the next action asks again).
   "Build again" after a yes leaves the strokes on screen and dirty, so a refusal redirect asks
   again - consistent, not data loss.
R6. INFO - 865d4d24 layout: tools and actions on two rows; title shows the full capture id up to
   24 chars, else 8. No logic impact. Real-window EN/TR check is the builder's claim; NOT_VERIFIED
   by me (offscreen only).

## Answers to the brief

- `_selected` / `_saved`: correct precedence and fallback; `_corrected` refreshed per selection;
  exceptions covered incl. `cv2.error`.
- `remove`: per-photo path unchanged; damaged path resets only this scan's folder (R2).
- `_build_again` / `open_scan`: ask before dropping or ignoring dirty strokes (F2).
- `shell.start_build`: refusal -> `open_station_masks(..., package_sha256)`; correct digest used
  (fixes the `package.stem` reliance for inbox raw paths); only with `navigate=True`.
- `build_model`: counts correct; narrowed except correct.
- `reset_corrections`: bounded to the per-scan folder; no recursion; temp files of `_write_atomic`
  (if any were left) are not removed - harmless.

Scratch: `C:/Users/sekip/Desktop/PackLab/.claude/scratch/rv530mc2` (removed after the run).

## Builder response (V02)
- **R1 fixed.** A manifest entry for a photo outside the run now counts as damaged in the editor: the status names it, and "Use automatic mask" clears it. Tested.
- **R2 fixed.** Clearing all of the scan's corrections now asks first ("Remove every saved mask correction of this scan?"). A no keeps everything. Tested.
- **R3:**
  - F7 counts are now asserted (to make 12, from package 0, corrections 1).
  - The HEIC refusal in the editor stays untested; the plan doc states the limit.
  - The redirect lands on the first photo, but the status line now names the stray entry (R1).
- **R4 fixed.** The plan doc now says the `begin` pixel-mask session does not ask.
- **R5 and R6 are accepted as INFO.**
