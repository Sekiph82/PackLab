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
