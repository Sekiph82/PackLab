# PL-0520 / PL-0521: QC results and revision evidence to the ERP (contract 1.3.0)

Status: client side implemented and tested against a mocked ERP transport (2026-12-04). Not
accepted against a running 1.3.0 ERP yet (see Limits).

## Contract

- Pin: `povu-ecosystem` 1.3.0, content_sha256 `683ff864…ab48a5`, ERP fa16a930 (contracts unchanged
  in 6b0dff2d). Vendored as `contracts/erp/povu-ecosystem-1.3.0/`; the 1.2.1 copy was replaced,
  as every earlier pin was (it stays in Git history). 1.3.0 is additive.
- Route: `POST /api/v1/sync/commands`, service scope `commands.write`. The issuing person
  (`issued_by.user_id`, IdP subject) needs the ERP right `quality.create`.

## PL-0520 QC results (`packaging_spec.qc_result`)

- `erp_contract.inspection_plan(release, critical=None)`: from an approved
  `packaging_spec_release` (approval and digest must match its content). Critical dimensions are
  the ones with both tolerances; naming one without a tolerance is refused.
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
  (409-type) or `validation_failed` (422-type). `ErpCommandRejected` carries that code, the
  HTTP-like status and a PackLab `reason` read from the ERP detail text:
  `digest_mismatch`, `inspection_conflict`, `unknown_dimension`, `unknown_release`, otherwise
  the contract code (e.g. `forbidden` for a missing `quality.create`). The detail-text match
  follows the ERP 6b0dff2d messages and falls back to the contract code if they change.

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
- Live gate check (127.0.0.1:8270, 2026-12-04): token with `commands.write` issued and the route
  reached, but both commands got 422 `validation_failed` before any rule ran. The same command
  validates against the 1.3.0 schema and fails only the `type` enum of 1.2.1, so the gate
  process most likely still runs the pre-1.3.0 contract. The full digest of the gate spec and
  an ERP-linked issuer with `quality.create` were also not available to PackLab.
- No Studio QC page and no automatic sending from the PackLab server yet.
