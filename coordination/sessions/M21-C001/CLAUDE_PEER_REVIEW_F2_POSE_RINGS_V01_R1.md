# CLAUDE_PEER_REVIEW: PR #173, round V01-R1

- Reviewer: independent Claude Code reviewer subagent. These are my own findings.
- Head reviewed: a1af20e80193eb4146222b517e830a5bc6b06c0b ("Fast pose rings: record the ring source, fall back when the capture does not go round"). The delta checked is from ae5bfc56.
- Verdict: **PASS** for source and tests. CI is **NOT_VERIFIED**: only "Scan tracked repository for signing material" (pass) was listed for this head, and the "Locked Python quality" result was not available when I checked.

## Evidence I gathered myself
- I ran the tests from a fresh git archive at %USERPROFILE%/Desktop/PackLab/.claude/scratch/rev173r1, with an isolated pytest.ini, QT_QPA_PLATFORM=offscreen, and the module confirmed to load from the archive. tests/studio/test_build_*.py plus test_reconstruction_execution.py gave **59 passed** (57 before, plus the 2 new tests).
- Real packages, opened read-only: the rings are unchanged (19/16/16/16/16, 17/16/16/16/17 and 16/17/16/16/16). Every split still falls on a jump in camera height, all three packages resolve to "pose", and the pair counts are unchanged (1205, 1198, 1174). No upper-ring photo is left without a partner, and the widest cross-ring pair is 35 degrees, inside the new 60-degree cap.
- Packages without poses: `fast_match_pairs(n)` and `fast_match_pairs(n, None)` still equal origin/main for every n from 0 to 399.
- Turntable (80 photos at one azimuth), ARKit jitter of plus or minus 3 degrees, a 4.5-degree x 40 half arc, and two rings going in opposite directions now all resolve to "fixed". Each gives exactly the old pair list (1148 pairs for 80 photos instead of 3160).
- A package where one record has `sample: null` with status unavailable, and another record has no poseBinding, keeps the other 8 posed photos instead of dropping to `{}`.

## Disposition of the V01 findings
- M1 RESOLVED. The determinism string at build_model.py:157-163 now describes both modes and their constants. The matching stage stdout (lines 772-781 and 808), which goes into the run manifest, now names the actual source and ring sizes, for example "Fast pair list: N pairs, rings from the ARKit camera azimuths, 19/16/16/16/16 photos" or "fixed rings of 16 photos (no usable poses)". `test_build_model.py:326` iterates DETERMINISM generically, so nothing else breaks.
- M2 RESOLVED. `fast_ring_source` (lines 259-268) requires the net signed turn to be at least 270 degrees, and otherwise returns "fixed", which gives the old pairs. This is checked by a test and by my own probes.
- L1 RESOLVED. The record fields are now read with `.get` (lines 341-352) and `transform` must be a list. A record without a usable pose only leaves that photo out. Covered by the `drop=5` test and my probe.
- L2 OPEN (Low, accept). `turn = 360 - usual/2` (line 290) equals the old 348.75 degrees whenever the median step is 22.5 degrees, so a ring's last photo at 350 degrees with no retake still opens the next ring (my probe still splits at index 15). The new test, `test_without_retakes_the_rings_still_split_on_the_turn`, would also have passed on V01. The case is ambiguous anyway and the sequential overlap covers it. No action needed.
- L3 RESOLVED. Adjacent-ring partners are now capped at 60 degrees (ADJACENT_RING_MAX_DEG, line 316). The partial-last-ring case drops from 445 to 442 pairs, and real packages are unaffected.
- L4 MITIGATED. A capture in alternating directions has a net turn below 270 degrees, so it falls back to fixed rings, which is safe.
- T1 RESOLVED. `drop` is now used. The plan test compares the name-mapped pair lines in full. There are new tests for the turntable, the arc and a capture with no retakes.

## New observations (Info, non-blocking)
- No test asserts the "Fast pair list: ..." note in the matching stdout (line 808). It is provenance text only.
- `pair_note` is bound only when `fast` is set, and is only read under `if fast:` (line 807). This is correct.

## Not verified
- CI quality run on a1af20e8.
- An actual COLMAP Fast build on the owner packages with the new pair list. Registration and timing were not measured.
