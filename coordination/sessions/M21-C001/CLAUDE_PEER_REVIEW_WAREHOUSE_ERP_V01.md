# CLAUDE_PEER_REVIEW — PR #105 Warehouse ERP box (PL-0513 / PL-0510)

Reviewer: independent packlab-reviewer subagent (did not implement). Branch `feat/pl-0513-warehouse-erp`.

## Round 1 — e07b32ba — PASS_WITH_FIXES
- M1 Sign out kept the previous person's ERP token in memory.
- M2 ERP token / device id not bound to the ERP address they were issued for.
- M3 Concurrent clicks: second browser sign-in, register re-enabled while running.
- L4 worker writes of `_token`; L5 device id without its ERP; L6 address saved on every click; L7 workers after close; L8 refresh without audience (external IdP gate).
- Test gaps: real worker path, self-sign-in plan path, failure path, sign-out, URL change.

## Fixes — 1366a9a0, 251a019d
- `forget()` on sign out / new sign-in; session tag on every result, stale results dropped.
- Token reused only for the same (ERP, issuer, app); device stored with `erp_device_url`.
- Single busy flag; tokens returned via signals (GUI thread only writes).
- `erp_url` saved only on successful registration.
- Crash found while testing (reproducible `Fatal Python error: Aborted` / heap corruption,
  also seen once in CI earlier): worker/sync closures held the last strong reference to the
  page and freed a QWidget off the GUI thread. Threads now hold a weak proxy and a parented
  bridge; emits tolerate a deleted page (`_emit`).
- ERP form wraps long rows: page fits 1280x720 (`test_studio_visual_polish`).

## Round 2 — 1366a9a0 — PASS
All Mediums fixed; tests reviewed (23 passed locally). Low 1 (unguarded ERP worker emits)
fixed in 251a019d. Remaining Low (usability only): buttons return at once after Sign out while
an old browser sign-in may still wait; a token from a failed self-sign-in plan is not kept;
no dedicated regression test for the weakref crash fix (covered by the suite running clean).

## Evidence
- Local: tests/studio + ERP/sign-in core tests: 693 passed, 3 skipped, 1 timing flake in
  `test_a_rotated_token_is_fetched_again_once` (13/13 passed in 3 isolated reruns; file untouched).
- mypy (345 files) clean; data guard PASS.
- Mock ERP / mock IdP only. Real IdP + ERP (E3) stays an external gate.
