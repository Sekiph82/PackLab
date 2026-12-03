# CLAUDE_PEER_REVIEW - fix/nav-accessible-select - V01

Reviewer: Claude (independent source reviewer; not builder/tester, not CHATGPT_AUDIT / CODEX_PEER_REVIEW)
Head: c6c80dab (origin/fix/nav-accessible-select), diff vs origin/main: navigation.py (+8), test_studio_visual_polish.py (+15)
Qt: PySide6 6.11.2, QT_QPA_PLATFORM=offscreen, temp worktree .claude/worktrees/review-nav-a11y (removed afterwards)

## Verdict: PASS

## Evidence
- Requested suite at head: test_studio_visual_polish.py, test_navigation.py, test_shell.py, test_project_menus.py -> 26 passed.
- Red check: navigation.py reverted to origin/main -> test_an_item_selected_by_assistive_technology_opens_its_page FAILS (AssertionError, tests/studio/test_studio_visual_polish.py:371). Test is not tautological.
- Own probe (scratchpad/probe/probe_nav.py) counted route_requested emits on a standalone NavigationPanel, head vs base:
  | action | head | base |
  |---|---|---|
  | select_route(SETTINGS) | 1 emit | 1 emit |
  | select_route same route again | 0 | 0 |
  | mouse click page | 1 | 1 |
  | Key Down / Key Up | 1 each | 1 each |
  | Ctrl+click current (deselect) | 0, current kept | same |
  | item.setSelected(SETTINGS) (a11y) | 1, current=settings | 0, current unchanged (bug) |
  | QAccessibleSelectionInterface.clear()+select(child) on page | 1, opens page | no navigation |
  | same on group heading | 0, nothing selected | same |
  | same / setSelected / selectionModel.select on disabled gated route (no project) | 0, nothing selected | same |
  | mouse click disabled route | 0 | 0 |
  | re-enabled gated route click | 1 | 1 |

## Checks
1. No double navigation - navigation.py:539-543. Qt's QItemSelectionModel::setCurrentIndex sets the current index before it emits selection, so for mouse, keyboard and select_route the selected item is already current and the guard at :541 makes the handler a no-op. The probe confirms exactly one emit per action.
2. No loop through select_route - shell.py:314 connects navigation changes to select_route (setCurrentRow, navigation.py:530). Re-selecting the current route gives 0 emits. The handler only calls setCurrentItem when selection != current, and that path ends in a single currentItemChanged.
3. Headings and disabled items ignored - headings have NoItemFlags (navigation.py:470), and the data(0x0100) guard at :542 also covers them. Disabled gated items (set_project_available, :507-519) never show up in selectedItems(), because Qt rejects or filters selection of non-enabled items. Verified through setSelected, selectionModel.select and the QAccessibleSelectionInterface path.
4. Keyboard and mouse unchanged - same emits as base (table above).

## Findings
- LOW (test coverage), tests/studio/test_studio_visual_polish.py:362-374: only the positive path is tested. Nothing locks in "heading / disabled gated item selected by AT does not navigate" or "one emit per click". The test simulates UIA with item.setSelected rather than QAccessibleSelectionInterface.select. This review verified both, but there is no regression test for them. Not blocking.
- INFO, navigation.py:542: the handler does not check ItemIsEnabled explicitly. It relies on Qt dropping disabled items from selectedItems(). This holds on Qt 6.11.2 (verified). An explicit `item.flags() & ItemIsEnabled` check would be a cheap guard against future Qt changes. Optional.
- INFO (pre-existing, out of scope): the accessible child of a disabled gated item reports state().disabled == 0 on offscreen. Screen readers may announce it as enabled even though selecting it does nothing. Unchanged by this PR.

## Limits
- NOT_VERIFIED: real Windows UIA / Narrator / NVDA on a desktop session (offscreen platform plugin only; no computer-use, per instruction). No CI run inspected.
