# POVU 590-capability audit of PackLab

Audit date: 2026-11-30. Audit only: no application code and no `TASKS.md` line was changed.

Companion files in this folder:

- `POVU_590_PACKLAB_MATRIX.csv` and `.json`: one row per capability, 590 rows.
- `PACKLAB_ERP_INTEGRATION_AUDIT.md`, `PACKLAB_FORMULAB_INTEROPERABILITY.md`, `PACKLAB_BRAND_VAULT_AUDIT.md`.
- `PACKLAB_DATA_OWNERSHIP_MATRIX.csv`: 37 data entities with owner and direction.
- `PACKLAB_PROPOSED_BACKLOG.md`, `PACKLAB_EXECUTIVE_SUMMARY_TR.md`.

## 1. Result in brief

- PackLab is a packaging scanning, measuring and design tool. It has no connection of any kind to the ERP, to FormuLab or to the Brand Vault: no adapter, no shared identifier, no export contract.
- Of the 590 capabilities, 552 are not packaging engineering and are marked `NOT_APPLICABLE`. PackLab has a part in 38.
- Of those 38, 16 have working code (2 `IMPLEMENTED_UNVERIFIED`, 14 `PARTIAL`), 2 are `PLANNED_ONLY` and 20 are `MISSING`.
- No capability is `IMPLEMENTED_VERIFIED`. Every dimension PackLab produces today is labelled metric-unverified, because the physical accuracy benchmark has not been run.
- Seventeen of the 20 missing items are integration interfaces that PackLab should feed but not own. Three are new packaging functions PackLab should own: carton design, pallet pattern and container load.

## 2. What was audited

| Repository | Commit | How it was read |
|---|---|---|
| `Sekiph82/PackLab` | `f8cf9ae1edcbee9c5ec832b01f3b40d2e2f38aa6` (`origin/main`) | Full checkout in an isolated worktree |
| `Sekiph82/fmcg-erp-system` | `9fd3abd6bfc641fe49742a9fba3b27a6dfb84e54` | Read-only sparse clone: `backend/app`, `backend/tests`, `docs/planning`, `coordination/brand-vault`, `frontend/src/lib`, root documents |
| `Sekiph82/FormuLab` | `dbe64bbea26de8bcfd78d3e4a1256d417cdbd58d` | Read-only sparse clone: `packages/shared/src`, `apps/desktop/src`, `docs` |
| `Sekiph82/POVU-Brand-Vault` | `2e910f6ee5a39afef98b636a1fac806c4f6b5f81` | Read-only full shallow clone |

The capability list is `docs/POVU_SOFTWARE_CAPABILITIES_590.md` in PackLab at the commit above (git blob `5e30d043a9ab49e178862fd59a841546e697e0ac`). It holds exactly 590 numbered capabilities in 28 domains, numbered 1 to 590 with no gap. The copies in `fmcg-erp-system` and `FormuLab` are byte-identical to the stored PackLab file (15,565 bytes, SHA-256 `10af8964445dcb626b087391bb0b978bedf2e4e68ff18658850e2d319937c33b`).

Local state at the start: the main checkout was on `main`, clean, at `4e65e3b0`, one commit behind `origin/main`. It was not touched. All work was done in the worktree `.claude/worktrees/audit-590` on branch `docs/povu-590-audit`.

### Tracker state read from `TASKS.md`

- 495 permanent `PL` task lines: 437 checked, 58 open. The 58 include the three `PL-POVU-VAULT` tasks. Four `IMG-V3` tasks are also open.
- 77 checked lines carry `CLAUDE_PEER_AUDITED_PASS`. About 190 carry only the historical `AUDITED_PASS` from the earlier Codex and ChatGPT period. This audit treats the two differently: historical passes are evidence that work was accepted then, not a fresh review.
- Milestones M13 (CAD), M14 (labels, materials, rendering) and M15 (library) are fully checked, all with historical `AUDITED_PASS`.
- `CLAUDE.md` still says "77 unchecked (360 of 437)". The tracker now holds more tasks than that sentence describes.

## 3. Method and limits

Each status rests on a file that was opened. The evidence columns of the matrix give file and line.

- **Source**: read directly; line numbers refer to the audited commit.
- **User interface**: the Studio window was built offscreen (`QT_QPA_PLATFORM=offscreen`, settings redirected to a temporary folder) and every route, button and combo box was listed. The real PackLab window was **not** opened, at the request of the main session. Where a row says a control exists, it means it exists in the constructed window, not that it was clicked on the desktop.
- **Tests**: see section 10.
- **Other repositories**: only the files named in the evidence were read. For the 552 out-of-scope rows the state of the responsible repository was not assessed.

