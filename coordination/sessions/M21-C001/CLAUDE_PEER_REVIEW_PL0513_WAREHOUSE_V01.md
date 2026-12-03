# CLAUDE_PEER_REVIEW PL-0513 Warehouse page V01

Reviewer: Claude (independent source reviewer; did not author the PR). PR #99, branch feat/pl-0513-warehouse-page.
Head 5dd9707c1302660c3db786f0e7e8897065ef6c3f, base origin/main 8b45ce24. Diff: 6 files, +380/-1.

## Verdict: CHANGES_REQUIRED

## Tests run (reviewer, temp worktree .claude/worktrees/review-pl0513-v01 at 5dd9707c, removed afterwards)
`pytest tests/studio/test_warehouse_view.py tests/studio/test_studio_visual_polish.py tests/studio/test_navigation.py tests/studio/test_shell.py tests/studio/test_project_menus.py tests/server` -> 99 passed in 45 s (offscreen).
Reviewer probes, run against the real local server fixture and then deleted (not committed):
- P1: same WarehouseView, connect with design-token, stop (True), connect with wh-token -> table shows `['Secret draft|None']`. A draft is shown under the warehouse token.
- P2: token source raising SignInError("signin_required") -> status reads "Offline: changes wait and are sent when the server is back."

## Findings

