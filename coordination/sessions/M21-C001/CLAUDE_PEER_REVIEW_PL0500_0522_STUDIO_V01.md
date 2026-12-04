# CLAUDE_PEER_REVIEW: PL-0500 / PL-0522 Studio "Pack Sustainability" page (PR #137) - V01

- Reviewer: independent Claude Code reviewer subagent (did not author the change)
- PR: #137, branch `feat/pl-0500-0522-sustainability-page`, reviewed head `3efcd10c`, base `origin/main` `184f91d0`
- Scope: `apps/windows-studio/src/packlab_studio/pack_sustainability_view.py` (new, 362 lines),
  `navigation.py` (+route, Production group, factory), `i18n.py` (+45 TR strings),
  `tests/studio/test_pack_sustainability_view.py` (new, 5 tests). Core
  `packlab_core/pack_sustainability.py` unchanged (read for authority).

## Verdict: CHANGES_REQUIRED

The live-edit path is correct: cell widgets map to `PackComponent` faithfully, figures and the
release block are exactly `pack_sustainability` / `erp_sustainability` results, 0 % is a
declaration distinct from the `-1` "not declared" sentinel, estimated masses show "Not
releasable", Save is disabled when the core refuses, page text claims no LCA / certification /
measurement, and TR coverage is complete. The **Open declaration** path is not: it can brick
the page on a malformed file and silently rewrites declared values (including turning an
unrecognised mass source into WEIGHED, which makes a release block), contrary to the
"declared only, never inferred" acceptance of PL-0500/PL-0522.

## Commands and results (reviewer-run, worktree at 3efcd10c)

Env: repo venv, `PYTHONPATH=.;core/src;server/src;apps/windows-studio/src`,
`QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`, absolute `--basetemp` under `.claude/scratch/`.

- `pytest tests/studio/test_pack_sustainability_view.py tests/core/test_pack_sustainability.py tests/studio/test_studio_visual_polish.py` -> 52 passed
- `pytest tests/studio` (whole directory; `tests/core` added to PYTHONPATH because the
  unchanged `tests/studio/test_reconstruction_execution.py` imports `test_reconstruction_orchestrator`
  from `tests/core` and otherwise fails collection, pre-existing and unrelated) -> 689 passed, 3 skipped in 503.65s
- `ruff check` on the 4 changed files -> All checks passed
- `git show HEAD:<path> | ruff format --check --stdin-filename <path> -` on the 4 changed files -> all formatted
- `mypy pack_sustainability_view.py navigation.py` -> Success: no issues found in 2 source files

## Mutation probes (each applied alone, new test file re-run, file restored)

| Mutation | Result |
|---|---|
| M1 treat 0 % as not declared (`pct <= 0.0`) | killed |
| M2 drop `.strip()` of recyclability class in the view | SURVIVED |
| M3 drop the stale-status reset in `recompute` | SURVIVED |
| M4 leave Save enabled on refusal | killed |
| M5 map "Estimated" combo entry to WEIGHED | killed |
| M6 ignore "Touches product" | killed |
| M7 ignore "Units per pack" (always 1) | SURVIVED |
| M8 invert the contract check on open | killed |
| M9 drop `erp_sustainability` from the saved file | killed |

M2 survives because core strips too; the view's strip is only observable for a whitespace-only
entry (without it the core refuses "1 to 40 characters" instead of "not declared") and in the
summary line. M3 and M7 are untested behaviours.

## Findings

### MEDIUM-1: malformed component value on Open bricks the page (pack_sustainability_view.py:309-331, 161-194)
`_open` validates only the top level inside its try block; per-component values are converted
later in `add_component` (`float(c.get("mass_g"))` line 174, `int(c.get("units_per_pack"))`
line 177, `float(pct)` line 189) after `self.table.setRowCount(0)` (line 326). A file with
`"mass_g": "abc"` raises an uncaught `ValueError` out of the slot after `insertRow` but before
any `setCellWidget`, leaving a row with no cell widgets. Reproduced: afterwards every
`recompute` raises `AttributeError: 'NoneType' object has no attribute 'value'` (product-mass
edits, Add component), the summary keeps the previous figures' text while `figures` is None,
and Save silently does nothing. The previous declaration on screen is lost.

### MEDIUM-2: Open silently rewrites declared values; mismatch never reported (pack_sustainability_view.py:170-189, 329)
Opened values pass through widget clamping/defaults instead of the core validators. Reproduced
(each opened with status "Declaration opened", release block produced):
- `"mass_source": "estimated"` (or any unknown) -> WEIGHED (`max(0, findData(...))`), so a
  non-releasable/unknown source becomes a releasable weighed mass;
