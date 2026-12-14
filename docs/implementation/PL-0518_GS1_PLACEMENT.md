# PL-0518 GS1 Code Placement and Check

Code: `core/src/packlab_core/gs1_placement.py`. Tests: `tests/core/test_gs1_placement.py`
(synthetic data only). Capability 091, AUD-07.

## Flow

1. **GTIN and symbology source.** ERP contract `povu-ecosystem` 1.5.0 (ERP 56b9aba2,
   content_sha256 `d2995bc8…61a2a11`; now pinned at 1.6.0, `contracts/erp/povu-ecosystem-1.6.0/`, unchanged for GS1) defines
   the feed entity `product_barcode` (1.4.0), one per product: `product_id`, `gtin`, `barcode_type`
   (EAN13 | UPC_A | ITF14 | GS1_128 | GS1_DATAMATRIX | CODE128 | QR_CODE), `packaging_level`
   (UNIT | INNER_PACK | CARTON | PALLET), `carton_gtin`, `pallet_gtin`, `is_active`, plus
   (1.5.0) `carton_barcode_type` and `pallet_barcode_type`. It arrives
   through the change feed and snapshots like every entity (`erp_sync.records_of` changed in
   #133 to report feed ids as `feed_record_id` / `feed_version`, see Limits).
   `gtin_from_projection(projection, sku, level=None)` reads the active ERP `product` whose
   `sku` (or record id) matches, then the one projection-active `product_barcode` record with
   that `product_id` and `is_active` true. By default the GTIN is `data.gtin` and the
   symbology is `data.barcode_type` (EAN13 → EAN-13, UPC_A → UPC-A, ITF14 → ITF-14). Source: the
   pinned 1.5.0 schema text (`$defs.entity.description`): "data.gtin (GS1 GTIN of the unit, may
   be null), data.barcode_type (symbology of that GTIN …) … data.carton_gtin and
   data.pallet_gtin (GTIN-14, may be null) … 1.5.0: data.carton_barcode_type and
   data.pallet_barcode_type (same values as barcode_type; null or absent = not set in the ERP,
   so no carton/pallet barcode may be derived). Consumers must not infer the symbology from the
   GTIN length when a product_barcode record exists." So `barcode_type` belongs to `gtin`,
   `carton_barcode_type` to `carton_gtin` and `pallet_barcode_type` to `pallet_gtin`.
   `packaging_level` does not pick a field: it says which trade-item level `data.gtin` is and
   is reported. A caller may pass `level` (CLI `--level`) to ask for one level's symbol:
   - CARTON / PALLET with `carton_barcode_type` / `pallet_barcode_type` set (not null): the GTIN
     is `carton_gtin` / `pallet_gtin`, which must be a valid GTIN-14 (exactly 14 digits, GS1
     check digit; a 13-digit value is `gtin_length_invalid`), drawn with that type. The schema
     allows every `barcode_type` value, but EAN13/UPC_A cannot carry 14 digits, so they are
     refused with `gtin_does_not_match_barcode_type`; GS1_128, GS1_DATAMATRIX, CODE128 and
     QR_CODE are `symbology_not_supported:<type>`; a null GTIN is
     `gtin_missing_in_erp_projection`. The reported sources are
     `erp_projection:product_barcode.data.carton_gtin` and
     `erp_projection:product_barcode.data.carton_barcode_type` (pallet likewise) and the
     reported packaging level is the asked one. When the record's own `packaging_level` is
     the asked level and `data.gtin` is set, `gtin` + `barcode_type` must equal the level's
     GTIN + type; otherwise the ERP describes that level twice, differently, and the record is
     refused with `erp_level_gtin_conflict:<level>` (no value is picked). A call without a
     level is treated as asking for the record's own level, so the same check runs there
     (review V03-R1 LOW-2).
   - CARTON / PALLET with the type null or absent (every 1.4.x record): no carton/pallet symbol
     is derived; only the record's own `packaging_level` can be asked for (its `gtin` +
     `barcode_type`), any other level is refused with `symbology_not_recorded_for_level:<level>`.
   - UNIT / INNER_PACK: unchanged, the record's own level only, else
     `symbology_not_recorded_for_level:<level>`.
   Every contract level, INNER_PACK included, is accepted for the record's own
   `gtin` + `barcode_type`: ERP's `ProductGS1Config` row describes one trade item, and its
   `packaging_level`, `gtin` and `barcode_type` describe that same item, so an INNER_PACK row's
   `gtin` is the inner pack's GTIN with its own symbology; nothing is inferred. The GTIN length
   is only a consistency check and is never used to choose the symbol. `product.data.barcode` (1.3.x) is not read: a product without a record is
   refused, never drawn from `data.barcode`. The result keeps its provenance: the GTIN field
   (`erp_projection:product_barcode.data.gtin`, or `.carton_gtin` / `.pallet_gtin`), the
   barcode_type source (`erp_projection:product_barcode.data.barcode_type`, or
   `.carton_barcode_type` / `.pallet_barcode_type`), the ERP
   `barcode_type` value, the packaging level, and the product and barcode record ids and
   versions, all in `Gs1Placement.as_dict()` and the CLI output. PackLab never invents or
   defaults a GTIN or symbology; `place_gs1_symbol` refuses a plain string (a nominal guard
   only, see Limits).
