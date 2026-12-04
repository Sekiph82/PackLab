# CLAUDE_PEER_REVIEW PL-0520 / PL-0521 V01 (PR #131)

- Reviewer: independent Claude Code reviewer subagent (did not author the change).
- PR: #131, branch `feat/pl-0520-0521-contract-130`, head `59ed54c4`, base `origin/main` `ebaca2a1`.
- Scope: ERP contract pin 1.3.0, `qc_result_payload` / `inspection_plan` (PL-0520),
  `revision_evidence_payload` (PL-0521), `ErpClient.submit_command` / `send_qc_result` /
  `send_revision_evidence`, `command_refusal`, tests `tests/core/test_erp_qc_evidence.py`, docs.

## Verdict: CHANGES_REQUIRED (small, non-safety)

The safety invariants hold and are pinned by tests: no verdict/pass/fail is ever sent,
`metric_verified` needs a calibration ref and is refused for synthetic values, the inspection
plan needs an approved release with matching digests, and revision evidence cannot be bound as
an approval. The required changes are F1 (wrong refusal reason for non-QC commands), F2 (plan
builder crashes with TypeError on an ERP-shaped release; source not documented) and F4 (stale
Limits). F3 and F5 are recommended, not blocking.

## Findings

### F1 MEDIUM: `command_refusal` applies QC detail-text hints to every command type
`core/src/packlab_core/erp_contract.py:660-678`, used by `core/src/packlab_core/erp_client.py:334`
for all commands through `submit_command`. The hints match substrings without knowing the command
type. Reproduced with ERP 6b0dff2d `backend/app/services/packaging_import.py` refusal texts:
- "This release id was already imported with different content." (ERP code release_conflict)
  -> reason `unknown_release` (wrong, that is the opposite meaning).
- "Every designed dimension needs a metric_verified measurement ..." -> `unknown_dimension` (wrong).
The contract `code` stays correct, so nothing unsafe happens today (no caller branches on
`reason` yet), but the documented public `reason` is wrong for `packaging_spec.import_release`.
Fix: apply the hints only for `packaging_spec.qc_result` (pass the command type), or match the
full ERP sentences; add a test with the import release_conflict text.

### F2 MEDIUM: `inspection_plan` raises TypeError on an ERP-stored release; plan source undocumented
`core/src/packlab_core/erp_contract.py:486` -> `spec_digest` line 299 expects artifacts as
objects. The ERP stores the content with artifacts as plain digest strings and without the
approval block, so a plan built from what the ERP holds fails with an untyped
`TypeError: string indices must be integers` (reproduced locally), not `ErpContractError`.
Coordinator's live-gate observation (a) agrees. The plan has to come from PackLab's own stored
approved release; `docs/implementation/PL-0520_0521_ERP_QC_AND_REVISION_EVIDENCE.md:16-18` says
"(as imported into the ERP)" in the docstring sense, which reads as the ERP copy. Fix: document the
source and turn malformed artifacts into `ErpContractError` (or accept digest strings); one test.

### F3 LOW: `ErpCommandRejected.status` is synthetic, not the wire status
`core/src/packlab_core/erp_client.py:75-93`. A stored `rejected` result arrives with HTTP 200;
the exception carries 409/422/403 from the code map (coordinator observation (b), confirmed:
ERP `ecosystem_sync.py` returns the result body with 200, `handle()` stores rejected results).
It is called "HTTP-like" in the doc, so not wrong, but callers that log `status` as the HTTP
answer will be misled. Recommend stating in the class docstring that the wire status was 200.

### F4 LOW: doc Limits are stale
`docs/implementation/PL-0520_0521_ERP_QC_AND_REVISION_EVIDENCE.md:56-60` still describes the
422 gate refusal (gate on pre-1.3.0 contract). Superseded by the coordinator's later live check
(below). Update the Limits with the current result.

### F5 LOW: test gaps found by mutation probes
21 source mutations against `tests/core/test_erp_qc_evidence.py` + `tests/core/test_erp_contract.py`
(source restored after each, `git status` clean): 17 killed, 4 survived:
- M4 drop `release.get("content_sha256") != digest` in `inspection_plan` (erp_contract.py:489):
  survives because every parametrized case also breaks the approval digest. Add a case where only
  the release's own `content_sha256` is wrong.
- M15 drop the `command_id` echo check (erp_client.py:332): untested.
- M19 drop the `sample_size` positive-int check (erp_contract.py:589): untested.
- M20 allow empty measurements (erp_contract.py:579): untested.
Killed: synthetic metric_verified, missing calibration, approval decision, approval digest,
bare-release guard, rejected-as-success, 409 status map, added verdict, synthetic label, unit
check, scale_state check, actor UUID check, event enum, tolerance filter, command type guard,
hint order, revision content_sha256 regex.

