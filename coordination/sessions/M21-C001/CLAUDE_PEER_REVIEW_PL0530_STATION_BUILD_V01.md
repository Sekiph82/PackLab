# CLAUDE_PEER_REVIEW: PL-0530 station build, first slice (V01)

- Reviewer: independent Claude Code source reviewer (not the builder). I did not edit any source.
- Subject: commit `bed33531` on `pl0530-station-build`, diff `origin/main (73302fcc)..bed33531`, 10 files, +783/-18.
- Scope checked against: the TASKS.md PL-0530 line and the "PL-0530 Build pipeline for station packages" section of
  `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md`, including the "As built, first slice" and "Not done in this slice" bullets.

## Verdict: PASS_WITH_FOLLOWUPS (first slice only; PL-0530 stays `[ ]`)

The slice works and is described honestly. It does not deliver the whole task. Station pose priors, making
masks (background removal) and masks in OpenMVS are still missing, and the doc says so. The task line must
stay open. None of the findings below blocks merging the slice.

## What I verified as correct

- Mask naming: masks are written as `<mask_path>/<working image name>.png`, and the working image name keeps
  its extension: `0003_e20-s03.jpg.png`, or `...HEIC.jpg.png` for HEIC files (`build_model.py:808-823`, `working_image_name` at :458). This is the
  name COLMAP's `ImageReader.mask_path` looks up. The studio test (`test_build_station.py:155`) asserts that
  every staged image has a mask with this name.
- Masks line up with the photos. Masks are read by `keys[position]` from the same sorted
  `image_asset_ids` order as `sources` (`build_model.py:766-774, 819-823`). A key with no mask raises
  `BuildModelError` (:802-803).
- Mask payloads (`kind: mask`) do not enter the image working set. The working set comes from the declared
  image paths (`reconstruction_workspace.py:363-392`). Mask payloads also do not trigger the intrinsics/pose
  binding (`_payload_kind`).
- Refusal order in `BuildModelController.build()` (`build_model.py:1221-1246`):
  1. The duplicate-build early return comes first. This is correct: a job that is already running was
     accepted when it started.
  2. Then the refusals run, before `register_raw_capture` and before a job is created, so a refused build
     registers nothing.
  3. `BuildModelError(text, code)` carries the code.
  4. Masks are refused even with `accept_partial=True`. Tested at `test_build_station.py:91-96` and
     `test_station_build.py:95-98`.
- Shell retry (`shell.py:996-1009`): only `station_run_incomplete` asks the operator, and a yes rebuilds with
  `accept_partial=True`. A no, or any other code, re-raises to the inbox note. Tested at `test_build_station.py:102-127`,
  which also checks that `station_partial_accepted` is recorded.
- Ring wrap: `(stop ± k) % stops_per_ring` (`station_build.py:195-198`). Retakes are linked by
  `link(i, (ring, stop))`. The top-down shot gets `ring_count` in `rings()`, which matches what the recipe
  generator puts in `ring_index` (`station_recipe.py:193-200`).
- Translations: all three refusal templates and the dialog title are in `i18n.TURKISH`, each with `{detail}`.
  `tr()` runs before `.format()`, so the placeholder survives.
- iPhone regression:
  - `read_station_run` returns `None` for any non-`station` mode.
  - In `import_report.py:149-154`, `device_summary` only gains `make`/`lens` when `platform == "camera"`.
  - The schema forbids `make` on iOS (`manifest.schema.json:28`), so `_device_name` returns the model unchanged
    for iPhones.
  - The existing `test_build_model.py` and `test_capture_inbox.py` pass.
- Honesty: the docstrings and the plan doc say there are no pose priors yet, masks are not used in OpenMVS,
  no background removal exists yet, and the evidence is only synthetic FakeCamera runs on fake engines. The
  `station_build.py:17` docstring is out of date (see F6) but claims less than was built, not more.

## Findings

1. **MEDIUM (test gap / tautological): the studio test cannot tell station pairs from the old pairs.**
   `tests/studio/test_build_station.py:156-160`. With 13 images and `FAST_MATCH_OVERLAP = 12`
   (`build_model.py:88`), the capture-order pairs already contain every pair except (0,12). I checked:
   `fast_match_pairs(13)` and `station_fast_pairs(rings, 6)` both give 78 identical pairs, and the set
   difference is empty.
   - `assert f"{images[0]} {images[5]}" in lines` passes without the station branch.
   - `len(lines) == len(station_fast_pairs(...))` compares the output with the function that made it.
   - The `station is not None` branch (`build_model.py:864-878`), including the ring note, would pass this
     test even if it were dead code.

   Follow-up: use a recipe with more than 12 shots, for example the owner recipe (81 shots, ring wrap 0 to 15
   and ring-above links 16 positions apart). Assert on a pair that only the station list contains, and on the
   "rings from the station record" note. The core test `test_station_build.py:153-164` does check the pair
   logic itself properly.
