# PL-0517 - POVU 590 capability reconciliation (PackLab)

Date: 2026-12-04. Source tree: `origin/main` at `e9b5d4a1`. For the ERP lead.

This report maps each of the 590 capabilities in `docs/POVU_SOFTWARE_CAPABILITIES_590.md` to PackLab task IDs and a status. Every row is in the machine-readable `PL-0517_CAPABILITY_RECONCILIATION.csv` (columns `row_id, title, owner_system, status, task_ids, evidence`). `tests/ci/test_pl0517_capability_reconciliation.py` checks five things:

- the CSV covers IDs 1 to 590 exactly once;
- every title matches the capability inventory;
- only the allowed statuses are used;
- every cited PL or IMG-V3 task exists in `TASKS.md` with the checkbox state its annotation claims;
- the summary counts below match the CSV.

No task was added, ticked or changed in `TASKS.md`.

## Method

1. Start from the 2026-11-30 audit (`docs/audits/POVU_590_PACKLAB_MATRIX.csv`, PR #69). It found 38 rows where PackLab has a part and 552 rows with no PackLab part. Titles and owning systems come from that matrix.
2. Five rows that the audit marked "no PackLab part" now have one, because of M21 tasks: 010 Digital Approval (PL-0510 release approval through ERP), 098 In-process QC (PL-0514 QC profile), 204 Vehicle Load Optimization (PL-0513 requests to the ERP optimizer), 534 MFA (PL-0506 step-up sign-in) and 542 Disaster Recovery (PL-0516 server backup and restore). A sixth row, 424 Competitor Packaging Analysis, was added for PL-0494 (supplier comparison and shelf lineup). That gives 44 PackLab rows. The other 546 stay "not PackLab".
3. For each of the 44 rows, read the task lines in `TASKS.md` (`[ ]` or `[x]`), the M21 STATE lines (merged PRs, reviews, limits), the session records in `coordination/sessions/M21-C001/` and the source module named in the evidence column.
4. Status rules:

| Status | Meaning |
|---|---|
| `done` | PackLab's part is merged and every task for it is `[x]` with review evidence |
| `partial` | Some PackLab code is merged; PackLab software work is still open (an open task, or a gap with no task yet) |
| `external` | The PackLab software for the row is merged; what is left needs real-world evidence (printer, caliper, physical sample, iPhone 16, production IdP or ERP, owner as approver, factory). The tasks stay `[ ]` |
| `not_started` | PackLab has a part in the row and no PackLab code exists for it yet |
| `out_of_scope` | PackLab deliberately does not build it; it only supplies data to the owning system |
| `not_packlab` | Owned by ERP, FormuLab or another system; PackLab has no part |

"Tested against the ERP" means tested against mocks, or against the isolated gate stacks built from the real ERP code with synthetic users (`coordination/sessions/M21-C001/ERP_GATE_E2E_V01.md`, `ERP_GATE_E2E_KEYCLOAK_V01.md`). Neither is production. No row counts as done because of a gate-stack run.

## Summary

| Status | Rows |
|---|---:|
| done | 0 |
| partial | 32 |
| external | 5 |
| not_started | 6 |
| out_of_scope | 1 |
| not_packlab | 546 |
| **Total** | **590** |

No row is `done`. Every PackLab row still has at least one open task, or a missing part with no task yet. That includes the M13 to M15 work with historical `AUDITED_PASS`: those tasks are `[x]`, but each row they support also depends on a `[ ]` task, usually a physical-accuracy gate, a real-window check or an M21 integration task.

How the 44 PackLab rows split:

- 11 rows (076 to 083, 086, 090, 095) are packaging functions that PackLab owns. 10 are `partial` and 1 is `external`: 086 carton, which waits on a physical sample. 081 measurement is `partial`: PL-0501 software is checked (printable mat saved from a local packaged Studio build, one-photo mat check, result always METRIC_UNVERIFIED), and PL-0387 and PL-0446 still have software parts. Its physical acceptance stays externally gated as well.
- 33 rows are shared or integration rows: PackLab supplies or consumes data and another system owns the capability. Under decision D3, pallet and container loads (085, 087) belong to the single ERP-side optimizer. Most of them depend on M21 tasks PL-0502 to PL-0514. Code for these is merged and tested against mocks and the gate stacks. The rest needs the production IdP and ERP (gates E3 and E4) and the owner as the linked approver.

## PackLab rows (44)

| ID | Capability | Owner | Status | Task IDs | Evidence |
|---:|---|---|---|---|---|
| 002 | MDM | ERP (PackLab consumes) | partial | PL-0507; PL-0508 | PR #78/#81/#84 contract pin; PR #86 core/src/packlab_core/erp_sync.py projection incl. crosswalk; gate E2E 17/17 (coordination/sessions/M21-C001/ERP_GATE_E2E_V01.md); not run by server or shown in Studio |
| 010 | Digital Approval | ERP (PackLab release needs an ERP-linked approver) | external | PL-0510 | core/src/packlab_core/erp_contract.py packaging_spec_release requires a human approval; Keycloak gate run refused synthetic approver 422 approver_not_linked, real import waits for owner (coordination/sessions/M21-C001/ERP_GATE_E2E_KEYCLOAK_V01.md) |
| 028 | BOM Management | ERP (PackLab proposes) | partial | PL-0509; PL-0484 | core/src/packlab_core/erp_contract.py packaging_bom_proposal payload only (PR #81); no client call sends it; assembly from scans PL-0484 open |
| 045 | Digital Twin | PackLab (packaging twin) / ERP (factory twin) | partial | PL-0332..PL-0346 (checked); PL-0508 | M15 asset records checked (historical AUDITED_PASS); assets not yet linked to ERP product records |
| 065 | Product Specification Management | ERP (PackLab publishes) | external | PL-0510; PL-0514 | spec release builder, ErpClient, server publisher (PR #85, #107); gate import 201 + idempotent 200 (coordination/sessions/M21-C001/ERP_GATE_E2E_V01.md); needs owner-linked approver, production ERP/IdP and physical benchmark |
| 066 | PLM | ERP | partial | PL-0504; PL-0510 | released immutable revisions on PackLab Server (PR #109); revision/approval events to ERP audit log not built |
| 076 | Packaging Lifecycle Management | PackLab (state mirrored to ERP) | partial | PL-0332..PL-0338, PL-0344, PL-0415..PL-0417 (checked); PL-0504; PL-0510; PL-0514; PL-0410; PL-0419 | drafts/checkout/release PR #109, production/QC on released revisions PR #107; Design Library real-app check pending; PL-0410/0419 need the factory |
| 077 | 3D Packaging Scanner | PackLab | partial | M03-M05 (checked); PL-0440; PL-0478; PL-0481 (checked); PL-0482 (checked); PL-0489; PL-0491 (checked) | one real-device run (coordination/sessions/M18-C001/CLAUDE_TEST_EVIDENCE_REAL_DEVICE_PACKSCAN_V01.md); delete scan and coverage rule still software work; device checks need iPhone 16 |
| 078 | Photogrammetry Software | PackLab | partial | M07-M08 (checked); PL-0386; PL-0437; PL-0481 (checked) | COLMAP/OpenMVS chain (core/src/packlab_core/reconstruction_orchestrator.py); owner iPhone captures of 81-83 photos fully registered (PL-0481, 2026-11-27; the earlier 17-photo capture registered 3/17); PL-0437 needs physical ground truth |
| 079 | Packaging CAD Integration | PackLab | partial | PL-0289..PL-0302 (checked); PL-0498 (checked); PL-0471 | STEP import PR #83/#93, NIST 32/33 files imported (docs/ecosystem/PL-0498_NIST_STEP_INTEROP.md, PR #92); Design Model reference record checked (STEP file kept with the current Design Model, PR #149; real-app check on OwnerDev a813d25e) |
| 080 | Parametric Bottle Designer | PackLab | partial | M11-M12 (checked); PL-0388; PL-0389; PL-0462; PL-0488; PL-0492 | core/src/packlab_core/revolved_design_model.py; owner oval fit in real app (M21 REAL-APP CHECK 2026-11-30); PL-0462 repeatability and PL-0492 oval open |
| 081 | Packaging Measurement | PackLab | partial | PL-0202..PL-0219 (checked); PL-0068; PL-0220..PL-0224; PL-0387; PL-0446; PL-0501 (checked) | every dimension METRIC_UNVERIFIED; PL-0501 software calibration support checked (printable mat saved from a local packaged Studio build; one-photo mat check; result always METRIC_UNVERIFIED); PL-0387/PL-0446 have open software parts; physical acceptance stays externally gated (printer, caliper; docs/calibration/verification-records/2026-10-04-a4-owner-print-v01.md REJECTED_MARKER_ENCODING) |
| 082 | Label Design Studio | PackLab (geometry) / FormuLab (content) | partial | PL-0310..PL-0317 (checked); PL-0497 (checked); PL-0487; PL-0475; PL-0511 | sleeve labels PR #80/#152 (core/src/packlab_core/sleeve_label.py), Sleeve dialog checked in real app 2026-12-05; labels on every part open; FormuLab text PL-0511 blocked |
| 083 | Dieline Generator | PackLab | partial | PL-0313, PL-0314, PL-0317 (checked); PL-0496 (checked); PL-0497 (checked) | carton dieline PR #73/#76/#155 (core/src/packlab_core/carton_case.py) seen in real app 2026-12-05; sleeve dieline PR #80/#152 on the label dieline contract; print_ready=false until physical verification |
| 084 | Packaging Cost Calculator | ERP (costing) | out_of_scope | PL-0500 (checked); PL-0510 (feed only) | no prices in PackLab by design (docs/audits/PACKLAB_PROPOSED_BACKLOG.md section E); mass/material travel in the spec release |
| 085 | Pallet Pattern Optimizer | ERP (single optimizer, D3) / PackLab (request) | partial | PL-0513; PL-0496 (checked) | core/src/packlab_core/load_plan.py request builder PR #91, Warehouse ERP box PR #105; gate solve PASS (coordination/sessions/M21-C001/ERP_GATE_E2E_KEYCLOAK_V01.md); carton/pallet constraint views not built |
| 086 | Carton Designer | PackLab | external | PL-0496 (checked) | core/src/packlab_core/carton_case.py + Shipping Case page PR #73/#76/#155, real-app run 2026-12-05; board/flute allowances caliper-only, print_ready=false and BCT an estimate until a physical sample is verified |
| 087 | Container Load Optimizer | ERP (owns the plan, single optimizer) / PackLab (request) | partial | PL-0513 | same request path as 085 (PR #91, #104, #105); proposal only, axle loads unchecked; MOCK and gate stack only |
| 088 | Artwork Management | Brand Vault / ERP (master); PackLab consumes | partial | PL-0315, PL-0316, PL-0336, PL-0416 (checked); PL-0512; PL-POVU-VAULT-001..003 | local artwork import and revisions (core/src/packlab_core/label_artwork.py); no Brand Vault code in source |
| 089 | Artwork Approval System | ERP (final print release) | not_started | PL-0512; PL-POVU-VAULT-003 | no PackLab code reads an ERP print-release result |
| 090 | Packaging Mockup Generator | PackLab | partial | PL-0324..PL-0331 (checked); PL-0475; PL-POVU-VAULT-002 | core/src/packlab_core/blender_render.py and Render mockup button; no recorded real-window render with POVU artwork |
| 091 | Barcode & QR Generator | ERP (GS1) | not_started | PL-0508 (GS1 read named, not built) | erp_sync projects product/material/packaging_item/supplier/price/warehouse/fx/crosswalk, no GS1; no symbol placement code |
| 092 | Label Compliance Checker | FormuLab / ERP | not_started | PL-0511 | blocked by FormuLab server/contract; geometric print-fit checks have no task |
| 093 | Packaging Material Database | ERP (material master) / PackLab (visual, geometric) | partial | PL-0318..PL-0323 (checked); PL-0499; PL-0508; PL-0410 | engineering fields + product-contact flag PR #77; ERP material projection PR #86; PL-0410 needs the factory library |
| 094 | Print Quality Management | ERP (QMS) | not_started | - | approved artwork/dieline reference for print QC not built; no task |
| 095 | Packaging Sustainability Analyzer | PackLab (per pack) / ERP (ESG) | partial | PL-0322 (checked); PL-0500 (checked); PL-0522 (checked) | core/src/packlab_core/pack_sustainability.py PR #77 + Studio page PRs #137/#139/#141 (reviews PASS, real app on OwnerDev); declared/synthetic inputs only, not LCA/EPR/certified; open: no Studio spec-release flow sends the block to ERP (PL-0510) |
| 097 | Incoming Quality Control | ERP (QMS) | partial | PL-0514; PL-0221 | QC records on released revisions PR #107; QC results not sent (no contract message); tolerances wait on PL-0221 physical thresholds |
| 098 | In-process Quality Control | ERP (QMS) | partial | PL-0514 | production/QC department profile on released revisions PR #107 (coordination/sessions/M21-C001/CLAUDE_PEER_REVIEW_PL0514_V02.md); QC results not sent (no contract message); publisher not run against a real ERP |
| 204 | Vehicle Load Optimization | ERP (single optimizer) | partial | PL-0513 | ErpClient.solve_load_plan service and staff solve PASS on gate stack (coordination/sessions/M21-C001/ERP_GATE_E2E_KEYCLOAK_V01.md); axle loads unchecked |
| 316 | DAM | Brand Vault / ERP | not_started | PL-POVU-VAULT-001..003; PL-0512; IMG-V3-01 | no vault import code |
| 320 | AI Image Studio | ERP marketing / PackLab (packaging concepts) | not_started | IMG-V3-01..IMG-V3-04 | IMG-V3 tasks open, no code |
| 323 | Virtual Product Studio | PackLab (geometry, render) / ERP marketing | partial | PL-0327..PL-0329 (checked) | same render code as 090; scenes, batch SKU renders and DAM hand-off have no task |
| 359 | PIM | ERP (PackLab feeds) | external | PL-0510 | release carries asset SHA-256; artifact upload goes through the ERP signed single-use link of PL-0510 (core/src/packlab_core/erp_client.py upload_artifact), not the unbuilt PL-0503 S3 adapter; upload + already_stored PASS on gate stack (coordination/sessions/M21-C001/ERP_GATE_E2E_V01.md); real import waits for owner approver and production ERP |
| 424 | Competitor Packaging Analysis | ERP (market research) / PackLab (packaging comparison views) | partial | PL-0494 (checked) | apps/windows-studio/src/packlab_studio/supplier_comparison.py and shelf_lineup.py reachable from the Library page (PR #79/#154); real-app check with synthetic assets 2026-12-05 |
| 493 | Carbon Footprint Calculator | ERP (ESG) | partial | PL-0500 (checked); PL-0510 | material mass split in the spec release sustainability block (contract 1.2.0, PR #81); PL-0500 accepted (see row 095); not yet published to a production ERP |
| 497 | EPR Management | ERP (EHS) | partial | PL-0500 (checked); PL-0510 | packaging mass by material in the spec release (PR #77, #81); PL-0500 accepted (see row 095); not yet published to a production ERP |
| 531 | IAM | ERP / company IdP | partial | PL-0506 | server token validation PR #94, desktop PKCE PR #97, DPAPI PR #102, revocation PR #106; Keycloak gate PASS with synthetic users; audience wiring, RFC 9207 iss, invalid_grant re-sign-in open |
| 532 | SSO | ERP / company IdP | partial | PL-0506 | PKCE browser sign-in to realm povu PASS on gate stack (coordination/sessions/M21-C001/ERP_GATE_E2E_KEYCLOAK_V01.md); open PL-0506 software: audience wiring, RFC 9207 iss, invalid_grant re-sign-in, Studio sign-in wiring; no production IdP yet |
| 533 | RBAC | ERP / company IdP | partial | PL-0506; PL-0504 | department roles from a token claim enforced on PackLab Server (server/src/packlab_server/oidc.py); Design Library honours server permissions (PR #109) |
| 534 | MFA | Company IdP | external | PL-0506; PL-0510 | step-up acr_values/max_age PR #104; password+TOTP sign-in PASS on gate realm; production IdP not available |
| 541 | Backup Management | PackLab (own data) / ERP IT | partial | PL-0345, PL-0418 (checked); PL-0516; PL-0412 | server backup/restore PR #108 (server/src/packlab_server/backup.py); not wired into launcher/installer; PL-0412 needs the factory library |
| 542 | Disaster Recovery | ERP IT / PackLab Server | partial | PL-0516 | staged restore and runbook (docs/ecosystem/PL-0516_OPERATIONS.md); token/OIDC files need their own protected backup |
| 546 | Integration Platform | ERP | partial | PL-0505; PL-0507; PL-0508; PL-0509; PL-0510 | contract tests vs ERP golden fixtures, sync agent PR #96/#98, server ERP outbox PR #107; publisher not run against a real ERP |
| 548 | Audit Logging | PackLab (local provenance) / ERP (enterprise log) | partial | PL-0338 (checked) | append-only local audit (apps/windows-studio/src/packlab_studio/packaging_library_audit.py); approval events to the ERP audit log not built, no task |

Task IDs are grouped with `;`. When a group ends in `(checked)`, every ID in that group is `[x]`, including the whole of an `a..b` range. Every ID in a group without that note is `[ ]`.

### Rows waiting only on external evidence

| ID | What is missing |
|---|---|
| 010, 065, 359 | Owner as the ERP-linked human approver, plus a production ERP and IdP (E3/E4). The gate run refused a synthetic approver with `approver_not_linked`, as designed |
| 086 | A physical sample to verify board and flute allowances. The dieline stays `print_ready=false` and the BCT figure is an estimate |
| 534 | The production company IdP |

### M21 tasks not mapped to a capability row

These are platform, stabilisation or acceptance work that sits under several rows and does not match a capability of its own:

- **PL-0493:** UI-thread freezes and autosave/recovery revalidation.
- **PL-0495:** stale documentation and the truthfulness of the licence register.
- **PL-0502:** the PackLab Server itself. It underpins 066, 076, 533, 546 and others.
- **PL-0503:** content-addressed assets, resumable uploads (PR #95) and the S3 adapter (not built).
- **PL-0515:** multi-client acceptance.

PL-0494 is mapped to row 424.

## Not PackLab (546)

Ownership follows the audit matrix. `ERP` is `fmcg-erp-system`. These rows had a first-pass check in the audit (scope plus a keyword scan of PackLab source). Their implementation in the owning repository was not assessed. 151 WMS stays ERP: PL-0513 explicitly builds no WMS.

| Owner | Domain | Count | IDs |
|---|---|---:|---|
| ERP | Kurumsal yönetim | 18 | 001, 003-009, 011-020 |
| ERP | Üretim | 28 | 021-027, 029-044, 046-050 |
| FormuLab | Ar-Ge | 23 | 051-064, 067-075 |
| ERP | Kalite | 18 | 096, 099-115 |
| ERP | Bakım | 15 | 116-130 |
| ERP | Tedarik | 20 | 131-150 |
| ERP | Depo | 20 | 151-170 |
| ERP | Dağıtım | 25 | 171-195 |
| ERP | Lojistik | 19 | 196-203, 205-215 |
| ERP | Saha satış | 25 | 216-240 |
| ERP | CRM | 20 | 241-260 |
| ERP | Dijital marketing | 35 | 261-295 |
| ERP | Sosyal medya | 20 | 296-315 |
| ERP (Brand Vault assets) | Marka | 17 | 317-319, 321-322, 324-335 |
| ERP | Trade marketing | 20 | 336-355 |
| ERP | E-ticaret | 19 | 356-358, 360-375 |
| ERP | CONNECT | 15 | 376-390 |
| ERP | Sadakat | 20 | 391-410 |
| ERP | Pazar araştırması | 19 | 411-423, 425-430 |
| ERP | Finans | 30 | 431-460 |
| ERP | İK | 20 | 461-480 |
| ERP | EHS | 18 | 481-492, 494-496, 498-500 |
| ERP | Enerji | 15 | 501-515 |
| ERP | Hukuk | 15 | 516-530 |
| ERP | IT | 12 | 535-540, 543-545, 547, 549-550 |
| ERP | AI ve analitik | 25 | 551-575 |
| ERP | Tesis | 15 | 576-590 |

By owner: ERP 506, FormuLab 23, ERP with Brand Vault assets 17. Total 546.

## PackLab gaps with no task ID yet (proposals only)

None of these is in `TASKS.md`. They are listed for the owner and the ERP lead to decide on. The `AUD-nn` labels are from `docs/audits/PACKLAB_PROPOSED_BACKLOG.md`.

1. **GS1 code placement and check (091, AUD-07).** Read GTIN and symbol size from ERP, place the symbol on a label zone, check quiet zone and curvature. PL-0508 names GS1, but `erp_sync` does not project it and there is no placement code.
2. **Geometric print-fit checks (092, 094, AUD-11).** Minimum text height, panel area, barcode quiet zone, checked against rules from the label owner. Also an approved artwork and dieline reference for print QC.
3. **Inspection plan for ERP QC (097, AUD-08).** Critical dimensions with tolerances for incoming packaging inspection, and a contract message for QC results. PL-0514 keeps QC records but sends no results. Tolerances depend on PL-0221, which is physically gated.
4. **Revision and approval events to the ERP audit log (548, 066, AUD-09).** Today the audit trail is local only.
5. **Recyclability class in per-pack sustainability (095).** The contract already carries a declared `recyclability_class` (`core/src/packlab_core/erp_contract.py:280-284`). What is missing is deriving or entering it in `core/src/packlab_core/pack_sustainability.py` and in the UI.
6. **Virtual product scenes, batch SKU renders and DAM hand-off (323).**
7. **Closure thread profile and seal geometry (080 area).** Not modelled. PL-0262 covers only the cap exterior.

### ERP lead answer (2026-12-04)

Status of every item: proposed; ERP accepts in principle where noted; owner decision pending. No task IDs are opened on either side until the owner confirms.

- **3 (QC results):** ERP accepts in principle a new command type on the existing `sync_commands` path, with idempotency key and company scope. PackLab would send measurements and the spec revision reference; the ERP quality gate decides pass or fail and records the outcome. A PackLab result never closes the gate on its own.
- **4 (revision and approval events):** ERP accepts in principle, as source evidence only (actor IdP subject, revision, hash). ERP approvals stay ERP decisions by a linked human approver; a PackLab event never counts as an ERP approval.
- **1 (GS1) and 5 (recyclability class):** no new contract message needed. ERP says the GTIN is already readable from its existing projection (PackLab `erp_sync` does not read it yet), and the recyclability class uses the field already in the contract.
- **2, 6 and 7:** PackLab-internal.

## Limits of this reconciliation

- Statuses come from `TASKS.md`, the M21 STATE lines, merged PRs, review records and the source files named in each row. No test suite was re-run for this report.
- "Partial" or "external" says nothing about physical accuracy. PackLab has no physically verified dimension yet.
- The 546 "not PackLab" rows are not a statement about ERP or FormuLab progress.