### F6 INFO: reported flaky test is a pre-existing test-mock race, not this PR
`tests/core/test_erp_client.py::test_a_rotated_token_is_fetched_again_once`: 12/12 pass alone;
in whole-file loops on the PR head it failed 2 of 55 runs (both in the first 25 runs;
0 of the last 30) with
`ErpRequestError: erp_0_unreachable: ConnectionAbortedError` at the second import (after the
token is cleared). Likely cause (not proven by a capture): the mock handler answers 401 in `_authorised()` before reading the
request body (`tests/core/test_erp_client.py:96`), and on Windows closing a socket with unread
data sends RST, so the client sometimes sees an aborted connection instead of the 401. Neither
`_call` nor that test file is changed by this PR. On `origin/main` (5c8dcb86) 50 whole-file runs
passed. 2/55 vs 0/50 is not statistically decisive; the flake is real (seen by builder and
reviewer), and by mechanism it does not depend on this PR. Fix (separate PR): read the body before replying 401.

### F7 INFO: `release.py` not vendored
Vendored tree equals ERP 6b0dff2d `contracts/` blob-for-blob except `contracts/release.py` (the
hash tool), which the earlier pins also omitted; PackLab has its own `release_hash`. Consistent.

## Checks that passed

- Byte identity: `git ls-tree -r` blob ids of `contracts/erp/povu-ecosystem-1.3.0/` equal ERP
  6b0dff2d `contracts/` for all 35 files (RELEASE.json, schema, 32 fixtures); only `release.py`
  absent (F7). ERP `contracts/` last changed at fa16a930, unchanged in 6b0dff2d, matching
  `CONTRACT_SOURCE`. Own recomputation of the release hash (CRLF->LF, sorted `v1/` paths):
  `683ff8641514866e5267cd0c96d90e1c7f3657f06f07dafda56eea1987ab48a5` = RELEASE.json =
  `CONTRACT_CONTENT_SHA256`.
- 1.2.1 removal: no code, test, packaging spec or workflow references `povu-ecosystem-1.2.1`;
  remaining mentions are historical docs/TASKS/review records. `contract_root()` derives the
  directory from `CONTRACT_VERSION`.
- `qc_result_payload`: no verdict/pass/fail/result key is produced; schema forbids them
  (`additionalProperties: false`, ERP invalid fixtures). metric_verified refused when synthetic or
  without calibration_ref; synthetic always labelled in notes (prefix survives the 2000 cut).
- `inspection_plan`: requires `approval.decision == approved`, approval digest == release digest
  == recomputed content digest; only dimensions with both tolerances; naming an untoleranced one
  is refused.
- PL-0521: payload has no `decision` field, so `packaging_spec_release(..., approval=evidence)`
  refuses it (`approval_not_bound_to_this_content`) even with `event="approved"` and the right
  digest; not a valid `approval_evidence`; command has no target; ERP handler 6b0dff2d
  `_revision_evidence` only writes an `ECOSYSTEM_SOURCE_EVIDENCE` audit row and returns
  `{"status": "applied"}`. No PackLab code reads the evidence result as an approval (only callers
  are tests).
- Refusal mapping vs ERP 6b0dff2d `ecosystem_commands.handle`: pre-acceptance refusals
  (422 invalid command, 403 other company, 409 idempotency/version conflict) come back as HTTP
  errors -> `ErpRequestError` via `_call`; post-acceptance refusals (`_err(409 digest_mismatch /
  inspection_conflict)`, `_err(422 unknown_release / unknown_dimension)`, missing right 403) are
  stored `rejected` results with HTTP 200 and codes version_conflict / validation_failed /
  forbidden -> `ErpCommandRejected`. Detail texts of the four QC refusals match the hints.
- `import_release` bare-release guard matches ERP `_apply` (validates
  `packaging_spec_import_release_payload` = `{"release": ...}`); refused before any network call.

## Evidence (reviewer's own runs, Windows, repo venv)

- Focused: `pytest tests/core/test_erp_*.py tests/core/test_pack_sustainability.py tests/server`
  -> 241 passed.
- `ruff check core apps server tools tests` (CI scope) -> pass; `ruff format --check` on changed
  Python -> already formatted; `mypy --no-incremental core apps server tools` -> no issues in 356
  files; `python -m tools.ci.ci_data_safety --tracked --check-workflows --check-signing-secrets`
  -> PACKLAB_CI_DATA_GUARD=PASS. (`ruff check .` reports 45 errors only in
  `coordination/` evidence scripts and `preview/`, outside CI scope and unchanged.)