Depth: 38 capabilities were audited to full depth (those with a PackLab part). The other 552 received a first pass: scope classification plus a keyword scan of PackLab source to confirm that no code for them exists.

Status definitions used:

| Status | Meaning here |
|---|---|
| `IMPLEMENTED_VERIFIED` | Complete, software-tested, reachable in the window, confirmed with real use |
| `IMPLEMENTED_UNVERIFIED` | Functionally complete with passing tests; acceptance or physical verification still open |
| `PARTIAL` | Some of it exists; named parts are missing |
| `PLANNED_ONLY` | Only tasks or documents exist |
| `MISSING` | PackLab has a part to play (its own function or an interface) and nothing exists |
| `EXTERNAL_ONLY` | Only external hardware or software can provide it |
| `NOT_APPLICABLE` | Not packaging engineering; PackLab has no part |
| `UNKNOWN` | Could not be assessed |

Maturity scale 0 to 5: 0 nothing; 1 data fields or prototype; 2 core logic with tests but large gaps; 3 implemented, reachable in the window, software-tested; 4 plus recorded real-data use; 5 physically validated and owner-approved. The highest score given is 4.

## 4. Counts

All 590 IDs appear exactly once. The generator asserts this and that the status totals sum to 590.

| Status | Count |
|---|---:|
| IMPLEMENTED_VERIFIED | 0 |
| IMPLEMENTED_UNVERIFIED | 2 |
| PARTIAL | 14 |
| PLANNED_ONLY | 2 |
| MISSING | 20 |
| EXTERNAL_ONLY | 0 |
| NOT_APPLICABLE | 552 |
| UNKNOWN | 0 |
| **Total** | **590** |

### Overall enterprise contribution

- PackLab has a part in 38 of 590 capabilities (6.4%).
- It has working code for 16 of 590 (2.7%).
- This low share is expected: 570 of the 590 capabilities belong to other domains, and PackLab is a specialist tool.

### Specialist scope

Packaging domain (IDs 076 to 095, 20 capabilities):

| Status | Count | IDs |
|---|---:|---|
| IMPLEMENTED_UNVERIFIED | 2 | 078, 090 |
| PARTIAL | 10 | 076, 077, 079, 080, 081, 082, 083, 088, 093, 095 |
| MISSING | 8 | 084, 085, 086, 087, 089, 091, 092, 094 |

Capabilities PackLab should own alone or share (20 capabilities: ten "Yes", ten "Shared"):

| Status | Count |
|---|---:|
| IMPLEMENTED_UNVERIFIED | 2 |
| PARTIAL | 14 |
| PLANNED_ONLY | 1 |
| MISSING | 3 |

Sum of maturity scores over these 20 is 41 of a possible 100, a mean of 2.05 out of 5. Sixteen of the 20 (80%) have some working code; none is complete and verified.

### Classification of the 38 rows with a PackLab part

| Class | Count | IDs |
|---|---:|---|
| Existing, partly built | 6 | 045, 076, 079, 082, 083, 548 |
| Existing with open planned tasks | 7 | 077, 078, 080, 090, 316, 320, 541 |
| Blocked by external evidence | 1 | 081 |
| Genuinely new gap | 4 | 085, 086, 087, 095 |
| Duplicate-function risk | 3 | 088, 093, 323 |
| Integration only | 17 | 002, 028, 065, 066, 084, 089, 091, 092, 094, 097, 359, 493, 497, 531, 532, 533, 546 |

## 5. Deep audit of the PackLab topics

"Window" means the control was found in the offscreen-built Studio window.

