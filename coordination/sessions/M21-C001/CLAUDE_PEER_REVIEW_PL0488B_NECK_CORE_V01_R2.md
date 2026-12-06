# CLAUDE_PEER_REVIEW PL-0488 (b) neck finish core, V01-R2 (re-review)

Reviewer: Claude Code independent peer reviewer (not the builder; not a CHATGPT_AUDIT or CODEX_PEER_REVIEW)
PR: Sekiph82/PackLab#170, branch pl0488b-neck-finish-core, head d37a6392
("ScaleState required (metric-unverified only), noise-aware step/edge, lip seed")
Previous: V01 at 3fbbb200 FAIL; R1 at 9b1f8bed PASS_WITH_FINDINGS
Date: 2026-12-06

## Verdict: FAIL (CHANGES_REQUIRED; one small fix)

R1 findings A-D are addressed. However, removing the `r0 != r1` guard introduced an untyped ZeroDivisionError
on a plausible profile. Part of the reason is that my own R1 INFO note wrongly said the guard could never be false;
this R2 corrects that. The fix is local and small.

## Evidence the reviewer ran
- Head archived with `git archive` into .claude/scratch/rev170/full, isolated pytest.ini: 64 passed (includes 40 seeded
  noise cases).
- probe6.py (probe2/3/4/5 cases combined and updated for `scale_state=ScaleState.METRIC_UNVERIFIED`):
  - ring Ø33 over Ø28 with a ring-sized catalogue entry: T 28.0, H 18.05, matched F28 (no regression).
    Cone + ring: T 28.0, H 18.05, matched.
  - lip drops 0.3 / 0.6 / 0.9 / 1.2 / 1.5 / 2.0 / 3.0 mm in the top 1 mm, a 0.5 mm r12 lip and a 2 mm rounded lip: all
    T 28.0, H 18.05, matched (C fixed).
  - taper, coarse 2 mm, smooth cone and 80 mm cone all match (H 18.12-18.95). A Ø30 closure left on gives no_match.
    38 on Ø50 gives no_narrow_neck.
  - scale: the string "metric-unverified", RELATIVE and METRIC_VERIFIED are all refused with scale_not_metric. The ScaleState
    enum is required (A fixed).
  - noise sweep over 100 `random` seeds: sigma 0.05 -> 0/100 not matched; 0.10 -> 2/100; 0.15 -> 2/100; 0.20 -> 2/100;
    0.30 -> 2/100. Minimum H in each sweep 0.97 mm (B largely fixed; see finding 2 for the residual).
  - **top 2 samples at r14.5 over the r14 neck -> ZeroDivisionError; top 3 samples at r15 (top bead) -> ZeroDivisionError.**
- `gh pr checks 170` (head d37a6392): signing-material scan pass; Locked Python quality not reported -> NOT_VERIFIED.

## Status of R1 findings
A. MEDIUM scale vocabulary / METRIC_VERIFIED / default - FIXED (neck_finish_match.py:97, :106-112: a keyword-only
   ScaleState with no default, `is not ScaleState.METRIC_UNVERIFIED` refused; the record hard-codes METRIC_UNVERIFIED, :164).
   Tests: RELATIVE and METRIC_VERIFIED refusals.
B. MEDIUM single-sample edge vs noise - LARGELY FIXED (MAD noise term in the step and the edge, :131-132, :140). Residual
   2 % from a different cause: finding 2.
C. LOW rounded lip - FIXED (SEED_MM 3 mm seed, :125-126; test test_a_rounded_lip_does_not_end_the_neck_at_the_top).
D. LOW missing tests - FIXED (noise x40 seeds, rounded lip, closure left on, ScaleState refusals).
V01 findings 1-11: no regression observed.

## Findings
1. MEDIUM - core/src/packlab_core/neck_finish_match.py:141-143
   `below` is searched from the top (`range(len(ordered) - 2, ...)`) and also covers the seed samples. If the top two or
   more samples are above `edge` (a top bead or land wider than the thread crest, or noise on the top samples),
   `below = len-2`. Then both r0 and r1 are greater than edge, and the comment's invariant "r0 > edge >= r1" is false.
   With r0 == r1 this raises an untyped ZeroDivisionError (reproduced); with r0 != r1 it extrapolates H to about the top sample.
   The R1 note that the guard was unreachable was the reviewer's error.
   Fix: search upward from the step sample instead:
   `j = index; while ordered[j + 1][1] > edge: j += 1`. That guarantees r0 > edge >= r1, because the neck median is
   <= crest < edge, so a sample at or below the edge exists above. Keep a typed refusal as a guard, and add a top-bead test.
2. LOW - same lines. The residual 2/100 noise failures (H 0.97) come from the same top-down search: a noisy top sample
   above the edge cuts H to the top. The upward search in finding 1 should remove this. Re-run the sweep with the
   `random` seeds as well; the numpy-seeded test (40 seeds) happens to pass.
3. LOW - core/src/packlab_core/neck_finish_match.py:125. When the neck is shorter than SEED_MM (probe: a 2 mm finish),
   the seed spans the step. Probe result: H 2.02, correct. With a sample spacing over 3 mm the seed is only the top
   sample. Not reproduced as a failure; note only.
4. INFO - NECK_RATIO is still fixed (V01-9, accepted as a safe refusal).

## Checks that pass
- No embedded thread standard data (GPI/PCO only in the docstring example). Synthetic test finishes. No owner, supplier or
  private data.
- OWNER_ENTERED, standard_table_embedded False, DERIVED_FROM_FITTED_DESIGN_MODEL, METRIC_UNVERIFIED.
- Ranking, tolerance and status logic unchanged and correct. The seal and the NaN-context refusal are unchanged.
- New dependency in the test only: numpy (already imported by existing core tests, e.g. tests/core/test_interior_merge.py).

## Required before PASS
Fix finding 1 (with a top-bead or flared-top test that expects a correct H or a typed refusal). Re-run the noise sweep.
Get Locked Python quality green.
