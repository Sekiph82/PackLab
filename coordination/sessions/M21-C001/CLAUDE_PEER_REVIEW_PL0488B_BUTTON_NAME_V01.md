# CLAUDE_PEER_REVIEW: PL-0488 (b) button rename (PR #178)

Reviewer: Claude Code independent source reviewer (read-only, no edits to source, TASKS or commits).
Scope: `gh pr diff 178` (head 41aea2a6, branch pl0488b-button-name, base main). Worktree HEAD equals the PR head.
Verdict: **PASS_WITH_FOLLOWUPS**

## Diff reviewed
- `apps/windows-studio/src/packlab_studio/measure_view.py` (~L450-456): button text `tr("Neck finish…")` -> `tr("Match neck to catalogue…")`, objectName `neck-finish` and slot unchanged.
- `apps/windows-studio/src/packlab_studio/i18n.py` (L208): key `"Match neck to catalogue…"` -> `"Boynu kataloğumla eşleştir…"`.
- `tests/studio/test_neck_finish_view.py` (L1): docstring only.
- `TASKS.md` (L925): PL-0488 progress text only; checkbox stays `[ ]`.

## Checks
1. Old key "Neck finish…" (U+2026): no remaining use in any .py/.md/.ts/.json in the worktree except the historical quote at `coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0488B_NECK_STUDIO_V01.md:15` (a read-only review record, acceptable). No stale i18n entry (`"Neck finish…" in TURKISH` is False at runtime). PASS.
   Unrelated "Neck finish" (no ellipsis) remains in use and has its own entry: `measure_view.py:139,1023`, `i18n.py:209` ("Ağız ölçüsü (boyun)"). PASS.
2. New key is translated: `TURKISH["Match neck to catalogue…"]` = "Boynu kataloğumla eşleştir…"; `tr()` under `_current="tr"` returns it (verified at runtime, UTF-8). The ellipsis in source, i18n key and lookup is the same U+2026 character. Turkish reads acceptably (accusative "boynu", instrumental "kataloğumla", imperative "eşleştir"). PASS.
3. TASKS note: the only changed line is the PL-0488 progress paragraph. `git diff origin/main -- TASKS.md` shows exactly one removed and one added line, both `- [ ] **PL-0488**`. No `[x]` flip anywhere in the PR; PL-0488 stays open with "OPEN: part (c) and real owner bottles". PASS.

## Tests run
`PYTHONPATH="core/src;apps/windows-studio/src;." QT_QPA_PLATFORM=offscreen C:/Users/sekip/Desktop/PackLab/.venv/Scripts/python.exe -m pytest -q -p no:cacheprovider --basetemp C:/Users/sekip/Desktop/PackLab/.claude/scratch/rev178 tests/studio/test_neck_finish_view.py tests/ci/test_pl0517_capability_reconciliation.py`
Result: 9 passed, exit 0.

## Findings (my own, not builder/tester evidence)
- LOW (F1) `tests/studio/test_neck_finish_view.py` never touches the button: there is no `findChild`/`objectName`/button-text assertion (the tests call the view methods directly). The rename is therefore covered by no automated test; a regression to the old label or a missing i18n key would pass CI. Follow-up: assert `view.neck_button.text() == "Match neck to catalogue…"` (and, under `tr`, the Turkish string) in an existing test.
- LOW (F2) `TASKS.md:925` (inside the PL-0488 paragraph) still reads "Measure & Design 'Neck finish...' edits the owner's catalogue" with ASCII dots, describing the label that no longer exists. The same paragraph then says it was renamed, so it is not a false claim, but the historical wording is stale. Suggest a clean-up in the next TASKS note; not a blocker.
- LOW (F3) The "real-app check" recorded in TASKS is on OwnerDev build 61cd6033 (the pre-rename label). The renamed build 41aea2a6 has not been shown in the real app, and no screenshot or artifact is kept. The note does not claim otherwise, so I do not count it as a false claim, but the rename itself is verified only by the runtime string check above, not by a real window. Owner rule is to verify in the real app; a short re-check on the new label would close this.
- INFO (F4) `TASKS.md` M21 STATE line (~L1076) still lists "PL-0488 (b) real-app check" as Next. It is outside this PR's diff and is not contradicted by it, but it will be stale once this is merged.

## Not verified
- The real-app check claimed in TASKS was not re-run by this reviewer (no screen access or OwnerDev run was part of this review).
- No CI run for PR #178 was inspected.

## Summary
The rename is complete and consistent: one key, one lookup, one translation, no stale i18n entry, no checkbox flip, PL-0488 stays open. Requested tests pass (9/9). Follow-ups F1 (add a button-label test) and F3 (real-app check on the renamed build) are recommended but do not block the merge.