2. **Validation.** GTIN-8/12/13/14, ASCII digits only, GS1 mod-10 check digit (weights 3,1,3,…
   from the right of the digits before the check digit).
3. **Symbol.** The symbology is the ERP `barcode_type`; its GTIN length must agree (EAN-13: 13,
   UPC-A: 12, ITF-14: 14 digits) or the record is refused. EAN-8 has no ERP `barcode_type`: it
   is reachable only through `gs1_symbol(raw_gtin, symbology="EAN-8")` (reference tests), and a
   raw GTIN string always needs an explicit symbology. EAN/UPC module patterns use the standard L/G/R tables; ITF-14 uses interleaved 2 of 5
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
   [--magnification M] [--level LEVEL]` prints the GTIN, symbology and size from a saved projection; exit 2 with
   the refusal code. Placement needs a dieline object and is a core API only. There is no Studio
   entry: Labels has no barcode/print-fit panel to extend (print_fit is not in Studio either).

## Refusal codes

`erp_projection_missing` (CLI), `erp_product_missing_in_projection` (no active product with
that SKU), `erp_product_ambiguous_in_projection`, `erp_barcode_record_missing` (no active
`product_barcode` record for the product, e.g. 1.3.x data), `erp_barcode_record_ambiguous`,
`symbology_not_supported:<type>` (GS1_128, GS1_DATAMATRIX, CODE128, QR_CODE),
`barcode_type_invalid` (missing or outside the contract list),
`packaging_level_invalid` (missing or outside the contract list),
`symbology_not_recorded_for_level:<level>` (a symbol asked for a level other than the record's
own, and for CARTON/PALLET the `carton_barcode_type` / `pallet_barcode_type` is null or absent),
`erp_level_gtin_conflict:<level>` (a CARTON/PALLET record asked for its own level, or with no level, whose
`gtin` / `barcode_type` differ from `carton_gtin` + `carton_barcode_type` / `pallet_gtin` +
`pallet_barcode_type`),
`gtin_does_not_match_barcode_type` (digit count differs from the recorded type, e.g. EAN13 or
UPC_A recorded for a GTIN-14 `carton_gtin` / `pallet_gtin`),
`gtin_missing_in_erp_projection` (the read GTIN field is null/empty: `data.gtin` by default,
also when only `carton_gtin` / `pallet_gtin` are set; `carton_gtin` / `pallet_gtin` when their
type is set; or a placement given a GTIN that was not read from the projection),
`symbology_missing` / `symbology_invalid` (raw `gs1_symbol` call without a valid symbology),
`gtin_reserved` (all zeros), `gtin_characters_invalid` (non-digit, non-ASCII, or a number instead of a string — a number
loses leading zeros), `gtin_length_invalid` (also a `carton_gtin` / `pallet_gtin` that is not
exactly 14 digits), `gtin_check_digit_invalid`,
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
- Known, not fixed (review V01 LOW-3): `Gtin` is a public dataclass, so the "projection GTIN
  only" guard is nominal (a caller can construct one).
- Fixed (review V01 LOW-5, V02 LOW-1): `erp_sync.records_of` returns the feed metadata as
  `feed_record_id` and `feed_version`, set after the ERP data. Payload keys can neither change
  the reported ids nor be hidden by them (supplier_price keeps its own `version`).
- Carton and pallet symbols need ERP 1.5.0 `carton_barcode_type` / `pallet_barcode_type`;
  1.4.x records (keys absent) still refuse them. On a record whose own `packaging_level` is
  CARTON/PALLET with that level's type and GTIN set, a non-null `data.gtin` + `barcode_type`
  must equal them or the record is refused (`erp_level_gtin_conflict:<level>`, review V03
  MEDIUM-1); with a null `data.gtin` the level fields are used alone. Other levels' fields are
  not cross-checked against `data.gtin`. `product.data.barcode` is not cross-checked against
  `product_barcode.gtin`.
- Coordinates are the dieline's `mm_unverified`; physical accuracy depends on the Design Model.
- Wrap limit is the PackLab practice value; GS1 placement guidance (which side, distance from
  edges on a pack) is not checked beyond the panel.

## Kenya GS1 membership note

GTINs must come from the owner's GS1 allocation (GS1 Kenya membership company prefix) through
ERP, which owns product master data. PackLab only reads the `product_barcode` record from the
ERP projection; it does not allocate, check prefix ownership, or register GTINs. Tests use only published
example numbers and synthetic SKUs, never real Kenya product data.
