# CLAUDE_PEER_REVIEW PR #125 V01

- PR: https://github.com/Sekiph82/PackLab/pull/125 (`chore/erp-fixture-synthetic-note` -> `main`)
- Reviewed head SHA: `4776122bfc0c17b8b0afccf1434f738d1e3fbd56`
- Reviewer: Claude Code (independent of the author), review of the PR diff only
- Verdict: **PASS**

## Scope check

- `gh pr diff 125`: one file, `tests/core/test_erp_contract.py`, +3 / -0. Comment-only; no code, assertion, or fixture change.
- `git diff origin/main HEAD` at the head SHA reports the same single-file, 3-insertion change.

## Claim check: no production code builds `SpecDimension` outside `erp_contract.py`

- Repo-wide grep (`--include` py/ts/tsx/js/mjs/swift/kt/toml/cfg/yml/json, excluding node_modules, caches and `contracts/`) at the head SHA:
  - `SpecDimension(` constructor calls appear only in `tests/` (`tests/core/test_erp_contract.py`, `tests/core/test_pack_sustainability.py`, `tests/server/test_department_profiles.py`).
  - `core/src/packlab_core/erp_contract.py` defines the class (line 128), uses it as a type in `spec_content` (line 202), and exports it in `__all__` (line 552).
  - Production imports of `erp_contract` (`desktop_signin.py`, `erp_client.py`, `erp_sync.py`, `server_sync.py`, `server/.../erp_publisher.py`, `server/.../store.py`) do not import `SpecDimension`.
  - `server/src/packlab_server/store.py:833` (`_check_erp_spec`) reads `erp_spec` as plain dicts and never constructs a `SpecDimension`.
- Claim holds: **confirmed**.

## Advice check against `SpecDimension.releasable()` (erp_contract.py lines 150-160)

- `designed` returns True only when `scale_state == "not_applicable"` and both `tolerance_minus_mm` and `tolerance_plus_mm` are not None.
- The comment's advice (`provenance="designed"`, `scale_state="not_applicable"`, with tolerances) matches that rule. Confirmed by the test `test_designed_geometry_needs_tolerances_and_a_dieline` (lines 273-289), which asserts `metric_unverified` and missing tolerances are not releasable.
- Non-blocking gap (LOW, documentation only): `releasable()` is necessary but not sufficient. `spec_content` also requires a dieline/drawing artifact for designed geometry (`erp_contract.py:253`, `designed_geometry_needs_a_dieline_or_drawing_artifact`; invalid fixture `packaging_spec_release__designed_without_dieline.json`). The comment does not mention this, so following it literally would still fail. Suggested optional follow-up: add "plus a dieline/drawing artifact" to the comment. This does not block the PR.

## Other evidence

- Tests at the head SHA (detached worktree, `PYTHONPATH=core/src:server/src`): `pytest tests/core/test_erp_contract.py tests/core/test_pack_sustainability.py tests/server/test_department_profiles.py` -> 112 passed.
- Contract golden fixtures `contracts/erp/povu-ecosystem-1.2.1/v1/fixtures/valid/packaging_spec_release.json` and `packaging_spec_import_release_payload.json` also carry `CAL-CALIPER-07` with `metric_verified`. They are marked "synthetic" in the approver name and approval reason, so they are not misleading. The new comment does not cover them, which is acceptable because the PR only touches the test helper.
- GitHub checks at the head SHA: "Scan tracked repository for signing material" SUCCESS; "Locked Python quality" had no conclusion yet when checked. Reviews: 0. Mergeable: MERGEABLE.

## Limits

- Review covers the 3-line comment and the claim/advice check only. It does not assess the wider ERP contract or the fixture content beyond the items above.
