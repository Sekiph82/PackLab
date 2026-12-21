# PL-0520 / PL-0521: QC results and revision evidence to the ERP (contract 1.3.0)

Status: client side implemented and tested against a mocked ERP transport and checked once
against the local rehearsal gate ERP (2026-12-04, see Limits).

## Contract

- Pin: `povu-ecosystem` 1.3.0, content_sha256 `683ff864…ab48a5`, ERP fa16a930 (contracts unchanged
  in 6b0dff2d). Vendored as `contracts/erp/povu-ecosystem-1.3.0/`; the 1.2.1 copy was replaced,
  as every earlier pin was (it stays in Git history). 1.3.0 is additive. The current pin is
  1.9.0 (ERP 239b4985; 1.7.0, 1.8.0 and 1.9.0 are additive, 1.6.0 added BOM, lot, stock and filling-target projections, 1.4.0 added the `product_barcode` entity and 1.5.0 its carton/pallet
  symbology for PL-0518); the two 1.3.0 commands are unchanged in it.
- Route: `POST /api/v1/sync/commands`, service scope `commands.write`. The issuing person
  (`issued_by.user_id`, IdP subject) needs the ERP right `quality.create`.

## PL-0520 QC results (`packaging_spec.qc_result`)

- `erp_contract.inspection_plan(release, critical=None)`: built from PackLab's own stored,
  approved `packaging_spec_release` (the message PackLab sent), not from ERP data. Approval and
  digest must match its content. The ERP-stored copy (artifacts as bare digest strings, no
  approval block) is refused with `ErpContractError`. Critical dimensions are the ones with
  both tolerances; naming one without a tolerance is refused.
- `erp_contract.qc_result_payload(plan, measurements, inspection_id=, inspected_at=, synthetic=)`:
  raw readings only. There is no verdict, pass or fail field: the ERP judges the readings
  against the released tolerances. Each reading states its `scale_state`; `metric_verified`
  needs a calibration reference and is refused for synthetic values. `synthetic=True` puts
  `SYNTHETIC test values, not a physical inspection` in the notes.
- Wrap with `erp_contract.command(... command_type="packaging_spec.qc_result")` (company scope,
  `idempotency_key = packlab-<intent uuid>`); send with `ErpClient.send_qc_result`.
- Idempotency: a retry with the same intent replays the stored result. The ERP also dedupes on
  `inspection_id`: same id with other content is `inspection_conflict`.
- Refusals: the ERP stores a `rejected` command_result whose code is only `version_conflict`
  (409-type) or `validation_failed` (422-type). `ErpCommandRejected` carries that code, a
  status mapped from it (409/422/403; the wire answer was HTTP 200) and a PackLab `reason`:
  `digest_mismatch`, `inspection_conflict`, `unknown_dimension`, `unknown_release`, otherwise
  the contract code (e.g. `forbidden` for a missing `quality.create`). The reason is read only
  from the full ERP 6b0dff2d `qc_result` refusal sentences, so refusals of other commands keep
  the contract code; it falls back to the contract code if the sentences change.

## PL-0521 revision evidence (`packaging_spec.revision_evidence`)

- `erp_contract.revision_evidence_payload(...)`: actor (IdP subject UUID + name), event
  (`revision_created`, `submitted_for_review`, `approved`, `rejected`, `superseded`,
  `released`), revision id, optional content digest and release id. Send with
  `ErpClient.send_revision_evidence`.
- The ERP writes it to its audit log as `ECOSYSTEM_SOURCE_EVIDENCE` (target = release_id).
  It is never an ERP approval, also for `event="approved"`: the command has no target, changes
  no ERP record, and the payload cannot be bound as the `approval` of a release
  (tested in `tests/core/test_erp_qc_evidence.py`).

## Import through /commands (ERP 6b0dff2d)

PackLab imports releases through the dedicated `POST /api/v1/ecosystem/packaging-releases`
(`server/src/packlab_server/erp_publisher.py`). `spec_import_command` already builds
`{"release": ...}`; `ErpClient.submit_command` now refuses a bare release for
`packaging_spec.import_release`.

## Limits

- Tests use synthetic values and a mocked transport; no physical inspection is claimed.
- Live gate check: 2026-12-04, rehearsal gate ERP at 6b0dff2d, synthetic issuer with
  quality-create only: qc_result applied (ERP verdict fail because readings metric_unverified;
  idempotent replay returned same record), revision_evidence applied
  (ECOSYSTEM_SOURCE_EVIDENCE audit), wrong digest rejected version_conflict/digest_mismatch,
  release rows unchanged DRAFT. This supersedes the earlier 422 refusal, which came from a
  gate still on the pre-1.3.0 contract.
- Rehearsal gate only: no production ERP, no company identity provider acceptance, no real
  calibrated instrument.
- No Studio QC page and no automatic sending from the PackLab server yet.
