# CLAUDE_PEER_REVIEW PL-0505 sync status bar V01 (PR #142, head e16944f0, base 12c919ce)

Reviewer: Claude (independent, own findings; not a CHATGPT_AUDIT or CODEX_PEER_REVIEW).

## Verdict: CHANGES_REQUIRED (small, test-only)

## Verified
- Emits: all GUI-thread. `sync_summary` is emitted from `_start_sync` (GUI), `_end_session` (GUI, covers sign-out), and `_show_status` (a queued `bridge.status` slot, so GUI thread). The sync thread only calls `_emit(bridge.status, ...)`. Matches the `sync_loop.py` threading contract.
- Late updates from a stopped loop are dropped by `sender is not self.loop` before any emit. After sign-out, `loop` is None, so a queued late status cannot revive the text.
- Auth-expired path closes the sync and emits the "sign in again" text. It stays visible on purpose.
- `mark_closed` and window close do not emit. The window is going away, so this is fine. `disconnect_sync` (tests only) does not emit; no production caller.
- `_show_failure` (a failed sign-in or resume) does not emit. The indicator stays hidden, or keeps the still-running sync's state. This is consistent.
- Accessible name equals the text. The indicator is hidden when empty.
- Ran: test_navigation, test_warehouse_view, test_studio_visual_polish, test_real_app_startup (78 passed); ruff check clean; ruff format on committed blobs clean; mypy clean on shell.py and warehouse_view.py.

## Findings
1. MEDIUM (test gap, mutation survives): `tests/studio/test_navigation.py` clears the indicator by calling `window._show_sync("")` directly. It never exercises the real sign-out path. I replaced `self.sync_summary.emit("")` in `WarehouseView._end_session` (warehouse_view.py:266) with `pass`. All 5 navigation tests still passed, so stale text after sign-out is unguarded. Fix: drive `warehouse._end_session()` (or `sign_out()` with an isolated data_root and a monkeypatched secure_store) and assert the indicator is hidden. Optionally cover the `_start_sync` "Connected: syncing." emit as well.
   The other mutation, removing the `_show_status` emit, is caught.
2. LOW (layout): at 1280 px, with the save indicator showing "unsaved edits (autosave pending)", the sync label got 696 px. The worst-case text (Offline + waiting + refused) has a hint of 1344 px, so it is clipped silently on the right. There is no wrap, elide or tooltip. Typical short states fit. Suggest `setToolTip(text)` and optionally a max width with elide. Non-blocking. No jobs widget is in the status bar, so there was nothing to collide with.
3. INFO: `Connected: syncing.` is shown as "Warehouse sync: Connected: syncing." (double colon). This is cosmetic.

## Re-review
Fix item 1, then PASS. Items 2 and 3 are optional.

## V01-R1 (head d6dc1357): PASS

Reviewer: Claude (independent).

- MEDIUM-1 is fixed. The test builds the window with `diagnostics_root=tmp_path/"diagnostics"` and asserts `warehouse.data_root == tmp_path`, so `_end_session()` deletes only `tmp_path/signin.dpapi` and never the real sign-in. It then drives `_end_session()` and asserts the indicator is hidden. I re-ran the mutation (replaced `sync_summary.emit("")` in `_end_session` with `pass`): test_navigation gave 1 failed, 4 passed. The mutation is now killed.
- LOW-2 is fixed. `_show_sync` sets `setToolTip(text)`, and the test asserts text == accessibleName == toolTip.
- INFO-3 is fixed. The connect path emits `tr("Syncing.")`, and the TR entry "Eşitleniyor." was added. The status_label text is unchanged.
- Ran: test_navigation, test_warehouse_view, test_studio_visual_polish and test_real_app_startup gave 78 passed. ruff check is clean, ruff format on committed blobs is clean, and mypy is clean.
- Remaining limit: the worst-case text is still clipped at 1280 px, but the tooltip now gives the full text. This is acceptable.
