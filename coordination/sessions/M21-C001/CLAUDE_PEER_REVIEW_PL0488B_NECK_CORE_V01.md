# CLAUDE_PEER_REVIEW PL-0488 (b) neck finish core, V01

Reviewer: Claude Code independent peer reviewer (not the builder; not a CHATGPT_AUDIT or CODEX_PEER_REVIEW)
PR: Sekiph82/PackLab#170, branch pl0488b-neck-finish-core, head 3fbbb2006fce7af653886d31a48252f24674af33
Files: core/src/packlab_core/neck_finish_match.py (+173), tests/core/test_neck_finish_match.py (+81)
Date: 2026-12-06

## Verdict: FAIL (CHANGES_REQUIRED)

The envelope uses every profile point below 0.75 x body radius as "neck". The fitted Design Model
has one control point per scan band (design_profile_fit.py), so it is dense. On a dense profile
the support ring and a conical shoulder fall inside that run. On realistic bottles T and H come out
wrong, and the result can be a confident "matched" to the wrong finish. The 5-point test bottle,
with a 1 mm step shoulder and no support ring, hides this.

## Evidence the reviewer ran
- PR tests from `git archive` of the head into .claude/scratch/rev170/full, with an isolated pytest.ini
  (the Desktop editable install otherwise shadows packlab_core): 12 passed.
- Probe, dense 0.5 mm profile: body r35 to 155 mm, support ring r16.5 155-157, neck crest r14 to 175.
  neck_envelope -> T=33.0 (ring, not crest 28), H=20.26. Catalogue {Finish 28: 28/18, Finish 33: 33/20}
  -> status "matched", Finish 33 score 0.18. **False confident match.**
- Probe, conical shoulder r35->r14 over 115-155 mm, plus the ring: T=52.15, H=43.3 (true about 28 / 18) -> no_match.
- CI on the PR at review time: signing scan pass; Locked Python quality PENDING (NOT_VERIFIED).

## Findings

1. HIGH - core/src/packlab_core/neck_finish_match.py:87
   `crest = max(r for _a, r in ordered[index:])` includes the support ring/transfer bead and every
   shoulder sample with r <= 0.75 x body. So T becomes the ring diameter (33 vs 28) or nearly
   1.5 x body on a conical shoulder (52 vs 28). This gives wrong identification (see the probe).
   The docstring (lines 5-7) says "about the thread crest T". Fix: find where the neck starts (the first
   upward radius jump/knee going down from the top, or the support-ring top). Take T from the
   run above that point only. The existing design_profile_zones neck/shoulder boundary could be
   reused for this.
2. HIGH - core/src/packlab_core/neck_finish_match.py:79-86
   H is measured down to the 0.75 x body crossing on the shoulder, not to the support ring or shoulder start.
   With any conical shoulder, H is overestimated by most of the shoulder height (43 vs 18 in the probe).
   The fixed tolerance is 1.5 mm, so genuine finishes come out no_match, or a taller catalogue
   finish wins. The docstring "down to where the neck widens" is not what the code does.
3. MEDIUM - tests/core/test_neck_finish_match.py:18
   BOTTLE has 5 points, a 1 mm step shoulder and no support ring. That is the only geometry under
   which findings 1-2 do not show, so the envelope test does not prove the behaviour on a fitted
   profile. Needed: a dense sampled profile with a conical shoulder and a support ring, asserting T = crest and
   H = top-to-ring. Also a negative test where the ring diameter matches a catalogue entry.
4. MEDIUM - core/src/packlab_core/neck_finish_match.py:65-67,104
   The input is bare (axial, radius) tuples and the record hard-codes "scale_state": "METRIC_UNVERIFIED".
   DesignProfile also allows ScaleState.RELATIVE (coordinate_unit "reconstruction_units"). A
   RELATIVE profile would be matched against mm and still labelled METRIC_UNVERIFIED. Accept the
   DesignProfile (or a scale_state) and refuse RELATIVE with a typed code, or ensure the Studio slice does it. As written
   the label is not tied to the input.
5. MEDIUM - core/src/packlab_core/neck_finish_match.py:72-78
   "Cap still on" is only refused when the cap is wider than 0.75 x body. A typical closure on a wider bottle
   (cap Ø30 on body Ø70) passes as a neck, so T and H come from the cap. The refusal message suggests cap-on is
   detected, but it is not in general. Document the limit, or require a caller-asserted "body without closure"
   part type.
6. LOW - core/src/packlab_core/neck_finish_match.py:83-84
   `no_body` cannot be reached. index==0 means every point <= 0.75 x max radius, which only happens if body <= 0, and that case
   is already refused at line 72. The r0 == r1 branch on line 86 also cannot be reached (r0 > limit >= r1). Neither is tested.
7. LOW - core/src/packlab_core/neck_finish_match.py:67-68
   Malformed points give an untyped ValueError: a non-numeric string, or a 3-tuple. Negative radii are accepted
   (probe: T = -30 mm). NeckEnvelope (line 35) is unvalidated, so match_neck_finish accepts a NaN or negative
   envelope. These are not typed refusals.
8. LOW - core/src/packlab_core/neck_finish_match.py:126-128
   The seal is deterministic (verified) and fixed fields override caller context (status and record_sha256
   cannot be forged via **context; verified). But json.dumps allows NaN/Infinity in the context (accepted in
   the probe), giving non-standard JSON. There is no verify helper. The test (test line 44) only checks length == 64 and does not
   check determinism or that the seal changes when the content changes.
9. LOW - core/src/packlab_core/neck_finish_match.py:21
   NECK_RATIO 0.75 is fixed. A 38 mm finish on a Ø50 body (19/25 = 0.76) is refused as no_narrow_neck. This is a safe
   refusal, but it should be documented or made a parameter.
10. LOW - tests: no test for `uncertainty_invalid`, an envelope from a cap left on, or a single-entry catalogue.
    The refusal at test line 67 exercises the same path as line 66.
11. INFO - core/src/packlab_core/neck_finish_match.py:147, docstring says "0-0.5" but the code uses `< 0.5`.

## Checks that pass
- No embedded thread standard data. The only GPI/PCO text is the docstring example at line 4, and the tests
  use invented "Finish A..E" values marked synthetic. No owner, supplier or private data.
- The record states OWNER_ENTERED, standard_table_embedded False, DERIVED_FROM_FITTED_DESIGN_MODEL and
  METRIC_UNVERIFIED (subject to finding 4). It names the closest finishes and does not claim a certified one.
- Tolerance math: tol = max(floor, 2 x sigma x value) per axis, score = max of the normalised deltas, fits <= 1.
  It is coherent. The matched/ambiguous/no_match logic is conservative: the runner-up must be at least 0.5 worse, and a
  non-fitting runner-up within the margin still makes the result ambiguous. Sorting on (score, name) is deterministic.
- Order independence of the input points is verified, and the interpolation of the crossing is correct.
- CatalogueFinish validation rejects bool, str, NaN and out-of-range values, and refuses an empty or non-string name.

## Required before PASS
Fix 1-2. Add the dense ring/conical-shoulder tests (3). Resolve the scale_state labelling (4) or
document it as the caller's duty with a test in the Studio slice. Get Locked Python quality green.
