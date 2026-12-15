# CLAUDE_PEER_REVIEW - PL-0530 follow-up (station masks in OpenMVS) + edelkrone SDK lock - V01

Reviewer: independent Claude Code source reviewer (not the builder, not a CHATGPT_AUDIT / CODEX_PEER_REVIEW).
Scope: `git diff origin/main...HEAD`, branch `pl0530-openmvs-masks`, one commit `961e7d6f`
(base `c789753e`). Date 2026-12-16.

## Verdict: PASS_WITH_FOLLOWUPS

The warp reproduces COLMAP 4.2.1 `image_undistorter` geometry (verified against the real binary),
the OpenMVS 2.4.0 mask contract is right (verified with the real DensifyPointCloud), and every
lock pin matches PyPI (hash, size, licence, dependency closure). No blocking defect. Follow-ups
below are robustness/provenance items.

## Evidence I produced (my own, not the builder's)

- Focused tests (command from the brief, worktree): `33 passed in 11.22s`
  (test_station_masks, test_build_station, test_edelkrone_sdk_lock, test_build_fast_preset); basetemp deleted.
- COLMAP parity, real `colmap.exe` 4.2.1 (bd1fcf6), mask used as the photo, text model -> BIN,
  `undistort_masks` vs COLMAP output thresholded at 128:
  - OPENCV f=1000, k1=-0.18, 1200x800, max 900 -> 900x572: 76 / 514,800 differ, 0 off the 1-px edge (without the +0.5 shift: 277).
  - OPENCV fx=1050 fy=980 cx=623.7 cy=388.2 k1=-0.21 k2=0.07 p1=0.0015 p2=-0.0012 (all params, asymmetric), max 900 -> 900x580: 95 / 522,000, 0 off-edge (no +0.5: 225).
  - same, max -1 -> 1285x828 (output larger than input): 195 / 1,063,980, 0 off-edge (no +0.5: 294).
  - PINHOLE, max 2000: 0 differ. SIMPLE_PINHOLE, max 1000 -> 1000x667: 145 / 667,000, 0 off-edge.
  - Two images sharing camera 1: `dense/sparse/cameras.bin` still has one PINHOLE camera (single_camera assumption holds).
  This confirms model ids (0/1/4), OPENCV parameter order, the +0.5 pixel-centre convention (the
  shifted variant is consistently worse) and that the new camera from `dense/sparse/cameras.bin`
  carries the max_image_size scaling and new size.
- OpenMVS 2.4.0 (built 2026-01-20), real tiny scene (3 views, 200 tracked points, COLMAP-undistorted, InterfaceCOLMAP `--image-folder ../dense/images`):
  - `--mask-path <abs>/masks --ignore-mask-label 0` -> exit 0, `231,664 depths`; unmasked -> `1,275,711 depths`
    (object disc is about 18-20 % of the frame, so pixels == 0 are ignored, 8-bit grayscale `.mask.png` is read).
  - wrong folder -> exit 1, `error: Mask image <folder>/0001_x.mask.png not found` (file name is `<folder>/<image stem>.mask.png`; no trailing slash needed).
  - relative `--mask-path masks` from the mvs cwd -> works.
- PyPI JSON (network first hop 192.168.1.1, not cellular): all 12 pins match name, version,
  SHA-256 and byte size of the cited file; licence_expression MIT for edelkrone, bleak, winrt-runtime
  and all 8 projections, PSF-2.0 for typing-extensions; none yanked; each is the latest release.
  Closure for win32/CPython 3.12 is complete: bleak 3.1.0 win32 Requires-Dist = winrt-runtime + the 8
  projections (typing-extensions only <3.12); winrt-runtime 4.2.1 needs typing_extensions>=4.13
  (4.16.0 pinned); projections need winrt-runtime<5,>=4.0/4.1 and each other (all pinned); only
  `[all]` extras pull more. edelkrone 0.1.6 needs only bleak>=0.22 (vision extras not used).
  The owner-local wheel hashes to the pinned c496d70d...f2fa. Its bleak usage (BleakClient,
  BleakScanner.find_device_by_filter, client.services, start_notify, write_gatt_char,
  AdvertisementData.rssi) is the current bleak API; real-unit pairing remains unverified (as the lock says).
- No private data in the lock, register row or plan text (no paths, serials, supplier contacts).

## Findings

1. LOW - provenance overclaims on the fallback. `apps/windows-studio/src/packlab_studio/build_model.py:1442`
   records `object_masks = STATION_MASKS` ("undistorted alike for OpenMVS DensifyPointCloud --mask-path ...",
   line ~543) before the build runs; when the warp fails (`:1169`) densify runs unmasked and the only
   trace is a note in the conversion-stage stdout. The run's configuration then states something
   that did not happen. Fix: either refuse (consistent with `station_masks_required`, since the
   station already demands a mask per photo) or record the outcome (e.g. `facts["openmvs_masks"]`
   used/not-used + reason) in the build result/manifest. In practice the fallback is nearly
   unreachable (features always uses OPENCV + single_camera; every photo must have a mask), so
   refusing costs little.
