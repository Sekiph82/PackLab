# CLAUDE_PEER_REVIEW PL-0524 V01

- Task: PL-0524, closure thread profile and seal land on the revolved Design Model (PR #122)
- Reviewer: independent Claude Code peer reviewer (not the author)
- Branch: feat/pl-0524-closure-thread
- Base: 906f261a
- Reviewed head: dcf3af2a522774f51f331f334f44a244bad59b2d
- Verdict: **CHANGES_REQUIRED** (code logic is correct; claimed guards are untested)
- PL-0524 stays `[ ]`.

## Scope reviewed

- `core/src/packlab_core/closure_thread_profile.py` (new, 335 lines)
- `tests/core/test_closure_thread_profile.py` (new, 18 tests)
- Compared with `revolved_design_model.py`, `design_model.py` (`revise_design_model_revision`, the unit and scale invariants), `screw_cap_exterior_fit.py` (the PL-0262 pattern) and `acceptance_thresholds.py` (the T/E/I/H names `neck_finish_thread_diameter_t` / `_root_diameter_e` / `_bore_diameter_i` / `_height_h`, which are consistent).
- The diff adds 2 new files only. No existing source changed. There is no Studio entry and no mesh or STEP output.

## Evidence (reviewer-run, detached worktree at the head)

- Focused tests: `test_closure_thread_profile`, `test_revolved_design_model`, `test_design_model`, `test_screw_cap_exterior_fit`, `test_neck_finish_candidates` and `test_acceptance_thresholds`. Result: 67 passed. Run with the venv python, `PYTHONPATH=".;core/src;server/src;apps/windows-studio/src"`, `QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider` and a basetemp under `.claude/scratch/pl0524r`.
- `ruff check core apps server tools tests`: All checks passed.
- `mypy --no-incremental core apps server tools`: no issues in 354 source files.
- CI on PR #122 at the time of review:
  - "Scan tracked repository for signing material": SUCCESS.
  - "Locked Python quality": still pending, so **NOT_VERIFIED** by this reviewer.

### Boundary probes (reviewer script, not committed)

**Rejected inputs:**
- inf, NaN, negative values and bool used as a dimension (for example `turns=True`).
- `starts=2.0` and `starts=True`.
- T==E and I==E.
- flank angle of 0 or 180 degrees.
- `owner_measured` passed as a set rather than a frozenset, or containing `starts`.
- A cap given a bool dimension.

**Accepted inputs:**
- `starts=2` when S + turns·pitch·starts <= H.
- An exact-length thread with S + turns·pitch == H.
- Seal diameter == I and seal diameter == T.

**Lineage:**
- The original revision is unchanged: its `as_dict()` is equal before and after, and it has no closure parameter.
- The new revision's `previous_revision_id` is the original revision id, and the result is deterministic (same revision id).
- Re-attaching onto the new revision keeps one parameter and the same features, and the parameter is byte-equal, so it is idempotent.
- The new revision has `metric-unverified` / `mm_unverified`, `mold_use_authorized=False` and `DEFERRED_OWNER_VALIDATION`.

**Guards that work but have no test:**
- A RELATIVE-scale model swapped into the revolved model is refused with `closure_thread_requires_metric_unverified_model`.
- A model with 2 NECK features is refused with `revolved_model_neck_zone_required`.

**Fit boundaries:**
- crest == 0 gives CLEARANCE.
- root == 0 gives CLEARANCE.
- engagement == 0 gives NO_ENGAGEMENT.
- A pitch off by exactly 2% (0.306 vs 0.3) gives PITCH_MISMATCH, because of floating point.
- Pitch mismatch combined with crest interference gives PITCH_MISMATCH.

### Mutation probes (each restored with `git checkout`; the tree was clean afterwards)

| # | Mutation | Result |
|---|---|---|
| M1 | Drop the `coordinate_unit != "mm_unverified"` refusal (line 208) | **survived** (18 passed) |
| M2 | Change `len(necks) != 1` to `< 1` (line 211) | **survived** |
| M3 | Drop the `root < 0` interference (line 182) | killed |
| M4 | Sample the neck only at its start point instead of 17 points (lines 234-237) | **survived** |
| M5 | Tooth base `>=` changed to `>` (line 102) | **survived** |
| M6 | Drop the `finish_height_exceeds_fitted_neck_zone` review code (line 246) | **survived** |
| M7 | `PITCH_MATCH_TOLERANCE` 0.02 changed to 0.5 (line 32) | killed |
| M8 | Seal land bound changed from (T-I)/2 to (T-I) (line 106) | killed |

## Findings

### MEDIUM-1: claimed safety guards are not tested (tests/core/test_closure_thread_profile.py)

The builder claims these behaviours, but no test covers them. Mutations M1, M2, M4, M5 and M6 survive.

- The metric-authority refusal of non-`mm_unverified` models (closure_thread_profile.py:208-209).
- The exactly-one-NECK rule (closure_thread_profile.py:210-212).
- The missing-boundary and `neck_zone_outside_profile` paths (closure_thread_profile.py:230-239).
- The 17-point neck sampling. The fixture neck is constant, so sampling only its start point gives the same 2.8.
- The tooth-base boundary (closure_thread_profile.py:102).
- The `finish_height_exceeds_fitted_neck_zone` review code (closure_thread_profile.py:245-246).

The unit refusal protects the scale and unit authority, so it needs a negative test. The probe script above shows that a RELATIVE model can be reached with `replace(revolved, model=relative_model)`.

**Required:**
- Add negative tests for the RELATIVE or reconstruction_units model and for the two-NECK model.
- Add a non-constant neck case, or assert the sampled maximum on a tapered neck.
- Add a tooth-base equality case.
- Add an H-exceeds-zone review-code case.

### LOW-1: tooth-base rule is stricter than the claim (closure_thread_profile.py:102)

The claim is "tooth base <= pitch", but the code rejects equality with `>= self.pitch`. Equality is a sharp-V thread with zero root land, which is a legitimate fundamental profile. Either accept equality or correct the claim and the docs.

### LOW-2: floating-point boundaries (closure_thread_profile.py:106, :180)

- With T=2.8 and I=2.0, `seal_land_width=0.4` (exactly (T-I)/2) is rejected because 2.8-2.0 = 0.7999999999999998.
- A pitch exactly 2% off is classified PITCH_MISMATCH.

Neither is dangerous because both fail closed, but the documented closed bounds do not hold at the exact value. Consider a small relative epsilon, or document the bounds as approximate.

### LOW-3: PITCH_MISMATCH hides INTERFERENCE (closure_thread_profile.py:180-183)

The status is a single value, so a cap that both mismatches the pitch and interferes radially reports only `closure_fit_pitch_mismatch` in `review_codes`. The negative crest and root numbers are still recorded in `fit_check`. Consider also adding an interference review code.

### LOW-4: line-to-line contact is classified CLEARANCE (closure_thread_profile.py:182)

`crest == 0` or `root == 0` is classified CLEARANCE. These are nominal values with no tolerance stack. Acceptable if documented, but zero nominal clearance arguably deserves a review code.

### LOW-5: traceability of the neck measurement (closure_thread_profile.py:256-279)

- The closure parameter records `neck_feature_id` and `neck_profile_max_diameter`, but not `revolved.profile.profile_id`, `feature_zone_revision_id` or the source revision id it was computed against.
- `RevolvedDesignModel` has no coherence validation, so a model swapped against a different profile is accepted silently. The test itself does `replace(revolved, model=...)`.
- A later `revise_design_model_revision` that edits the neck will carry a stale closure parameter forward without any detectable invalidation.

The PL-0262 pattern records explicit parent ids. Recommend recording `profile_id`, `feature_zone_revision_id` and `computed_on_revision_id`.

### INFO-1: seal diameter and seal land width are not cross-checked (closure_thread_profile.py:106-109)

`seal_diameter=T` combined with a maximal land width is allowed, which lets the land extend past the crest. The semantics (land centred or inner-edge) are undocumented.

### INFO-2: malformed zone entries escape unwrapped (closure_thread_profile.py:232)

`float(boundary["start_axial"])` would raise a raw KeyError or TypeError on a malformed zone entry instead of `ClosureThreadError`. The input is builder-produced, so the risk is low.

## Confirmed correct

- **Dimension validation:**
  - NaN, inf, negative values and bool are rejected; `starts` must be a positive int and not a bool.
  - T > E > I > 0.
  - pitch and turns > 0, flank angle in (0, 180).
  - The thread-length formula uses lead = pitch·starts, which is correct for a multi-start thread.
- **Fit maths:** crest = (cap major − T)/2, root = (cap minor − E)/2, engagement = (T − cap minor)/2. Interference is crest < 0 or root < 0; no engagement is engagement <= 0.
- **Revision immutability, lineage, determinism, idempotent replace:** as described in the lineage probes above.
- **Honest authority fields:**
  - Units are `mm_unverified`; flank angle is `degrees` / `UNVERIFIED`.
  - Per-value provenance is recorded, with `owner_measured` overriding the record-level value.
  - `thread_standard_inferred` and `seal_performance_inferred` are both False; status is `DEFERRED_OWNER_VALIDATION`; `mold_use_authorized` is False.
- **No regressions:** no existing behaviour changed, because no existing file is modified.

## Remaining limits

- There is no physical validation. All values are nominal `mm_unverified` with no tolerance stack, flank or axial fit, or seal-performance claim.
- There is no Studio UI, mesh or STEP output in this task.
- CI "Locked Python quality" for dcf3af2a was pending at review time and is NOT_VERIFIED here.
- Mutation testing was manual and limited to 8 probes.
