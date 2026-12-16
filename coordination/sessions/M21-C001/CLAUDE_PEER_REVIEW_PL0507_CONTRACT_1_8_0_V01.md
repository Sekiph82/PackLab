# CLAUDE_PEER_REVIEW PL-0507 ERP contract 1.8.0 pin, V01

Reviewer: independent Claude Code source reviewer (did not write this change). Date 2026-12-16.
Scope: branch `erp-contract-1.8.0`, HEAD 20e1c5c9 on origin/main f8b44bba (one commit).
ERP read only: `C:\Users\sekip\Desktop\fmcg-erp-system` at 846fba0c (no checkout, edit or commit).

## Verdict: PASS_WITH_FOLLOWUPS

No blocking defect. The pin, the vendored bytes and the hash are correct; the client code path is
right for ERP's real wire behaviour. Follow-ups are wording and test-depth items (all Low/Info).

## What was verified (own checks)

1. Vendored tree: `git -C <erp> archive 846fba0c contracts/RELEASE.json contracts/v1` extracted
   under `.claude/scratch/`, `diff -r` against `contracts/erp/povu-ecosystem-1.8.0/`: IDENTICAL.
   Scratch removed. Only `povu-ecosystem-1.8.0` remains under `contracts/erp/`.
2. Hash: `erp_contract.verify_vendored_contract` (PackLab's own `release_hash`) reproduces
   `b730ae4c286458564ce699a0a0c54e675483cdec0f3dc3784a6bcf10efe452a2`; same value in RELEASE.json.
3. 1.7.0 provenance: `git diff 4ce46fc7 a0a8d0b8 -- contracts` in ERP is empty, so the 1.7.0 that
   ERP's RELEASE.json records at `a0a8d0b8` has the same content as PackLab's 1.7.0 pin from
   4ce46fc7 (sha 0f1767cf...); 4ce46fc7 is an ancestor of 846fba0c.
4. Schema diff 1.7.0 -> 1.8.0 (`git diff -M` of the vendored trees): error.code enum gains
   `packaging_spec_not_approved`; `stability_study_result_payload` gains optional
   `supersedes_study_id`; one new valid fixture; all other fixtures 100% renames. Additive for
   PackLab (PackLab does not send stability results; no required field, no narrowed enum).
5. ERP behaviour at 846fba0c (source read):
   - Arrival: `ecosystem_commands._apply` runs `ecosystem_bom.check_draft` (no writes) for
     `bom.propose_draft`; a refusal becomes `CommandError(422, CONTRACT_CODES[...] or
     validation_failed, message)`; `handle` stores `status: rejected` with envelope
     `{error: <message>, code, detail: <message>, retryable: false, correlation_id: command_id}`,
     returned with HTTP 200 (ERP test `test_m60_g2_proposals_db.py`). Not retryable, so the claim
     is kept and a replay of the idempotency key returns the same stored result.
     `CONTRACT_CODES`: invalid_bom->validation_failed, erp_record_mismatch->not_found,
     unit_mismatch, packaging_spec_not_approved. Unexpected exceptions stay
     `internal_error` retryable (claim released), forbidden for rights, unchanged.
   - Race: `ecosystem_proposals.decide` (approve=True) re-runs `create_draft` -> `check_draft`;
     any 422 closes the command as `rejected` with the mapped code, same envelope shape,
     correlation_id = command id, audit `ECOSYSTEM_PROPOSAL_INVALID`, then re-raises 422 to the
     approver. Replay returns it (ERP test asserts this). Reviewer refusal remains
     `rejected`/`forbidden`, not retryable.
6. PackLab client: `submit_command` -> `command_refusal` -> `ErpCommandRejected(code, retryable
   from the envelope)`; no `_REFUSAL_HINTS` string can collide with ERP's BOM messages. So
   `propose_bom` raises ErpCommandRejected with the ERP code and `retryable False` for both the
   arrival and the replayed race result. Docstring broadly matches.
7. Tests (own run): `pytest ... test_erp_contract_bom_glb.py test_erp_contract.py
   test_gs1_placement.py test_erp_client.py test_erp_qc_evidence.py
   tests/server/test_department_profiles.py` -> **243 passed** in 23.16 s. Basetemp deleted.
8. Docs: PL-0518 and PL-0520/0521 now name 1.8.0 / 846fba0c; pin doc table matches the
   constants; TASKS.md line 1101 note matches the pin, sha and gate status (PL-0507 stays open).

## Findings

- **F1 Low (accuracy)** - race-path wording overstates ERP. ERP does not close a pending proposal
  when the spec changes; it closes it only when an approver *tries to approve* (decide,
  approve=True) and `check_draft` then fails. Until someone acts, PackLab keeps seeing
  `pending_approval`; if the approver refuses instead, the result is `forbidden`. Also the late
  close can carry any of the four codes (an ERP material/unit change too), not only
  `packaging_spec_not_approved`.
  `core/src/packlab_core/erp_client.py:401-404`,
  `core/src/packlab_core/erp_contract.py:424-427`,
  `docs/ecosystem/PL-0507_ERP_CONTRACT_V1_PIN_AND_CONFLICTS.md:20-22`, `TASKS.md:1101`
  ("closes a pending one as rejected if the spec stops being approved"). Suggest: "when an
  approver later approves and ERP's checks fail (e.g. the spec is no longer approved), ERP closes
  it as rejected with the check's code".
- **F2 Low (test depth)** - the new test
  `tests/core/test_erp_contract_bom_glb.py:131-151` is a single canned 200/rejected answer through
  the generic `command_refusal` path; its value is the schema check that the 1.8.0 enum accepts
  the code (would fail on 1.7.0). It does not exercise the replay sequence (first
  `pending_approval`, same command again -> `rejected`/`packaging_spec_not_approved`), nor assert
  `detail`/`correlation_id` propagation. The synthetic envelope differs from ERP's real one
  (`error` is ERP's human message and `correlation_id` is the command id, not
  `"proposal_refused"`/`"synthetic-correlation-1"`); harmless for the assertions, but mirroring
  ERP's shape would make it evidence of the real wire. Suggest a two-answer fake opener test.
- **F3 Low/Info** - `ErpCommandRejected._STATUS` (`core/src/packlab_core/erp_client.py:113`) maps
  only version_conflict/validation_failed/forbidden; `not_found`, `unit_mismatch` and
  `packaging_spec_not_approved` get `status == 400`, although ERP raises all of them as 422
  internally. The class docstring (lines 105-111) says status is mapped, so not wrong, but a
  caller branching on 422 for "contract refusal" would miss three BOM codes. Either add them as
  422 or document 400 for codes outside the three. No current caller branches on it.
- **F4 Low (stale text)** -
  `tests/core/test_erp_contract_bom_glb.py:106-107` docstring still says "ERP 4ce46fc7 checks
  spec revisions only when a person approves" (false for the pinned 1.8.0);
  line 162 comment "the old fixtures are still in the 1.7.0 tree";
  `docs/ecosystem/PL-0507_ERP_CONTRACT_V1_PIN_AND_CONFLICTS.md:44-46` (1.7.0 section) says
  `unit_mismatch` belongs to stock commands PackLab does not send, which the 1.8.0 section
  (line 20) now contradicts for BOM proposals; add "(and, since 1.8.0, BOM proposals)".
- **F5 Info** - `tests/core/test_gs1_placement.py:429-431` pins ERP's `previous` 1.7.0 entry
  (a0a8d0b8, 0f1767cf...); verified against ERP history (item 3). Rename of
  `test_erp_contract_1_7.py` leaves only a historical reference in
  `coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0507_CONTRACT_1_7_0_V01.md:72` (read-only
  evidence, fine).

## Limits

No live ERP (gate E3); ERP behaviour taken from source and ERP's own DB tests at 846fba0c, not
run here. No CI run inspected for this branch. PL-0507 authentication parts remain gated.
