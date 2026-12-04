# CLAUDE_PEER_REVIEW - caliper-free ruler/tape path, V01-R1 fix verification

- Reviewer: independent Claude peer reviewer (not the builder). Everything below is my own
  finding unless it is marked as the builder's claim.
- PR: #124, branch `feat/caliper-free-ruler-path`
- Verified head: `eb80b6ffb1fd2a3c060b300fdc60351941582250`. It is one commit on top of the
  V01 record `b8a08512`.
- Diff inspected: `b8a08512..eb80b6ff`, 6 files:
  - `physical_accuracy_benchmark.py`
  - the procedure doc
  - 3 test files
  - `threshold_fixtures.py`

## Verdict: PASS

All V01 findings that required changes (F1 MEDIUM, F2 LOW) are fixed and verified by
mutation. The optional items F3 and F6 were also taken up. The remaining notes below are
INFO only.

## Verification

| V01 item | Fix | Reviewer check |
|---|---|---|
| F1 MEDIUM: mixed-record test gap | `mix_in_ruler` helper (`tests/core/threshold_fixtures.py:120`) plus `test_mixed_caliper_and_ruler_ground_truth_never_reaches_mold_use` and `test_mixed_caliper_and_ruler_group_is_coarse_and_other_groups_stay_caliper` | Re-ran the mutants. **M6** (`mold_use_eligibility.py:322` `all`->`any`) is now killed, as is **M7** (`acceptance_thresholds.py:352` `all`->`any`): each gives 1 failed / 113 passed. The helper keeps readings `(truth, truth)`, so u=0.75 is exactly the legal 1 mm ruler minimum. The fixture does not bypass the guard. |
| F2 LOW: digest not pinned | `test_physical_accuracy_benchmark.py:237` pins `sha256:690caaf4...93cc` | The pinned value equals the digest I measured on base and head code in V01. |
| F3 INFO: caliper with a coarse resolution | `physical_accuracy_benchmark.py:111-117`: refuses `caliper` with `resolution_mm >= 0.1` (`benchmark_ground_truth_caliper_resolution_too_coarse`) | Boundary probe: None, 0.01, 0.02, 0.05 and 0.099 are accepted; 0.1 and 0.5 are refused. Mutant M10 (guard disabled) is killed. No existing caliper record or fixture is affected (see "Existing records" below). |
| F6 INFO: docs | Turkish text now uses correct diacritics. A bilingual warning against wrapping a flexible ruler or tape round a curve (arc length) was added. | Read in full; the wording is accurate (see "Docs" below). |

### Existing records

A grep over `core apps server tools tests docs` shows that no caliper record or fixture
sets `resolution_mm`:
- `benchmark_fixture` defaults to None.
- `test_backend_benchmark._relabel_as_physical` caliper uses None.
- The blank template has no ground truth.

So the F3 guard cannot refuse any existing caliper evidence, and the caliper digests stay
unchanged (the pinned test passes).

### Docs

The warning is correct: tape over a curve gives arc length, not width or depth. Every
reading is a straight gap between parallel blocks. The arithmetic is unchanged and correct.
The Turkish text is natural and clear, including "sarmayın" and "yay uzunluğu". The docs make
no caliper-grade or mould-use claim.

### Commands run (reviewer)

| Check | Result |
|---|---|
| Focused tests (4 files) | 114 passed |
| `ruff check core apps server tools tests` | All checks passed |
| `mypy --no-incremental core apps server tools` | no issues, 353 files |
| Mutants M6, M7, M10 | all killed |
| Mutant M11 (`>= 0.1` -> `> 0.1`) | survived; see note N1 |
| `tests/core tests/calibration`, with the known pre-existing worker-cwd test deselected | Partial: my run with `-x` hit a 590 s timeout at about 51 % and had no failures up to that point. The builder's 2777 passed / 1 pre-existing failure is still only the builder's claim. |

The worktree was clean (`git status`) after each mutant was restored.

## Notes (INFO, non-blocking)

- **N1:** the exact 0.1 boundary is untested (mutant M11 survives). Asserting that 0.1
  itself is refused would close this.
- **N2:** real 1/10 mm vernier calipers exist.
  - An owner who records such a caliper *with* `resolution_mm: 0.1` would be refused.
    Omitting `resolution_mm` bypasses the guard. That is consistent with F3 being only a
    cheap tamper or mistake tell, not authenticity (the V01 F3 limit stands).
  - Today the owner has no caliper, so this is acceptable. Document it if such an
    instrument is ever used.
- **N3:** the schema does not encode the caliper `resolution_mm < 0.1` rule. The schema
  accepts a record that the code refuses, which is the safe direction.

## Limits

- This is a software-only verification.
- No physical measurement was made or checked.
- No CI run was triggered.
- Nothing under `local/` was read.
- No code was changed; only this record was added.
