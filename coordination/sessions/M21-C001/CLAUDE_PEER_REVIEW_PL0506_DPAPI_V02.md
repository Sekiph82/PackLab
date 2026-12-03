# CLAUDE_PEER_REVIEW PL-0506 DPAPI secure store, PR #102, V02

Reviewer: independent Claude security/code reviewer (not the implementer)
Source: origin/feat/pl-0506-secure-store @ acf48fb54f34afb6971377fe48829bf96d7e50df
Delta reviewed: 182292a0..acf48fb5, plus the parts of V01 that still apply
Verdict: CHANGES_REQUIRED. The fix is small: a lock, described under N-1. A V03 only needs a delta check.

## Evidence
- Temp worktree .claude/worktrees/review-pl0506-tmp2 (detached at acf48fb5), removed afterwards.
- pytest tests/core/test_secure_store.py tests/core/test_desktop_signin.py tests/studio/test_warehouse_view.py:
  15 passed, 1 warning. The warning is the same unrelated thread warning as in V01, from the tamper_state test in
  test_desktop_signin.py.
- Scratchpad probe_signout.py, which drives the real TokenSource refresh against MockIdp. It prints:
  saved after sign-in: True / after sign_out: None / after late refresh: False. The V01 M-1 case is FIXED.
- Scratchpad probe_toctou.py, a new probe. It lets sign_out() run after keep() has passed its session check but
  before the write (injected through secure_store._protect). It prints "after sign_out during save: True", so the
  file comes back after Sign out (finding N-1).
- ruff check passes. ruff format --check with line-ending=auto, as CI runs it in windows-python-quality.yml:131,
  reports the files as already formatted.

## Status of the V01 findings
- M-1: FIXED for the reported case. warehouse_view.py:199 bumps the session before close_sync and delete, and
  :222 `session == self._session` blocks a late keep() that starts after Sign out. A test was added
  (tests/studio/test_warehouse_view.py test_a_late_refresh_after_sign_out_never_saves_again). A small check-then-act
  window remains (N-1).
- L-1: FIXED. warehouse_view.py:186-187 deletes the saved file only on token_refused or idp_discovery_failed. When
  the IdP is unreachable (idp_unreachable) the file is kept. Remaining nuance (INFO): an IdP that answers 5xx during
  an outage also maps to token_refused or idp_discovery_failed, so the file is deleted. That is fail-safe and
  acceptable.
- L-2: PARTLY. The new test checks the rotation (rt-1 -> rt-2) by calling `source.on_refresh` directly. That
  TokenSource.__call__ itself calls on_refresh is shown by my probe, not by a committed test. Not blocking.
- L-3: FIXED (desktop_signin.py:9-10). Cosmetic: line 10 is now 128 characters long. ruff passes.
- I-1: FIXED. The DPAPI user-scope limit and the fact that the entropy string is public are documented in the
  secure_store.py docstring.

## New finding
### N-1 (LOW-MEDIUM, CHANGES_REQUIRED): Session check and save are not atomic with Sign out
The questions asked:
- Is reading the int without a lock safe under the GIL? Yes. Reading an int attribute is atomic, and the value
  cannot be torn.
- Is there a window between the comparison and the save during which sign_out deletes? Yes.
  - keep() (warehouse_view.py:219-222) compares the session on the sync thread. It then runs secure_store.save:
    the DPAPI call, mkstemp, fsync, os.replace, which takes milliseconds.
  - If sign_out (GUI thread, :197-201) bumps the session and deletes the file inside that window, os.replace then
    writes the file again.
  - The next launch resumes the person who signed out. On a shared warehouse PC this is exactly the case Sign out
    exists for.
  - probe_toctou.py reproduces it deterministically. In real use it needs a refresh to coincide with the click,
    which is a narrow chance.
- A second, rarer race: `_new_session` (:210-212) is a `+=` read-modify-write, and it is called from worker
  threads (resume `work`, start_sign_in `work`, through `_token_source`) and from the GUI thread (sign_out).
  Two threads can lose an increment, so a source can end up with the same number as the post-sign-out value.
- Fix (a few lines):
  ```python
  self._session_lock = threading.Lock()          # __init__
  def _new_session(self):                         # under the lock
      with self._session_lock: self._session += 1; return self._session
  def keep(fresh):
      with self._session_lock:                    # check + save as one step
          if fresh.refresh_token and session == self._session: secure_store.save(...)
  def sign_out(self):
      with self._session_lock:                    # bump + delete as one step
          self._session += 1; secure_store.delete(self._signin_path())
      self.close_sync(); ...
  ```
  - Holding the lock during one DPAPI save blocks the GUI for a few milliseconds at most.
  - Regression test: make `secure_store._protect` call `view.sign_out()` from another thread, or use a
    threading.Event, and assert the file stays deleted.

### INFO
- A Sign in already in progress (the browser is open) that completes after Sign out still saves and reconnects.
  This is user-initiated, so it is acceptable. A later step could have sign_out cancel a pending sign-in.

## Still PASS (unchanged from V01)
- The DPAPI ctypes usage, the user scope, UI_FORBIDDEN, entropy, LocalFree, no plaintext on disk or in logs.
- No storage on non-Windows; CI runs the tests on windows-latest.
- AppLocalData location, atomic write, rejection of tampered files and of the format marker.
- The refresh token is sent only to the token endpoint discovered from the stored issuer (https, exact issuer
  match, no redirects).
- Keeping the per-person cache on Sign out.

## Secrets, licensing, public repo
- The delta contains no secrets. Test tokens are dummies.
- The committed coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0506_DPAPI_V01.md contains no secret or
  private data.
- No new dependencies.
- Real IdP acceptance (E3) remains EXTERNAL_PENDING_REVIEW.
