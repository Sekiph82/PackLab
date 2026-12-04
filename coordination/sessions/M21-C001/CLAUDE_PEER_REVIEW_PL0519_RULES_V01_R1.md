# CLAUDE_PEER_REVIEW — PL-0519 standard default print-fit rules, verification V01-R1

- Reviewer: independent Claude Code peer reviewer (not the author of PR #123)
- Prior review: `CLAUDE_PEER_REVIEW_PL0519_RULES_V01.md` (CHANGES_REQUIRED) at record `093b9a62`
- Fix commit verified: `09aa5774b8b666672ee718fc6a514d481d7c2262` (diff `093b9a62..09aa5774`)
- Verdict: **PASS**

## Evidence (reviewer-run, detached worktree at 09aa5774)

- `pytest tests/core/test_print_fit.py`: 16 passed. Wider label/print set (14 files importing
  print_fit, label_artwork or label_metric_surface_binding): 149 passed, 3 skipped.
- `ruff check core apps server tools tests`: All checks passed.
- `mypy --no-incremental core apps server tools`: no issues in 354 source files.
- V01 counter-example re-run (built-in defaults, EAN-13 at 150 %, `x_dim_mm=0.495`, 4.0 mm left
  clear): `barcode_quiet_zone` FAIL, limit 5.445, report FAIL. Also 5.444999 FAIL / 5.445 PASS,
  and 7.25 FAIL / 7.26 PASS at X 0.660 (200 %).
- Reviewer mutations (each restored; tree clean afterwards), all killed:
  1. drop the 11X term (rule value only): 1 failed
  2. 11X -> 7X: 1 failed
  3. rounding 6 -> 1 decimal: 1 failed
  4. revert except clause to `JSONDecodeError/UnicodeDecodeError/OverflowError`: 1 failed
  5. owner-local check back to `is_file()`: 1 failed
  6. remove the export `OSError` -> `export_target_unwritable` mapping: 1 failed
  7. remove `except PrintFitError: raise` (codes collapse to not_json): 2 failed

## Findings closed

- MEDIUM-1: closed. `print_fit.py:385` uses `max(rules.barcode_quiet_zone_mm,
  round(11 * element.x_dim_mm, 6))`; the comment (`print_fit.py:68-72`) and doc table no longer
  call 3.63 mm conservative on its own and state the EAN/UPC assumption. The 11X term uses the
  declared lay-flat X while clear space is projected on wraps, which errs strict.
  Rounding: `round(..., 6)` can lower the limit by at most 0.5 µm (a sweep of X 0.00001..2.0 mm in
  10 µm steps showed only float noise, 3.6e-15 mm). That is far below print tolerance, so it cannot
  hide a real shortfall.
- LOW-1: closed. Oversized integers and deep nesting give `print_fit_rules_not_json`; rule codes
  raised during parsing (contract mismatch, duplicate key) are re-raised unchanged and tested.
- LOW-2: closed. Missing folder / folder target give `print_fit_rules_export_target_*`, exit 2.
- LOW-3: closed. Anything present at the owner-local path that is not a readable file (folder,
  dangling link) is refused with `print_fit_rules_override_unreadable`. The rules source is
  documented as identifiable by `rules_version`/`rules_sha256` only (accepted as INFO).
- LOW-4: closed. Exact-limit tests for the defaults (0.264, 3.63, 3.0), 11X scaling tests and a
  QC-reference record/verify with the built-in defaults were added.

## Edited older tests

- Flat-panel edge test now uses X 0.2 (11X = 2.2 < 2.5), so the exact-limit check still compares
  2.5 against the legacy rule value 2.5.
- Wrap test now uses X 0.23 with `min_barcode_x_dim_mm=0.2`. It still shows the same behaviour:
  0.23 x cos(0.25) = 0.223 passes, 0.23 x cos(0.75) = 0.168 fails; the 2.6 mm lay-flat gap passes
  the 2.53 mm limit, while the projected 2.470 mm fails, so the projection still decides the result.

## Limits

- GS1 / EU values checked from reviewer knowledge, not fresh copies of the documents; Kenyan rules
  and printer specifications not verified. No CI run inspected. No Studio UI uses the override yet.
- This review does not change TASKS.md.
