# CLAUDE_PEER_REVIEW PL-0488 (b) neck finish core, V01-R3 (re-review)

Reviewer: Claude Code independent peer reviewer (not the builder; not a CHATGPT_AUDIT or CODEX_PEER_REVIEW)
PR: Sekiph82/PackLab#170, branch pl0488b-neck-finish-core, head 54e30af7
("find the neck end by searching up from the step, not down from the top")
Previous: V01 3fbbb200 FAIL; R1 9b1f8bed PASS_WITH_FINDINGS; R2 d37a6392 FAIL
Date: 2026-12-06

## Verdict: PASS (core slice; LOW notes only)
CI Locked Python quality at 54e30af7: NOT_VERIFIED (only the signing-material scan was listed, and it was pending at
review time). The coordinator must confirm it is green before merging.

## Diff reviewed (d37a6392..54e30af7)
core/src/packlab_core/neck_finish_match.py:141-152. `below` now starts at the step sample `index` and walks up while the
next sample is above `edge`. This guarantees r0 > edge >= r1, so the `# r0 > edge >= r1` comment now holds. A typed
`no_narrow_neck` refusal covers the case where the walk reaches the top. That guard should be unreachable, because the neck
median <= crest < edge means a sample at or below the edge exists above the step, but it is a sound backstop.
Tests add a top-bead test (2 cases) and a 100-seed `random` noise test at sigma 0.15 (H within 0.8 mm).

## Evidence the reviewer ran
- Head archived with `git archive` into .claude/scratch/rev170/full, isolated pytest.ini: 166 passed.
- probe6.py (all earlier cases): no regression. Ring with a ring-sized entry gives T 28.0, H 18.05, matched F28. Cone+ring
  matched. Lip drops 0.3-3.0 mm, the r12 lip and the 2 mm rounded lip all give H 18.05, matched. Taper, coarse, smooth cone
  and long cone all match. Cap on gives no_match. 38 on Ø50 is refused. String / RELATIVE / VERIFIED scale states are refused.
  **R2 crash cases: top 2 samples r14.5 -> H 18.05 matched; top 3 samples r15 -> H 18.05 matched (no ZeroDivisionError).**
- probe7.py: top bead of 1/2/3/4/6/8/12 samples at +0.5/+1.0/+2.0 mm gives H 18.05 matched in all 21 cases. A groove r13
  just above the ring gives H 18.18 matched.
  Noise sweep, 300 `random` seeds per cell (not matched / H range); no crashes or refusals in any cell:
  | sigma | ring profile           | cone profile             |
  | 0.05  | 0/300  H 18.02-18.07   | 0/300   H 18.23-18.68    |
  | 0.10  | 0/300  H 18.01-18.13   | 2/300   H 18.16-19.54    |
  | 0.15  | 0/300  H 18.02-18.19   | 51/300  H 18.20-20.23    |
  | 0.20  | 0/300  H 18.03-18.25   | 173/300 H 18.36-20.69    |
  | 0.25  | 1/300  H 3.39-18.32    | 219/300 H 3.39-21.13     |
  | 0.30  | 3/300  H 3.34-18.41    | 251/300 H 3.34-22.44     |
  probe6 sweep (100 seeds, ring): 0/100 not matched at 0.05, 0.10, 0.15 and 0.20.

## Status of R2 findings
1. MEDIUM ZeroDivisionError / top-down search - FIXED (:141-152); crash cases and 21 bead variants verified, with a test.
2. LOW noise cut-off from noisy top samples - FIXED. Ring H no longer collapses up to sigma 0.20 (0/300).
3. LOW seed shorter than SEED_MM - note only, unchanged; the 2 mm finish still gives H 2.02.
4. INFO NECK_RATIO fixed - unchanged, accepted.

## Remaining notes (non-blocking)
N1. LOW - core/src/packlab_core/neck_finish_match.py:131-132 (single-sample step test). At sigma >= 0.25 mm, 1-3 of 300 ring
    seeds stop early on one noisy neck sample (H about 3.4), so the result is no_match. Safe, and outside the noise a smoothed fit
    should have. A 2-consecutive-sample step test would remove it.
N2. LOW - core/src/packlab_core/neck_finish_match.py:140 (noise-widened edge on a cone). On a conical shoulder the edge
    moves down the cone by about 4 x sigma / slope, so H is overestimated: about +0.5 mm at sigma 0.05, up to +2.7 mm at 0.20.
    The cone fails to match in 17 % of seeds at 0.15 and 58 % at 0.20. This is a safe no_match (never a false match), but cone-shouldered
    bottles need a fit smoother than about 0.1 mm. Possible upgrade: fit a line to the cone samples and intersect it
    with the neck median. Worth recording as a known limit with the Studio slice.
N3. INFO - the `below + 1 == len(ordered)` refusal at :146-150 is a backstop the reviewer believes cannot be reached
    (see the reasoning above); it is untested. Acceptable.

## Checks that pass
- No embedded thread standard data (GPI/PCO only as a docstring example); synthetic test finishes; no owner, supplier or
  private data.
- OWNER_ENTERED, standard_table_embedded False, DERIVED_FROM_FITTED_DESIGN_MODEL, record METRIC_UNVERIFIED; only a
  ScaleState.METRIC_UNVERIFIED input is accepted.
- Ranking, tolerance, status logic, the seal and the NaN-context refusal are unchanged and correct.
- Typed refusals: profile_invalid, no_narrow_neck, scale_not_metric, catalogue_empty, catalogue_entry_invalid,
  uncertainty_invalid, record_invalid.
