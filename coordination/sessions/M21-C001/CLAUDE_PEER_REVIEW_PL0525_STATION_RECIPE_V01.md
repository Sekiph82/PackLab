# CLAUDE_PEER_REVIEW PL-0525 station recipe (code half) V01

- Reviewer: independent Claude peer reviewer (did not author the implementation or TASKS.md)
- Diff reviewed: `e759fdfb..42878780` (branch `pl0525-station-setup`, HEAD 4287878008f8d805552621568a041262e8779970)
- Files: `core/src/packlab_core/station_recipe.py` (new), `tests/core/test_station_recipe.py` (new),
  `TASKS.md` (+PL-0536, +PL-0537 open lines), `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md`

## Verdict: FAIL (CHANGES_REQUIRED) at 42878780

The only blocking item is F1: the new module fails `ruff format --check`, and CI runs that
check on changed Python files (`.github/workflows/windows-python-quality.yml:128-131`), so the
commit would go red. The recipe logic, order, refusals, identity handling and authority flags
are correct for the owner recipe. If F1 is fixed by formatting only, a re-review can give
PASS_WITH_FOLLOWUPS, with F2 and F3 left as follow-ups.

## Commands run by this reviewer
- `PYTHONPATH=core/src .venv python -m pytest -q -p no:cacheprovider tests/core/test_station_recipe.py tests/core/test_multi_ring_capture_recipe.py` -> 29 passed
- `ruff check` on both files -> All checks passed
- `ruff format --check` on both files -> station_recipe.py would be reformatted (test file OK)
- `git diff --quiet e759fdfb..42878780 -- core/src/packlab_core/multi_ring_capture_recipe.py` -> v1 unchanged
- Edge-case probes run in an ad-hoc interpreter (results below)
- Hygiene grep of the diff for personal names, local paths, tokens and secrets -> clean

## Findings

### F1 MEDIUM (CI-blocking): formatting gate fails
`core/src/packlab_core/station_recipe.py:184-188`: ruff format wants the `StationShot(...)`
call on one line (`StationShot("station-shot:" + digest, ordinal, ring, stop, elevation, platter, top)`).
The CI changed-file format check will fail. Fix: run `ruff format` on the file.

### F2 LOW: valid tiny negative start angle is refused as tampering
`station_recipe.py:114`, `:143`, `:155`: `create()` applies `% 360.0` once and `__post_init__`
applies it again. For `start_platter_deg=-1e-20`, `(-1e-20) % 360.0 == 360.0`, so `create()`
hashes 360.0 while `__post_init__` changes it to 0.0 and hashes 0.0. A legitimate
`StationRecipe.create(start_platter_deg=-1e-20)` therefore raises `recipe_identity_mismatch`
(reproduced). Not exploitable, but it gives the wrong refusal code and can break a valid input.
Fix: normalise once with one helper that folds 360.0 to 0.0, and use it in both places.

### F3 LOW: planned platter angle can be 360.0, outside [0, 360) and the PackScan schema
`station_recipe.py:193`: `round(platter, 9)` after the modulo can give exactly 360.0. For
example, `start_platter_deg=359.9999999999` gives stop 0 = 360.0 (reproduced). The field
comment says `[0, 360)` (`:49`), and `schemas/packscan/manifest.schema.json:120` has
`angle_deg` `exclusiveMaximum: 360`. The top-down shot (`:199`) uses the unrounded start
angle, so ring and top-down values are handled differently. Fix: round first and then reduce
modulo 360, or fold 360.0 to 0.0, using the same helper as F2.

### F4 INFO: misleading refusal code for non-tuple elevations
`station_recipe.py:82-85`, `:133-134`: a list such as `[10.0]` is refused with
`ring_count_out_of_bounds`. A separate `ring_elevations_not_tuple` code would be clearer.

### F5 INFO: test gaps (the tests check real behaviour and are not tautological, but coverage is thin)
`tests/core/test_station_recipe.py`:
- No test pins the contract digest. Stability is tested only within one process (`:43-46`). A
  pinned `recipe_id` for `owner_recipe()` would catch silent changes to the identity body,
  which the plan's "digest stability" test item is meant to cover.
- The tamper test (`:95-100`) only changes elevations. It does not change `stops_per_ring`,
  `top_down` or the start angle, and it does not try a forged `recipe_id` string.
- No tests cover the start-angle wrap and edge values (F2, F3), negative or over-360 starts,
  `top_down=False` (shot count 80), or a non-bool `top_down`.

## Checks that passed
- Owner recipe: 5 rings at 10/20/30/40/50 deg x 16 stops of 22.5 deg + 1 top-down at 90 deg
  = 81 shots, matching the PL-0525 TASKS line (`TASKS.md:1030`).
- Order: ring by ring from the lowest elevation, stops ascending within each ring, top-down
  last. This matches the plan's strict-order rule (PL-0481).
- Angle convention: `clockwise_from_reference` matches PackScan
  (`schemas/packscan/manifest.schema.json:117`), `turntable_driver.py:16` and
  `turntable_sync.py:10,191`. Stop angles increase in that convention.
- Identity: `recipe_id` is a SHA-256 over canonical JSON (`allow_nan=False`) and is checked
  again in `__post_init__`, so a constructor called with a mismatched id is refused. Shot ids
  are derived from `recipe_id`, ordinal, ring and stop, so they are unique (81 distinct).
  `int` and `float` inputs give the same id.
- Refusals: empty or too many rings, duplicate or descending rings, out-of-range, NaN or bool
  elevations, out-of-range, float or bool stop counts, non-finite start, and the
  identity-mismatch case are all refused with named codes.
- Authority: `as_dict` marks every shot `PLANNED_NOT_OBSERVED` / `NOT_CAPTURED`, and sets
  `authority_class=PLANNED_CAPTURE_RECIPE`, `hardware_control_performed=False` and
  `scan_master_replaced=False`. The module claims no measurement or Scan Master authority.
- The v1 `multi_ring_capture_recipe.py` is byte-unchanged in the diff. Its 22 existing tests
  pass.
- TASKS.md: PL-0525 stays `[ ]`, and PL-0536 and PL-0537 are added as open lines with their
  dependencies stated. The plan doc dependency line is updated consistently.
- Public-repo hygiene: the diff contains no personal names, local paths, credentials or
  supplier secrets.

## Limits
This review covers the code and docs only. Nothing was run on hardware, no CI run was
observed for 42878780, and no real-app check was done (none is needed for a core-only module).
