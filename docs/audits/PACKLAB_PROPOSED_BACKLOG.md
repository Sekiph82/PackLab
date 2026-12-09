# Proposed PackLab backlog from the POVU 590 audit

Audit date: 2026-11-30. This is a proposal. Nothing here has been added to `TASKS.md` and nothing has been implemented. IDs below (`AUD-nn`) are placeholders for discussion; permanent `PL` IDs are assigned only if the owner approves.

Sizes: S up to a few days, M one to two weeks, L several weeks, XL more than a month. They are estimates from reading the code, not from a plan.

## A. Already planned in `TASKS.md` (no new task needed)

These capabilities are covered by open tasks. The audit adds no scope.

| Capability | Open tasks |
|---|---|
| 077 3D Packaging Scanner | PL-0440, PL-0478, PL-0481, PL-0482, PL-0489, PL-0491 |
| 078 Photogrammetry Software | PL-0386, PL-0437, PL-0481 |
| 080 Parametric Bottle Designer | PL-0388, PL-0389, PL-0462, PL-0488, PL-0492 |
| 081 Packaging Measurement | PL-0068, PL-0220 to PL-0224, PL-0387, PL-0446 |
| 082 Label Design Studio | PL-0475, PL-0487 |
| 090 Packaging Mockup Generator | PL-0475, PL-POVU-VAULT-002 |
| 316 DAM (Brand Vault consumption) | PL-POVU-VAULT-001 to -003 |
| 320 AI Image Studio (packaging concepts only) | IMG-V3-01 to -04 |
| 541 Backup Management | PL-0412 |
| Turntable and station (no capability ID of its own) | PL-0425, PL-0401 |
| Kenya library population | PL-0403 to PL-0411, PL-0419 |

## B. Decisions the owner must take before any integration work

| # | Decision | Why it blocks |
|---|---|---|
| D1 | Is the ERP SKU the single product key for PackLab and FormuLab? | Three SKU code spaces exist today |
| D2 | Which system is the artwork master: ERP brand assets or FormuLab label artwork? | Three artwork stores exist |
| D3 | Does PackLab compute pallet patterns and container loads, or does ERP logistics? | Avoids two solvers |
| D4 | Who may approve a packaging specification, and with which identity? | PackLab has no users; approval must use ERP identity |
| D5 | Are physical pack attributes (weight, dimensions, capacity) owned by PackLab once approved, with FormuLab and ERP reading them? | FormuLab already stores component weight |

## C. Integration-only work (PackLab feeds, another system owns)

| ID | Work | Capabilities | Depends on | Size |
|---|---|---|---|---|
| AUD-01 | Add read-only ERP identifiers to PackLab records: product id and SKU on the SKU record, material code and supplier id on the asset | 002, 093 | D1 | M |
| AUD-02 | Define the "approved packaging specification" export: JSON Schema, sample package, contract test in both repositories | 065, 066, 546 | D1, D4 | M |
| AUD-03 | Approval state on a Design Model revision, with ERP user identity and refusal when scale authority is unverified | 010 (note), 076, 089 | D4, physical benchmark | L |
| AUD-04 | Signed export package (file drop first): dimensions with uncertainty, material, weight, capacity, drawing and 3D references with SHA-256; idempotent by content hash | 065, 359, 546 | AUD-02, AUD-03 | L |
| AUD-05 | Component list per approved assembly for the ERP packaging BOM | 028 | AUD-01 | M |
| AUD-06 | Mass and material per component for ERP cost, carbon and EPR | 084, 493, 497 | AUD-01 | S |
| AUD-07 | Read GTIN and symbol size from ERP; place and check the code on a label zone | 091 | AUD-01 | M |
| AUD-08 | Critical dimensions and tolerances for the ERP incoming inspection plan | 097 | PL-0221 | M |
| AUD-09 | Revision and approval events to the ERP audit log | 548, 066 | AUD-03 | M |
| AUD-10 | ERP-issued service credential for PackLab; no user database in PackLab | 531, 532, 533 | ERP side | M |
| AUD-11 | Geometric print-fit checks against rules supplied by the label owner (text height, panel area, quiet zone) | 092, 094 | D2 | M |

ERP-side work is needed for every row (endpoints or import, a specification entity, a 3D asset reference). It belongs in the ERP tracker and is not listed here.

## D. Genuinely new PackLab functions