- Flaky loops: PR head 12/12 single-test runs pass, 53/55 whole-file runs pass; main 50/50 (F6).
- GitHub Actions for 59ed54c4 (`gh pr checks 131`): Locked Python quality pass (run
  47285374914, 27m22s); Scan tracked repository for signing material pass (run 47285374858).

## Live gate (coordinator-supplied, not run by this reviewer)

The coordinator re-ran against the local gate ERP now at 6b0dff2d, using PR head 59ed54c4 and
the PR's own functions with a synthetic issuer without approval rights: qc_result applied with
ERP verdict fail (expected, readings metric_unverified); idempotent replay returned the same
record id; revision_evidence applied and wrote an ECOSYSTEM_SOURCE_EVIDENCE audit row; a wrong
digest raised ErpCommandRejected version_conflict / digest_mismatch; release rows unchanged and
still DRAFT. This supersedes the earlier 422 result (pre-1.3.0 gate). The reviewer did not call
the gate.

## Limits

- Synthetic values and mocked transport in tests; no physical inspection, no real calibrated
  instrument, no production ERP or company IdP acceptance.
- No Studio QC page and no automatic sending from the PackLab server yet.
- This review does not accept PL-0520/PL-0521 by itself; task closure stays with the
  coordinator after the required changes.

---

## V01-R1: fix verification (head 9c039bd0, diff 087428bf..9c039bd0)

Same independent reviewer, fresh detached worktree; reviewed the diff and source myself.

### Verdict: PASS

| Finding | Status | Evidence |
|---|---|---|
| F1 | FIXED | `erp_contract.py` `_REFUSAL_HINTS` now holds the four full `qc_result` refusal sentences; compared verbatim with ERP 6b0dff2d `ecosystem_commands.py` `_qc_result` messages (the stored detail is `_refusal(exc)` = `detail["message"]`): identical. New test `test_non_qc_refusal_texts_get_no_qc_reason` feeds both `packaging_import` texts and gets `(code, code)`. FakeErp texts aligned to the ERP sentences. |
| F2 | FIXED | `inspection_plan` refuses input without an approval mapping (`inspection_plan_needs_packlab_approved_release`); `spec_digest` refuses non-list artifacts or non-object items (`spec_artifacts_must_be_artifact_objects`). Docstring and doc name PackLab's own stored approved release as the only source. Test covers both ERP-shaped variants. |
| F3 | FIXED | `ErpCommandRejected` docstring and the doc state that `status` is mapped from the contract code and the wire answer was HTTP 200. |
| F4 | FIXED | Limits rewritten with the live rehearsal-gate summary (no names/UUIDs), the 422 note marked superseded, rehearsal-only limits stated. |
| F5 | FIXED | New tests: release-own-digest case, foreign `command_id` answer, sample_size (0, -1, True, "5", 2.0), empty measurements. |

Shared `spec_digest` change, callers checked: `packaging_spec_release` (erp_contract.py:317),
`inspection_plan`, `server/src/packlab_server/erp_publisher.py:141` (content built from
`erp_spec` with artifacts replaced by the `_upload` artifact objects, or the key removed) and the
tests in `test_erp_client.py`, `test_erp_contract.py`, `test_pack_sustainability.py`. All pass
lists of artifact objects or omit the key, so valid callers are unaffected; the only new
refusals are inputs that previously raised an untyped TypeError (string items, `None`) or a
non-list iterable (tuple), which no caller produces. The ERP digest rule (`artifacts: []` when
absent) is unchanged; the golden-fixture digest tests still pass.

Mutation probes re-run (25 mutants, source restored after each, `git status` clean): 25 killed,
0 survived. They are the 21 from V01 with M18 adapted to the new sentences, plus:
dimension hint back to a substring, approval-block guard off, artifact-object check off, and a
changed digest sentence. The four V01 survivors (M4, M15, M19, M20) are now killed.

Runs (reviewer's own, Windows, repo venv): focused `tests/core/test_erp_*.py`,
`tests/core/test_pack_sustainability.py`, `tests/server` -> 252 passed; `ruff check core apps
server tools tests` pass; `ruff format --check` on the changed Python files: already formatted;
`mypy --no-incremental core apps server tools`: no issues in 356 files;
`tools.ci.ci_data_safety --tracked --check-workflows --check-signing-secrets`:
PACKLAB_CI_DATA_GUARD=PASS.

F6 (pre-existing flaky mock in `tests/core/test_erp_client.py`) and F7 (no `release.py`) remain
INFO, outside this PR. Limits from V01 still apply (synthetic values, mocked transport plus one
rehearsal-gate check; no production ERP, company IdP or calibrated instrument).

GitHub Actions for 9c039bd0 (`gh pr checks 131`): Locked Python quality success (run
47290615828); PackLab Signing Material Guard success (run 47290615698).
