# CLAUDE_PEER_REVIEW - caliper-free ruler/tape path, V01

- Reviewer: independent Claude peer reviewer (not the builder). Findings below are the
  reviewer's own; builder claims are quoted only as claims.
- PR: #124, branch `feat/caliper-free-ruler-path`
- Reviewed head: `7c9d7d955b2a4314b73ff2421c99840b999e58f0` (base `08aa05e0`, 1 commit)
- origin/main at review time: `be1dce21`
- Owner decision context: 2026-12-04 "kumpassiz devam" (no caliper available).

## Verdict: CHANGES_REQUIRED

The production code is correct on every path I probed: ruler/tape never becomes caliper-grade,
never binds `PHYSICAL_CALIPER`, never reaches mould use, and caliper digests are unchanged.
Changes are required for one test gap: two safety guards survive mutation (M6, M7) because no
test uses a mixed caliper + ruler record. The fix is test-only.

## Merge state

`git merge-tree --write-tree origin/main HEAD` gives a clean result with no conflicts.
Main moved on with print-fit and sustainability work (6 files). None of those files overlap
this PR.

## Evidence (reviewer-run, detached worktrees under `.claude/worktrees/`)

| Check | Result |
|---|---|
| Focused: test_physical_accuracy_benchmark, test_acceptance_thresholds, test_mold_use_eligibility, test_backend_benchmark | 112 passed |
| `ruff check core apps server tools tests` | All checks passed |
| `mypy --no-incremental core apps server tools` | no issues, 353 files |
| Full suite, prescribed relative PYTHONPATH | NOT_VERIFIED by reviewer: my run hit a 590 s timeout at about 46 % with no failures in the completed part. The builder's 4275 passed / 1 failed is the builder's claim. |
| Caliper digest, base code (origin/main) vs head, `threshold_fixtures.benchmark_fixture()` | both `sha256:690caaf4e7351327b1aacbcfc303c3de54c260be41751c0577a3c1e0752693cc`; serialized bytes sha256 `5655f702...e227` on both |
| Blank template record digest, base vs head | both `sha256:2d9cd745...ef19` |

### Negative / tamper probes (head)

| Probe | Result |
|---|---|
| ruler 1 mm, readings 100/101, u=1.25 | accepted; minimum_uncertainty 1.25 |
| same, u=1.24 / tape u=1.49 | `uncertainty_understated` |
| ruler without resolution; resolution NaN; resolution `True` | refused (`resolution_required` / `resolution_invalid`) |
| ruler u=NaN | `uncertainty_invalid` |
| instrument_type `"Caliper"` | `instrument_type_unsupported` |
| ruler with 1 reading, or u=None | `complete == False` (ACCEPTED sample refused) |
| ruler record serialize -> `load_physical_record` | round-trips as `ruler` |
| `instrument_type` key removed, digest recomputed | refused. The `.get(..., "caliper")` default is unreachable for success: `as_dict()` always emits `instrument_type`, so the digest check or the content-equality check (`backend_benchmark.py:860-863`) fails closed |
| ruler->caliper, digest not recomputed | `physical_record_digest_mismatch` |
| ruler u understated, digest recomputed | `physical_record_malformed:PhysicalBenchmarkError` |
| ruler->caliper, digest recomputed | **loads as caliper** (see F3: the digest proves integrity, not authenticity) |
| mixed record (1 ruler sample, rest caliper) | matte_bottle group becomes `COARSE_RULER_TAPE`, floor 1.5; other groups stay `CALIPER`; `_caliper_grade_ground_truth` returns False. Correct behaviour, but untested (F1) |

### Mutation probes (each restored with `git checkout`; final `git status` clean)

| Mutant | Killed? |
|---|---|
| M1 `caliper_grade` -> `True` | killed |
| M2 understated-uncertainty guard disabled | killed |
| M3 ruler parallax 0.25 -> 0.0 | killed |
| M4 ruler min readings 2 -> 1 | killed |
| M5 backend `PHYSICAL_CALIPER` caliper-grade binding disabled | killed |
| M6 mould guard `all(...)` -> `any(...)` (`mold_use_eligibility.py:322`) | **SURVIVED** |
| M7 group grade `all` -> `any` (`acceptance_thresholds.py:352`) | **SURVIVED** |
| M8 loader drops instrument_type/resolution again | killed |
| M9 reading spread dropped from uncertainty | killed |

### Item 7: failing `test_worker_command_cannot_import_modules_planted_in_its_working_directory`

It is pre-existing. It fails the same way on origin/main `be1dce21` with the prescribed
relative PYTHONPATH (`returncode 42 == 1`). The cause is the environment, not this PR: the
probe subprocess inherits `PYTHONPATH` containing `.`, which resolves against `cwd=tmp_path`.
`-P` does not neutralise `PYTHONPATH`. With an absolute PYTHONPATH the test passes on main.
The inverse happens too: with an absolute PYTHONPATH,
`tests/ci/test_owner_dev_launcher_contract.py::test_owner_bootstrap_accepts_matching_project_current_runtime`
fails, because PySide6 and packlab_studio resolve differently. This PR touches neither area.

