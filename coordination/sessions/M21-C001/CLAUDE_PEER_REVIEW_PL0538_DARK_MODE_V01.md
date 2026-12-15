# CLAUDE_PEER_REVIEW PL-0538 Studio dark mode V01

- Reviewer: independent Claude Code reviewer (did not author the implementation or TASKS.md)
- Scope: `git diff ae0595d9 9d3c3e22` (branch pl0538-dark-mode), commit 9d3c3e22
- Files: apps/windows-studio/src/packlab_studio/{appearance.py (new), shell.py, navigation.py, project_parts.py, i18n.py}, tests/studio/test_appearance.py
- Verdict: **PASS_WITH_FOLLOWUPS** (source level). Owner real-app check in both modes remains NOT_VERIFIED by this review and is a task requirement, so PL-0538 should stay `[ ]` until it is recorded.

## Evidence I ran (my own)

- `tests/studio/test_appearance.py`, QT_QPA_PLATFORM=offscreen: 18 passed.
- Same file, QT_QPA_PLATFORM=windows (real Windows theme, style windows11): 18 passed (the scheme/palette assertions are only live on this platform).
- Regression, offscreen: test_build_fast_preset, test_project_menus, test_project_parts, test_studio_visual_polish, test_navigation: 55 passed.
- Live probe, QT_QPA_PLATFORM=windows, `StudioMainWindow(settings_path=<scratch ini>)` with `ui/language=tr`:
  - Menus: `&Dosya, Dü&zen, &Görünüm, &Yardım`; View menu: `Sahne / Nesneler, İşler (boşta), Gö&rünüm teması` - no mnemonic clash (`R` is unique in the View menu; dock toggles carry no mnemonic).
  - Appearance menu and Settings combo both show `Windows'u izle / Açık / Koyu`.
  - Settings combo `activated(dark)` -> menu "dark" checked, colorScheme Dark, app Window #1e1e1e, ini `ui/appearance=dark`; navigation list Base #2d2d2d / Text #ffffff.
  - Menu "light" -> combo currentData light, Window #f3f3f3, nav Base #ffffff (live switch, no restart).
  - Menu "system" -> ColorScheme.Unknown requested, Qt resolved to Light on this machine (Windows app mode light).
- Scratch basetemp and probe folder deleted afterwards.

## Checks

- Hard-coded colours (grep of every module for `#rrggbb`, `QColor(`, `GlobalColor`, `setStyleSheet`, `setForeground/Background`, `color:`, `style=`, `<font`, `setPalette`): the only stylesheet colour (project_parts.py:279) now comes from `status_color('error')`; the navigation heading `setForeground(placeholderText)` (a build-time cached brush) was removed. Remaining literals are self-contained canvases that fill their own background and pick their own pens, so they read the same in both modes: viewport.py:859-1199 (#101820 canvas), design_review.py:27/300, mask_correction.py:42/52 (#292929), shelf_lineup.py:181-198, shipping_case_view.py:276 (white dieline sheet), packaging_library_contact_sheet.py:197-286 (light tiles with dark text), packaging_library_browser.py:1380-1382 (lightGray placeholder, darkGray text). QR (capture_inbox.py:44) is a segno PNG with white light modules, so it stays scannable. No rich-text HTML colours, no QtCharts/matplotlib, no app-level stylesheet.
- Stale palette caching: none found. `_HeadingDelegate.initStyleOption` (navigation.py:590-596) reads `option.palette` at paint time; the confirm dialog stylesheet is computed when the modal dialog is created (the appearance cannot change while it is open).
- Sync/persistence: `set_appearance` (shell.py:474-484) normalizes, applies, saves `ui/appearance`, updates combo and exclusive action group; startup applies the stored value before the views are built (shell.py:203-208). Verified both directions live.
- Translation: new strings present in `TURKISH`; no duplicate keys in the dict (942 keys, AST check); `Light`/`Dark` do not collide with another existing UI string today.
- Contrast: status pairs meet WCAG AA 4.5:1 on #ffffff/#f3f3f3/#202020/#2b2b2b (test), and the real dark window #1e1e1e is darker than the tested dark backgrounds, so contrast only improves. Contrast formula matches WCAG 2 (0.03928 threshold, 2.4 exponent).

## Findings

1. **LOW - transparent user artwork previews may vanish in dark mode.** labels_view.py:1427-1435 (`_show_artwork`) and package_families_view.py:707-709 put the user's PNG/SVG artwork straight on the page background. Label artwork is very often dark ink on a transparent background, which becomes nearly invisible on #1e1e1e. Not a hard-coded colour, but it is a "painted preview keeps readable colours" case from the task text. Suggested follow-up: draw the artwork onto a light (white or checkerboard) backing pixmap, as shipping_case_view.py already does for the dieline.
2. **LOW - CI cannot see the real scheme switch.** test_appearance.py:30-34 only asserts `colorScheme()`/`is_dark()` when `platformName()=="windows"`; under the offscreen CI the scheme tests reduce to checking the module variable `_requested` (close to tautological). Acceptable given Qt's offscreen platform ignores the hint, but the evidence for the real switch is the local windows-platform run above plus the pending owner check; record that in the acceptance note.
3. **LOW - test gaps.** No test for the Settings combo -> menu direction (only menu -> combo, test_appearance.py:78-82); no test that the heading delegate leaves page items (UserRole data set) untouched; no test of the Turkish labels; no guard against new hard-coded light colours (e.g. a grep-based test with an allow-list of the self-contained canvases above). I verified the first three manually (see probe); they are worth pinning.
4. **INFO - `Açık` is ambiguous in Turkish** (also "open"). In the Appearance menu/combo context it reads correctly; `Açık tema` / `Koyu tema` would remove any doubt. Owner's call.
5. **INFO - magic role number.** navigation.py:592 uses `0x0100` while navigation.py:549 uses `Qt.ItemDataRole.UserRole` for the same role; consistent with existing code at :514/:559, harmless.
6. **INFO - "Follow Windows" depends on Qt resolving `ColorScheme.Unknown` to the OS setting.** Verified it resets to the system scheme on this machine (light app mode); the dark-app-mode path is part of the owner real-app check.

## Status

- Source review: PASS_WITH_FOLLOWUPS (no blocking defects; findings 1-3 are follow-ups).
- Owner real-app check in Light and Dark (and Follow Windows with Windows set to dark): NOT_VERIFIED - required by the task text before `[x]`.
