# CLAUDE_PEER_REVIEW PL-0516 V02 (PR #108, round 2)
Reviewer: independent Claude reviewer subagent (not implementer). Base e55fb6ea -> head 84491d3dad98f7ab9c7a4d560d4956c717f228e4.
Verdict: PASS_WITH_FIXES — M1 must be fixed before merge (CHANGES_REQUIRED for round-1 item 1); items 2-7 PASS.
Evidence (run by reviewer in an isolated worktree, since removed):
- pytest tests/server: 81 passed; tests/tools/test_install_update.py + tests/tools/test_sbom.py + tests/server/test_backup.py: 18 passed, 0 skipped (junction-based link tests really executed).
- ruff check core apps server tools tests: pass. mypy --no-incremental core apps server tools: 0 issues / 348 files.
- Not run: GitHub Actions, full suite.
Findings:
- MEDIUM M1 tools/release/sbom.py:43 — entries without `version` and without a parsable /tree/<version> (commit pins, tag refs like openssl-3.0.16) are accepted, so a licence attaches to any locked version. Today 5 components (cadquery-ocp-novtk, cadquery-ocp-proxy, pyside6-addons, pyside6-essentials, shiboken6) are licensed only via this path; a PySide6 bump would silently keep LGPL-3.0-only. Fix: `match is not None and match.group(1) == locked`; add "version" (6.11.2 for pyside6/pyside6-addons/pyside6-essentials/shiboken6, 7.9.3.1.1 for cadquery-ocp-novtk/-proxy — the versions the registry already records in license_file / source_evidence); update test_sbom.py:84 and the docs SBOM sentence. Reviewer trial: same 11 licensed components, inventory and engine-bundle tests pass.
- LOW L1 tools/release/install_update.py:133-136 — non-string state values (e.g. "previous": 7) pass validation; rollback then raises uncaught TypeError (reproduced). Require isinstance str.
- LOW L2 server/src/packlab_server/backup.py:97 — create checks the object store for symlinks only; also refuse junctions.
- LOW L3 install_update.py:59-60 — root-is-link refusal has no test.
Round-1 items 2 (docs config backup), 3 (backup link refusal), 4 (tests), 5 (state/version checks), 6 (is not None), 7 (src close) verified PASS.
Limits: no physical/factory evidence involved; review covers source, diff and local test runs only.

Fixes: 742754606ea553d120d46f4915aacac8aff198de

## Addendum: fix verification (head 7b321aab8a438874570ab422582165cc650bcf6f, fix 742754606ea553d120d46f4915aacac8aff198de)
Verdict: PASS — M1, L1, L2, L3 resolved; no open findings from rounds 1-2.
- M1: sbom.py rule `match is not None and match.group(1) == locked`; registry `version` added (6.11.2 for pyside6/pyside6-addons/pyside6-essentials/shiboken6, 7.9.3.1.1 for cadquery-ocp-novtk/-proxy). Real SBOM still licenses the same 11 components.
- L1: read_state rejects non-str state values (InstallError, exit 2). L2: backup.create refuses junctions in the object store. L3: payload-root link test added.
- Reviewer evidence (isolated worktree, PYTHONPATH=".;core/src;server/src;apps/windows-studio/src", imports confirmed from the worktree): tests/server 81 passed; test_install_update + test_sbom + test_windows_redistribution_inventory + test_engine_bundle 35 passed, 0 skipped; ruff pass; mypy 0 issues/348 files.
- Mutation checks: reverting each of the root-link refusal, the state type check and the SBOM rule makes its corresponding test fail (tests are not tautological).
- Info: no direct test for the backup.create junction refusal (one-line change mirroring tested logic). Actions not run by reviewer.