2. LOW - the fallback is not reached for some failures. `core/src/packlab_core/station_masks.py:232`
   `cv2.imdecode(np.fromfile(...))` raises `cv2.error` (verified: empty buffer -> cv2.error, an
   `Exception`, not `OSError`) for a zero-byte mask; `read_image` (`:62-64`) guards `data.size`, this
   path does not. `build_model.py:1169` catches only `(OSError, StationMaskError)`, so the stage
   fails via the orchestrator's fail-closed boundary instead of the documented fallback. Fail-closed
   is safe, but behaviour differs from the plan text; guard `data.size` and wrap cv2 errors.
3. LOW - no size check of the source mask against the distorted camera. `station_masks.py:217`
   discards `_width, _height`; a mask whose size differs from the photo (the HEIC path skips
   `_same_size`, `build_model.py:923`) is remapped with wrong geometry without error. Add
   `mask.shape == (_height, _width)` -> StationMaskError.
4. LOW - tests do not pin the geometry. `tests/core/test_station_masks.py:130-162`: the identity case
   passes with or without the +0.5 shift (it cancels), and the barrel case asserts only centre/corner
   labels and `count_nonzero(out) > truth/4` (`:162`), which also passes with swapped p1/p2, a wrong
   cx/cy order or no +0.5. The cameras.bin writer in the tests mirrors the reader's own `<iiQQ`
   layout (self-consistent, not independent). My real-COLMAP runs cover this, but CI does not:
   add a tiny golden fixture (COLMAP-written cameras.bin pair + expected mask, or an analytic
   check: project a known point with `cv2.projectPoints` and assert the mask edge lands within
   1 px). No test covers the fallback/refusal path in `conversion` (warp failure -> no
   `--mask-path` + note).
5. INFO - `tests/tools/test_edelkrone_sdk_lock.py:49` checks licences from the lock's own comments,
   so it is tautological for licence truth; the PyPI check above is the real evidence. Acceptable as
   a format guard.
6. INFO - `station_masks.py:173` reads camera_id as signed `i`; COLMAP writes `camera_t` = uint32.
   Harmless for id 1; `<IiQQ` would be exact.
7. INFO - `build_model.py:1167` passes an absolute `--mask-path`. With a non-ASCII absolute path
   OpenMVS 2.4.0 reported "Mask image ... not found" (exit 1) while the relative `masks` (cwd = mvs)
   works. Not a regression in practice: COLMAP 4.2.1 `image_undistorter` also failed on the same
   non-ASCII absolute path in my probe, and the pipeline already passes absolute paths to COLMAP.
   Passing `masks` relative matches the existing `../dense` convention and is a free hardening.
8. INFO - `station_masks.py:232` uses `IMREAD_GRAYSCALE` without `IMREAD_IGNORE_ORIENTATION`
   (read_image deliberately ignores orientation). PNG masks rarely carry orientation; align for
   consistency.

## Answers to the brief

1. Yes, geometry reproduces COLMAP 4.2.1 (ids, OPENCV order, +0.5, new camera and max_image_size), all
   residual differences on the 1-px edge from COLMAP's bilinear vs nearest.
2. Yes: `<folder>/<stem>.mask.png`, label 0 ignored, 8-bit grayscale accepted; missing masks make
   OpenMVS fail, and `undistort_masks` writes one per `dense/images` entry, which is the scene's image set.
   Fallback: acceptable but should be recorded or turned into a refusal (finding 1). Stale facts: no
   issue; `facts` is created fresh per build (`build_model.py:1520`), there is no stage resume in
   Studio, and `openmvs_mask_dir` is reset to None at every conversion run before being set.
   Leftover files in `mvs/masks` from a partial warp are harmless (flag stays None).
3. Lock correct and complete for win_amd64/cp312; licences consistent with PyPI; no private data.
4. Tests are meaningful as plan/format guards; geometric correctness is not pinned in CI (finding 4).

Scratch: `C:/Users/sekip/Desktop/PackLab/.claude/scratch/rv530m*` (removed after the review).

## Builder response (V01)
1. **Fixed.** A mask that cannot be warped now stops the build (`BuildModelError`, code `station_masks_required`, translated) instead of densifying unmasked, so the record's "undistorted alike" claim holds. Test: an emptied mask makes the conversion stage raise.
2. **Fixed.** A `cv2.error` from an empty or broken mask file now becomes `StationMaskError` ("the mask cannot be read").
3. **Fixed.** A mask that is not the source camera's size is refused ("the mask is not the size of its photo").
4. **Fixed.** New test `test_the_warp_follows_colmaps_camera_model_pixel_by_pixel`.
   - It is an independent, hand-written COLMAP mapping: output pixel centre at +0.5, then the new PINHOLE, then the OPENCV k1, k2, p1, p2 distortion formula, then source −0.5.
   - On a random 10-px-block mask with uneven fx/fy/cx/cy, every sampled pixel away from a block edge must match (more than 1000 checked).
   - A swapped p1/p2, a swapped cx/cy or a missing +0.5 would fail it.
   - Plus `test_a_mask_of_another_size_or_an_empty_file_is_refused`.
5. Accepted as a format guard.
6. **Fixed.** `<IiQQ`.
7. **Fixed.** `--mask-path masks` is now relative to the OpenMVS folder (DensifyPointCloud's working directory).
8. **Fixed.** Masks are read with `IMREAD_IGNORE_ORIENTATION`.
