# CLAUDE_PEER_REVIEW PL-0506 DPAPI secure store, PR #102, V01

Reviewer: independent Claude security/code reviewer (did not implement this change)
Source: origin/feat/pl-0506-secure-store @ 182292a02a9dced6afbcc53992a433fefdccd1b7 (diff against origin/main)
Verdict: CHANGES_REQUIRED (one MEDIUM finding; everything else PASS or LOW/INFO)

## Tests run
Temp worktree .claude/worktrees/review-pl0506-tmp (detached at 182292a0), removed afterwards.
PYTHONPATH="core/src;apps/windows-studio/src;server/src;." QT_QPA_PLATFORM=offscreen
.venv python -m pytest tests/core/test_secure_store.py tests/core/test_desktop_signin.py tests/studio/test_warehouse_view.py
Result: 14 passed, 1 warning in 17.15s. The warning is PytestUnhandledThreadExceptionWarning from the existing
test_desktop_signin.py::test_a_forged_or_refused_answer_is_not_accepted[tamper_state] (browser lambda thread, HTTP 400).
That file is not touched by this PR.
Reviewer probe (scratchpad probe_signout.py, not committed): it reproduces finding M-1 and prints
"after sign_out: None" and then "after late refresh: True".

## Findings

### M-1 (MEDIUM): Sign out can be undone by a late token refresh
- warehouse_view.py `_token_source.keep` (around lines 208-222) saves unconditionally on every refresh.
  It does not check whether the session it belongs to is still current.
- warehouse_view.py `sign_out` (around 194-204) calls `close_sync()`. close_sync (268-273) stops the loop on a
  background thread without waiting, and then the file is deleted.
- If a sync pass still running calls `TokenSource.__call__` (desktop_signin.py:213-219) inside the refresh margin,
  `on_refresh` writes signin.dpapi again after it was deleted. The next start then resumes the sign-in silently.
  On a shared warehouse PC, "Sign out" is then not honoured. The probe reproduces this deterministically.
- The same gap allows an older TokenSource (from a loop that is stopping) to overwrite the file that a newer
  sign-in saved, possibly for a different identity: last writer wins.
- Fix: give each session a generation or "active" flag. `keep()` should do nothing when its session is no longer
  current, and sign_out/_start_sync should invalidate the flag before deleting. Alternatively, sign_out can wait
  with `disconnect_sync()` before deleting. Add a test like the probe.

### L-1 (LOW): A resume that fails for any reason deletes the saved token
- warehouse_view.py resume `except Exception` (around 182-188) calls `secure_store.delete`, even for
  `idp_unreachable` (a PC that starts offline or has a network blip).
- This is fail-safe, but it costs a browser sign-in after every offline start.
- Suggestion: delete only when the token is refused or discovery does not match. Keep the file when the IdP is
  unreachable.

### L-2 (LOW): on_refresh and rotation have no tests
- MockIdp never rotates the refresh token (tests/core/test_desktop_signin.py:98-100).
- The studio test only checks that "rt-1" is kept. No test runs TokenSource(on_refresh=...) through a rotation
  or checks that the rotated token is the one persisted.
- If `secure_store.save` raises inside `on_refresh` (DPAPI failure), the error comes out of `token()` after
  `self.tokens` has already been updated. Sync will report an error, which is acceptable, but it is untested.

### L-3 (LOW/doc): Stale module docstring
- desktop_signin.py:9-10 still says "Tokens stay in memory ... persisting with DPAPI is a later step".

### I-1 (INFO): Hard-coded entropy
- secure_store.py:20 hard-codes the entropy in a PUBLIC repo, so it is not a secret.
- Any process running as the same Windows user can decrypt the file. This is the normal DPAPI limit and is
  acceptable for a refresh token, but the limit should be documented.

