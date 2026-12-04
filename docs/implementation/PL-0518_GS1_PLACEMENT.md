# PL-0518 GS1 Code Placement and Check

Code: `core/src/packlab_core/gs1_placement.py`. Tests: `tests/core/test_gs1_placement.py`
(synthetic data only). Capability 091, AUD-07.

## Flow

1. **GTIN source.** `gtin_from_projection(projection, sku)` reads the active ERP `product`
   record whose `sku` (or record id) matches from the local ERP projection (`erp_sync`,
   `load_projection`/`records_of`) and takes `data.barcode`. **Assumption pending the ERP
   product-GS1 contract:** no ERP contract recorded in this repo defines a `product` entity or a
   `barcode` field yet. The POVU audit (`docs/audits/POVU_590_PACKLAB_MATRIX.csv`, row 091) names
   ERP `ProductGS1Config` (`gtin`, `barcode_type`, `packaging_level`) as the GS1 source; when that
   contract is recorded the field path must be changed to it. ERP `barcode_type` and
   `packaging_level` are not read yet: the symbology is inferred from the GTIN length (step 3).
   The result keeps its provenance: `erp_projection:product.data.barcode`, the product record id
   and version. PackLab never invents or defaults a GTIN; `place_gs1_symbol` refuses a plain
   string (a nominal guard only, see Limits).
2. **Validation.** GTIN-8/12/13/14, ASCII digits only, GS1 mod-10 check digit (weights 3,1,3,…
   from the right of the digits before the check digit).
