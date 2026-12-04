# CLAUDE_PEER_REVIEW — PL-0519 standard default print-fit rules (V01)

- Reviewer: independent Claude Code peer reviewer (not the author of PR #123)
- PR: #123, branch `feat/pl-0519-standard-rules`
- Base: `be1dce21` / Head reviewed: `7538c018c206429f9e901b048a5dba3ce4b1a7ca`
- Owner decision reviewed against: chat 2026-12-04, "standard degeri kullan, sonra degistirilebilsin ama"
- Verdict: **CHANGES_REQUIRED** (one MEDIUM finding; the rest are LOW/INFO)

## Evidence (reviewer-run, detached worktree at head)

- `pytest tests/core/test_print_fit.py`: 13 passed.
- `ruff check core apps server tools tests`: All checks passed.
- `mypy --no-incremental core apps server tools`: no issues in 354 source files.
- Mutation probes (each restored with `git checkout`; tree clean afterwards), all killed:
  1. default `barcode_quiet_zone_mm` 3.63 -> 2.5: 1 failed
  2. unreadable named override falls back to defaults instead of raising: 1 failed
  3. export `open("x")` -> `open("w")` (overwrite): 1 failed
  4. owner-local override file ignored: 1 failed
  5. zero-limit skip `limit <= 0.0` -> `< 0.0`: 2 failed
- Hostile override probes via `load_effective_print_fit_rules(path)`: NaN, Infinity, `true`, -0.1,
  `"3"`, 400-digit int, extra key, int `rules_version`, list `status`, whitespace `confirmed_by`,
  empty file, `[]`, raw latin-1 bytes -> all refused with `PrintFitError`. UTF-8 BOM and UTF-16
  files load (json bytes detection). 200 MB whitespace-padded file parsed in 0.4 s.
  A >4300-digit integer -> uncaught `ValueError`; 200000-deep `[` nesting -> uncaught `RecursionError`.
  A directory passed as the explicit override -> `print_fit_rules_override_unreadable`.
- Export probes: target in a missing directory -> uncaught `FileNotFoundError`; target that is a
  directory -> uncaught `PermissionError` (Windows). Both exit via traceback (code 1), not 2.
- Quiet-zone counter-example (built-in defaults): EAN-13 at 150 % (`x_dim_mm=0.495`) with a 4.0 mm
  clear space on the left -> `barcode_quiet_zone` PASS (4.0 >= 3.63), report `passed=True`, although
  GS1 left quiet zone is 11X = 5.445 mm.

## Source accuracy

- EU 1169/2011: 1.2 mm x-height in Art. 13(2), x-height defined in Annex IV — accurate. The 0.9 mm
  case for largest surface < 80 cm2 is Art. 13(3) (not cited by clause; acceptable as worded).
  The regulation applies to the mandatory food particulars (Art. 9(1)); the checker applies 1.2 mm
  to every TEXT element — stricter than the source, not an overstatement of authority.
- GS1 General Specifications, EAN/UPC general retail POS: X target 0.330 mm, minimum 0.264 mm (80 %),
  maximum 0.660 mm (200 %) — the cited minimum is accurate.
- EAN-13 quiet zones 11X left / 7X right; 11X x 0.330 = 3.63 mm, 7X = 2.31 mm — arithmetic accurate.
- Safe margin 3.0, panel area 1500, wrap angle 30 are labelled as practice values, not standards — honest.
- KS EAS 38 mentioned only as not verified — honest. `confirmed_by` contains no personal name.
- No invented clauses found.

## Findings

### MEDIUM-1 — quiet-zone default is called "conservative" but under-checks any X > 0.330 mm
`core/src/packlab_core/print_fit.py:66-68`, `docs/implementation/PL-0519_PRINT_FIT_RULES.md:26`.
3.63 mm is conservative only for EAN/UPC with X <= 0.330 mm (80-100 %). GS1 allows up to 0.660 mm
(200 %), where 11X = 7.26 mm; ITF-14 (min X 0.495 mm, 10X quiet zone) is also above 3.63 mm. The
checker already knows each barcode's `x_dim_mm` (`print_fit.py:340`), yet the fixed absolute
value lets a magnified EAN-13 pass with a too-small left quiet zone (counter-example above). Because
the defaults are now CONFIRMED, `record_print_qc_reference` will record such a PASS with no further
step. Required: either (a) check against `max(rules.barcode_quiet_zone_mm, 11 * element.x_dim_mm)`
(state the EAN/UPC assumption) or (b) at minimum correct the code comment and doc to say the value
is conservative only for EAN/UPC at X <= 0.330 mm and must be raised in the override file for larger
magnification or other symbologies, with a test either way.

### LOW-1 — some malformed override files escape as non-`PrintFitError`
`print_fit.py:142` catches `JSONDecodeError/UnicodeDecodeError/OverflowError` only. A >4300-digit
integer raises plain `ValueError`; deep nesting raises `RecursionError`. Library callers catching
`ValueError` survive the first; the CLI (`print_fit.py:622`) catches only `PrintFitError` and prints a
traceback. Owner-local file, so low risk; adding `ValueError, RecursionError` to the except clause fixes it.

### LOW-2 — export path OSErrors are not mapped to the documented exit code
`print_fit.py:170` / `main` at `print_fit.py:612-625`: missing parent directory or a directory
target raise uncaught `FileNotFoundError`/`PermissionError` (exit 1, traceback). Overwrite refusal
itself is correct and tested (`open("x")`, exit 2, file unchanged).

### LOW-3 — owner-local path that exists but is not a regular file falls back silently
`print_fit.py:159` uses `is_file()`, so a directory (or dangling link) at
`%APPDATA%\PackLab\print-fit-rules.json` yields built-in defaults with no signal. A corrupt or
invalid regular *file* is refused (not silent) — acceptable. The report records `rules_version`,
`rules_sha256` and `rules_status` (verified), so the effective rules are identifiable; the source
(built-in vs override path) is not recorded (INFO).

### LOW-4 — test gaps for the newly enabled behaviour
`tests/core/test_print_fit.py`: no test records a `PrintQcReference` with the built-in default rules
(the path this PR newly opens), and no geometric boundary test runs at the new default limits
(X 0.264, quiet zone 3.63, margin 3.0); the defaults are pinned only by the `STANDARD` dict equality.
Moving older geometry tests to `LEGACY_RULES` keeps them meaningful (checker logic is rule-value
parametric and the legacy file also proves PLACEHOLDER compatibility).

### INFO
- `%APPDATA%` read: path from `config.user_config_path`, user-owned location, read-only, size
  uncapped (no practical risk shown). Not a trust-boundary concern beyond the local user.
- Item 5 (defaults now recordable): consistent with the owner's explicit adoption; `approved_by`
  is still required, and `print_fit_verified`/`regulatory_approval` stay `false`. The doc should say
  explicitly that `record_print_qc_reference` now accepts the built-in defaults.

## Limits

- GS1 / EU 1169/2011 values checked against reviewer knowledge of the published texts, not a fresh
  copy of the documents; Kenyan rules (KS EAS 38) and printer specifications not verified.
- No CI run inspected; no Studio UI uses the override yet. Desktop/real-app verification not applicable.
- This review does not change TASKS.md.