## Checks that PASS
1. DPAPI through ctypes (secure_store.py:24-112)
   - _Blob {DWORD cbData; BYTE* pbData} matches DATA_BLOB.
   - No argtypes/restype are set, but every argument is a byref/pointer, None, a Python str (passed as wchar_t*
     for the LPCWSTR description) or a small int. Nothing is truncated on 64-bit.
   - The BOOL return as c_int is correct. The LocalFree return is truncated but ignored. The pointer argument to
     LocalFree is a ctypes pointer instance, so it is passed at full width.
   - Recommendation, not blocking: declare argtypes and restype anyway.
   - LocalFree runs in `finally` after a successful call. On failure nothing was allocated and ValueError is
     raised before the try. Correct.
   - Flag 0x1 is CRYPTPROTECT_UI_FORBIDDEN. CRYPTPROTECT_LOCAL_MACHINE (0x4) is not set, so the scope is the
     current user.
   - The entropy is passed on both protect and unprotect.
   - The description "PackLab" is stored in clear inside the blob. It is harmless.
   - The plaintext is never written or logged. Only `_FORMAT + sealed` reaches disk (secure_store.py:42).
   - Error strings do not carry the token: `dpapi_failed`, and `token_refused: <error>` truncated to 60 characters.
   - The plaintext in Python memory is not zeroed. Python cannot do this reliably (INFO).
2. Non-Windows
   - `available()` is False, so save() returns False and load() returns None. There is no plaintext fallback.
   - The tests skip there.
   - windows-python-quality.yml and packlab-preview-windows.yml run on windows-latest, so the DPAPI tests do run
     in CI. Acceptable for a Windows-only Studio.
3. File handling
   - The default data_root is QStandardPaths AppLocalDataLocation (warehouse_view.py:63-66), that is
     %LOCALAPPDATA%\<org>\<app>. It is not roamed and not inside OneDrive Known Folders by default.
   - If it were synced, another machine or user could not decrypt the file. load() returns None and the person
     signs in again.
   - The write is atomic: mkstemp in the same folder, fsync, os.replace, and the temp file is unlinked in
     `finally`. File ACLs are inherited from the per-user folder, which is fine because the content is sealed.
   - A tampered file fails the DPAPI MAC, raises ValueError and load() returns None. This is tested.
   - The "PLSS1" marker rejects plain JSON. This is tested.
4. Resume
   - The refresh token goes only to `endpoints.token_endpoint`, which comes from discovery of the stored issuer
     (desktop_signin.py:52-67, 170-189).
   - Discovery requires https (loopback http only for tests) and an exact match of the issuer in the document,
     and the opener does not follow redirects (erp_client._NO_REDIRECT_OPENER).
   - The stored server_url receives only access tokens, through PackLabServerClient, which has its own https
     check.
   - Only the same Windows user can write a valid sealed file, and that user can already read the token. There
     is no escalation.
   - If the issuer changes, the discovery mismatch makes resume fail. The file is deleted and the person signs
     in again.
   - Resume ignores the editable UI fields and server.json, so a tampered server.json cannot redirect the token.
   - Within one TokenSource, refresh and on_refresh are serialized by `_lock`. Writes across sources are atomic,
     but see M-1.
5. Sign out
   - It stops the loop, deletes signin.dpapi, clears the agent and the table, and turns off the buttons.
   - It keeps sync/<sha(server, identity)> on disk. This is acceptable: the cache is per person and per server
     (warehouse_view.py:248-251), another identity cannot see it, and it holds the offline queue. Purging it
     would lose observations not yet sent.
   - It does not revoke the token at the IdP (RFC 7009). Recommend this as a follow-up, not a blocker.
   - It is undermined by M-1.
6. Test coverage
   - The tests prove: the round trip leaves no cleartext; tampered and plain files are rejected; resume works;
     sign_out deletes the file; a revoked token is dropped.
   - The tests do not prove: rotation through on_refresh (L-2), or that sign_out holds while a sync pass is
     running (M-1).

## Secrets, licensing, public repo
- The diff contains no tokens, keys, .env values, signing material, private scans or supplier data.
- The test tokens are dummies ("rt-1", "rt-very-secret-123", "revoked").
- No new dependencies: ctypes and stdlib only. No license impact (PySide6 QTimer was already in use under LGPL).

## Required before acceptance
- Fix M-1 and add a regression test.
- L-1 to L-3 are recommended. Real IdP acceptance (E3) remains EXTERNAL_PENDING.