| Topic | State | Main evidence | What is missing |
|---|---|---|---|
| iPhone 16 capture workflow | Built; one real-device run recorded | `apps/ios-capture/PackLabCapture` (24 Swift files); `coordination/sessions/M18-C001/CLAUDE_TEST_EVIDENCE_REAL_DEVICE_PACKSCAN_V01.md` | PL-0440, PL-0478, PL-0481, PL-0482, PL-0489 open; Swift tests not run here |
| Windows Studio | Built, 11 routes, File/Edit/View/Help menus | `apps/windows-studio/src/packlab_studio/navigation.py:61-72`, `shell.py` | Real-window click-through tasks PL-0465 to PL-0477 open |
| Photo capture and image import | Built | Capture Inbox: Receive from iPhone, Import .packscan file; `ingest.py`, `receiver.py` | Delete scan (PL-0491) |
| Capture calibration | Built in software; physical record rejected | `core/src/packlab_core/calibration/`; `docs/calibration/verification-records/2026-10-04-a4-owner-print-v01.md` (status `REJECTED_MARKER_ENCODING`) | Valid printed-mat verification (PL-0068, PL-0446) |
| Turntable integration | Prototype against a simulated device only | `core/src/packlab_core/turntable_driver.py:1-4,77` (flag default off; "No physical turntable exists yet"); `turntable_sync.py` | Hardware, protocol, e-stop (PL-0425) |
| Automated capture | Planning logic and remote trigger | `multi_ring_capture_recipe.py:1` ("no camera or turntable control"); Capture Inbox: Capture now, Finish scan | A real automated station |
| Camera angle management | Built as plans and suggestions | `adaptive_angle_plan.py:58`, `recapture_sector_suggestions.py`, `scan_station_layout.py:18` | Phone coverage rule that matches reconstruction (PL-0481) |
| Photogrammetry | Built on COLMAP and OpenMVS | `reconstruction_orchestrator.py:40`, `dense_reconstruction.py:42` | PL-0386, PL-0437 |
| 3D reconstruction | Built | `mesh_reconstruction.py:43`, `texture_reconstruction.py:44`; neural lane is research only (`neural_reconstruction.py:1`) | Low-texture and glossy packs remain weak (limitations document) |
| Mesh processing | Built on Open3D | `geometry_adapter.py`, `component_cleanup.py`, `mesh_smoothing.py`, `hole_filling.py`, `proxy_decimation.py` | No dedicated window page; used inside the build and measure steps |
| Scan Master | Built | `scan_master.py:1` ("Captured-evidence-only"); Scan Master route: Promote to Scan Master | Actor is free text, not an authenticated user |
| Editable Design Model | Built | `design_model.py:42`, `design_serialization.py:44`, `design_history.py:32` | No approval state on a revision |
| Real-world dimensional measurement | Built; unverified | `bounding_dimensions.py:95`, `two_point_measurement.py:55` | Physical benchmark (PL-0220) |
| Measurement uncertainty | Built | `measurement_uncertainty.py:51` | Uncertainty is propagated from scale evidence, not confirmed against a caliper |
| Parametric bottle design | Built for round bottles; oval in progress | `revolved_design_model.py:71`, `oval_section_fit.py:52` | PL-0462, PL-0492 |
| Cap and closure design | Built | `screw_cap_exterior_fit.py:41`, `flip_top_exterior.py:44`, `packaging_components.py:27` | Thread geometry and sealing are not modelled |
| Label and sleeve design | Labels built; sleeves absent | `label_zone.py:31`, `label_artwork.py:34` | No sleeve model anywhere in the source |
| Dieline generation | Label dielines only | `label_dieline_svg.py:80` | Carton and sleeve dielines |
| Carton design | Missing | Only `packaging_asset.py:35` (enum value) | Everything |
| Packaging CAD | Built on OCCT | `cad_adapter.py:38`, `cad_brep.py:157`, `cad_boolean.py` | Import of external CAD |
| Engineering drawing generation | Built | `technical_drawing.py:51`, `technical_drawing_export.py:76`, `technical_drawing_pdf.py:32`; Exports format "Dimension sheet (SVG + DXF + PDF)" | Tolerances and GD&T; values are `mm_unverified` |
| OBJ, STL, GLB and other exports | Built | `cad_stl_export.py:42`, `cad_mesh_export.py:100`, `scan_master_export.py:1` (PLY, OBJ, GLB), `blender_glb_export.py:28` | Real-window check PL-0471 |
| Editable CAD export and interoperability | STEP export with read-back check | `cad_step_export.py:107`, `cad_step_roundtrip.py:88` | Check in a third-party CAD package; STEP import |
| Packaging weight and capacity | Capacity estimate built; weight is a typed field | `capacity_estimation.py:91`; `packaging_asset.py:88-107` (`empty_package_weight`) | Computed weight from wall thickness and density (PL-0488) |
| Packaging material specifications | Visual presets and declared fields only | `visual_material_library.py:1` ("no certified resin claims"), `starter_material_catalog.py:28` | Engineering specifications |
| Packaging BOM | Missing | `assembly_graph.py:42` is the nearest structure | BOM export |
| Packaging cost calculations | Missing, and should stay out | No cost code | Weight and material feed to ERP |
| Pallet pattern optimization | Missing | No code, no task | New |
| Container load optimization | Missing | No code, no task | New |
| Product mockups | Built on Blender | `blender_render.py:33`; Labels: Render mockup (Blender) | Recorded real render; Blender installed |
| Artwork management | Local import and revision only | `label_artwork.py:34,83` | Approval link, single master |
| Print and label validation | Missing | `print_scale_sensitivity.py:1` concerns the calibration mat only | Geometric print-fit checks |
| Barcode and QR integration | Missing | `segno` is used only for the pairing QR | Placement of ERP codes |
| Packaging lifecycle management | Status fields and revisions | `packaging_asset.py:64` | Approval workflow |
| Packaging version control | Built locally | `project_revisions.py:24`, `design_history.py:32` | Publication to ERP |
| Engineering approval | Missing as a workflow | Free-text actor and reason on Scan Master promotion | Named approver, state, signature |
| Packaging sustainability | PCR declaration only | `pcr_material_declarations.py:1` ("never certification") | Analyzer; ERP feed |
| Packaging quality control | Threshold and mould-use logic | `acceptance_thresholds.py:90`, `mold_use_eligibility.py:104` | Owner-accepted thresholds (PL-0221) |
| Manufacturing compatibility | Only the mould-use exclusion check | `mold_use_eligibility.py:99-133` | Line-fit check against ERP line constraints |
| Brand Vault integration | Missing (three tasks open) | No vault code; `TASKS.md:978-982` | Verified importer |

