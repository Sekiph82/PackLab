# CLAUDE_PEER_REVIEW — PR #89 feat/ui-main-layout — V02

Reviewer: independent Claude peer reviewer. Fix commit 55e419b9, on top of 6faa0c86.

## Verdict: PASS (one new LOW advisory; V01 lows 1, 3 and 4 accepted as noted)

## Tests run by the reviewer
Same 9 files, run offscreen with the same PYTHONPATH: **81 passed (38.6 s)**. The new test is
test_relaunch_runs_the_owner_launcher_not_the_bare_venv, and the visual-polish test now checks "ÜRETİM".
ruff check on the changed files: clean.
PR CI at review time: only "Scan tracked repository for signing material" was listed (pass). I did not see
a completed "Locked Python quality" run, so that check is NOT_VERIFIED.

## MEDIUM-1 (V01): FIXED
- branding.py `relaunch_command()` and `set_window_taskbar_identity` (values: ID always; Relaunch
  command, icon and display name only when a command exists).
- Probes on the owner PC:
  - `relaunch_command(r"C:\Users\sekip\Desktop\PackLab\OwnerDev\current\.venv\Scripts\pythonw.exe")`
    -> `"C:\Users\sekip\Desktop\PackLab\OwnerDev\launcher\PackLab.exe"`
  - An immutable-release path `OwnerDev\releases\<id>\.venv\Scripts\pythonw.exe` gives the same launcher.
  - The dev checkout (`Desktop\PackLab\.venv`) gives `"...\.venv\Scripts\pythonw.exe" -m packlab_studio`,
    and that venv can import packlab_studio (editable install).
- `OwnerDev\launcher\PackLab.exe` has the same SHA-256 as `Desktop\PackLab.exe` (41edea63...). Its
  PackLab.build.json source_commit 41d4d33c matches current\owner-dev-runtime.json, so the pinned button
  starts the same verified launcher the owner uses. The launcher resolves its owner root from the
  `launcher` folder name (PackLabOwnerLauncher.cs:142-143).
- When PACKLAB_OWNERDEV_RUNTIME_ID is set and no launcher is found, the code returns None and sets only
  the AppUserModel ID, so no pin is ever created that cannot start. The relaunch icon and display name
  are skipped together with the command, which is consistent with how Windows handles these properties.

## Turkish İ (V01 LOW-2): FIXED
navigation.py:458-461 replaces i with İ before upper() when language() is "tr".
- "Üretim" -> "ÜRETİM" (the test asserts this).
- "Tasarım" -> "TASARIM": ı uppercases to I, which is correct.
- `language` was already imported (navigation.py:50).

## New finding
### LOW-5 (advisory): the launcher search climbs every parent folder
`relaunch_command` walks all of `python.parents` up to the drive root and takes the first
`<ancestor>\launcher\PackLab.exe` it finds. On this PC that is the correct one for both OwnerDev layouts,
and the dev checkout finds none. However, a source-checkout venv placed under any folder that happens to
contain `launcher\PackLab.exe` would pin that foreign exe. Suggested hardening:
- require the ancestor to be named `OwnerDev`, or stop the walk at parents[4];
- or only search when PACKLAB_OWNERDEV_RUNTIME_ID is set.

Separately, in a source checkout `find_spec("packlab_studio")` checks the *running* process, which has
already imported it, so it is always true. A checkout run through PYTHONPATH (not an editable install)
would still pin `pythonw -m packlab_studio`, which cannot import. This affects dev only.
Neither point blocks the PR.

## Unchanged areas
I re-checked them against the fix diff: COM layout, invalid hwnds, closeEvent, the status-bar button and the
heading items are as in V01. The fix commit only touches branding.relaunch_command, the values dict, the
nav heading text, tests, and a coordination copy of the V01 review.

## Not verified
- What the real taskbar shows and an actual pinned relaunch on the owner PC (no computer-use).
- Completion of the CI quality job.
