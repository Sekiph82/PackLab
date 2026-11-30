# PackLab and FormuLab interoperability

Audit date: 2026-11-30. PackLab at `f8cf9ae1`, FormuLab at `dbe64bbe`. Audit only.

## Finding

The two applications do not exchange anything and do not know about each other.

- PackLab source contains no occurrence of "FormuLab".
- FormuLab mentions PackLab once, in `docs/FORMULAB_FILE_CONSOLIDATION_REPORT.md:35`, as "a distinct packaging-design project ... unrelated codebase".
- FormuLab has no ERP connection either. It produces a "draft ERP BOM" CSV that its own code describes as not a real ERP import format (`packages/shared/src/engine/exports.ts:135-166`).

## What FormuLab already holds about packaging

FormuLab is not empty on packaging. It keeps its own packaging data for costing and stability:

| FormuLab record | Content | Evidence |
|---|---|---|
| Packaging SKU | `skuCode`, product family, quantity, unit, packaging type (bottle, tube, drum, trigger spray, bag, wet wipe pack) | `packages/shared/src/schemas/product.ts:40-66` |
| Packaging component | code, type (includes label, carton, shrink wrap, corrugated case), supplier code, unit price, currency (default KES), weight in grams, material type, waste percent | `packages/shared/src/schemas/costing.ts:70-107` |
| Packaging BOM | lines per `skuCode`, fill quantity and unit, fill loss, units per case | `packages/shared/src/schemas/costing.ts:113-145` |
| Packaging snapshot in a stability study | frozen copy of the BOM at study start | `packages/shared/src/schemas/stability.ts:79-95` |
| Packaging compatibility status | derived from stability results (packaging compatibility, seal integrity, leak test) | `packages/shared/src/engine/approvalDerivation.ts:91-102` |
| Label artwork | upload, approve, reject, replace with a supersede chain | `docs/LABEL_ARTWORK.md` |

PackLab holds the geometry of the same objects (`core/src/packlab_core/packaging_asset.py`, `packaging_components.py`, `packaging_sku_library.py`) under different identifiers.

## Exchange by exchange

| Exchange | Today | Who should own it | Route |
|---|---|---|---|
| Product identifiers | Three separate SKU code spaces (ERP `sku`, FormuLab `skuCode`, PackLab SKU id) | ERP | Both applications store the ERP SKU |
| Packaging BOMs | FormuLab has one; ERP has one; PackLab has an assembly graph | ERP | PackLab proposes components to ERP; FormuLab reads from ERP |
| Packaging costs | FormuLab and ERP both compute them; PackLab none | ERP | PackLab sends weight and material only |
| Material compatibility | FormuLab derives it from stability | FormuLab | Result shown in PackLab through ERP |
| Chemical resistance | PackLab has none and says so | FormuLab | PackLab supplies component material; FormuLab judges |
| Product contact materials | PackLab knows material per component, not which surface touches product | PackLab | Add a product-contact flag; send through ERP |
| Fill volume | FormuLab `fillQuantity`; PackLab capacity estimate (`capacity_estimation.py:91`) | FormuLab or ERP for target; PackLab for geometric capacity | Compare and report headspace |
| Stability testing | FormuLab only | FormuLab | Its packaging snapshot should carry the PackLab revision id |
| Product claims and labels | FormuLab only | FormuLab | PackLab receives the approved artwork file and hash |
| Approved artwork | FormuLab, ERP and PackLab each store artwork | Undecided | One master, others hold reference plus SHA-256 |
| Packaging revision impact | A PackLab change notifies nobody | PackLab | Event through ERP; FormuLab flags affected studies |

Details per entity are in `PACKLAB_DATA_OWNERSHIP_MATRIX.csv` (11 FormuLab rows).

## Is ERP-mediated integration enough?

Yes for ten of the eleven exchanges. They are master data, costs, BOMs, approvals and change events. Sending them through ERP avoids a second product master and keeps one approval trail.

One exchange can justify a direct specialist link later: **material and contact data for compatibility work**. A formulator choosing between HDPE and PET for a new product needs the candidate pack's wetted materials, capacity and closure type before any of it is approved in ERP. That is a read-only lookup of draft data, and forcing draft data through ERP would put unapproved records into the central system. Recommendation: do not build it now; if the need appears, make it a read-only file export from PackLab that FormuLab can open, clearly marked as draft.

## Risks to settle first

1. **Duplicate product master**: three SKU identifiers with no mapping. Decide that the ERP SKU is the key.
2. **Conflicting packaging specification**: FormuLab component weight (`weightG`) and PackLab `empty_package_weight` can disagree for the same bottle. Decide that the physical attributes of a pack come from PackLab once approved, and that FormuLab reads them.
3. **Duplicate cost and BOM logic**: already present in FormuLab and ERP. PackLab should not add a third.
4. **Artwork in three places**: see `PACKLAB_BRAND_VAULT_AUDIT.md` and the ERP audit.

## Not assessed

FormuLab screens, its Tauri backend, the content of `docs/PRODUCT_LABELS.md`, `docs/LABEL_REVIEWS.md`, `docs/STABILITY_STUDIES.md` and `docs/COMPATIBILITY_ENGINE.md` beyond their titles, and FormuLab tests.
