# CLAUDE_PEER_REVIEW PL-0505 project writer lock V01 (PR #138)

Reviewer: independent Claude Code reviewer subagent (did not author the change).
Reviewed: branch `feat/pl-0505-project-writer-lock`, head `2d17c680`, base `origin/main` `184f91d0`.
Scope: `apps/windows-studio/src/packlab_studio/project.py` (`_HeldLock`, `_ProjectWriterLock`,
`ProjectLockedError`, `WRITER_LOCK_NAME`, `ProjectManager.new_project/open_project/close`,
`_acquire_writer_lock`) and `tests/studio/test_project_writer_lock.py`.

## Verdict: PASS

The lock delivers only the "single-writer lock on local project storage" part of PL-0505.
PL-0505 stays `[ ]` (Studio wiring of the sync agent, user-session background process).

## Checks

1. Windows lock and release. `open(..., "a+b")`, `seek(0)`, `msvcrt.locking(LK_NBLCK, 1)` locks
   byte 0 (beyond EOF of the empty file is allowed). The OS lock goes when the handle closes:
   `_ProjectWriterLock.release()` drops its reference, the last reference to `_HeldLock` closes
   the handle (`weakref.finalize`). `close()` releases; `open_project` failure path calls
   `lock.release()` so a traceback keeping the frame (and `lock`) alive does not keep the
   `_HeldLock`. Verified by probe: `ProjectBusyError` from switching kept alive in a variable,
   the refused target is free to another process, the current project stays held and open.
   No cycle through `_HeldLock` (finalize holds `handle.close`, not the object).
2. In-process sharing, keyed by `normcase(resolve())`: probe confirmed a relative + upper-case
   spelling and an NTFS junction share one handle; the lock stays held until the last manager
   closes and is then free for another process.
3. Ordering. `open_project` acquires before closing the current project; refused switch keeps
   the current project (test + probe). `close()` raising `ProjectBusyError` before release
   leaves the project open and locked, which is correct (it is still open).
4. Elsewhere. Root-level file `.packlab-writer.lock`: `ProjectLayout.validate` checks only the
   marker and area directories; portability scans only area folders; `ProjectLayout.create`
   runs on the staging folder; packaging-library backup works on the library root, not a
   project. Probe: `shutil.copytree` of an open project succeeds and the copy opens;
   deleting the open project folder is refused (PermissionError on the open lock file),
   which is desirable. Only `shell.py` constructs a `ProjectManager`; no other process opens
   projects through it.
5. UX. Shell dialogs show `Reason: project is already open in another PackLab window, Windows
   account or computer; close it there first` - accurate. English-only dialog reason text is
   pre-existing behaviour.

## Findings (own)

- LOW-1 `project.py:1324-1326` `new_project` closes the current project before acquiring the
  new project's lock. If acquisition fails (another process opened the freshly renamed folder
  in that window, or an OSError such as antivirus/permissions), the user is left with no
  project open and a created-but-unopened folder. The race needs the other side to know the
  new path, so it is practically nil; acquiring before `self.close(...)` (as `open_project`
  does) would remove it. Acquiring inside the staging folder is not an option on Windows
  (renaming a folder with an open file in it fails).
- LOW-2 `project.py:96` `weakref.finalize` is not tested: mutation "drop finalize" survives all
  tests because CPython closes an unreferenced file object on deallocation anyway. Behaviour is
  still correct on CPython; the finalize only avoids a ResourceWarning and non-refcount GCs.
- LOW-3 / NOT_VERIFIED `project.py:113` key by `resolve()` but open at the given path: if one
  process reaches the same folder through two spellings that `resolve()` maps differently (MSIX
  redirected vs real path), the second open in the same process gets a second handle and a
  false "already open in another window". Not reproduced; real-app MSIX startup tests pass.
