# CLAUDE_PEER_REVIEW: OwnerDev refresh running-app guard (PR #82), V01

Reviewer: Claude (independent source reviewer, read-only). The builder PR description was not taken as evidence; everything below I checked myself.
Diff: origin/main...origin/fix/owner-dev-refresh-running-app (one commit, 9fa9fcde1e079bdc39e5406d32a3fbc2a2d8306d). Files: tools/dev/post_codex_owner_dev_refresh.ps1, tools/dev/update_owner_dev_current_runtime.ps1, tests/ci/test_owner_dev_launcher_contract.py.
I did not run the refresh or deploy scripts against the real OwnerDev root.

## Verdict: PASS_WITH_FINDINGS

The change is correct, safe to merge, and better than the current state. It does not fully remove the half-deployed state; see F1.

## Root cause: confirmed
- tools/dev/build_owner_packlab_exe.ps1:104 bakes SourceCommit and RuntimeId into the launcher. Line 111 then atomically swaps it into OwnerDev\launcher\PackLab.exe. From that point the new launcher is live.
- tools/dev/PackLabOwnerLauncher.cs:26 and :52-56 read OwnerDev\current\owner-dev-runtime.json. If deployedSha != ExpectedSourceCommit or manifestRuntimeId != RuntimeId, it throws "Owner runtime manifest is invalid or has no successful smoke result."
- post_codex_owner_dev_refresh.ps1 runs the steps in this order: build launcher (L43), Desktop EXE copy (L45), current switch (L47). A refusal at L47 because Studio is running leaves the new launcher next to the old current, and Studio cannot start. That matches the reported symptom exactly.
- The -eq to -like change is a real fix. apps/windows-studio/src/packlab_studio/shell.py:449 sets the title to "PackLab Studio <em-dash> <name>[*]". Qt shows the [*] as "*" when the project is modified. Under -eq, a running Studio with a project open, or with unsaved changes, was not detected as a window. It was only caught by the CIM command-line check, and only when launched from current\.

## Checks performed
- PowerShell parse: I parsed both branch scripts and the origin/main current script with System.Management.Automation.Language.Parser (Windows PowerShell 5.1). All three had 0 errors.
- Escaping: Join-Path of C:\x\OwnerDev and current, plus a single-quoted backslash, gives C:\x\OwnerDev\current\ (verified). A backslash inside single quotes is literal, so it is correct. The trailing separator stops current-stage-* and current2 from false-matching.
- Wildcard: the pattern "PackLab Studio*" has no bracket or ? metacharacters. Verified: it matches "PackLab Studio", "PackLab Studio*" and "PackLab Studio - x*". Plain -eq did not match "PackLab Studio*".
- What the guard catches: a Studio window with any title, plus any process whose command line contains OwnerDev\current\. That includes the pythonw child of the launcher, because the launcher starts current\.venv\Scripts\pythonw.exe. The launcher itself returns once the window is stable (PackLabOwnerLauncher.cs:73-105).
- "Nothing was changed." is accurate. The only step before the guard is git fetch (AllowPublishedCommit), which only touches refs. Engine staging (L28) and everything after it run after the guard.
- Tests: uv run --locked python -m pytest tests/ci/test_owner_dev_launcher_contract.py -q on 9fa9fcde gave 7 passed, 1 failed. The failure is test_compatibility_current_runtime_switch_keeps_only_current_release, which got "A PackLab Studio window is running; refusing..." because a PackLab Studio window was open on this machine (see F2). The failure comes from the environment, not from the code.
- CI: when I checked, PR #82 had "Scan tracked repository for signing material" = SUCCESS and "Locked Python quality" with no conclusion yet. CI result: NOT_VERIFIED.

## Findings

