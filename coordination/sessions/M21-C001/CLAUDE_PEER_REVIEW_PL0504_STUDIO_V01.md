# CLAUDE_PEER_REVIEW PL-0504 Studio Design Library client, V01

Reviewer: Claude Code independent source reviewer (subagent), not the builder. PR #109, branch `feat/pl-0504-studio-design-client`, head 3910c537ea64179b5de6cab7729821d75ebde03a, base 962e6f62.
Verdict: PASS_WITH_FIXES. Fix M1 and M2 before `[x]`.

## Checklist
1. Idempotency-Key: keyed on exact (method, path, body), kept only for status 0 or >= 500, dropped on any definite answer; server stores the answer in the same transaction. OK, except the M2 race.
2. expected_version: always from the loaded editor state; `_show_items` never refreshes the editor; 409/423 become DesignConflict. OK.
3. Qt threading: worker closures capture only library, bridge and plain values; bridge parented; `_emit` tolerates a deleted bridge; answers of an earlier connection dropped. OK.
4. Tokens: in memory only; server.json gets server_url and issuer only; no logging added. OK.
5. Release authority: UI offers only DESIGN_NOMINAL / METRIC_UNVERIFIED; server refuses METRIC_VERIFIED. OK (see L4).
6. Role checks: server refusals shown verbatim. OK.

## Findings
- MEDIUM M1 design_library.py:65, design_library_view.py:206-208: `save()` always sends `"assets": []`, so a note save from the page deletes the draft's assets (probe: assets ['82d98f12…'] -> []). Fix: `assets` parameter, view passes the head revision's assets; test.
- MEDIUM M2 design_library.py:79,81: concurrent identical writes share a key; the first finisher deletes it and the others raise KeyError (probe: 8 concurrent saves, server applied once, 7 KeyErrors shown as refusals). Fix: `self._keys.pop(request, None)`; optionally disable action buttons while a request runs.
- LOW L1: a lost answer (status 0 / 5xx) reads as "The server refused"; say it can be retried safely.
- LOW L2: "Not saved:" also shown for check-out / check-in refusals; word it by action.
- LOW L3: status line shows the issuer instead of the user.
- LOW L4: `DesignLibrary.release` accepts any metric_status; guard against RELEASE_METRIC_STATUSES.
- LOW L5: server.json load/save duplicated from warehouse_view.py and not atomic; share a helper, write via temp file + os.replace.
- LOW L6: no tests for asset preservation, concurrent identical writes, or the lost-answer path through the page.

## Evidence (reviewer runs, detached worktree at PR head)
- tests/core/test_design_library.py tests/studio/test_design_library_view.py tests/core/test_reconstruction_orchestrator.py: 25 passed.
- tests/core/test_reconstruction_orchestrator.py tests/studio: 676 passed, 3 skipped.
- tests/server + design_library + desktop_signin + erp_sync: 91 passed.
- ruff check core apps server tools tests: pass; ruff format --check (line-ending auto) on the 6 files: formatted; mypy --no-incremental core apps server tools: 0 issues / 347 files.
- Probes against a real local PackLabServer reproduced M1 and M2.

## Limits
Not checked in the real Studio window; no real IdP sign-in; final CI not observed. PL-0504 stays `[ ]`.

## Addendum V01-R1: re-review of the fixes (2026-12-04)
Reviewer: independent subagent, not the builder. Base 882f6022 -> head a7d6b117 (one commit, 7 files). Verdict: PASS (M1, M2, L1-L6 resolved).
- M1 fixed: save sends the head revision's assets; probe on a real server keeps the files.
- M2 fixed: `pop(request, None)`; page runs one request at a time (buttons disabled while busy). Probe: 8 identical saves at once, 0 errors, applied once, no keys left.
- L1 no-answer message; L2 wording by action; L3 user label from unverified ID-token claims (label only); L4 client release guard; L5 shared atomic server_settings.py (warehouse erp_* keys kept, failed write leaves the old file, no temp left); L6 tests.
- Mutation checks: reverting each fix fails its test (view/core assets, pop->del, busy buttons, no-answer message, release guard).
- Reviewer runs at a7d6b117 with worktree src paths: 772 passed, 3 skipped (orchestrator + tests/studio + design_library + server + desktop_signin + erp_sync); ruff pass; format clean; mypy 0 issues / 348 files.
- Optional Lows: JWT body decoding duplicated with warehouse_view._subject; no test for L2 wording or _shown_name.
- Limits: not checked in the real Studio window; no real IdP sign-in; CI not observed at review time.