| ID | Work | Capability | Depends on | Size |
|---|---|---|---|---|
| AUD-20 | Parametric carton and shipping case model with dieline | 086, 083 | none | XL |
| AUD-21 | Pallet pattern calculation from carton size and weight | 085 | AUD-20, D3 | L |
| AUD-22 | Container load calculation | 087 | AUD-21, D3 | L |
| AUD-23 | Sustainability figures per pack: pack-to-product weight ratio, material mass split, declared recycled content | 095 | AUD-06 | M |
| AUD-24 | STEP import and one recorded interoperability check in an external CAD tool | 079 | none | M |
| AUD-25 | Sleeve label model and sleeve dieline | 082, 083 | none | L |
| AUD-26 | Product-contact flag and engineering material fields on components | 093 | AUD-01 | S |

For AUD-21 and AUD-22, check for an existing solver with a licence that allows internal commercial use before writing one.

## E. Duplicate functions to resolve, not to build

| Function | Where it exists | Proposal |
|---|---|---|
| Packaging SKU | ERP `products`, FormuLab `PackagingSku`, PackLab SKU record | ERP is the key (D1) |
| Packaging material or component | ERP `materials`, FormuLab `PackagingComponent`, PackLab asset fields | ERP codes; PackLab keeps geometry and declared weight |
| Packaging BOM | ERP `advanced_boms`, FormuLab `PackagingBom` | ERP; PackLab proposes components only |
| Packaging cost | ERP BOM costing, FormuLab `costSku` | ERP; none in PackLab |
| Artwork record and approval | ERP `brand_assets`, FormuLab `LabelArtwork`, PackLab `label_artwork` | One master (D2) |
| Mockup and virtual product studio | Capabilities 090 and 323 map to the same PackLab code | Treat as one function |

## F. Small corrections found during the audit

| Item | Where |
|---|---|
| Blender row says "Planned, not installed" while render code and a button exist | `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md:28` |
| Backlog numbers in `CLAUDE.md` no longer match `TASKS.md` | `CLAUDE.md` |
| `supplier_comparison.py` and `shelf_lineup.py` are not reachable from the window | `apps/windows-studio/src/packlab_studio/` |
| Brand Vault README and tracker contradict its manifest | `POVU-Brand-Vault` (other repository) |

Status 2026-12-04 (PL-0495; the table above is the audit's original text):

| Item | Current status |
|---|---|
| Blender row | Corrected. The register row now records an optional owner-installed Blender found at run time and run as a separate process for Labels > Render mockup, never bundled; PackLab's own Blender-API scripts now fall under the top-level proprietary, internal-use `LICENSE` (PR #118, 08aa05e0); the licence does not settle Blender's script guidance; the open counsel items in the register still apply, including for internal use: copyright holder and written grant to the using entity, whether handing builds over is conveying, the OpenMVS `ibfs` term and the `bpy` script review. `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md` (Blender row and Blender section). |
| `CLAUDE.md` backlog numbers | Corrected. `CLAUDE.md` now gives the recount of `TASKS.md` task lines (88 open / 439 checked checkbox lines, 83 open and 437 checked PL tasks, on 2026-12-04) and says to count them in `TASKS.md`. |
| `supplier_comparison.py` / `shelf_lineup.py` reachability | Reachable since PL-0494 (PR #79, f8da6aeb): Packaging Library page (`navigation.py` `Route.LIBRARY` -> `PackagingLibraryBrowserView`) has "Compare suppliers…" and "Shelf lineup…" buttons (`packaging_library_browser.py`, Turkish strings in `i18n.py`). PL-0494 stays open in `TASKS.md`: the dialogs were not yet seen in the real app with real library assets. |
| Brand Vault README | Not a PackLab change; not re-checked here (other repository). |

## G. Cannot be done by software

Physical accuracy benchmark, printed mat verification, real factory samples, turntable hardware, Apple signing, licence and release approval. These stay open until the owner supplies the hardware, the samples or the decision. See section 8 of `POVU_590_PACKLAB_AUDIT.md`.

## Suggested order

1. Close the open M20 tasks (section A). They make the existing chain dependable.
2. Take decisions D1 to D5.
3. AUD-01 and AUD-02: identifiers and the contract. Small, and everything else in section C depends on them.
4. PL-POVU-VAULT-001: the vault is ready and the ERP has already consumed it.
5. Run the physical benchmark when hardware allows; only then AUD-03 and AUD-04 can produce an approved specification.
6. Section D by business need, carton first.
