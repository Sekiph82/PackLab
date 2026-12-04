# CLAUDE_PEER_REVIEW: PL-0499 Studio grade/colour columns (PR #143) - V01

- Reviewer: independent Claude Code reviewer subagent (did not author the change). Own findings; not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
- PR: #143, branch `feat/pl-0499-material-fields`, head `bc462626`, base `main` `d30fa6e5`
- Scope: `pack_sustainability_view.py` (+14/-3), `i18n.py` (+4), `tests/studio/test_pack_sustainability_view.py` (+10/-6). Core unchanged (already carries material_code/grade/colour/product_contact).

## Verdict: CHANGES_REQUIRED (two LOW test gaps and one MEDIUM layout regression; no data-integrity defect)

## Commands and results (reviewer-run, worktree rev143 at bc462626)

Env: repo venv, PYTHONPATH core/src;server/src;apps/windows-studio/src;tests/studio;tests/core, QT_QPA_PLATFORM=offscreen, -p no:cacheprovider, absolute basetemp.
- `tests/studio/test_pack_sustainability_view.py`: 18 passed.
- Committed blobs are LF (worktree is CRLF via autocrlf); no CRLF in blobs.
- Probe (scratch script, deleted): saved a core-valid document, opened it in the page with a pre-existing row "keep":

| File content | Result |
|---|---|
| grade "blow", colour "natural" | opened, shown |
| grade " blow " (padded) | refused, page unchanged |
| grade "" | refused, page unchanged |
| colour "   " | refused |
| grade 5 (non-string) / colour ["a"] | refused |
| grade of 81 chars | refused (setMaxLength truncates, revision differs) |
| grade of 80 chars | opened |
| material_code "MAT-1" | refused with the "cannot show exactly (... material code/grade/colour ...)" message; not dropped |
| unicode / newline in grade | opened, exact |

The revision-id comparison after `_fill` (from V02 of PR #139) catches every non-restorable value: the page never silently rewrites grade/colour/material_code. Verified, PASS on that point. Edge: `_rows` always emits material_code absent (None); a file with material_code is therefore refused, which is correct for now (PL-0508 crosswalk is the place to add it).

## Findings

### MEDIUM-1 Layout: the page already overflowed 1280 px in Turkish and now overflows more
Offscreen, TR, 1280x800: the grid's minimum width is 1694 px with this PR versus 1562 px on base. The scroll area shows a horizontal scrollbar; Grade, Colour and Remove are off-screen at first view, and recycled-content is half cut. The overflow pre-exists (8 columns), but the PR widens it by 132 px and pushes the new inputs plus Remove beyond reach without scrolling. Fix options: shorter column heads / narrower spinboxes, or stretch only the name column and cap widths (e.g. grade/colour min width ~110), or wrap the grid in two lines. (Offscreen rendering has no fonts, so exact pixels need a real-app look; widths above are layout minimums and are font-dependent.)

### LOW-1 Mutation survivors (tests not binding the new behaviour)
Five mutations run on the view:
- swap colour column index to 7: killed. Drop `or None` on colour: killed. Grade not restored from the file: killed.
- Remove `.strip()` on grade: SURVIVED (18 passed). No test enters a padded value.
- Drop the `grade`/`colour` `textChanged -> recompute` connection: SURVIVED. Without it the saved figures/revision go stale after editing only grade or colour (the saved file would not hold what the page shows). Only a test that edits grade, then checks `view.figures` components/revision, kills it.
Add: set `cell(0,7).setText("  x ")` and assert figures grade "x"; set grade text and assert `figures["revision_id"]` changed and status cleared.

### LOW-2 No test for the refusal of unshowable grade/colour/material_code files
The behaviour is correct (see table) but only the generic V01-R1 test covers the path, and not for these fields. Add one parametrized test: padded, empty string, non-string grade, 81 chars, material_code present -> status starts "Cannot open", rows unchanged.

### INFO
- i18n: 4 new TR strings present ("Kalite", "Renk", two placeholders). "Kalite" for Grade is acceptable (could be mistaken for "quality"; "Sınıf/Kalite" would be unambiguous). Existing i18n tests pass.
- Accessibility: names `Grade N`, `Colour N`, ids `packlab.sustainability.rN.c7/c8`, Remove moved to c9, Tab order follows column order through `_place_rows`; the updated tests assert all 10 columns, Tab chain and ids. Fine. The Remove accessible name uses `len(_COLUMNS)` = 9 correctly.
- Max length 80 is a Studio-only limit not in the core validator; core also does not type-check grade/colour (accepts ints/lists). The page's exact-restore check guards it, but a core `isinstance(str)` check would be the proper home (outside this PR; note for PL-0508/0511).

## PL-0499 acceptance in the Studio, and limits
With this PR the Studio can declare, per component, product contact (checkbox, since #137), material family, grade and colour, round-trip them exactly and carry them into the revision id. That covers the declaration half of PL-0499. Remaining limits, so PL-0499 should stay `[ ]` or be marked partial:
- material_code (ERP code) is not editable on the page; refused on open (waits for PL-0508).
- Grade/colour are free text, not validated against a vocabulary; family is a fixed enum; no resin density/melt-index style engineering fields.
- Chemical compatibility is intentionally absent; it must come from FormuLab (PL-0511), not implemented or claimed here.
- Not checked in the real app window (offscreen only); layout finding above needs a real-app look at 1280 px TR/EN.
- Server/ERP export of the new fields beyond the sustainability JSON not reviewed here.

## V01-R1 (head 416f7f84)

Verdict: PASS (one LOW remaining, one cosmetic nit).

Reviewer-run, same env: `test_pack_sustainability_view.py` 24 passed; mypy on the view: no issues.
- MEDIUM-1 fixed: offscreen layout minimum width at 1280 px is now 1188 px in TR and 1182 px in EN (was 1694 / base 1562); all 10 columns get real widths (TR: name 90, grade/colour 88, Remove 86). Consistent with the coordinator's real-app check (no scrollbar). The 8-character combo minimum shows truncated family/source text at minimum width; acceptable, the popup lists the full choice.
- LOW-1 fixed for grade: re-run mutations: grade `.strip()` removed -> killed; grade/colour `textChanged -> recompute` removed -> killed; max length 80 -> 800 -> killed (81-char colour case). 
- LOW-2 fixed: the refusal parametrize now covers material_code, padded grade, empty grade, non-text colour, 81-char colour; passing.
- mypy loop-variable clash fixed (`field`).

Remaining:
- LOW (new): removing `.strip()` on the COLOUR only (`cell(row, 8)`) survives all 24 tests; the new test trims only the grade value. Add `"  natural "` -> `"natural"` to `test_grade_and_colour_edits_recompute_and_are_trimmed`.
- Nit: `self._grid.setColumnStretch(0, 1)` now appears twice in `__init__` (one is redundant).

PL-0499 acceptance limits are unchanged from V01 above (Studio declaration half only; material_code editing waits for PL-0508; chemical compatibility from FormuLab PL-0511; not checked by me in the real app).

## V01-R2 (PR #146, head 4787c656)

Verdict: PASS. Both V01-R1 items are closed.

Diff vs base 39bb238f: view -1 line (duplicate `setColumnStretch(0, 1)` removed; one remains), test +2/-1 (colour set to `"  natural "`, asserts stored colour `"natural"`).
Reviewer-run: `test_pack_sustainability_view.py` 24 passed. Mutations: colour `.strip()` removed -> now killed (1 failed); grade `.strip()` removed -> still killed. No findings remain from V01.
