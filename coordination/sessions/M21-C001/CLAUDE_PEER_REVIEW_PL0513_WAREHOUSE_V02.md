# CLAUDE_PEER_REVIEW PL-0513 Warehouse page V02

Reviewer: Claude (independent source reviewer; did not author the PR). PR #99, branch feat/pl-0513-warehouse-page.
Head 2a7ce753c1ba2360903f43fc937f267edc484fa4 (V01 was at 5dd9707c). Fix diff 5dd9707c..2a7ce753: warehouse_view.py +99/-24, shell.py, i18n.py +1, tests +24, plus the V01 record at coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0513_WAREHOUSE_V01.md.

## Verdict: PASS (two LOW findings remain; recommended, not blocking)

## Tests run (reviewer, temp worktree .claude/worktrees/review-pl0513-v02 at 2a7ce753, removed afterwards)
- The requested suite (test_warehouse_view, test_studio_visual_polish, test_navigation, test_shell, test_project_menus, tests/server): 100 passed in 44 s, offscreen.
- Reviewer probes, real local server fixture, deleted after the run and never committed:
  - P1 cross-role, re-run: one view connected as design ("dee"), then as warehouse ("wally"). Design: 1 draft cached, 0 rows shown. Warehouse: 0 cached, 0 rows. Separate cache and no draft shown. In V01 the same probe showed `Secret draft|None`. FIXED.
  - P2 token source raising SignInError: status "Sign-in expired or refused: sign in again.", loop None. FIXED.
  - P3 same identity, connect_with called 5 times in a row (four background stops racing a new loop on the same folder): it ends "Online.", the row shows, and an observation reaches the server once. While the old pass finishes, the new loop gets sync_busy ("Another sync is running", interval not backed off). No loss and no duplicate. OK.
  - P4 fake agent: item B selected, then B disappears from the cache. The selection silently moves to A (`selected after B vanished: a`). See LOW-1.

## V01 findings: status
- HIGH-1 FIXED. warehouse_view.py:149 sets identity = issuer|sub. Line 179 keys the cache on sha256(base_url \n identity), so queue, cursor and items are per person. Since each person has a separate queue, observations are no longer sent under another person's token. reload() shows `released_revision is not None` only, as defence in depth. The test now covers two people on one server.
- MEDIUM-2 FIXED for re-ordering. The id is kept in UserRole, record_observation resolves the item by id, and reload re-selects by id (line 229). Residual edge: LOW-1.
- MEDIUM-3 FIXED. _show_status (line 256) catches "SignInError", any code containing "token", and "no_packlab_role". The 401 path is detected. In flush, 401 is a retry status (break, queue kept), so the error surfaces from catch_up as ServerError(401, "invalid_token"), which matches "token". Checked against every server AuthError code (auth.py, oidc.py):
  - matched: invalid_token, bearer_token_required, token_expired, token_audience_wrong, token_issuer_not_trusted, invalid_token_signature, token_algorithm_not_allowed, token_times_invalid, token_not_yet_valid, token_subject_missing, no_packlab_role.
  - not matched: unknown_signing_key and service_client_used_by_another_subject (shown as Offline; rare). idp_keys_unavailable (server-side IdP outage) is correctly NOT shown as sign-in.
  - The test test_an_expired_sign_in... proves invalid_token through the real server.
  - The queue is kept, and the same person's next sign-in reuses the folder, so nothing is lost.
- MEDIUM-4 FIXED. close_sync() (line 194) stops on a daemon thread, so the GUI does not freeze. The shell calls mark_closed() (shell.py:1249), and _start_sync returns early once the page is closed; the test covers this. A different identity uses a different folder, so a pass still finishing only sends its own person's queue with that person's token. The same identity is handled by the OS lock (P3). On process exit a daemon pass can be killed mid-flush; the files are written atomically and the resend carries the same Idempotency-Key, so nothing is lost.
- Lows FIXED:
  - the worker catches Exception and re-enables Sign in;
  - no "None" is shown;
  - OSError/ValueError in reload is skipped;
  - shell.py:279 gives warehouse_data_root beside the diagnostics root (in production, diagnostics_root is None, so AppLocalData is used).

## Remaining findings (LOW)
- LOW-1: warehouse_view.py:210-230. When the selected id is no longer in the list, reload leaves Qt's current row where it was, so another item becomes selected silently (P4). Record then files the observation against that item. A cache rebuild can trigger this: when catch_up resets on high_watermark, it unlinks every item and refills them, and a reload in between sees a partial list. Fix: when no row matches `selected`, call `self.table.setCurrentCell(-1, -1)` / clearSelection().
- LOW-2: the status signal is not tied to its loop. Every SyncLoop emits through the same bridge.status. A pass from a loop already being stopped can publish after a new loop started:
  - the label shows the old person's state;
  - if that stale status is an auth error (old token expired while the user signs in as someone else), _show_status calls close_sync() and stops the NEW loop.
  This is rare and recoverable (sign in again). Fix: emit (loop, status) and ignore statuses where `loop is not self.loop`.
- NOTE (NOT_VERIFIED, real IdP): _subject() reads `sub` from the access token. An opaque access token (for example Auth0 without an audience; sign_in is still called without the povu-erp-api audience) falls back to a hash of the token. Each sign-in then gets a new folder, and observations queued offline under the previous sign-in stay unsent in the old folder. The id_token `sub` (TokenSet.id_token) would be stable. Tie this to the open audience item from PL-0506.

## Other checks
- Qt threading is unchanged and correct: workers only emit, and the stop thread touches only the SyncLoop.
- Turkish: the new key "Sign-in expired or refused: sign in again." -> "Oturum sona erdi veya reddedildi: yeniden giriş yapın." is correct, with no duplicates.
- The server still enforces roles; the PR adds no new dependency.

## PL-0513 status
After merge PL-0513 stays [ ]: load-planning UI through the ERP optimizer, carton/pallet/handling constraint views, real IdP/ERP (MOCK only). The real PKCE path from start_sign_in into sync is still not exercised by any test (NOT_VERIFIED).
