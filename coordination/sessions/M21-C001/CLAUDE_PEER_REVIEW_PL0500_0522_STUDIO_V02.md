# CLAUDE_PEER_REVIEW: PL-0500 / PL-0522 Studio "Pack Sustainability" accessible rows (PR #139) - V02

- Reviewer: independent Claude Code reviewer subagent (did not author the change)
- PR: #139, branch `fix/pl-0500-sustainability-accessible-rows`, reviewed head `2a30c2db`, base `origin/main` `8dd8ee41`
- Scope: `apps/windows-studio/src/packlab_studio/pack_sustainability_view.py` (+49/-34),
  `i18n.py` (+4/-2), `tests/studio/test_pack_sustainability_view.py` (+30/-12).
  Core `packlab_core/pack_sustainability.py` unchanged.

## Verdict: PASS

The QTableWidget is replaced by a `QGroupBox` + `QGridLayout` of plain widgets. The defect
being fixed (cell widgets not exposed to accessibility) is resolved: reviewer walked
`QAccessible.queryAccessibleInterface(view)` offscreen after a middle-row removal and every
row input and Remove button was reachable with the expected name (`Component 1` ..
`Recycled content (%) 2`, `Remove component 1/2`). Row add/remove/refill, figures, release
block and the #137 open/restore refusal paths behave as before.

## Commands and results (reviewer-run, worktree at 2a30c2db)

Env: repo venv, `PYTHONPATH=core/src;server/src;apps/windows-studio/src;tests/studio;tests/core`,
`QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`, absolute `--basetemp` under `.claude/scratch/`.

- `pytest tests/studio/test_pack_sustainability_view.py tests/studio/test_studio_visual_polish.py tests/studio/test_navigation.py tests/core/test_pack_sustainability.py` -> 68 passed
- `ruff check` on the 3 changed files -> All checks passed
- `ruff format --check` on committed blobs (`git show HEAD:path | ruff format --check --stdin-filename path -`) -> all 3 already formatted
- `mypy pack_sustainability_view.py` -> no issues
- Removed i18n keys `"declared for "`, `"of the pack mass"`: no remaining callers. `"Remove selected"`
  key is kept (still used by `batch_render_dialog.py`). New keys `Components of one sales pack`,
  `Remove`, `Remove component`, and the `{pct}` format string are present once each; TR
  `"%{pct}"` places the percent sign correctly for Turkish.

## Reviewer probes (offscreen script, not in Git)

- Accessibility tree walk: all 16 row names reachable after removing row 0 of 3; ids renumbered
  `r0..r1`, names suffixed with the new row number.
- Layout: group `sizeHint` height after 3 rows -> remove one = 109 px, identical to a fresh
  2-row page (109). The grid keeps an empty trailing row (`rowCount` 4) but it takes no space;
  no visual gap.
- Stale widgets: removed widgets stay children of the group until the deferred delete runs
  (one event-loop turn); gone afterwards. Connections die with the deleted widgets.

## Mutation probes (test_pack_sustainability_view.py, source restored after each)

| Mutation | Result |
|---|---|
| skip `_place_rows()` in `remove_component` | killed (1 failed) |
| drop `setAccessibleName` in `_place_rows` | killed (1 failed) |
| accessible name set to constant `"x"` | killed (1 failed) |
| Remove lambda always removes the last row | killed (2 failed) |

## Findings

- LOW-1 (pre-existing, not a regression): keyboard Tab order. Row widgets are reparented after
  the page is built, so they join the end of the focus chain: Tab goes recyclability -> Add ->
  Open -> row inputs. Origin/main (table) had the same tail order for cell widgets (measured:
  `components, add, remove, open, r0.c0 ...`). Follow-up: in `_place_rows` chain
  `QWidget.setTabOrder` from `recyclability` through each row to `add_button`.
- LOW-2: `remove_component` / `_fill` leave removed widgets visible and in the accessibility
  tree until the deferred delete; calling `widget.hide()` before `deleteLater()` would make
  removal immediate for assistive tech. Cosmetic.
- LOW-3: the new test checks object names, the row-number suffix and the parent widget but not
  the column text of the accessible name, nor the `QAccessible` tree itself (the reviewer probe
  above did). Acceptable; the parent check is a sound proxy for the table defect.
- No `ponytail`/simplification concerns; diff is minimal for the defect.

Limits: offscreen Qt accessibility only; real Windows UI Automation (Narrator / Inspect)
was not exercised by this reviewer.


## V03 (PR #141, head 394ba1b0)

Reviewer: CLAUDE_PEER_REVIEW (independent; own findings, not CHATGPT_AUDIT or CODEX_PEER_REVIEW). Base 12c919ce.

Verdict: PASS

- LOW-1 (Tab order): `_place_rows` chains recyclability -> every cell in row-major order -> add_button via `QWidget.setTabOrder`. Spin boxes and combos resolve through their focus proxy, so the nested line edits stay adjacent and the chain is intact. Remove and refill re-run `_place_rows`, so nothing is left stale.
- LOW-2 (hide before deleteLater): `hide()` is added in `remove_component` and in the refill loop. A hidden widget hands focus on at once. Newly added rows are not affected, because the layout shows them.
- Checks (run by me in worktree rev141): focused pytest (test_pack_sustainability_view, test_project_writer_lock, test_project, test_studio_visual_polish) gave 43 passed. ruff format and ruff check on the committed blobs are clean. mypy on the two source files is clean.
- Mutation: removing `hide()` makes the new test fail. Removing both setTabOrder calls makes it fail. Removing only the per-widget `setTabOrder(previous, widget)` line is NOT caught (18 passed), because the final link to add_button still holds and Qt's default creation-order chain already equals row order in these scenarios.
- LOW-3 (test strength, non-blocking): the Tab assertion cannot tell a missing per-cell chain from a correct one. A test that adds a row, reorders or removes a middle row, and then compares the chain would discriminate.