### HIGH-1: one cache folder per server, not per identity, so drafts leak across roles and queued commands run under another person's token
warehouse_view.py:166-167 keys the cache only on `client.base_url`. The server is correct (store.get_item hides drafts and draft revisions without read_drafts). But:
- a design/admin sign-in on this page caches drafts, with `include_drafts` payload and revisions, in `<data_root>/sync/<host>/items`. A later warehouse sign-in reuses the folder and the cursor. catch_up only refreshes items that the feed names after that cursor, so the drafts stay. reload() (186-197) shows every cached file with no filter. Probe P1 confirms this.
- the queue in the same folder is flushed with the new token. Observations recorded by person A are sent and attributed to person B (author = B, role = B's role).
Fix: key the cache on server + authenticated subject (and role). Or wipe items/cursor and refuse/hold the queue when the identity changes. Also filter rows to `released_revision is not None` as defence in depth.
Tests do not cover this: the only connected test uses one static token.

### MEDIUM-2: the observation goes to the selected row index, and the background reload can re-order rows under it
record_observation (199-212) uses `self.table.currentRow()` into `self._items`. `_show_status` calls reload() on every sync pass (every 15 s and after each record). cached_items is sorted by UUID filename, so a newly released item can be inserted above the selection. Row N then names a different item and the observation is filed against the wrong packaging, with that item's released revision. Fix: store the item id in the row (Qt.UserRole) and re-select by id after reload, or read the id from the row.

### MEDIUM-3: sign-in expiry or refresh failure is shown as "Offline"
TokenSource raises SignInError inside client.call. SyncLoop.run_once catches it as a generic Exception (online=None, last_error="SignInError"). _show_status (219-226) maps every non-online, non-busy status to "Offline: changes wait…". Probe P2 confirms this. The person is never told to sign in again, and the loop backs off to 300 s. Fix: map last_error "SignInError" (or a dedicated code) to a "Sign in again" message, stop the loop, and re-enable Sign in. A server 401 is in _RETRY_STATUSES and has the same effect.

### MEDIUM-4: the stop() result is ignored, and stop blocks the GUI thread
- _start_sync line 165 calls `self.disconnect_sync()` and discards the bool. The sync_loop docstring contract says to check it returned True before touching the cache folder. A pass can be blocked in a network call: client timeout_s=60 > stop timeout 10 s. Then a second SyncLoop/SyncAgent starts on the same folder while the old thread still runs with the old token. _SingleWriter prevents corruption, but the old pass can still flush the queue with the previous identity (it combines with HIGH-1). The new loop reports "Another sync is running".
- shell.py:1247 also discards the result, and `loop.stop()` joins for up to 10 s on the GUI thread (in close and in re-sign-in): the window can freeze.
Fix: on False, refuse the new connection with a message (or retry) and do not start a new agent. Consider a shorter client timeout for the loop.

### LOW-5: the sign-in worker only catches SignInError/ServerError
At line 147, another exception from the sign-in worker (OSError binding the loopback port, a webbrowser failure, an unexpected IdP payload) kills the thread silently. Sign in stays disabled and the status says "Signing in: finish in your browser." for good. There is also no cancel during the 300 s wait. Catch Exception, emit `failed`, and restore the button.

### LOW-6: sign-in that finishes after the window closed
A sign-in that finishes after closeEvent (shell.py:1245-1247) has already run, in the active-jobs shutdown path where the event loop still spins, triggers `_start_sync` and starts a fresh loop after shutdown disconnect. The thread is a daemon, so the impact is small. Guard it with a `_closed` flag set in disconnect_sync from close.

### LOW-7: data and display details
- line 193: `str(item.get("released_revision", ""))` renders "None" for a None value (visible in P1). If a None item were recorded, line 212 would enqueue `revision: None` and the server refuses it into queue/failed. This only happens through HIGH-1, but filter it.
- reload() calls cached_items() on the GUI thread while the sync thread may unlink cache files (404 refresh, high_watermark rebuild): there is a FileNotFoundError window between glob and read_text, raised inside a Qt slot. Wrap it, or have the sync thread pass the item list in the status.
- line 166: the folder name maps every non-alphanumeric character to "_" and truncates to 80, so `https://a-b.com` and `https://a.b.com` share a folder (low; no escape from data_root is possible, since only alnum and "_" remain).
- line 250: server.json uses a plain write_text (not atomic; a torn file falls back to empty settings, so the only harm is a lost setting). It contains only server_url, issuer and app_client; no tokens are written anywhere by this page (TokenSource stays in memory). OK.
- navigation.py:577: no service provides "warehouse_data_root", so every StudioMainWindow, including the shell tests, reads `server.json` from the real AppLocalData folder. It is read-only unless Sign in is pressed. Test hermeticity is minor.

## Checks that passed
- Qt threading: worker threads only call `bridge.*.emit` (warehouse_view.py:146-148, 168). The bridge lives on the GUI thread, so AutoConnection queues; no widget access off the GUI thread. A bound SignalInstance.emit as on_status is fine. The lambda/closure in `work()` captures only strings and the bridge.
- Language switch: shell.set_ui_language applies at the next start; RouteStack builds each view once, so the page and its loop are not rebuilt.
- Window close while syncing: shell.closeEvent stops the loop (subject to MEDIUM-4).
- Observation payload {revision, kind, text} at POST /v1/items/{id}/observations matches api.py (`_int revision`, `_str kind`, `_str text`, permission observe) and store.add_observation. The kinds inspection/damage/fit/handling/note match the server OBSERVATION_KINDS. The end-to-end test proves the server stores it.
- The server enforces role limits: the warehouse role has {read, observe}, no drafts, version/head/checkout hidden. The test proves a draft stays invisible for the warehouse token.
- i18n: no duplicate keys in TURKISH (575 constant keys, AST check). "Fit check" -> "Uyum kontrolü" is separate from the existing "Fit" -> "Oturt". The Turkish strings read correctly.
- No new dependency; ERP keeps authority (the docstring says so; no load solver is added).

## Do the tests prove the points?
Partly. They prove the happy path with a single static warehouse token: draft hidden, observation delivered, count refreshed, Online status, and the three-field guard. They do not cover identity change, re-sign-in, stop() returning False, token expiry, offline text, row re-ordering, or close during sign-in. The real PKCE sign-in path, start_sign_in -> _start_sync with TokenSource, is untested (NOT_VERIFIED). The audience (povu-erp-api) is not passed to sign_in, so real-IdP acceptance by the server's oidc aud check is NOT_VERIFIED (already listed as open in TASKS).

## PL-0513 status
Even after the fixes, PL-0513 stays [ ]: ERP-side load planning UI, carton/pallet/handling constraints view, real IdP/ERP (MOCK only).
