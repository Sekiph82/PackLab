# CLAUDE_PEER_REVIEW PL-0525 station recipe (code half) V02

- Reviewer: independent Claude peer reviewer (did not author the implementation or TASKS.md)
- Diff reviewed: `42878780..66bea6a1` (fixes for V01), branch `pl0525-station-setup`,
  commit 66bea6a1afad9fdfcc01e4b4da797c025ac807c2
- Files: `core/src/packlab_core/station_recipe.py`, `tests/core/test_station_recipe.py`

## Verdict: PASS at 66bea6a1

All five V01 findings are fixed. No new defects were found.

## Commands run by this reviewer
- `PYTHONPATH=core/src .venv python -m pytest -q -p no:cacheprovider tests/core/test_station_recipe.py tests/core/test_multi_ring_capture_recipe.py tests/core/test_rig_kinematics.py` at 8316f7ef -> 58 passed
- `ruff check` and `ruff format --check` on station_recipe.py and test_station_recipe.py -> clean, already formatted
- `git diff --quiet e759fdfb..8316f7ef -- core/src/packlab_core/multi_ring_capture_recipe.py` -> v1 unchanged
- Ad-hoc probes in a scratch interpreter (results below)

## V01 findings, checked one by one
- F1 (format, CI-blocking): FIXED. The `StationShot(...)` call is on one line
  (`station_recipe.py:186`), and `ruff format --check` passes.
- F2 (tiny negative start refused as tampering): FIXED. A single `_wrap` helper
  (`station_recipe.py:224-227`) folds 360.0 to 0.0. `create()` (`:135`) and `__post_init__`
  (`:114`) both use it, so the hashed value and the stored value are the same. Probes:
  `create(start_platter_deg=-1e-20)` and `-1e-300` both give 0.0 with no mismatch, and
  rebuilding the recipe from its own fields with the constructor succeeds.
- F3 (platter angle can be 360.0): FIXED. Ring stops are rounded first and then wrapped
  (`:192`). The top-down shot uses the same expression (`:198`). Probes with start values
  359.9999999999, 359.99999999999994, 720.0 and -0.0 give every shot in [0, 360), with
  stop 0 and top-down both at 0.0.
- F4 (list elevations gave a misleading code): FIXED. Both paths raise the new code
  `ring_elevations_not_a_tuple` (`:82-83`, `:133-134`).
- F5 (test gaps): FIXED. The tests now pin the owner digest (`test_station_recipe.py:17,105-107`).
  I confirmed the value `af64b943...8780f` independently. Added tests cover start-angle wrap and
  edge values (`:110-116`), `top_down=False` giving 80 shots (`:119-123`), tampering of
  stops, top_down and start angle (`:126-145`), and the list and non-bool `top_down` codes (`:148-151`).

## Residual (INFO, non-blocking)
- R1 INFO: no test passes a forged `recipe_id` string. The tamper tests reuse the real id with
  changed fields. My probe shows a forged id with the right fields is refused with
  `recipe_identity_mismatch`, so the behaviour is correct, but no test covers it.

## Limits
This review covers the code only. No CI run was observed for 66bea6a1, and nothing ran on
hardware. TASKS.md was not changed in this commit. PL-0525 lifecycle is up to the coordinator.