## Findings

- **F1 MEDIUM (test gap on the mould-use safety guard)**
  - Where: `tests/core/test_mold_use_eligibility.py` (new test at ~line 159) and
    `tests/core/test_acceptance_thresholds.py` (~line 212).
  - Problem: every ruler fixture is all-ruler and every caliper fixture is all-caliper.
    Mutants M6 (`core/src/packlab_core/mold_use_eligibility.py:322` `all`->`any`) and M7
    (`core/src/packlab_core/acceptance_thresholds.py:352` `all`->`any`) both survive the
    whole focused suite. M6 is the realistic failure: a later record mixing caliper samples
    with one ruler sample would reach mould use if someone weakened that line. Today the
    code is correct (probe above).
  - Required: one mixed-record test for each guard. Mould use must report
    `ground_truth_not_caliper_grade`. The affected group must be `COARSE_RULER_TAPE` with a
    floor of at least `2*u`, while the other groups stay `CALIPER`.
- **F2 LOW (test name over-claims)**
  - Where: `tests/core/test_physical_accuracy_benchmark.py:229`.
  - Problem: `test_existing_caliper_record_keeps_shape_digest_and_schema_validity` asserts
    shape and schema only. No digest is pinned, so the "digest unchanged" claim was never
    tested; it holds only by my cross-version probe.
  - Fix: pin `benchmark_fixture()`'s digest
    (`sha256:690caaf4e7351327b1aacbcfc303c3de54c260be41751c0577a3c1e0752693cc`, identical on
    base and head) or rename the test.
- **F3 INFO (pre-existing limit, not introduced here)**
  - Problem: `record_digest` is an unkeyed SHA-256. Anyone who edits a ruler record to
    `"caliper"` and recomputes both the record digest and the case's
    `physical_record_digest` gets caliper-grade authority. The same is already true of any
    value in the record.
  - Mitigation: the authenticity of who measured with what still depends on owner custody of
    the file (kept outside Git) and on references. Suggestion only: refuse
    `instrument_type="caliper"` with `resolution_mm >= 0.1`, since a leftover ruler
    resolution is a cheap tamper/mistake tell. This is not required for this PR.
- **F4 INFO (naming)**
  - Where: `acceptance_thresholds.py:371`.
  - Problem: the group key `caliper_floor_mm` and the field `caliper_reference` keep their
    historical names for ruler/tape. The docs explain this, and renaming would break
    digests. Acceptable as is.
- **F5 INFO (proposal shape)**
  - Problem: group results now carry `ground_truth_grade` and `RULE` text changed, so any
    proposal or acceptance derived before this PR no longer re-derives equal.
  - Impact: none is stored in the repo (PL-0220 has not been executed), so nothing breaks
    today.
- **F6 INFO (docs)**
  - Uncertainty maths: the linear sum is conservative. The worked numbers are correct
    (ruler 0.75 / tape 1.0 minimum at 1 mm resolution, giving 2u floors of 1.5 / 2.0 mm).
    The docs never claim caliper grade, physical accuracy or mould eligibility for ruler/tape.
  - Turkish text: it is ASCII-only (no c/s/g/i/o/u diacritics, e.g. "celik", "sise",
    "olcum"). A Turkish reader will understand it, but it reads as degraded. Adding proper
    diacritics is optional.
  - Schema: it agrees with the code on the enum, `resolution_mm > 0` and resolution being
    required for ruler/tape. It cannot express the uncertainty floor or the ">= 2 readings
    when complete" rule. The code enforces both, and the schema's `minItems: 1` is
    consistent with incomplete records being allowed.

## Checklist answers

1. **Uncertainty maths and honesty: OK.**
   - The floor `resolution/2 + allowance + spread/2` is enforced for ruler and tape whenever
     `uncertainty_mm` is set.
   - `complete` requires `uncertainty_mm` to be set.
   - The threshold is `max(parametric, max|e|, 2*max u)`, so it is never below 2u.
   - The grade label is `CALIPER` only when every sample is a caliper reading.
2. **Mould use and PHYSICAL_CALIPER paths: OK in code, untested for mixed records (F1).**
   - `_physical_binding` refuses ruler and tape.
   - The mould guard is independent of the PL-0220 gate and of the threshold outcome.
   - A missing `instrument_type` fails closed.
   - A tampered record with a recomputed digest is the pre-existing limit F3.
3. **Caliper digests: unchanged** (cross-version probe above).
4. **Schema and code: agree** (F6).
5. **Docs: no false claims. Turkish text: understandable** (F6).
6. **Mutation probes:** 9 run, 7 killed, 2 survived (F1).
7. **The failing test is pre-existing on main** and is an environment artefact.

## Limits

- This is a software-only review.
- No physical ruler, tape or caliper measurement was made or checked.
- None of the values above are physical evidence.
- No CI run was triggered.
- Nothing under `local/` was read.
