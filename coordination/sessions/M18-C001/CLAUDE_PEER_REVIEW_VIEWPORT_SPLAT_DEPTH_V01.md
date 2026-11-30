# Viewer: wide splats are depth-tested per pixel (PR #68) - peer review V01

Date: 2026-11-30. Implementer: Claude Code main session. Reviewer: packlab-reviewer subagent
(separate, read-only, synthetic probes). Status: CLAUDE_PEER_AUDITED_PASS (verdict PASS, two
LOW notes).

## Problem
At fit zoom the cap's light ring of the Assembled photo surface looked like a dotted line and
the body was speckled. An earlier guess in this session (rim geometry) was wrong.

## Cause (measured through the real viewer code on the owner's part, in memory)
`viewport._splat_points` draws points far-to-near as square splats, one numpy pass per pixel
offset. Inside a pass the nearest point wins, but a farther point's later pass overwrote the
pixel a nearer point drew in an earlier pass. At fit zoom 12 % of the samples are drawn with
2-px splats, so whatever lay behind the surface came through as speckle. Evidence: all samples
with 1-px splats (one pass) gave a solid ring; a larger splat changed nothing.

## Change (5e124d78, merge fd6c384c)
For splats wider than 1 px every pixel keeps the depth it was drawn at; a point writes only
where it is not farther. 1-px splats are unchanged (byte-identical per the reviewer's probe).

## Evidence
- New test fails on origin/main's function (3x3 block red) and passes on the fix; tests/studio
  612 passed / 3 skipped; ruff, mypy clean; CI green before merge.
- Reviewer: 0 mismatching pixels against a brute-force per-pixel z-buffer (splat 2 and 3);
  red pixels inside a tiled near grid 20880 -> 0; cost +10-22 % render time (120k points
  0.077 -> 0.089 s; 1.5M 1.43 -> 1.75 s), `drawn` buffer about 3 MB.
- Main session, owner part at fit zoom: 30-41 ms -> 44-47 ms per frame (offscreen).
- Real app (OwnerDev fd6c384c): Model Viewer at fit zoom shows the ring as an even light band.

## Not done / notes
- Occluder (`limit`) path reviewed by reading only; no test for splat 2 or with a mesh occluder.
- The Model Viewer reported "loaded in 21.7 s" on this start (10.4-10.7 s on earlier cold
  starts today); not investigated, another agent was running test suites at the time.