Two built modules are not reachable from the window: `supplier_comparison.py` and `shelf_lineup.py` are imported by no other Studio module.

### The three levels of truth

PackLab keeps these apart in code, and the integration must keep them apart too.

1. **Source evidence**: the photos and the `.packscan` package. Immutable and digest-bound (`core/src/packlab_core/packscan/`, `transfer_protocol.py:1-4`).
2. **Reconstructed reference geometry**: the dense cloud, the mesh and the promoted Scan Master. `scan_master.py:1` calls it "captured-evidence-only". It is a record of what was photographed, at a scale that is still metric-unverified. It is not a specification.
3. **Editable engineering model**: the parametric Design Model and its CAD and drawing exports (`design_model.py:1`, `cad_step_export.py:1`). This is the only level that can become an approved specification, and only after two things that do not exist yet: a physical accuracy benchmark and an approval step with a named person.

`docs/development/V1_LIMITATIONS_AND_MANUFACTURING_BOUNDARY.md` states the same boundary and forbids direct mould manufacture from PackLab output. A mesh that looks right proves nothing about accuracy, and this audit makes no accuracy claim.

## 6. External engines and licences

Source: `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md:17-37` and `pyproject.toml:9-17`. Licence names below are as recorded in that register; no legal review was done here.

| Engine | Role | Status in PackLab | Licence (as registered) | Needs | Adapter | Build our own instead? |
|---|---|---|---|---|---|---|
| COLMAP 4.2.1 | Camera registration, sparse model | In use, separate process, staged under `engines/colmap` | BSD 3-clause | Windows x64; CPU build | `sparse_mapping.py`, `engine_probe.py` | No |
| OpenMVS 2.4.0 | Dense cloud, mesh, texture | In use, separate process | AGPL v3: high attention before any distribution or service use | Windows x64 | `dense_reconstruction.py`, `mesh_reconstruction.py`, `texture_reconstruction.py` | No, but keep it a separate unmodified process |
| Open3D 0.20.0 | Mesh and point-cloud processing | In use (Python wheel) | MIT per register | CPython 3.12 Windows | `geometry_adapter.py` | No |
| OpenCV 5.1.0 (headless) | Marker detection | In use | Apache 2.0 per register | none special | `calibration/marker_detection.py` | No |
| OCCT 7.9.3 via `cadquery-ocp-novtk` | BREP, STEP | In use | LGPL 2.1 with exception | Windows x64 wheel | `cad_adapter.py` | No |
| Blender | Mockup render, GLB | Code and a window button exist; register still says "Planned, not installed or selected at a version" | GPL | External executable installed by the user | `blender_render.py`, `blender_capability.py` | No |
| PySide6 / Qt 6.11.2 | Studio window, vector PDF | In use | LGPL route | Windows | UI layer | No |
| SAM 2.1 (with PyTorch) | Object masks | Adapter built; runtime optional | Apache 2.0 for SAM 2 per register; PyTorch "Planned, not installed" | Model checkpoint; GPU helpful | `sam21_backend.py`, `segmentation.py` | No |
| FFmpeg | HEIC to JPEG before COLMAP | Optional external executable | LGPL or GPL depending on build | On PATH or `PACKLAB_FFMPEG_PATH` | `build_model.py` | No |
| NextLevel | iOS camera control | In the iOS app | MIT | iOS, Xcode | Camera service boundary | No |
| cryptography 45.0.7, segno 1.6.6 | TLS identity, pairing QR | In use | Apache/BSD, BSD | none | `transfer_security.py`, `capture_inbox.py` | No |
| VGGT, SAM 3D Objects, TRELLIS | Neural reconstruction, AI visual reference | Not installed, research only | VGGT-1B original checkpoint is forbidden for commercial use per register | GPU | `neural_reconstruction.py` (boundary only) | Not now |