- `"recycled_content_pct": 150` -> 100.0 and appears as `recycled_content_percent: 100.0` in the release block;
- unknown `material_family` -> HDPE; `"product_contact": "false"` -> True (`bool("false")`);
- `mass_g` 30.125 -> 30.13 (2 decimals), product mass 2e6 -> 1e6 (range clamp), recycled % to 1 decimal;
- a core-produced file with component ids other than `c1..cN` is renumbered.
In every case the recomputed `revision_id` differs from the file's, with no notice. This is
inference/alteration of declared data, which PL-0500/PL-0522 forbid.
Suggested minimal fix (one place): inside `_open`'s try, rebuild the declaration with core
(`PackComponent(**…)` for each component + `pack_sustainability(...)`), catch
`PackSustainabilityError`, and refuse the file unless the rebuilt `revision_id` equals the
file's; only then clear and fill the table. Widget decimals/range should accommodate whatever
values the core accepts (or the refusal makes the limit explicit). Add tests for a malformed
value and an unknown mass source.

### LOW-1: typed negative recycled content shows a raw code (pack_sustainability_view.py:185-189, 231, 335-349)
The recycled spin box accepts -0.9..-0.1 (range -1..100, 1 decimal); such a value is passed to
core and the summary shows the untranslated "Cannot compute: recycled_content_out_of_range".
Either treat `< 0` as not declared or add the code to `_REFUSALS` (+TR). Other codes missing from
`_REFUSALS` (`unknown_*`, `duplicate_component_id`, `units_per_pack_must_be_positive`) are
unreachable from the widgets.

### LOW-2: test gaps (mutations M2, M3, M7 survive)
No test covers units per pack > 1, the stale "Declaration saved" line being cleared after an
edit, or a whitespace-only recyclability class reading as "not declared".

### INFO
- Navigation: route added to Production group between Shipping Case and Exports; factory takes
  injectable save/open providers; TR title "Sürdürülebilirlik" passes `test_studio_visual_polish.py`.
- Accessibility names set on every cell widget (`"<column> <row>"`), the class field and via form labels.
- Honesty: intro text and core `note` state "not a life-cycle assessment, EPR filing or certified
  claim"; recyclability class is only the typed, stripped text; numbers come from user declarations.
- Material family names are shown as enum codes (HDPE, CORRUGATED_BOARD...) untranslated; acceptable
  as codes, optional polish.

## Limits
Offscreen Qt only; no real-app screenshot by this reviewer. No CI run inspected. Reviewer did
not change code, TASKS.md or merge.

## V01-R1 (re-review of head `d65bd6e7`, diff `f5cbb238..d65bd6e7`)

- Reviewer: independent Claude Code reviewer subagent (did not author the change); own worktree at `d65bd6e7`.
- Scope: `pack_sustainability_view.py` (`_rows`/`_fill`, new `_open`, 6 `_REFUSALS` entries), `i18n.py` (+8 TR), `tests/studio/test_pack_sustainability_view.py` (+3 tests, 7 parametrised cases).

### Verdict: CHANGES_REQUIRED

V01 MEDIUM-2, LOW-1 and LOW-2 are closed. MEDIUM-1 is closed for every malformed value the
core refuses, but one core-valid file still bricks the page (MEDIUM-1R below).

### Commands and results (reviewer-run)

Env: repo venv, `PYTHONPATH=.;core/src;server/src;apps/windows-studio/src;tests/studio;tests/core`,
`QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`, absolute `--basetemp` under `.claude/scratch/`.

- `pytest tests/studio/test_pack_sustainability_view.py tests/studio/test_studio_visual_polish.py tests/studio/test_navigation.py tests/core/test_pack_sustainability.py` -> 65 passed
- `ruff check` on the 3 changed files -> All checks passed; `git show HEAD:<path> | ruff format --check --stdin-filename <path> -` -> all formatted
- `mypy pack_sustainability_view.py` -> Success: no issues found in 1 source file

### V01 findings

- MEDIUM-1: closed for refused values. Re-run reproductions: `"mass_g": "abc"`, NaN, Infinity,
  `product_net_mass_g` `true` / `"500"`, missing key, extra key, components not a list -> each
  "Cannot open: ..." (translated), table and figures unchanged, page still recomputes. The
  validation now runs before `setRowCount(0)`. Residual: see MEDIUM-1R.
- MEDIUM-2: closed. `mass_source "estimated"`, 150 %, unknown material, `"false"` contact -> core
  refusals; valid-but-edited values (30.125, removed `revision_id`) -> "the file was changed after it
  was saved"; core-valid files the widgets would alter (ids `bottle`, units 20000, mass 1e300) ->
  "cannot show exactly", previous rows restored. Restore probe (estimated row with 3 units and 12.5 %,
  an invalid empty-name row, product mass 321.5, class " k "): `_rows()`, product mass, class text,
  summary and Save state identical after the refused open; cell signals still recompute.
- LOW-1: closed (`pct < 0.0` -> not declared; `recycled_content_out_of_range` now translated).
- LOW-2: closed (units 2 -> pack mass 36.0, stale saved line cleared, whitespace class -> not declared).

### Mutation probes on d65bd6e7 (each alone, new test file re-run, file restored)

| Mutation | Result |
|---|---|
| A drop the file `revision_id` comparison | killed |
| B drop the restore `_fill(*previous)` | killed |
| C drop the post-fill revision check | killed |
| D not-declared only at `<= -1` | killed |
| E skip the core rebuild (no components) | killed (9 failed) |
| F drop `.strip()` of the class (was M2) | killed |
| G drop the stale-status reset (was M3) | killed |
| H units per pack always 1 (was M7) | killed |
| I raw refusal code on open | killed |

