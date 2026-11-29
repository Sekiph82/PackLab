# CLAUDE_PEER_REVIEW - Fit Design Model off the UI thread (PR #59)

Recorded by the main session from the independent reviewer's hand-back report (the
reviewer agent cannot write files itself). Reviewer: packlab-reviewer, separate from the
author (main session). Reviewed: the working tree later committed as `f10c218d`. The
reviewer read the diff and the called code and ran the 4 new tests (passed); it did not run
its own probes and did not reproduce the LOW findings.

## V01 - PASS_WITH_FOLLOWUPS (no HIGH, no MEDIUM)

- LOW 1: a result could be saved under another part: `use_latest_build` only rebinds
  `loaded_part` when the requested cloud is the one already loaded, the Scan Master and
  project stay the same, and `_save` reads `loaded_part` when the fit finishes.
- LOW 2: if the worker thread could not be started, the job marker stayed set and Fit and
  the other steps stayed disabled until restart.
- LOW 3: after a project switch during a fit, Fit stays disabled in the new project until
  the old worker returns, and its "not used" status can replace a newer status line.
- LOW 4: the promote step (still on the UI thread, writes a mesh) lost its wait cursor.
- LOW 5: the project-switch and undo tests pass through the Scan Master reset alone, so
  they do not pin the project-id comparison; no test for redo back to the same revision,
  a failed thread start, a load during a fit, or closing during a fit.

Verified correct by the reviewer: the Scan Master revision given to the worker is a frozen
dataclass and is never replaced in place; the worker path is numpy and core code with no
Qt, project manager or shared cache; the only Qt use on the worker is emitting the signal,
which is delivered queued, and `RuntimeError` is what PySide6 raises for a deleted view;
load, project switch, undo and close all lead to a discarded result; the job marker is
cleared before anything else in the finish handler; Save and Apply are disabled during a
fit and autosave writes only draft files; the only project write happens on the UI thread,
so closing during a fit cannot leave a half-written project; the in-place mode keeps the
old order and texts; the shared steps are the same code in both modes.

## After the review (main session, NOT re-reviewed)

Second commit: LOW 1 - the job remembers the part and a result for another part is not
used; LOW 2 - a failed thread start clears the job and reports; LOW 4 - wait cursor around
the promote step. Tests added for LOW 1 and LOW 2. LOW 3 and the remaining test gaps of
LOW 5 are carried as follow-ups, together with the reviewer's suggestion to run the
existing Fit end-to-end tests once in background mode.

Tester (packlab-tester) on `f10c218d`: ruff and mypy clean; the whole studio folder 576
passed, 3 skipped (run with `PYTHONPATH=tests/core`: one existing studio test imports a
helper that lives in tests/core and only resolves in a whole-tree run); the new file passed
3 more times in a row; CI Locked Python quality SUCCESS, signing-material scan SUCCESS.
Main session on the second commit: ruff and mypy clean, 45 Fit-related tests passed.

Not verified by anyone at the time of this record: the real OwnerDev app (done by the main
session after deployment, with screenshots).