- INFO: protection is per file system. A project folder synchronised by OneDrive/Dropbox
  between computers has separate local copies, so two computers are not excluded. On SMB
  shares msvcrt byte-range locks are enforced by the server (not exercised here).
  `.packlab-writer.lock` is visible in Explorer (dot files are not hidden on Windows).

## Tests run by the reviewer (own worktree, venv Python, offscreen)

- `tests/studio/test_project_writer_lock.py tests/studio/test_project*.py
  tests/studio/test_real_app_startup.py tests/studio/test_m06_r01.py
  tests/studio/test_measure_design.py`: 151 passed.
- Whole `tests/studio`: 689 passed, 3 skipped, 0 failed (`-x`, ~10 min).
- `ruff check` clean; `ruff format --check` on committed blobs of both files clean;
  `mypy project.py` no issues.

## Mutation probes (test_project_writer_lock.py)

| Probe | Result |
|---|---|
| skip lock in `new_project` | killed (test_new_project_is_locked_against_other_processes) |
| acquire after `close()` in `open_project` | killed (refused switch test) |
| `WeakValueDictionary` -> plain dict | killed (4 tests) |
| no release in `close()` | killed |
| drop `weakref.finalize` | survived (LOW-2, CPython closes on dealloc) |

## V01-R1 (PR #140, head 40961bdc) - verdict PASS

Independent review of the fix for LOW-1 (`new_project` took the new project's lock after
`close()`). Diff inspected with `gh pr diff 140`; own findings, not builder/tester claims.

- Correct: the lock is acquired before `close()`, so a refused lock leaves the current project
  open. The target is freshly created, so it cannot share a held lock with the current project;
  a lock refusal on a just-created folder is only possible through a race, and the new folder
  then stays on disk (harmless, as before).
- LOW-1 (R1, non-blocking): if `close(allow_active_jobs=True)` raises after the lock is taken
  (`mark_clean_close` OSError, or a listener exception in `_notify`), the local `lock` is not
  released explicitly. `open_project` does `try: close() except BaseException: lock.release();
  raise`; `new_project` does not. Release then depends on refcount/GC: the traceback keeps the
  frame (and `lock`) alive while the exception is referenced (Qt slot handlers, pytest excinfo),
  so the new folder can stay locked until that is dropped. Not a leak past process end and not
  reachable in the tested path; suggest mirroring open_project's try/except for consistency.
- Test is not tautological: it monkeypatches the acquire to refuse and asserts the current
  layout is unchanged; mutation (old order) fails it.

Evidence: `test_project_writer_lock.py` + `test_project.py` + `test_real_app_startup.py` 60
passed; writer-lock file re-run twice clean 6 passed; `ruff check` clean; `ruff format --check`
on committed blobs of both files clean; `mypy project.py` no issues. Mutation (old order
restored): `test_refused_new_project_keeps_the_current_project` FAILED as required;
`test_lock_is_dropped_when_the_holder_process_dies` also failed once in that run and passed in
all clean runs (subprocess timing, not related to the mutation; noted as a possible flake).


## V01-R2 (PR #141)

Reviewer: CLAUDE_PEER_REVIEW (independent; own findings). Head 394ba1b0, base 12c919ce.

Verdict: PASS

- R1 LOW-1 closed: `new_project` wraps `self.close(allow_active_jobs=True)` in `try/except BaseException: lock.release(); raise`. The new test raises OSError from a patched `close` and checks that the `_HELD_WRITER_LOCKS` key is gone while the traceback is still alive (`failure` is held), so the release is explicit and does not rely on garbage collection.
- Mutation: replacing `lock.release()` with `pass` makes `test_failed_close_during_new_project_releases_the_new_lock` fail (1 failed, 6 passed). The test is not tautological.
- Checks: test_project_writer_lock.py and test_project.py pass (43 passed in the focused set). ruff format, ruff check and mypy are clean.
- No change to the success path or to the refused-lock path. The current project stays open and keeps its own lock when close fails (the old lock is released only by the real `close`).
