# CLAUDE_PEER_REVIEW — PR #89 feat/ui-main-layout — V01

Reviewer: independent Claude peer reviewer (not the builder). Head 6faa0c86, base origin/main 41d4d33c.
Diff: git diff origin/main...HEAD (12 files, +276/-15).

## Verdict: CHANGES_REQUIRED (one MEDIUM finding, the rest LOW)

## Tests run by the reviewer
QT_QPA_PLATFORM=offscreen, PYTHONPATH=core/src;apps/windows-studio/src;server/src, .venv python -m pytest on
test_studio_visual_polish, test_viewer_state_persist, test_owner_dev_branding, test_build_model,
test_capture_inbox, test_m06_r01, test_workspace, test_project_menus, test_shell: **80 passed (35.9 s)**.
ruff check on the changed files: clean. PR CI at review time: signing scan pass, "Locked Python quality" pending.
Also ran probe scripts (scratchpad probe.py and probe2.py) for keyboard, mouse and invalid-hwnd behaviour.

## Findings

### MEDIUM-1: RelaunchCommand does not work in the owner's real runtime (OwnerDev)
branding.py:82-87 sets RelaunchCommand = `"<dir of sys.executable>\pythonw.exe" -m packlab_studio`.
The owner starts PackLab through the native launcher, which runs
`OwnerDev\current\.venv\Scripts\pythonw.exe tools\dev\owner_packlab_bootstrap.py`
(tools/dev/PackLabOwnerLauncher.cs:36-62). The bootstrap puts the source on sys.path itself
(owner_packlab_bootstrap.py, `sys.path[:0] = ...`) because the runtime venv is built with
`uv sync --no-install-project` (update_owner_dev_runtime.ps1:52). I checked:
`OwnerDev\current\.venv\Scripts\python.exe -c "find_spec('packlab_studio')"` -> **None**.
If the owner pins the running window to the taskbar (which is what this change is for), the pin runs
`pythonw -m packlab_studio`. That fails with ModuleNotFoundError and shows nothing, because pythonw
has no console. Even if the import worked, the pin would skip the launcher's manifest, identity and
smoke checks, its startup log, and the PACKLAB_OWNERDEV_* environment.
In the dev checkout it works only because packlab_studio is an editable install.
Fix: when the launcher started the process (PACKLAB_OWNERDEV_* set), point RelaunchCommand at the
native launcher (OwnerDev\launcher\PackLab.exe, or the Desktop PackLab.exe it resolves to). In other
cases, either leave the relaunch properties unset (set only the AppUserModel ID) or use a command that
is known to import. Add a test for the OwnerDev case.

### LOW-1: the Home key no longer works in the navigation list
navigation.py:458-461 puts a non-selectable heading at row 0. Probe: from Library (row 10) Home stays
on row 10, and from Settings Home does nothing. Qt moves to row 0, which is disabled, so the cursor
does not move. Before this PR row 0 was a page, so Home worked. Up, Down, End and PageUp/PageDown
work and skip the headings correctly. A mouse click on a heading leaves the current page unchanged,
and the string "None" is never emitted as a route.

### LOW-2: Turkish uppercase heading spelled wrong
navigation.py:458 `tr(group).upper()` turns "Üretim" into "ÜRETIM". Turkish needs "ÜRETİM" (dotted
capital İ). Python's str.upper() is not locale-aware. "TARAMA", "TASARIM" and "UYGULAMA" are correct.
Fix: map i to İ when the language is tr, or store the uppercase headings in i18n.py.

### LOW-3 (advisory): window properties are never cleared
Microsoft's taskbar guidance and samples clear the per-window AppUserModel/Relaunch properties
(set them to VT_EMPTY) before the window is destroyed. branding.py never clears them, and neither does
StudioMainWindow.closeEvent. Nothing was observed to break. Consider clearing them in closeEvent.

### LOW-4: the status-bar button can open Jobs on the parts screen
workspace.py:55-60: on the parts screen every dock is hidden. While a job runs, clicking
"N job(s) running" toggles the Jobs dock over the parts screen. Back then restores the state from
before the parts screen and drops that choice (shell.py:853-860). This is cosmetic. The
keep_jobs_dock interaction is correct: the click goes through toggleViewAction().trigger, which emits
triggered, which calls keep_jobs_dock (workspace.py:46-49). A Jobs dock the owner opens from the
status bar therefore stays open after the job ends. The new test confirms that clicking hides a dock
the job had shown, and that the button hides when no job is active.

## Areas that pass
- **Heading items (data None).**
  - set_project_available (navigation.py:494-505) only touches gated route values. Headings keep NoItemFlags (probe: flags 0 before and after).
  - select_route and item_for match on route value.
  - _on_item_changed never receives a heading. Keyboard, mouse and keyboardSearch probes never made a heading current.
  - fit_to_labels includes the headings in sizeHintForColumn. That is harmless: they are shorter, bold, 0.85x size.
  - No other code or test indexes navigation rows by position. test_project_menus._enabled already looks rows up by value.
- **ctypes COM.**
  - PROPERTYKEY: 16-byte GUID + c_ulong (32-bit on Windows).
  - PROPVARIANT: vt + 3 reserved WORDs, then the value at offset 8. Size is 24 on x64 and 16 on x86, which matches the SDK.
  - VT_LPWSTR = 31.
  - IPropertyStore vtable: Release 2, SetValue 6, Commit 7 (GetValue 5 in the test) are correct.
  - WINFUNCTYPE is stdcall, so the code is 32-bit safe.
  - Release runs in a finally block.
  - The unicode buffer stays alive for the SetValue call, and SetValue copies the value.
  - Property IDs are correct: ID 5, RelaunchCommand 2, IconResource 3, DisplayNameResource 4. FMTID 9F4C2855-... is correct.
- **Invalid handles.** Offscreen winId() is 2. Calls with hwnd 2, 1, 0xDEADBEEF, 2**40+7 and -1 all return False and do not crash, because SHGetPropertyStoreForWindow fails. hwnd 0 and non-nt systems return early. The function is called from __init__ for every StudioMainWindow in the 80 offscreen tests and never crashed.
- **No registry or taskbar-database writes.** No winreg/HKEY anywhere in apps/windows-studio/src. Only the documented SHGetPropertyStoreForWindow is used.
- **closeEvent (shell.py:1246-1250).**
  - It does nothing when the parts screen is closed, because _docks_before_parts is None after Back (shell.py:857).
  - The shutdown path is safe. The first close with active jobs is ignored before the restore (1236-1240). The second close from _finish_shutdown restores once and then saves.
  - SCENE is excluded, as in close_parts_screen.
  - The new persistence test exercises this path (LOGS kept).
- **Turkish strings.** The other strings are correct. Turkish needs no plural after a number, so "{count} iş çalışıyor" for both forms is right. No duplicate dict keys ("Scan" already existed at i18n.py:166).

## Not verified
- Real-app evidence that the owner's taskbar now shows the PackLab icon was not checked (computer-use was not allowed). The test sets properties on a real STATIC HWND and reads back the ID and icon resource. It does not show what the taskbar actually renders.
- Pinned-relaunch behaviour on the owner PC was not run. MEDIUM-1 comes from the runtime layout plus the find_spec check.
- CI "Locked Python quality" was still pending.
