# CLAUDE_PEER_REVIEW - upright part display and cached mat-marker scale (PR #56)

Recorded by the main session from the independent reviewer's hand-back report (the
reviewer agent cannot write files itself). Reviewer: packlab-reviewer, separate from the
author (main session). Reviewed: the working tree later committed as `885a5f21`.

## V01 - PASS_WITH_FOLLOWUPS (no HIGH)

- MEDIUM 1: the scale cache key covered the cloud, the cameras, the loaded point count,
  the free-space method, the isolation method and the mat reference, but not the mat
  constants, the marker detector (OpenCV) or the estimator code; a later change there
  would keep serving the old scale until the manual version string is bumped.
- MEDIUM 2: a cached value was trusted for any positive finite scale; a negative
  uncertainty or an absurd scale in a hand-edited file would have been accepted.
- LOW 1: cache files of earlier clouds stay in the build folder (same as the mask cache).
- LOW 2: `_turned` on an empty array would raise (unreachable: loaders never return empty).
- LOW 3: any file opened from a folder named `derived/parts` is turned; the status note
  says so; the trailing "Units as stored in the file" is about units, not axes.

Verified correct by the reviewer: the turn is (x, y, z) -> (-x, z, y), the same as Measure
& Design and Labels, determinant +1 (no mirror), normals turned with the points; every
file kind written to `derived/parts` (cloud, mesh, photo surface, placed parts, body
interior) is in the Z-up mat frame; mixed scenes with a raw single scan had no meaningful
relative placement before either; the viewer cache stores the turned geometry (no double
turn), the fit box is computed from the shown geometry, no camera is persisted across
sessions; cached scale equals the computed one bit for bit and changes no record or
digest; a failed estimate is never cached; the write is atomic and a read-only folder is
harmless; the cache is never written into `derived/parts`. Reviewer's own runs: 46 tests
passed; `_upright` on 4M surface points 0.07 s.

## After the review (main session, NOT re-reviewed)

Second commit on the PR: MEDIUM 1 - the key now also holds the four mat constants and the
OpenCV version, and the version string carries a comment saying it must be bumped when the
estimator or isolation code changes (the code itself cannot be keyed). MEDIUM 2 - a cached
scale must be in (0, 1e6) and its uncertainty in [0, scale). Tests added for both, for
int/bool values in the cache and for a coloured part cloud keeping its colours when turned.
LOW 1-3 carried as follow-ups.

Tester (packlab-tester) on `885a5f21`: ruff and mypy clean, 97 focused tests passed; CI
Locked Python quality SUCCESS, signing-material scan SUCCESS. Main session on the second
commit: ruff and mypy clean, 35 tests (new file + project parts) passed.

Main-session timing on the owner's two real scans before the change (not a reviewer
result): mat-marker scale 61.2 s and 88.5 s per scan, on every combine.

Not verified by anyone at the time of this record: the real OwnerDev app (done by the main
session after deployment, with screenshots).