Formats: `.packscan` in; PLY, OBJ, GLB, STL, STEP out; SVG, DXF, PDF drawings; SVG dielines; PNG renders. No external CAD import. Operating systems: Windows for Studio and engines; iOS for capture; macOS and Xcode only through GitHub Actions.

For internal use on the owner's machines the current set works. Before any installer is given to others, the register itself requires a review of OpenMVS (AGPL), Blender (GPL), OCCT and Qt (LGPL) obligations. The repository is public and the release gate in `TASKS.md` (PL-0368) remains open; this audit changed none of them.

Inconsistency found: the Blender row in the register contradicts the code (a render path and a button exist).

Status 2026-12-04 (PL-0495): the register's Blender row was corrected (optional owner-installed executable, separate process, never bundled; PackLab's Blender-API scripts now fall under the top-level proprietary, internal-use `LICENSE` added in PR #118, 08aa05e0; the licence does not settle Blender's script guidance; the open counsel items in the register still apply, including for internal use: copyright holder and written grant to the using entity, whether handing builds over is conveying, the OpenMVS `ibfs` term and the `bpy` script review). The PyTorch, SAM 2, VGGT, cryptography and segno rows were also brought in line with `uv.lock` and the source; no licence was cleared.

## 7. Technical integration

| Topic | Finding | Evidence |
|---|---|---|
| Existing APIs and adapters | Only one network interface: the local receiver for the iPhone. No outbound business API. | `receiver.py`, `transfer_protocol.py:17-19` |
| Local-first operation | Yes. All data is in local files; engines run as local processes. | `packaging_library_store.py:1`, `project_layout.py` |
| ERP connectivity | None. | No ERP term in source |
| Authentication and RBAC | Device pairing only; no users or roles. | `pairing.py:32,111` |
| Service-to-service authorization | None. | - |
| Shared identifiers | None. PackLab IDs are local. | `docs/development/PL-0402_PACKAGING_ASSET_NAMING_AND_IDS.md` |
| Schema versioning | Present for local records: 21 source files carry `schema_version`; JSON Schemas under `schemas/packscan`. | `design_serialization.py`, `schemas/packscan/manifest.schema.json` |
| Units and precision | Millimetres with an authority label; 93 source files reference `mm_unverified` or `METRIC_UNVERIFIED`. | `measurement_report.py`, limitations document |
| Currency and cost | Absent. | Keyword scan |
| File and large 3D asset transfer | Chunked upload exists only for phone to Studio. Nothing toward ERP. | `transfer_protocol.py`, `transfer_store.py` |
| Asset checksums | Strong: SHA-256 on captures, meshes, exports, artwork and backups. | `scan_master.py:39`, `packaging_sku_library.py:35` |
| Synchronization, idempotency, conflict resolution | Only inside the phone transfer (resume and completion). No ERP sync, so no conflict handling. | `receiver.py`, `transfer_completion.py` |
| Error recovery | Autosave, recovery dialog and job cancellation exist locally. | `autosave.py`, `recovery.py`, `shell.py:113-135` |
| Audit history | Local append-only records with free-text actor. | `packaging_library_audit.py:238` |
| Backup and restore | Local library backup and validate-only restore. | `packaging_library_backup.py:1` |
| Security | Secrets policy, signing-material guard workflow, TLS with pinned identity for the phone link. | `docs/security/SECRETS_POLICY.md`, `.github/workflows/packlab-signing-material-guard.yml`, `transfer_security.py:35` |
| Contract tests | Exist for `.packscan` and the transfer protocol. None for ERP because no contract exists. | `tests/packscan`, `tests/transfer` |

