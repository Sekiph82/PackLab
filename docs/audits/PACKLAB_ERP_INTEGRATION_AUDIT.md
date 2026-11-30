# PackLab and FMCG ERP integration audit

Audit date: 2026-11-30. PackLab at `f8cf9ae1`, `fmcg-erp-system` at `9fd3abd6`. Audit only.

## Finding

There is no integration between PackLab and the ERP. Neither side contains code, configuration, an API route, an event or a document that mentions the other, apart from the shared capability list.

- PackLab: a word-boundary search for `ERP` in `core/src` and `apps/windows-studio/src` returns nothing. The only network interface is the local receiver for the iPhone (`apps/windows-studio/src/packlab_studio/receiver.py`).
- ERP: a search for `packlab` in `backend/app`, `backend/tests`, `docs/planning` and `frontend/src/lib` returns nothing. `backend/app/core/integration_capabilities.py:38-205` lists 14 integration providers (M-Pesa, webhooks, AI providers, e-mail, WhatsApp, eTIMS, IoT, CRM, e-commerce, barcode printing, bank API, bank files, GraphQL, marketing); PackLab and FormuLab are not among them.

Integration readiness is therefore **not started**. What exists is a good starting position on both sides, described below.

## What each side already has

### PackLab

| Asset for integration | Evidence |
|---|---|
| Immutable, digest-bound revisions of scans, models, artwork and exports | `core/src/packlab_core/project_revisions.py:24`, `scan_master.py:39`, `packaging_sku_library.py:35` |
| Per-field provenance class (supplier fact, PackLab estimate, user declared) | `core/src/packlab_core/packaging_asset.py:81` |
| Explicit scale authority on every dimension (`mm_unverified`) | `docs/development/V1_LIMITATIONS_AND_MANUFACTURING_BOUNDARY.md` |
| Export manifests with source revision and software versions | `core/src/packlab_core/cad_export_manifest.py` |
| Schema versions on local records | 21 source files carry `schema_version` |
| Local backup and restore | `apps/windows-studio/src/packlab_studio/packaging_library_backup.py:1` |

Missing in PackLab: users and roles, an approval state, ERP identifiers, any outbound adapter, an outbox, retry and conflict handling.

### ERP (only the files named here were read)

| Asset for integration | Evidence |
|---|---|
| Product master with unique `sku`, `barcode`, `units_per_carton`, `weight_kg`, cost and currency | `backend/app/models/master.py:101-141` |
| Material master with type `PACKAGING`, cost and supplier | `backend/app/models/master.py:54-58,144-162` |
| Supplier master | `backend/app/models/master.py:68-99` |
| Packaging BOM type and link from a conversion profile to a packaging BOM | `backend/app/models/bom.py:35,104,405` |
| Packaging cost total in BOM costing | `backend/app/services/bom_costing_service.py:52-111` |
| GS1 data per product: GTIN, packaging level, carton and pallet GTIN, cartons per pallet, net weight and volume | `backend/app/models/gs1.py:95-120` |
| Brand asset record with version chain and four approval stages | `backend/app/models/brand_assets.py:42-99` |
| Product carbon footprint with a packaging share | `backend/app/models/esg.py:189` |
| Webhook engine: signed inbound webhooks must carry an idempotency key | `backend/app/api/v1/endpoints/webhooks.py:404-410` |
| Developer portal with API keys; roles endpoint; access control module | `backend/app/models/api_portal.py`, `backend/app/api/v1/endpoints/api_portal.py`, `roles.py`, `backend/app/core/access_control.py` (existence seen; behaviour not tested) |

Missing in ERP: a packaging specification entity with dimensions and tolerances, a 3D asset or drawing reference, pallet pattern and container load results, and any endpoint for PackLab.

## Entity-by-entity result

The full table with source of truth, owner, authority, direction, contract, identifier mapping, versioning, approval and missing work for all 24 ERP entities is in `PACKLAB_DATA_OWNERSHIP_MATRIX.csv`. Summary:

### ERP to PackLab (10 entities)

| Entity | Implemented | Owner | Missing work |
|---|---|---|---|
| Product and SKU master | No | ERP | ERP product id and SKU on the PackLab SKU record |
| Packaging material master | No | ERP | ERP material code beside `base_material` |
| Packaging suppliers | No | ERP | Validate `supplier_id` against ERP |
| Material prices | No, and not wanted | ERP | None; keep prices out of PackLab |
| Product volume and target weight | No | ERP | Read per SKU for capacity checks |
| Production line constraints | No | ERP | Constraint set definition (ERP side not assessed) |
| Packaging cost targets | No | ERP | Optional display |
| Warehouse and transport constraints | No | ERP | Needed only with pallet and container functions |
| Quality specifications | No | ERP | Tolerance classes |
| Approved product identity | No | ERP | Read with the SKU import |

### PackLab to ERP (14 entities)

| Entity | Implemented | Owner | Missing work |
|---|---|---|---|
| Approved packaging specifications | No; no approved record exists | PackLab | Payload, approval gate, export |
| Packaging dimensions | Local only, all metric-unverified | PackLab | Export with unit, uncertainty, authority, revision |
| Packaging material BOM | No; assembly graph only | ERP (PackLab proposes) | Component list per approved assembly |
| Packaging costs | Not applicable | ERP | None |
| Bottle, cap, label, carton relationships | Partly local; no carton | PackLab for fit, ERP for structure | Export; carton model |
| Engineering drawing references | Local files only | PackLab | Reference plus checksum |
| Approved 3D asset references | Local files only | PackLab | Reference plus checksum; large-file path |
| Barcode and QR metadata | No; ERP is the real owner | ERP | PackLab reads codes and returns placement |
| Artwork versions | Local only | Undecided | Choose one master |
| Pallet configurations | Not built | ERP stores, PackLab may compute | New function |
| Container loading information | Not built | Undecided | New function and ownership decision |
| Packaging quality requirements | Local threshold logic | ERP inspection plan | Export critical dimensions and tolerances |
| Packaging revision history | Local append-only | PackLab | Events with ERP user id |
| Manufacturing compatibility evidence | Mould-use check only | PackLab | Needs line constraints first |

## The rule that must hold

An unvalidated scan or a reconstructed mesh must never become an approved ERP manufacturing specification automatically. Today nothing can cross at all, so the rule is not broken. When an interface is built, it should enforce the rule in the data itself:

1. Only a Design Model revision can be published as a specification. A Scan Master, a mesh or a raw capture can be published only as a reference attachment marked "not a specification".
2. Every dimension carries its unit, uncertainty and scale authority. ERP rejects a specification whose authority is `mm_unverified`.
3. Publication requires an approval record with an ERP user identity. PackLab's free-text actor field is not enough.
4. ERP stores the PackLab revision id and SHA-256, so a later change in PackLab is a new revision and never an edit in place.

## Suggested contract shape (for discussion, not built)

- **Direction 1, ERP to PackLab**: read-only pull of products, packaging materials and suppliers with their ERP ids. PackLab caches them and works offline.
- **Direction 2, PackLab to ERP**: one signed export package per approved revision: a JSON document (schema version, PackLab asset and revision ids, ERP SKU, dimensions with uncertainty and authority, material codes, weight, capacity, component relationships) plus references and SHA-256 for the drawing and 3D files. Sending the same package twice must change nothing (idempotency key equals the content hash).
- **Transport**: a file drop is enough to start and keeps PackLab local-first. An HTTP call using an ERP-issued API key and the existing idempotency rule can follow.
- **Contract tests**: one shared JSON Schema with a sample package checked in both repositories.

## Not assessed

ERP frontend pages, database migrations, the behaviour of ERP authentication and API keys at run time, and whether the ERP production, warehouse and quality modules hold line and transport constraints.