### Findings

#### MEDIUM-1R: a core-valid file with `units_per_pack` >= 2**31 still bricks the page (pack_sustainability_view.py:177, 235-241, 348-352)
Core accepts any `int >= 1`, so a file built by `pack_sustainability` with `units_per_pack` 2**31
(revision id valid; it is a public SHA-256 of the content) passes every pre-fill check. `_fill`
then clears the table and `QSpinBox.setValue` raises `OverflowError` (shiboken 32-bit int) after
`insertRow`, before any cell widget is set. Reproduced: previous rows lost, every later
`recompute` raises `AttributeError: 'NoneType' object has no attribute 'value'`, status empty -
the V01 MEDIUM-1 symptom. Minimal fix: in `_open`, run the first `_fill` inside
`try/except (OverflowError, ValueError, TypeError)` that calls `_fill(*previous)` and shows the
"cannot show exactly" refusal (or refuse `units_per_pack > 10_000` before filling); add the
2**31 case to the refusal test.

#### LOW-3: `recyclability_class_must_be_text` is not in `_REFUSALS` (pack_sustainability_view.py:338-340, 366-386)
A file with `"recyclability_class": 5` shows "Cannot open: recyclability_class_must_be_text"
(raw code). Add the entry and its TR string.

#### INFO
- Deeply nested JSON (`[`*200000) raises `RecursionError` out of the slot from `json.loads`; it
  happens before the table is touched, so the page survives, but no status is shown.
- JSON syntax errors show Python's English decoder message after the translated prefix.
- `_fill` recomputes once per added row (O(n^2)); 200 components open without visible delay.

### Limits
Offscreen Qt only; no real-app screenshot; no CI run inspected. No code, TASKS.md or merge change by this reviewer.

## V01-R2 (independent re-review of f7c1c5f0)

Reviewer: Claude Code peer reviewer (distinct from the builder; not CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Diff inspected: `aa06ac72..f7c1c5f0` (pack_sustainability_view.py, i18n.py, test_pack_sustainability_view.py).

### Verdict: PASS

### Fix verification
- MEDIUM-1R: resolved. `_open` now runs the first `_fill` inside `try/except (OverflowError, ValueError, TypeError)`;
  on failure or a revision mismatch it calls `_fill(*previous)` (which starts with `setRowCount(0)`, so the
  half-inserted row is removed) and shows the "cannot show exactly" refusal. `previous` comes from the widgets
  themselves, so the restore cannot overflow them. The refusal test is parametrized with `units_per_pack=2**31`
  and asserts row count and figures unchanged.
- LOW-3: resolved. `recyclability_class_must_be_text` is in `_REFUSALS` with a Turkish string; new test asserts it.
- INFO RecursionError: now caught in the pre-fill `except`, shows "not a PackLab pack sustainability declaration".

### Reproductions (offscreen Qt, one preloaded row, then Open on a core-built file)
| Input | Result |
|---|---|
| units_per_pack 2**31, 10**20, 10_001 | refused "cannot show exactly", previous row/figures kept, no exception |
| mass_g 1e300, 100_001 | refused (spin box clamps, revision differs), page kept |
| product_net_mass_g 1e300, 2_000_000 | refused, page kept |
| recycled_content_pct 1e-9 | refused, page kept |
| name with lone surrogate `\ud800` | refused, page kept |
| name with NUL | opened exactly (revision matches) |
| recyclability_class 5 | "the recyclability class must be text." |
| 100000-deep nested JSON | "not a PackLab pack sustainability declaration", page kept |

Hunt for other escape paths: every widget setter in `add_component` either clamps (float spin boxes, combos via
`max(0, findData)`) or raises a caught type (int overflow); `PackSustainabilityError` subclasses `ValueError`;
any clamped value changes the core revision id, so the revision comparison remains the backstop. No path found
where the table is cleared and an exception escapes.

### Mutation probes
| Mutation | Result |
|---|---|
| drop `OverflowError` from the new except | killed (2**31 case) |
| replace the new except with `except ZeroDivisionError` | killed |
| drop `RecursionError` from the pre-fill except | survived (no nested-JSON test) |

### Tests run (worktree at f7c1c5f0)
- pytest `tests/studio/test_pack_sustainability_view.py tests/studio/test_studio_visual_polish.py tests/studio/test_navigation.py tests/core/test_pack_sustainability.py`: 67 passed.
- ruff check: clean. ruff format --check on committed blobs of the three files: clean. mypy on the view: no issues.
- CI at f7c1c5f0 when reviewed: signing-material scan pass; "Locked Python quality" pending (not verified by this reviewer).

### Findings
- INFO-1: the RecursionError catch has no test (mutation survived). Optional: add a nested-JSON open test.
- INFO-2: shiboken prints a RuntimeWarning on the 2**31 case before raising; harmless, the error is caught.

### Limits
Offscreen Qt only; no real-app screenshot; CI quality job not observed to completion. No code, TASKS.md or merge change by this reviewer.
