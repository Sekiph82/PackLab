# CLAUDE_PEER_REVIEW: PR #87, Scene / Objects full-window screen (V02 re-review)

Reviewer: Claude Code independent reviewer (subagent), read-only. My own findings, not a builder/tester report.
Branch feat/ui-scene-focus-layout, head 30cd7de0 (fix for V01), base origin/main 9e1f957c.
Fix diff: git show 30cd7de0 -- shell.py +9, workspace.py rename, test_viewer_state_persist.py +47.

## Verdict: PASS (two LOW non-blocking notes; finding 6 stays NOT_VERIFIED)

## Evidence I produced
- pytest offscreen (venv python, PYTHONPATH core/src;apps/windows-studio/src;server/src): test_viewer_state_persist, test_workspace,
  test_studio_visual_polish, test_project_parts, test_shell -> 39 passed in 151.6 s.
- Probe (scratchpad probe_v02.py) on the real StudioMainWindow: not open at startup; route change closes the screen;
  navigating to the current route keeps it open (navigate() emits only on change); 3 open/close cycles end closed.

## V01 findings
1. FIXED. shell.py:1002 hides SCENE right after restoreState; shell.py:758 hides its toggleViewAction (removes it from
   createPopupMenu and View). reset_to_default (workspace.py:78-81) keeps SCENE hidden (DEFAULT_VISIBLE_DOCKS empty).
   No other .show() of SCENE. Test saves a real state with SCENE visible and restores it - not tautological.
2. FIXED. shell.py:855 calls workspace.update_jobs_dock() after restoring dock visibility; it shows JOBS when
   active_jobs() is non-empty (workspace.py:89-99). Test monkeypatches active_jobs and undoes before close.
3. FIXED. shell.py:870-871 unpins the Model Viewer when the owner picks on the parts screen (owner_action True only);
   refresh-driven re-emits do not unpin. On Back, _show_part loads the part. A later build result
   (_open_in_viewer sets pinned=True before navigate) still wins, correct.
4. FIXED. shell.py:390 sets parts_action enabled from project_manager.layout in _build_menus; later project changes
   go through _sync_project_state (shell.py:1074-1075, guard now passes).
5. FIXED for route changes. shell.py:756 connects route_changed -> close_parts_screen.
6. NOT_VERIFIED, not made worse: the fix commit touches no ScenePanel widths, buttons or translations.

## Recursion / startup / open checks (requested)
- No recursion: close_parts_screen sets central_stack index 0 (shell.py:847) before _show_part and dock restore, so any
  re-entrant call returns at the parts_screen_open guard. _show_part, measure.show_part and labels.show_part do not
  navigate (navigate() is only called in shell.py:956, 978, 1006/1008, 1049, 1131 plus panel/builds/mask route_requested).
- Startup: _wire_scene_panel (shell.py:342) runs before _restore_preferences (345) navigates; the slot sees index 0
  and returns before touching docks or update_jobs_dock. navigation_panel.select_route re-emits the same route,
  which navigate() does not re-emit.
- Opening: open_parts_screen does not navigate; refresh -> part_selected -> _show_part does not navigate.
- Rename: no remaining caller of _update_jobs_dock (grep over the repo: only update_jobs_dock at workspace.py:46-49,89
  and shell.py:855).

## New notes (LOW, non-blocking)
A. Background route changes now pull the owner off the parts screen. Auto-build after a phone import
   (shell.py:700-708) navigates to RECONSTRUCTION when the current route is CAPTURE_INBOX, and a finished build
   (shell.py:965-971) opens the Model Viewer when the current route is RECONSTRUCTION. Both now close the parts
   screen while the owner may be mid-combine/merge. No state is lost (Back/reopen restores), but it conflicts with the
   intent at shell.py:699 ("a phone transfer must not pull them off"). Optional: pass navigate=False / skip the
   viewer jump when parts_screen_open.
B. Same-route self-opens do not close the screen, because navigate() emits only on change (navigation.py:194-196).
   E.g. recovery accept to MEASURE_DESIGN while the hidden current route is MEASURE_DESIGN. Practically unreachable
   now (recovery dialog follows a project switch, which already closes the screen); note only.

## Not verified
Real-app visual check, real-font Turkish widths (finding 6), GitHub Actions for this PR.
