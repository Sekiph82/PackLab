# Photo surface: base colour agreed by the scan's photos (PR #66) - peer review V01

Date: 2026-11-30. Implementer: Claude Code main session. Reviewer: packlab-reviewer subagent
(separate, read-only, synthetic probes; two passes). Status: CLAUDE_PEER_AUDITED_PASS
(both PASS_WITH_FOLLOWUPS; F1, F2, F3, F5 of the first pass fixed and re-verified).

## Problem (owner report, Assembled part of the owner's bottle)
The cap's light ring showed as scattered white dots and blotches instead of an even band.

## What was measured (owner data, in memory only; none of it is a physical measurement)
- Refuted: mat colour bleeding in from the upside-down scan (the top 6 mm is coloured 99 %
  from the upright scan; keeping each scan's photos off its support plane changed nothing).
- Refuted: mesh resolution (Poisson depth 9 and 10 gave the same triangles and picture).
- Refuted: isolated-sample noise (a neighbour-median despeckle changed 0.16 % of samples).
- Refuted: layered surface (5 % of 1 mm cells on the cap top hold more than one layer).
- Found: the photos that see one spot disagree. Brightness range between photos above
  80 of 255 on 90 % of cap-top spots, 61 % on the ring band, 42 % on the body label. One
  photo per 8 mm patch therefore blotches the glossy cap patch by patch.
- The ring is real, and so is its gap at the front (the flip-top), per the owner's photos.

## Change (b4badb49 + 05defb8b, merge a0b0923d)
`core/src/packlab_core/photo_surface.py`: `_votes`, `_group_median`, `_agreed_base`; METHOD
`..._agreed_base_v2`. For 4 overlapping grids of 4 mm cells, each photo of the sample's own
scan that faces the cell (cosine > 0.6) and whose depth map shows it gives its mean
difference from the chosen photo on the samples it shows; the cell shifts by the median of
those over >= 3 photos; the detail of the chosen photo is untouched.
Tried on the owner data and dropped: per-sample median (erased print), replacing far-off
cells by the per-sample median (damaged print), voters down to cosine 0.3 (washed the body).

## Evidence
- tests/core 2464 passed / 15 skipped, tests/studio 590 / 3; photo-surface file 22 tests,
  3 consecutive runs clean; ruff, mypy clean; CI green on 05defb8b before merge.
- Reviewer probes: F1 ramp 100..105..120 over 4 mm (was a 100-level step); F2 one-sided
  photos give zero shift; even median exact; identical photos are an exact no-op.
- Owner data, same merge: cap wall and ring band even, neck blotches gone, large glare
  patch on the cap top fainter; label print as sharp as before; body colour kept; 30-48 s.
- Real app (OwnerDev a0b0923d): Combine part re-run on Assembled (succeeded), Model Viewer
  shows the new file (3,591,232 points); white share top face 6.7 % -> 4.5 %, ring band
  18.5 % -> 21.9 %.

## Limits / follow-ups (not done)
- At fit zoom the ring is still a thin dotted line: rim geometry, not colour.
- Glare smaller than a cell and sheen shared by most photos stay; clipping reduces print
  contrast near black/white (F4); a photo with one sample in a cell counts as a voter.
- `_agreed_base` peaks at about 1.3 GB extra memory on 3.6 M samples (reviewer probe).
- Single-scan parts still have no photo surface.

# Remaining UI freezes (PR #65, PR #67; separate session "ui-freezes")
Written and independently reviewed in that session (packlab-reviewer, PASS with findings,
fixed there); CI green on each; merged f331b715 and 54a5dc74 by the main session after a
combined run of 65 threading tests on main. Real app (OwnerDev 54a5dc74): Labels page drawn
1 s after the click while the Design Model and its saved label loaded; Measure "Use selected
part" showed "reading ... the window stays usable" and then the model. That session's own
timings (not re-measured here): Labels open + 2 labels 20.8 s -> 0.15 s on the UI thread.
Still on the UI thread per that session: Promote, Apply dimensions, draft recovery.