3. **Symbol.** Symbology choice (documented PackLab choice following GS1 general retail POS):
   GTIN-13 → EAN-13, GTIN-12 → UPC-A, GTIN-8 → EAN-8, GTIN-14 → ITF-14 (logistics / outer
   cases). EAN/UPC module patterns use the standard L/G/R tables; ITF-14 uses interleaved 2 of 5
   with a wide:narrow ratio of 2.5 (PackLab choice in GS1's 2.25–3.0 range).
4. **Placement.** `place_gs1_symbol(gtin, dieline, x_mm=, y_mm=, magnification=, orientation=)`
   places the bar area's lower-left corner on the lay-flat panel of a Design Model label
   dieline (`print_fit.panel_from_label_dieline`: planar rectangle or cylinder wrap). The bar
   area becomes a `print_fit` BARCODE element (`x_dim_mm` = the symbol's X), so the accepted
   PL-0519 checks (safe margin, overlap, minimum X, uniform 11X quiet zone, wrap angle) run
   unchanged. GS1 checks are added next to them:
   - `gs1_min_x_dim`, `gs1_max_x_dim`: the symbology's X range;
   - `gs1_quiet_zone_left`, `gs1_quiet_zone_right`: per-side quiet zone in the module
     direction (EAN-13 11X/7X, UPC-A 9X/9X, EAN-8 7X/7X, ITF-14 10X/10X) to the panel edge or
     another element overlapping the bar area; projected to the front view on a picket-fence wrap;
   - `gs1_symbol_wrap_arc` (wrap panels only; overall size including quiet zones and the ITF-14
     bearer frame);
   - ITF-14: `gs1_bearer_frame_safe_margin` and `gs1_bearer_frame_no_overlap`.
   The placement passes only when both the PL-0519 report and every GS1 check pass. The
   PL-0519 quiet zone (11X on all four sides) is stricter than GS1 on the EAN-13 right side,
   UPC-A, EAN-8 and ITF-14; a GS1-exact placement with only 7X on the EAN-13 right side therefore
   fails `barcode_quiet_zone` (tested). This is deliberate: PL-0519 was not changed.
5. **Curvature.** On a cylinder wrap: `PICKET_FENCE` (bars parallel to the cylinder axis, the
   symbol width with quiet zones runs around the circumference) or `LADDER` (symbol turned 90°
   counter-clockwise, bars run around the circumference, left quiet zone at the bottom). The
   arc (symbol width with quiet zones for picket fence, bar height for ladder) is compared with
   `max_barcode_wrap_angle_deg` (PackLab practice value, not a GS1 value). A failure carries the
   reason `use_ladder_orientation` (picket fence) or `bar_length_arc_exceeded` (ladder). For a
   ladder symbol the PL-0519 checks still treat the element as picket fence (wrap angle of the
   bar height, X foreshortened by it), which is stricter than needed.
6. **Geometry output.** `bar_rects_mm` (x, y, w, h per bar and per ITF-14 bearer bar) and
   `svg_fragment()` (a `<g>` of `<rect>`s) are in dieline mm, the coordinates
   `label_dieline_svg` writes, so the fragment can be inserted into that SVG.
7. **CLI.** `python -m packlab_core.gs1_placement --projection PATH --company ID --sku SKU
   [--magnification M]` prints the GTIN, symbology and size from a saved projection; exit 2 with
   the refusal code. Placement needs a dieline object and is a core API only. There is no Studio
   entry: Labels has no barcode/print-fit panel to extend (print_fit is not in Studio either).

## Refusal codes

`erp_projection_missing` (CLI), `erp_product_missing_in_projection` (no active product with
that SKU), `erp_product_ambiguous_in_projection`, `gtin_missing_in_erp_projection` (no/empty
`barcode`, or a placement given a GTIN that was not read from the projection),
`gtin_reserved` (all zeros), `gtin_characters_invalid` (non-digit, non-ASCII, or a number instead of a string — a number
loses leading zeros), `gtin_length_invalid`, `gtin_check_digit_invalid`,
`gs1_magnification_invalid`, `gs1_orientation_invalid`, `gs1_pattern_not_modular` (asking ITF-14
for a module string). Placement findings are checks in the report, not exceptions.

## Sources (GS1 General Specifications, symbol specification tables)

Verify against the current edition before release; these are the values the code uses.

| Symbology | X at 100 % | X range | Modules | Quiet zones | Bar height at 100 % |
|---|---|---|---|---|---|
| EAN-13 | 0.330 mm | 0.264–0.660 (80–200 %) | 95 | 11X left, 7X right | 22.85 mm |
| UPC-A | 0.330 mm | 0.264–0.660 | 95 | 9X, 9X | 22.85 mm |
| EAN-8 | 0.330 mm | 0.264–0.660 | 67 | 7X, 7X | 18.23 mm |
| ITF-14 | 1.016 mm | 0.495–1.016 | 48 + 29N (120.5 at N 2.5) | 10X, 10X inside a bearer frame | 31.75 mm minimum (fixed) |

Cross-checks in the tests: EAN-13 at 100 % is 37.29 × 22.85 mm with quiet zones, EAN-8 26.73 ×
18.23 mm, ITF-14 152.4 × 41.4 mm with the 4.83 mm bearer frame. EAN/UPC bar height scales with
magnification; ITF-14 height is the fixed minimum and the bearer thickness is scaled with X
(PackLab choice). Reference patterns typed by hand from the GS1 tables (not from the module):
EAN-13 4006381333931 plus 13 GTIN-13s with leading digits 0-9 that use every L, G and R code and
all ten parity rows, UPC-A 036000291452, EAN-8 96385074, ITF-14 15400141288763 and
09590000000007 (narrow/wide sequences; together every ITF digit).

## Limits

- Not a GS1 verification or ISO/IEC 15416 grading; no print, scan or symbol-contrast check.
- No human-readable interpretation (HRI) digits and no extended guard bars are drawn; the
  artwork must add them. Bar height excludes HRI. A PASS reserves no space for HRI digits or
  the guard-bar extension: the checked element is the bar area only, so the artwork must leave
  room for them below the bars.
- Height truncation, colour/substrate, print gain (bar width reduction) and other symbologies
  (GS1 DataMatrix, GS1 QR, GS1-128) are out of scope.
- Known, not fixed (review V01 LOW-3, LOW-5): `Gtin` is a public dataclass, so the
  "projection GTIN only" guard is nominal (a caller can construct one); and the reported ERP
  record id/version come from `erp_sync.records_of`, where product data keys named `record_id`
  or `version` override them (pre-existing in `erp_sync`).
- Coordinates are the dieline's `mm_unverified`; physical accuracy depends on the Design Model.
- Wrap limit is the PackLab practice value; GS1 placement guidance (which side, distance from
  edges on a pack) is not checked beyond the panel.

## Kenya GS1 membership note

GTINs must come from the owner's GS1 allocation (GS1 Kenya membership company prefix) through
ERP, which owns product master data. PackLab only reads `data.barcode` from the ERP projection;
it does not allocate, check prefix ownership, or register GTINs. Tests use only published
example numbers and synthetic SKUs, never real Kenya product data.
