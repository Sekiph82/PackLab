# CLAUDE_PEER_REVIEW PL-0465 empty docks (PR #184) V01

Reviewer: Claude peer reviewer (own findings, not a prior CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Scope: `git diff origin/main...HEAD` on branch pl0465-remove-empty-docks (6 files, +20/-44).

## Verdict: PASS_WITH_FOLLOWUPS

## Checks
1. Residual references: none. A grep of apps, tools, tests and core finds no `DockId.PROPERTIES`, `DockId.LOGS`, `packlab.dock.properties`, `packlab.dock.logs` or "Properties / Inspector". The remaining "PROPERTIES" hits are CMake `set_target_properties` strings and are unrelated. Other tests (test_jobs, test_m06_r01) only use SCENE or JOBS.
2. Lost function: none. Both docks were created in `_create_docks` with a `QLabel(tr(title))` as their widget, because only JOBS got a `JobPanel`. Nothing writes to a Logs widget: there is no log handler and no dock-log reference anywhere in the studio sources. `set_project_available` previously only enabled/disabled the Properties placeholder.
3. restoreState with an old state naming the removed docks: safe. The only restore call is shell.py:1082. Qt's `QMainWindow::restoreState` matches docks by objectName and skips entries for unknown names. The following lines only touch SCENE and JOBS, which still exist, and then `_redock_offscreen_docks` iterates `workspace.docks`. This is based on code reading and Qt semantics. No test exercises a legacy state blob.
4. Removed test `test_closing_on_the_parts_screen_keeps_the_pages_docks`: justified in intent, since it used LOGS as its probe dock. It covered a close-on-parts-screen dock-state save (shell.py ~1326-1329), and that behaviour is still there. Replacement assertions are meaningful. The `test_scene_objects_opens...` test now toggles JOBS via `toggleViewAction` and checks it is restored after Back. The workspace and polish tests assert `set(docks) == {SCENE, JOBS}`, so they would fail if a placeholder returned. The About test triggers the action and asserts `current_route is Route.SETTINGS`.
5. About wiring: `about_action` is added to the Help menu and navigates to `Route.SETTINGS`. SettingsView hosts `AboutView` (navigation.py imports `.version.AboutView`), so the About content exists there. Turkish entry "&About PackLab" is added to i18n, and the two removed keys are dropped. The menu-translation path is the same as for neighbouring actions.
6. CRLF: the diff contains 0 carriage returns.

## Test run
The three requested studio test files: 27 passed (18.2 s). The basetemp folder was deleted (the scratch directory has no rev184).

## Follow-ups (non-blocking)
- F1 (low): the removed close-on-parts-screen test leaves that persistence path without a direct regression test. Add an equivalent using the JOBS dock.
- F2 (low): add a small test that `restoreState` with a legacy state blob naming the removed dock ids does not raise, so the safety claim in check 3 is tested rather than assumed.
- F3 (info): the About action only navigates to Settings and does not scroll to or focus the About section. This is acceptable as stated in the PR.
- F4 (info): the real UI was not checked by this review (offscreen tests only).
