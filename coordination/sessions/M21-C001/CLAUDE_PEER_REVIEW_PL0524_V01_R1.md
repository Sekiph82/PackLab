# CLAUDE_PEER_REVIEW PL-0524 V01-R1 (fix verification)

## Summary

- **Task:** PL-0524, closure thread profile and seal land (PR #122).
- **Reviewer:** independent Claude Code peer reviewer, not the author.
- **Prior review:** `CLAUDE_PEER_REVIEW_PL0524_V01.md` (CHANGES_REQUIRED), recorded at 6867ebbc.
- **Reviewed head:** c52ede731353444f6e26a3a30fc8b45fedd57e0f.
  - This is one fix commit on top of 6867ebbc.
  - It touches only `core/src/packlab_core/closure_thread_profile.py` and `tests/core/test_closure_thread_profile.py`.
- **Verdict: PASS.**
- PL-0524 stays `[ ]` until the coordinator records acceptance. This review does not edit `TASKS.md`.

## Evidence (reviewer-run, detached worktree at c52ede73)

### Test runs

- Closure thread test file alone: 31 passed.
- Focused set, 84 passed. It covered these test files:
  - closure thread profile
  - revolved design model
  - design model
  - screw cap exterior fit (PL-0262)
  - neck finish candidates
  - acceptance thresholds
  - design control point edits
- Run conditions: venv python, `PYTHONPATH=".;core/src;server/src;apps/windows-studio/src"`, `QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`, basetemp under `.claude/scratch/pl0524r1`.
- `ruff check core apps server tools tests`: all checks passed.
- `mypy --no-incremental core apps server tools`: no issues in 354 source files.

### Mutations that survived V01, re-run

All are now killed. Each mutation was restored with `git checkout`, and the tree was clean afterwards.

| Mutation | Result |
|---|---|
| M1: drop the unit refusal | killed (1 failed) |
| M2: neck count `!= 1` changed to `< 1` | killed |
| M4: sample one point instead of 17 | killed (2 failed) |
| M5: tooth base check made strict | killed |
| M6: drop the finish-height review code | killed |

### Reviewer mutations on the new logic

| Mutation | Result |
|---|---|
| N1: drop the `revolved_model_evidence_mismatch` refusal | killed |
| N3: interference not reported when the pitch also mismatches | killed |
| N4: drop the `seal_land_outside_finish` band check | killed |
| N5: `RELATIVE_TOLERANCE` set to 0 | killed |
| N2: stale check ignores `feature_zone_revision_id` | **survived** (see INFO-A) |

### Legitimate-model probes (reviewer script, not committed)

- **Normal revolved model:**
  - The attachment is accepted.
  - `closure_thread_stale_codes` returns `()`.
- **Unrelated later revision:** a screw-cap-style (PL-0262) parameter was added to an attached revolved model with `revise_design_model_revision`.
  - The stale check returns `()`.
  - Re-attaching is accepted, with review codes `('metric_unverified_until_measured',)`.
  - The PL-0262 flow builds its own cap model. It does not carry the control-points contract, so it cannot trigger the coherence refusal.
- **Real control-point edit:** the profile was edited through `edit_design_profile_control_point`.
  - The new evidence check prefers the control-points `profile_id` over the stale `fitted_profile_evidence`. As a result the edited revolved model is accepted and is not refused.
  - The stale check flags `closure_thread_neck_geometry_changed`.
  - Re-attaching samples the bulged neck (diameter 3.2) and clears the stale state.
  - The builder's test `test_neck_edit_after_attach_is_detected_and_neck_max_is_sampled_across_zone` covers this case, and I confirmed it by reading the test.
- **Fit codes:**
  - Pitch mismatch with interference gives `PITCH_MISMATCH` with codes `(closure_fit_pitch_mismatch, closure_fit_interference)`.
  - A crest clearance of 0 gives `CLEARANCE` with `closure_fit_line_to_line_contact`.
  - The nominal clearance case gives `CLEARANCE` with no codes.

## Disposition of V01 findings

| Finding | Status |
|---|---|
| MEDIUM-1 (untested guards) | **Resolved.** New refusal tests cover the RELATIVE unit, two NECK features, missing, malformed and outside-profile zones, and evidence mismatch. There are also tests for a tapered neck, the finish-height review code and exact boundaries. Refusal tests build the patched models with `object.__setattr__`; this is test-only and acceptable. |
| LOW-1 (tooth base equality) | Resolved: a sharp V thread is now accepted (`closure_thread_profile.py:107-110`). |
| LOW-2 (floating-point bounds) | Resolved with `_exceeds`, a 1e-9 relative tolerance on closed bounds (`:364-365`). |
| LOW-3 (mismatch hides interference) | Resolved: `ClosureFitCheck.codes` reports every problem (`:199-221`). |
| LOW-4 (line-to-line contact) | Resolved: the `closure_fit_line_to_line_contact` code was added. |
| LOW-5 (traceability) | Resolved: `profile_id`, `feature_zone_revision_id`, `computed_on_revision_id` and `neck_zone_axial` are recorded. There is an evidence-coherence refusal (`:277-293`) and `closure_thread_stale_codes()` (`:224-236`). |
| INFO-1 (seal band) | Resolved: `seal_land_outside_finish` (`:121-124`). |
| INFO-2 (malformed zone) | Resolved: `revolved_model_neck_zone_malformed` (`:273-276`). |

## New observations (non-blocking)

- **INFO-A:** `closure_thread_stale_codes` compares `feature_zone_revision_id` (`:231-233`), but no test changes the zone revision alone, so mutation N2 survives. This comparison is a fail-safe extra, and the `profile_id` leg is tested.
- **INFO-B:** re-attaching after a neck edit stores `closure_thread_neck_geometry_changed` in the new record's `review_codes`, even though that record was computed on the current geometry. This documents that the replaced record was stale, and the builder's test asserts it as intended. The live `closure_thread_stale_codes` correctly returns `()` afterwards.

## Remaining limits

- All values are nominal `mm_unverified`. There is no tolerance stack, no flank or axial fit, no seal-performance claim and no physical validation.
- There is no Studio UI and no mesh or STEP output.
- The CI result for head c52ede73 was not inspected in this round: NOT_VERIFIED.
- Mutation testing was manual: 10 probes in this round.