2. **LOW: the top-down shot is detected by counting, not from the record's `top_down` flag.**
   `station_build.py:200-203`. In a run with no top-down shot whose last ring is partial (an accepted partial
   run), that ring is taken for a top-down shot and every photo in it is paired with every photo of the ring
   below. My check: 3 rings × 16 stops with 3 shots missing gave 208 pairs between ring 1 and ring 2, where
   about 13×5 are expected. The result is still correct, just more matching work. A full ring of retakes
   could also hide a real top-down shot. Follow-up: carry `StationShot.top_down` into the ring list, or build
   the top-down set from it.
3. **LOW: the backend quietly goes back to guessed rings if the station ring map does not cover every key.**
   `build_model.py:786-799` deletes `station_rings.json` and Fast matching falls back to `fast_match_pairs`.
   The doc promises "never falls back to guessed rings". This cannot happen with packages from the writer,
   because the photo list and the record agree. It can happen with a hand-made package that has extra photos
   outside the record. Masks would still fail closed at :802. Follow-up: raise `BuildModelError` when
   `station_rings` is present but incomplete, the same way masks are handled.
4. **LOW (provenance): the masks are read from the RAW package zip, not from the working set.**
   `build_model.py:819-823`, `:1376`. The working-set input digests list only images. Masks are covered
   indirectly by the package/source digest, and `object_masks` is recorded only as a fixed string. Follow-up,
   for when masks start coming from Mask Correction: record a mask digest per image, or a mask-set digest.
   The zip is also reopened once per image, which is a minor cost.
5. **LOW (diagnostics): an unreadable package gets the station-specific message even if it is not a station
   package.** `station_build.py:94-111`. If the zip cannot be opened or `manifest.json` is missing, the error
   is `station_record_invalid` before the capture mode is known. A corrupt iPhone package would then show "The
   capture-station record in this scan cannot be read". Inbox validation makes this unlikely. Follow-up: give
   open/manifest failures their own code or message.
6. **LOW (text):**
   - The `station_build.py:17` docstring says "the use of masks in feature extraction come[s] in a later
     slice", but this slice already does that (`--ImageReader.mask_path`).
   - The Turkish masks refusal reads awkwardly with its detail: "({detail} fotoğrafta yok)" becomes
     "(2 of 13 photos fotoğrafta yok)". The `detail` strings are English and not translated.
   - `_device_name` would return "Canon " with a trailing space if the model were empty. The schema makes this
     unlikely.
7. **INFO:** `station_run_incomplete` can only come from `run_log` `shot_failed`/`shot_skipped` entries or
   from packages not made by the writer. `write_station_package` already refuses runs with missing shots
   (`station_package.py:225`), and no producer writes those events yet (PL-0532, as the doc says). The
   partial-accept flow is therefore exercised only with injected log entries.

## Tests I ran (venv `.venv`, `QT_QPA_PLATFORM=offscreen`, `PYTHONPATH=core/src;apps/windows-studio/src;tests/core`, `-p no:cacheprovider`, basetemp `.claude/scratch/rv530`, deleted afterwards)

- `tests/core/test_station_build.py tests/studio/test_build_station.py tests/core/test_station_package.py`: 26 passed.
- `tests/studio/test_build_model.py tests/studio/test_capture_inbox.py tests/core/test_station_package.py tests/core/test_station_recipe.py tests/core/test_station_formats.py`: 71 passed.
- Full `tests/studio`: 765 passed, 3 skipped in 1296.89s, exit 0 (`-p no:warnings`).
- Ad-hoc checks (not committed): `fast_match_pairs(13)` and `station_fast_pairs` are identical with 78 pairs (F1). Partial last ring with no top-down shot: 208 cross-ring pairs (F2).

Not verified: real COLMAP with masks (fake engines only), a real camera or rig, and GitHub Actions for this
commit.

## Builder response (CLAUDE, after V01)

- F1 fixed: the Studio plan test uses the 81-shot owner recipe and asserts pairs only the station list has ((0, 31) ring-above stop wrap, (66, 80) top-down), plus a count different from the guessed rings of 16.
- F2 fixed: the top-down shot comes from the record's `top_down` flag (`top_down_ring`), not from a photo count; test for a short last ring.
- F3 fixed: a station photo with no ring stops the build (`BuildModelError`), never falls back; an unreadable or mismatched ring list also stops it.
- F4 fixed in part: `station_masks_sha256` (digest over the manifest's mask path + SHA-256 pairs) is recorded; the package zip is opened once per extraction. Masks still do not enter the working set (later slice).
- F5 fixed: a package whose manifest cannot be read is not called a station package (`None`).
- F6 fixed: module docstring; mask refusal detail is `n/m` with "photos have none" / "fotoğrafın maskesi yok"; `_device_name` strips.
- F7: stays open with PL-0532 (the run writes failed/skipped shots to its log).