F1 (MEDIUM): the guard narrows the half-deploy window but does not close it. The guard runs at L19-22. The point of no return is the launcher swap at L43 (build_owner_packlab_exe.ps1:111). Between the two sit engine staging and update_owner_dev_runtime.ps1 (uv sync --locked plus a source-mode Studio smoke test), which takes minutes. If the owner opens PackLab in that time, the L47 switch still refuses, and the old failure comes back: new launcher, old current, "manifest is invalid". After the swap there are other ways to fail as well:
  - refresh_owner_packlab_shortcuts.ps1:46-55: copying or MoveFileEx-ing the Desktop PackLab.exe can fail.
  - update_owner_dev_current_runtime.ps1:30-62: copy or verification failures.
  - A process started from current\ between L45 and L47.
  Minimal fix: run the same check again immediately before L43, for example by putting the three lines into a function called twice. That shrinks the race from minutes to seconds. A complete fix would be either:
  - (a) If L45 or L47 fails, rebuild the launcher for the runtime that current still points to. current\owner-dev-runtime.json has source_commit and runtime_id, and the fingerprint-reuse path makes this cheap.
  - (b) Print a clear recovery line: "close PackLab and re-run refresh". A re-run already recovers, because each run creates a new runtime ID and the launcher is rebuilt.
  Until this is fixed, the comment at L16-18 slightly overstates the guarantee.

F2 (LOW, test isolation): test_compatibility_current_runtime_switch_keeps_only_current_release (tests/ci/test_owner_dev_launcher_contract.py:537-620) runs the real update_owner_dev_current_runtime.ps1. That script checks every process on the machine for a "PackLab Studio*" window. On a developer machine with Studio open, the test fails, and I reproduced this. -like widens the trigger compared with -eq: with -eq, a Studio window with a project open did not trip it. CI runners have no Studio, so CI stays green. Do not add an environment-variable bypass to the production script, because that weakens a safety guard. Simplest fix: at the start of the test, run the same Get-Process title probe and call pytest.skip("PackLab Studio is running on this machine; the switch script refuses by design") if it matches. That way a local run reports SKIPPED instead of a misleading failure. Leaving it as-is is defensible, because the refusal is the intended behavior, but it will keep producing false-alarm failures for the owner and agents.

F3 (LOW): the contract asserts are text-only and partly weak (test file L43-47).
  - post.index("Nothing was changed.") < post.index("update_owner_dev_runtime.ps1") proves ordering against the runtime deploy. It does not prove ordering against engine staging or build_owner_packlab_exe.ps1, which is where the harm happens. Assert against "build_owner_packlab_exe.ps1" too, or instead.
  - The asserts would also pass if the strings appeared only in a comment.
  - No test exercises the post-refresh guard at runtime. That is acceptable, because running it would deploy.

F4 (LOW): possible false positives from the "PackLab Studio*" pattern. Any top-level window whose title starts with "PackLab Studio" matches. Examples are Notepad on "PackLab Studio notes.txt" (Notepad titles lead with the file name), or Explorer on a folder named that way. The failure is safe (it refuses, nothing changes), but the message "PackLab is running" would be misleading. Optional tightening:
  - Match the exact title, the em-dash project form, and the "*" modified form, or
  - Also require ProcessName -like python* (OwnerDev Studio runs under pythonw).
  Not required for merge.

F5 (LOW, pre-existing, scope note): the check fails open. Get-CimInstance with -ErrorAction SilentlyContinue returns an empty list on WMI failure, and then the guard passes silently. The same pattern was already in update_owner_dev_current_runtime.ps1:24 and :83. The window check still covers the common case.

F6 (INFO, out of scope, same root class): PackLabOwnerLauncher.cs:194 HasVisibleStudioWindow still uses exact title == "PackLab Studio". If Studio changes its title during the startup-stability window of the launcher, for example when it reopens a project or marks it modified, the launcher would report "window exited or became hidden during startup". Consider StartsWith in a follow-up. This needs its own launcher rebuild and test, so it is not part of this PR.

F7 (INFO, pre-existing): test file line 633 raises SyntaxWarning "invalid escape sequence" for C:\o\current. That line is not in this diff. It should become a raw string or use an escaped backslash at some point.

## Summary
- Root cause: confirmed.
- Fix: correct and fails safe.
- Parse: clean.
- Tests: 7/8 pass locally; the 1 failure is environmental (F2).
- CI: NOT_VERIFIED (still pending).
- F1 should be addressed: at minimum, re-check right before the launcher build. F2 and F3 are cheap test hardening.
