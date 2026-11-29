# CLAUDE_PEER_REVIEW - photo-coloured surface of a combined part (PR #55)

Recorded by the main session from the independent reviewer's hand-back reports (the
reviewer agent cannot write files itself). Reviewer: packlab-reviewer, separate from the
author (main session). Reviewed: the working tree later committed as `ea6e2f42`.

## V01 - CHANGES_REQUIRED

- HIGH H1: `read_photo` followed the JPEG EXIF orientation tag while the COLMAP camera
  refers to the stored pixel grid; an orientation-tagged original would have been sampled
  with swapped axes, silently (reviewer reproduced it with a synthetic Orientation=6 JPEG).
- MEDIUM M1: the photo file had no stat/digest in the record; `part_states` only checked
  that it exists.
- MEDIUM M2: tests asserted flat colours only; image y axis, a rotated surface matrix and
  the pinhole fallback scaling were not pinned.
- LOW L1: header spacing `1e300` raised OverflowError in a frame; L2: inherited dataclass
  `__eq__`/`__hash__` raised on array fields; L3: resolution figures in the docstring had
  no source; L4: `photo_unavailable` could store local paths; L5: lens models read from
  `colmap/sparse/0` even if the dense stage used another sparse model; L6: about 0.6-0.7 GB
  peak in the job thread at 4M samples.

Verified correct in V01 (reviewer probes, synthetic data): COLMAP binary parsing and the
five lens models; pixel-centre conversions; direction of the alignment matrix; `_toward`
under rotation, scale and reflection (max colour error 0.5 level); rank logic; bilinear
bounds; the viewer's eye position (0 mismatches over 300 random cameras); truncated and
oversized PLY files; per-frame cost at 4M samples (18-125 ms at 900x700); Measure & Design,
placement, interior merge and promotion never read the photo file; path validation; a
photo failure never fails a combine; stale-photo cleanup cannot touch another part.

## V02 - PASS_WITH_FOLLOWUPS

H1, M1, M2 (pinhole path), L1, L2, L3, L4 fixed and re-probed by the reviewer; L5
documented, behaviour unchanged. 22 new tests passed in the reviewer's own run.

Follow-ups to carry (not blocking):

1. Use the sparse model the build actually undistorted instead of `sparse/0`.
2. Peak memory in the job thread at 4M samples (float32 / chunked sampling).
3. `SceneModel.bounds()` walks a surface geometry row by row (not reached from Model
   Viewer today).
4. `photo_sha256` if stronger tamper evidence than size + mtime is wanted.
5. Tests still missing: real depth occlusion inside the combine test, rank-1 fill when the
   rank-0 view is occluded, an open or cropped mesh, the OPENCV source path with real
   distortion against an analytic reference.
6. The pinhole fallback omits the half-pixel conversion (zero at full-resolution depth maps).

Tester (packlab-tester) on `ea6e2f42`: ruff and mypy clean, 176 focused tests passed.
CI on PR #55: Locked Python quality SUCCESS, signing-material scan SUCCESS.

Main-session observation on the owner's real Assembled pair (in memory, METRIC_UNVERIFIED,
no caliper truth, not a reviewer result): 3,591,174 samples at 0.09 mm from 156
full-resolution photos in 24-29 s; label print readable in the rendered views.

Not verified by anyone at the time of this record: the real OwnerDev app on the owner's
project (done by the main session after deployment, with screenshots).
