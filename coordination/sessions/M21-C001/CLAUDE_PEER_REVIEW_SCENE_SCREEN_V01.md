# CLAUDE_PEER_REVIEW: PR #87, Scene / Objects as its own full-window screen (V01)

Reviewer: Claude Code independent reviewer (subagent). Read-only. These are my own findings, not a builder or tester report.
Branch: feat/ui-scene-focus-layout, head fe3c6cde. Base origin/main 9e1f957c. Diff: git diff origin/main...HEAD, 8 files, +194/-23.

## Verdict: CHANGES_REQUIRED

Two medium defects affect exactly what the owner asked for ("only the parts on screen", "the normal layout should look better"). Each needs a fix of one to three lines. Everything else passes.

## Evidence I produced myself
- pytest, QT_QPA_PLATFORM=offscreen, worktree sources: test_viewer_state_persist, test_studio_visual_polish, test_workspace, test_project_parts, test_jobs, test_m06_r01, test_shell, test_navigation, test_preferences, test_project_menus, test_labels_per_part, test_measure_design, test_model_viewer, test_real_app_startup, test_scan_part_roles, test_upright_parts_and_scale_cache, test_owner_dev_branding. Result: 183 passed in 268 s.
- Probe scripts (scratchpad probe_scene.py and probe2.py) run against the real StudioMainWindow. They cover: opening without a project, a job started while the screen is open, repeated open/close, switching and closing the project while open, shortcut duplicates, closing the window while open followed by a restart, an old saved dock_state that has the Scene dock visible, the pinned viewer, and timing.
- Offscreen renders at 1280x720 in en and tr (scratchpad normal_en/tr.png, parts_en/tr.png). Offscreen fonts show as boxes, so I could check structure but not real text width.

## Findings

1. MEDIUM: an old saved layout brings back an empty "Scene / Objects" dock.
   - Where: shell.py:993 restoreState, workspace.py:57 (the SCENE dock still exists, with a placeholder QLabel as its widget).
   - Before this PR, _reveal_scene_panel showed the Scene dock every time a project with scans opened. The owner's saved preferences dock_state therefore very likely has it visible.
   - Probe result: a saved state with Scene visible, restored on the next start, gives SCENE visible = True, and its widget is a QLabel that reads 'Scene / Objects'. So the first start after the upgrade shows an empty labelled panel on the left. That is the "looks bad" problem the owner reported.
   - The dock is also still listed in QMainWindow.createPopupMenu() (right-click on the dock area). The probe returned ['Scene / Objects', 'Properties / Inspector', 'Jobs (idle)', 'Logs'], so the empty dock can be switched back on from there.
   - Fix: after restoreState call `self.workspace.docks[DockId.SCENE].hide()`, and call `toggleViewAction().setVisible(False)` on the SCENE dock (or stop creating it). Add a test that restores a state with Scene visible.

2. MEDIUM: Back hides the Jobs dock while a job is still running.
   - Where: shell.py:839-849 close_parts_screen and workspace.py:99 _update_jobs_dock.
   - Jobs shows itself when a job starts, including while the parts screen is open. Combine, place and merge start jobs from this screen. Back then restores the visibility saved before the screen opened, which was hidden.
   - Probe result: job started while open gives Jobs visible = True. After Back: job active = True, Jobs visible = False. The owner loses the progress display on the normal pages while the job runs.
   - A related point: the "only the parts" screen does get the Jobs dock on top of it when a job starts. That is probably acceptable, since it shows progress, but it is not documented.
   - Fix: in close_parts_screen, leave JOBS visible if `self.job_manager.active_jobs()` is non-empty, or call `self.workspace._update_jobs_dock()` after restoring. Add a test.

3. LOW: a part picked on the parts screen does not reach a pinned Model Viewer.
   - Where: shell.py:862-870.
   - While the screen is open, _show_part returns early, before the code that unpins the viewer and loads the part. On Back, _show_part(*shown) runs with scene_panel.owner_action False, so `viewer.pinned and not owner_action` returns early.
   - Probe result: viewer pinned, owner picks Body on the parts screen, Back. The viewer stays pinned and still shows the old model.
   - Before this PR, the owner's click on a part replaced the pinned model ("stays until they pick a part again"). Measure and Labels do follow the pick (measure.part_key = body), so only the viewer is affected.
   - Fix: record whether an owner action happened while the screen was open, and on Back unpin and load if it did.