**Can PackLab work alone while synchronizing approved data with ERP?** It works alone today; that half is true. The synchronizing half does not exist. The local design (immutable revisions, digests, provenance classes) is a good base for it, because an approved revision can be exported as a signed, self-describing package without changing how PackLab stores data.

## 8. Physical and owner blockers

None of these can be closed by software work.

| Blocker | Effect | Tracker |
|---|---|---|
| POVU factory not operational | No production data, no line constraints, no accepted library | PL-0370, PL-0403 to PL-0412, PL-0419 |
| Calibrated physical measurements | Every dimension stays metric-unverified | PL-0068, PL-0220 to PL-0224, PL-0387 |
| Printed calibration mat | First print about 2% small; the 2026-10-04 record is rejected | PL-0446 |
| iPhone 16 device testing | One real run recorded; guidance and coverage tasks open | PL-0440, PL-0478, PL-0481 |
| No macOS or Xcode locally | Swift tests and builds only through GitHub Actions | PL-0393 |
| Apple signing | Owner credentials | M16 |
| Turntable hardware | Prototype runs only against a simulator | PL-0425 |
| Licence and release approvals | No release, no distribution | PL-0368 |

Synthetic-data tests in the repository (for example the 96-sample proxy of PL-0370) are software checks. They are not physical validation and are not counted as such here.

## 9. Things that look wrong

1. `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md:28` lists Blender as "Planned, not installed or selected at a version" while render code and a window button exist.
2. `CLAUDE.md` gives backlog numbers (77 open, 360 of 437) that no longer match `TASKS.md` (58 open `PL` lines of 495, plus 4 `IMG-V3`).
3. The Brand Vault `README.md` says "There are no binary brand files in this repo yet" and its `TASKS.md` leaves BV-010 and BV-011 unchecked, yet the repository holds 27 assets that match its `APPROVED_RELEASE` manifest. See `PACKLAB_BRAND_VAULT_AUDIT.md`.
4. Three systems each define a packaging SKU, a packaging material and an artwork record with no shared key (PackLab, ERP, FormuLab). Two of them also define a packaging BOM and packaging cost.
5. `supplier_comparison.py` and `shelf_lineup.py` are built and tested but not reachable from the window.
6. The Brand Vault README and manifest publish a local Windows folder path of the owner. It is not a secret, but it is personal information in a public repository.

Status 2026-12-04 (PL-0495), original items above unchanged: item 1 corrected in the register (see section 6 note). Item 2 corrected: `CLAUDE.md` now carries the 2026-12-04 recount (88 open / 439 checked checkbox lines; 83 open, 437 checked PL tasks). Item 5: reachable since PL-0494 (PR #79) through the Packaging Library page's "Compare suppliers…" and "Shelf lineup…" buttons (`apps/windows-studio/src/packlab_studio/packaging_library_browser.py`, `navigation.py` `Route.LIBRARY`); PL-0494 stays open until the dialogs are seen in the real app with real assets. Items 3, 4 and 6 are outside this correction (other repositories or integration design) and were not re-checked.

## 10. Tests run in this audit

Environment: repository virtual environment, Python 3.12, `QT_QPA_PLATFORM=offscreen`, `PYTHONPATH` pointing at the worktree. Each suite was run once.

| Suite | Result |
|---|---|
| `tests/core` | 2464 passed, 15 skipped, 0 failed (20 min 45 s) |
| `tests/studio` | 611 passed, 3 skipped, 0 failed (9 min 38 s) |

Not run: `tests/packscan`, `tests/transfer`, `tests/calibration`, `tests/ci`, `tests/tools`, `tests/packaging` (test counts in the matrix for these come from reading the files), Swift tests (no macOS), any GitHub Actions workflow, and any test that needs Blender, a GPU model or real hardware.

## 11. Not checked

- The real PackLab window on the desktop (not opened on instruction).
- The owner's project data under the local application data folder.
- ERP frontend, ERP migrations, ERP user manual, FormuLab desktop screens beyond file names.
- Whether each of the 552 out-of-scope capabilities is implemented in ERP or FormuLab.
- Legal meaning of any licence.
