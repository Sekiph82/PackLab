# PL-0507: ERP contract v1 pin and conflict review (PackLab)

Status: contract part implemented, 2026-11-30. Authentication parts stay BLOCKED by ERP gate E3
(M57.S03.T003). This is PackLab's handoff evidence for ERP M57.S02.T002 / gate E2.

## Current pin: 1.9.0 (2026-12-21)

| Field | Value |
|---|---|
| Version | `1.9.0` |
| content_sha256 | `fd73d513f68b925dd533623c065f9acdcfac1b20d10278b1b204f69a4ed1871e` (recomputed by PackLab's `release_hash` from the vendored files) |
| Source | `Sekiph82/fmcg-erp-system` 239b4985 (1.9.0 released in ecb447ad; 239b4985 only adds 1.8.0 to RELEASE.json `previous`) |
| Vendored copy | `contracts/erp/povu-ecosystem-1.9.0/` (`RELEASE.json` and `v1/` from ERP 239b4985 `contracts/` via `git archive`; 1.8.0 stays in Git history) |

1.9.0 is additive (ERP third integrator audit INT-N010, owner decision 2026-12-21, option A).
PackLab now tells ERP what it holds: after a snapshot is loaded and saved, `erp_sync.sync`
calls `ErpClient.complete_snapshot` (`POST /api/v1/sync/snapshots/{id}/complete`,
`snapshot_complete_result`); only then does ERP count the snapshot as handed to PackLab. After
the pass is saved it sends `ErpClient.ack_feed` (`POST /api/v1/sync/feed/ack`,
`feed_ack_request`) with the last applied sequence and the cursor saved with it; the cursor
carries ERP's feed epoch, so an acknowledgement from before an ERP restore is refused instead
of being taken for the new feed. Before 1.9.0 PackLab never acknowledged. Once PackLab did
either, ERP treats its service account as strict (an ack without cursor is refused). Both
calls are best effort: the projection is already saved. An ERP before 1.9.0 has no complete
route (the call is refused and `SyncReport.confirm_errors` records it without failing the sync)
and accepts the acknowledgement without checking the cursor.

## Pin 1.8.0 (2026-12-16, superseded by 1.9.0)

| Field | Value |
|---|---|
| Version | `1.8.0` |
| content_sha256 | `b730ae4c286458564ce699a0a0c54e675483cdec0f3dc3784a6bcf10efe452a2` |
| Source | `Sekiph82/fmcg-erp-system` 846fba0c |

1.8.0 is additive and closes the gap PackLab raised on 1.7.0: ERP now runs an approver's checks
when a `bom.propose_draft` arrives (no writes). A proposal no approver could approve gets
`command_result` `rejected` at once, not retryable, with a contract code: new
`packaging_spec_not_approved` (a packaging line's item has PackLab specs but none ERP-approved,
or `source_ref` names a revision ERP has not approved), `validation_failed`, `not_found` or
`unit_mismatch`. A waiting proposal stays `pending_approval` until a person decides: approval
gives `applied` with the DRAFT BOM id as `record_id`, a refusal `rejected` with `forbidden`, and
if the checks fail at that approval (e.g. the spec is no longer approved) ERP closes it as
`rejected` with the mapped code; sending the same command again (same idempotency key) returns
the stored result. `ErpClient.propose_bom` raises `ErpCommandRejected` with that code.
`stability_study_result_payload.supersedes_study_id` is FormuLab-only. ERP's RELEASE.json records
1.7.0 at erp_commit `a0a8d0b8` (same content_sha256 PackLab pinned from 4ce46fc7).

## Pin 1.7.0 (2026-12-16, superseded by 1.8.0)

| Field | Value |
|---|---|
| Version | `1.7.0` |
| content_sha256 | `0f1767cf537d54a2148a60c2fda57f32c2aa3f19127c914cfffeb6ce91fedfef` (recomputed by PackLab's `release_hash` from the vendored files) |
| Source | `Sekiph82/fmcg-erp-system` 4ce46fc7 |
| Vendored copy | `contracts/erp/povu-ecosystem-1.7.0/` (`RELEASE.json` and `v1/` from ERP 4ce46fc7 `contracts/` via `git archive`; ERP's `release.py` not vendored; 1.6.0 stays in Git history) |

1.7.0 is additive; every 1.6.x payload and digest stays valid. What PackLab uses:

- `bom.propose_draft` (ERP M60 INT-125): a `packaging_item` line names its spec revision in
  `source_ref` = the `source.revision_id` of a packaging_spec_release ERP imported and APPROVED
  for that item (`packaging_bom_proposal` line tuple's optional 5th item; the publisher writes
  revision ids as `<asset id>:<revision>`). In 1.7.0 ERP checked the spec link only when a
  person approved and the failure stayed with that approver (gap raised with ERP, closed in
  1.8.0 above). Without `source_ref` ERP links the item's latest approved spec.
  `ErpClient.propose_bom` sends it.
- error code `unit_mismatch` (quantity unit not convertible to the ERP unit): for stock
  commands, which PackLab does not send (raw-material ones wait for a manager:
  `pending_approval`), and since 1.8.0 also for BOM proposals.
- feed: `lot` gains retest_date, retest_overdue, qc_status; `stock_balance` gains qc_status. The
  generic projection stores them; no PackLab view reads them yet. `cursor_expired` (410, also
  after an ERP restore) already leads to a fresh snapshot (`erp_sync`). The feed ack endpoint is
  not used.
- ERP's 3D viewer (frontend `artifact_view.ts` glbCheck, INT-127) shows a GLB only when its
  header length is the file size, its JSON chunk is at most 4 MB, it uses no Draco/meshopt/KTX2
  extension and no buffer or image URI other than `data:`; ERP still stores and offers others for
  download. `glb_view_problems` applies the same rules and `ErpClient.upload_artifact` refuses
  such a GLB before upload (stricter than ERP, so the release fails instead of carrying an
  unviewable model); PackLab's own GLB writers (design model, closure thread, Blender export
  with Draco off and no URIs) write plain GLBs.
- FormuLab-side entities (product_release_spec, pilot_batch_result, formula_release_decision,
  coa_result, stability results) are not used by PackLab.

## Pin 1.6.0 (2026-12-09, superseded by 1.7.0)

| Field | Value |
|---|---|
| Version | `1.6.0` |
| content_sha256 | `45ffcb341de84586280cf4bc29d632424fe4276df158f8b2d9a85f4e88a17bd4` |
| Source | `Sekiph82/fmcg-erp-system` 2ce2e06b |
| Vendored copy | `contracts/erp/povu-ecosystem-1.6.0/` (`RELEASE.json` and `v1/` from ERP 2ce2e06b `contracts/` via `git archive`; ERP's `release.py` not vendored; PackLab's `release_hash` recomputes the pinned digest; 1.5.0 stays in Git history) |

1.6.0 is additive (PL-0508): new entity names `bom_line`, `lot` and `filling_target`; `bom` and `stock_balance` were already enum names and now carry published fields. `bom` (header: bom_code, bom_name, bom_type,
product_id, base_qty, base_uom, expected_process_yield_pct, version_no, revision_no, is_default,
lifecycle, effective_from/to), `bom_line` (own record per line, linked by data.bom_id: line_no,
component_type, item_type, item_id, item_code, child_bom_id, required_qty, required_uom,
basis_type, wastage_pct, process_loss_pct, is_optional, critical_component; deleted line =
tombstone), `lot` (lot_number, batch_number, manufacture/expiry date, is_quarantine, product or
material, supplier), `stock_balance` (per warehouse/location/lot: on hand, reserved, available
in the item's ERP unit, is_blocked; read-only, stock changes only via `stock.*` commands) and
`filling_target` (profile, version, effective dates, bulk and SKU product, standard fill volume +
unit, symmetric tolerance %, density g/ml, linked packaging BOM, active). No costs. Not in 1.6.0
(ERP has no source): headspace/fill height, declared quantity, asymmetric tolerance and line /
filler constraints. The generic projection (`erp_sync`) already stores every entity; no
PackLab view reads the new entities yet.

## Pin 1.5.0 (2026-12-04, superseded by 1.6.0)

| Field | Value |
|---|---|
| Version | `1.5.0` |
| content_sha256 | `d2995bc87a01092ae4203f42147627faf3407edc8686353c25e01c25361d2a11` |
| Source | `Sekiph82/fmcg-erp-system` 56b9aba2 |
| Vendored copy | `contracts/erp/povu-ecosystem-1.5.0/` (`RELEASE.json` and `v1/`, every blob identical to ERP 56b9aba2 `contracts/`; ERP's `release.py` is not vendored, as before; 1.4.0 stays in Git history) |

1.5.0 is additive: `product_barcode` gains `data.carton_barcode_type` and
`data.pallet_barcode_type` (same values as `barcode_type`; null or absent = not set in the ERP,
so no carton/pallet barcode may be derived). PackLab uses them for CARTON/PALLET symbols
(PL-0518). Every 1.4.x payload stays valid.

## Pin 1.4.0 (2026-12-04, superseded by 1.5.0)

| Field | Value |
|---|---|
| Version | `1.4.0` |
| content_sha256 | `867fd5833a9ec1d95014134ac3567fe19e3086394fcbd98617c55c0d3daf90b6` |
| Source | `Sekiph82/fmcg-erp-system` 937b5925 |
| Vendored copy | `contracts/erp/povu-ecosystem-1.4.0/` (`RELEASE.json` and `v1/`, every blob identical to ERP 937b5925 `contracts/`; ERP's `release.py` is not vendored, as before; 1.3.0 stays in Git history) |

1.4.0 is additive: feed entity `product_barcode` (ERP GS1 product configuration: `product_id`,
`gtin`, `barcode_type`, `packaging_level`, `carton_gtin`, `pallet_gtin`, `is_active`), in the
change feed and snapshots. PackLab reads the GS1 symbology from it (PL-0518, see
`docs/implementation/PL-0518_GS1_PLACEMENT.md`). Every 1.3.x payload and digest stays valid.

## Pin 1.3.0 (2026-12-04, superseded by 1.4.0)

| Field | Value |
|---|---|
| Version | `1.3.0` |
| content_sha256 | `683ff8641514866e5267cd0c96d90e1c7f3657f06f07dafda56eea1987ab48a5` |
| Source | `Sekiph82/fmcg-erp-system` fa16a930 (contracts unchanged in 6b0dff2d) |
| Vendored copy | `contracts/erp/povu-ecosystem-1.3.0/` (Git tree identical to ERP `contracts/v1`; 1.2.1 stays in Git history) |

1.3.0 is additive: commands `packaging_spec.qc_result` and `packaging_spec.revision_evidence`
(see `docs/implementation/PL-0520_0521_ERP_QC_AND_REVISION_EVIDENCE.md`). Every 1.2.x payload
and digest stays valid.

## Pin 1.2.1 (2026-12-01, superseded by 1.3.0)

| Field | Value |
|---|---|
| Version | `1.2.1` |
| content_sha256 | `f43902fe5a61a8e2d93251eacbaf2ef2b3fe155091614d4261d1dbab406bc3bc` |
| Source | `Sekiph82/fmcg-erp-system` release 7ab5d8b7 (read at main 752ea0f; contract unchanged since) |
| Vendored copy | `contracts/erp/povu-ecosystem-1.2.1/` (unmodified; earlier copies stay in Git history) |

1.2.1 settles the open question below: a release without artifacts is digested with
`"artifacts": []` present (a digest computed without the key is refused). PackLab already did
this; the new golden fixture `packaging_spec_release__no_artifacts` (digest `d2821e54…`) is
reproduced in `tests/core/test_erp_contract.py`. No other change for PackLab.

## Pin 1.2.0 (2026-12-01, superseded by 1.2.1)

| Field | Value |
|---|---|
| Version | `1.2.0` |
| content_sha256 | `e031a588e6ec0ffa5c11a3a072502b736c49c2ea55693c1ce6219b9fe478efc3` |
| Source | `Sekiph82/fmcg-erp-system` main 7977e97 (`RELEASE.json previous`: 1.1.0 `ad60eaa5…`, 1.0.0 `9ad4385e…`) |
| Vendored copy | `contracts/erp/povu-ecosystem-1.2.0/` (unmodified; the 1.0.0 copy was removed, it stays in Git history) |

ERP's decisions on the nine items below are implemented in `packlab_core.erp_contract`:
`spec_digest` now covers the whole release except `release_id`, `released_at`, `approval` and
`content_sha256`, with artifacts replaced by their sorted `content_sha256` (both ERP golden
fixtures reproduced, including `packaging_spec_release__designed_jerrycan`); provenance
`designed` is releasable only with both design tolerances, `scale_state = not_applicable` and a
dieline or drawing artifact; `materials`, `product_contact` and `sustainability` are part of the
release and its digest; `packaging_bom_proposal` builds `bom_propose_draft_payload`
(`bom_kind = packaging`); `spec_import_command` wraps an approved release as
`packaging_spec.import_release`; `artifact_upload_request` announces a file; units `g/m2`,
`kN/m`, `N` accepted; family `jerrycan` mapped.

Open question for ERP after 1.2.0 (raised by the independent review V03):
- **Digest of a release without artifacts.** The 1.2.0 rule says artifacts are replaced by the
  sorted list of their digests but not what happens when there are none. ERP's self-test
  (`backend/tests/test_m57_contract_v1.py`) always inserts an empty list; PackLab follows that.
  Ask: state it in the schema/doc and add a golden fixture without artifacts.
- ERP's production gate also requires first-article `metric_verified` QC evidence before a
  `designed` spec is used in production (ERP S03.T006); PackLab sends no such release yet.

Remaining after 1.2.0 (PackLab side, no new contract conflict):
- The Packaging Library has no JERRYCAN family yet (jerrycans are stored as OTHER), so PackLab
  sends `other` for them until the library gains the family.
- `materials[].material`, `packaging_item`, `supplier` and BOM lines need ERP references from the
  crosswalk/feed (PL-0508), and approvals need ERP identity (gate E3): no release is sent before.
- Load-planning messages: none in 1.2.0 (ERP S03.T008).

## Earlier pin: 1.0.0 (history; superseded by the 1.2.0 section above)


| Field | Value |
|---|---|
| Contract | `povu-ecosystem` |
| Version | `1.0.0` |
| content_sha256 | `9ad4385e56a0bfb5c493df0d4faa6b1be1aa299f1abe89e66662ebd54942dad6` |
| Source | `Sekiph82/fmcg-erp-system` `contracts/` (release commit b77a43f, read at main 60fb01e5b4) |
| Vendored copy | `contracts/erp/povu-ecosystem-1.0.0/` (RELEASE.json + v1 tree, unmodified) |
| Hash check | recomputed by PackLab's own code, not by running ERP's script: `packlab_core.erp_contract.release_hash`, test `tests/core/test_erp_contract.py::test_vendored_contract_matches_the_pinned_release` |

Nothing is downloaded at run time. A new ERP release is taken by replacing the vendored tree
and the pin constants (`CONTRACT_VERSION`, `CONTRACT_CONTENT_SHA256`, `CONTRACT_SOURCE`) in `packlab_core/erp_contract.py` in one reviewed change.

## What PackLab implements against v1 (`packlab_core.erp_contract`)

- `packaging_spec_release` builder: dimensions as decimal strings + `mm`, tolerances, evidence
  (provenance, scale_state, calibration_ref, standard_uncertainty, measured_at), artifacts
  (content-addressed `artifact`), supplier/volume/weight. Estimated, unknown or unverified
  geometry is refused before a message exists. The approval must be `approved`, name an
  `actor` and carry ERP's digest (`spec_digest`: packaging_item, source, family, dimensions).
- `command` envelope: `command_id` and `idempotency_key` come from a client intent UUID that
  is created once per user action and stored with the queued command, so a retry reuses it and
  two separate actions with equal payloads stay distinct; `expected_version` required with a
  target id, `source_system = packlab`.
- `FeedProjection`: per-company change-feed consumer: strict sequence, duplicate/replay
  ignored, gap stops the page (`FeedGap`), older versions never overwrite, tombstones
  deactivate, `cursor_expired` -> `CursorExpired` -> `load_snapshot` (company-checked, all or
  nothing), `health()` for sync visibility.
- Tests: all 12 valid and 6 invalid ERP golden fixtures against the vendored schema
  (JSON Schema 2020-12), PackLab-built messages validated against the same schema.

## Conflicts and gaps found (for the ERP lead; PackLab did not invent workarounds on the wire)

1. **The approval digest does not bind every released field.** ERP's digest of a
   `packaging_spec_release` covers exactly `packaging_item`, `source`, `family`, `dimensions`
   (ERP `backend/tests/test_m57_contract_v1.py`; PackLab reproduces the golden fixture's
   `7d6234…` with `spec_digest`, test `test_spec_digest_reproduces_the_erp_golden_fixture`).
   PackLab follows this scope. Consequence: `company_id`, `supplier`, `nominal_volume`,
   `empty_weight` and `artifacts` (including the drawing/dieline hashes) can change after the
   approval without breaking it. Ask: confirm this is intended, or widen the digest in a 2.0.0.
   (An earlier draft of this review wrongly said the fixture digest could not be reproduced;
   the independent review corrected it.)
2. **No `$def` for the payloads of `bom.propose_draft` and `packaging_spec.import_release`**
   (command `payload` is a free object). PackLab cannot validate a packaging-BOM proposal or know
   whether `packaging_spec.import_release` wraps a `packaging_spec_release`. No separate
   packaging-BOM command is assumed; ask: a `bom_proposal` `$def` that can carry packaging
   components (component `erp_ref`, quantity per pack + `pcs`, PackLab source revision).
3. **Designed geometry cannot be released.** `provenance` allows only `measured` or
   `supplier_fact` in a release. Shipping cases and new designs (PL-0496 `carton_case`) have
   dimensions defined by design, confirmed later by the supplier's sample. Ask: either a
   `design_nominal` provenance (released only with a later supplier/measured confirmation) or
   confirm that designed items must go through `supplier_fact` after a sample. PackLab sends
   nothing for designed items until this is settled.
4. **Families.** The Packaging Library families (`PackagingFamily`: BOTTLE, JAR, TUBE, POUCH,
   CAN, CARTON, OTHER, UNKNOWN) map one-to-one to the contract; UNKNOWN is refused. The contract
   also has `cap`, `trigger`, `pump`, `label`, `pallet`, which the library cannot express yet:
   jerrycans, closures, triggers and pumps are stored as OTHER with a label, so they would be
   sent as `other` (PackLab-side gap). Ask ERP: add `jerrycan` (1.x compatible).
5. **Units missing for engineering data PackLab already computes:** grammage (`g/m2`), edge
   crush (`kN/m`), compression force (`N`). Ask: add them, or confirm these stay PackLab-only.
6. **No place for per-pack sustainability and product-contact data** (PL-0499/PL-0500:
   material mass split, declared recycled content, product-contact flag per component). Ask: an
   optional block on `packaging_spec_release` or a separate `$def`.
7. **Approval needs an ERP identity (gate E3).** `approval.approver.user_id` must be a UUID from
   the shared identity provider; PackLab has none until E3. PackLab will not fabricate one; the
   release path stays blocked, the builder takes the approval as input.
8. **Artifacts are by reference only, no upload endpoint/signed link in v1** (passed to ERP
   M57). PackLab computes `content_sha256`/`byte_size` locally; transfer waits.
9. **No load-planning message** (pallet/container optimizer, solver/licence pending at ERP).
   PackLab warehouse workspace (PL-0513) waits for it; PackLab will not build its own optimizer.

## Still blocked

PL-0507 also needs ERP UUID/code crosswalk consumption from the live feed (with PL-0508).

PL-0507 auth parts (E3), PL-0508 live projections (ERP feed endpoint, E4), PL-0509 commands
(E4), PL-0510 ERP publication (E3/E4 + physical evidence for `metric_verified`).