4. LOW: the View > Scene / Objects action is enabled at startup when no project is open.
   - Where: shell.py:1065-1066 and 388.
   - _sync_project_state runs before _build_menus, so the `hasattr` guard skips the update. The probe showed the navigation button disabled but the action enabled.
   - Ctrl+Shift+O then does nothing, without saying why (open_parts_screen returns because layout is None). No crash.
   - Fix: call `self.parts_action.setEnabled(self.project_manager.layout is not None)` in _build_menus.

5. LOW: pages that open themselves stay hidden behind the parts screen.
   - Where: shell.py:948, 970, 1040, 1122.
   - navigation.navigate(...) calls do not close the parts screen. Examples are build with navigate=True, _open_in_viewer, family export and recovery accept. If one fires while the screen is open, the page changes but stays invisible behind it.
   - Most of these start from the pages, so the effect is small. Consider calling close_parts_screen() from route changes, or document the behaviour.

6. LOW / NOT_VERIFIED: Turkish button widths.
   - In the 1280x720 tr render, the Scene panel is fixed at about 480 px. The grid cells for "Kapağı gövdeye yerleştir" and "Birleştirmeyi iptal et" are 236 px against size hints of 302 and 278 px. "Yine de birleştir - ..." is 640 against 794.
   - The size hints come from offscreen box glyphs, which are wider than Segoe UI, so real clipping is NOT_VERIFIED.
   - QPushButton clips text instead of eliding it. This needs a screenshot from the real app in Turkish.
   - The status column in the tree is cut off by design; a tooltip shows the full text.

## Checks that passed
- Opening without a project is refused (guard at shell.py:826). The navigation button follows project availability.
- Dock visibility is saved on open and restored on Back. SCENE is never restored. Repeated open/close (3x, then 5x timed) leaves the state consistent.
- Switching or closing the project while open: ScenePanel's listener, registered first, refreshes before _reveal_scene_panel closes the screen. The pages get the new project's part and no stale paths.
- Closing the window while open: project_manager.close() in closeEvent fires the listener and closes the screen before saveState. After a restart, Logs (visible before the screen opened) was visible again and the parts screen was not open. The current index is not persisted, which is correct.
- Shortcuts: Ctrl+Shift+O is unique among QActions (Ctrl+Z, Ctrl+Y, Ctrl+Shift+O). No QShortcut conflicts found by grep.
- No code path calls docks[DockId.SCENE].show() or expects ScenePanel inside the dock any more (grep). test_floating_dock_off_screen still shows the SCENE dock, but that only tests redocking.
- Double read: while the screen is open only parts_viewer reads. Back takes the part from the model_viewer cache (test asserts reads == 1, and my run confirms it). Caveat: _display's cache is bounded by CACHE_POINT_BUDGET. An Assembled view with several multi-million-point clouds can be evicted and read again on Back. That read happens on the worker thread, so the UI does not freeze.
- UI thread cost: open+Back takes about 0.10 s per cycle on the synthetic jar project (refresh plus Labels project_changed on every Back, even when nothing changed). Back alone took 0.011 s. Acceptable, though labels.show_part runs again on every Back.
- Idle Jobs dock: hidden by default (DEFAULT_VISIBLE_DOCKS empty). Nothing found that relies on it being visible at idle; the tests were updated to match. The dock never hides itself again after a job ends (existing behaviour, unchanged).
- i18n: '← Geri', the title 'Sahne / Nesneler' and the hint are translated through translate_widget_tree (verified in the tr run). The action and the navigation button are translated.
- Layout: the normal 1280x720 screen has no empty Jobs band. On the parts screen, the details area scrolls in its own space (QScrollArea) and buttons are in a 2-column grid.

## Tests: is anything tautological?
The new test_scene_objects_opens_as_its_own_screen... checks real visibility, a real background read count and dock restoration. It is not tautological. Missing: tests for findings 1, 2 and 3 (legacy dock_state, a job running across Back, pinned viewer plus a pick on the parts screen).

## Not verified
Real-font Turkish rendering on Windows (finding 6), a real-app visual check, real large-cloud cache eviction timing, and GitHub Actions (none checked for this PR).
