# CLAUDE_PEER_REVIEW PL-0518 V01: GS1 code placement and check (PR #130)

- Reviewer: independent Claude Code peer reviewer (not the builder). Own findings only; builder
  claims are listed separately and were re-checked, not adopted.
- Head reviewed: `5d29d48f3b2975b380f40c7b4585eeb320b86989` (branch `feat/pl-0518-gs1-placement`),
  base `ebaca2a1`. Diff: `core/src/packlab_core/gs1_placement.py` (+436),
  `tests/core/test_gs1_placement.py` (+245), `docs/implementation/PL-0518_GS1_PLACEMENT.md` (+94).
  No change to `print_fit.py`, `erp_sync.py`, `TASKS.md`.

## Verdict: CHANGES_REQUIRED

The encoder, GS1 values, refusals and the PL-0519 interaction are correct, and I found no false
PASS. Two MEDIUM items block acceptance. (1) The tests do not pin most of the encoding tables:
the ITF-14 encoding, the EAN-8 halves, several L/G codes and the parity rows can be broken with
all 24 tests still passing. (2) The doc cites an ERP "contract 1.3.0" for `product.data.barcode`,
and nothing in the repo records that contract. Both are cheap to fix.

## Evidence (my own runs, detached worktree at the head SHA, venv python, offscreen, no cacheprovider)

| Command | Result |
|---|---|
| `pytest tests/core/test_gs1_placement.py` | 24 passed |
| `pytest tests/core/test_gs1_placement.py tests/core/test_print_fit.py tests/core/test_erp_sync.py` | 46 passed |
| `ruff check core apps server tools tests` | All checks passed |
| `ruff format --check --config "format.line-ending = 'auto'"` (2 new .py files, as CI does) | already formatted |
| `mypy --no-incremental core apps server tools` | no issues in 357 source files |
| Independent encoder (own L-code width table, G = reversed complement, R = complement, parity A/B table, 2-of-5 weights 1-2-4-7-0 for ITF) | identical patterns for EAN-13 4006381333931, 5901234123457; UPC-A 036000291452, 012345678905; EAN-8 96385074, 55123457; ITF-14 15400141288763, 00012345600012, 10614141000415. Module counts: EAN-13 95, UPC-A 95, EAN-8 67, ITF-14 120.5 (= 48 + 29 x 2.5, 77 elements) |
| Random cross-check (seed 518): 3,000 each of GTIN-13/12/8/14 against my encoder, plus 2,000 check digits against an independent implementation | 0 mismatches |
| Geometry probe | EAN-13 at 100 %: picket fence bar box in the dieline (-80, 10)-(-48.65, 32.85), the panel origin of -100 is applied; ladder box 22.85 x 31.35; ITF-14 ladder box including the frame 36.58 x 76.204, equal to `overall_mm` with the axes swapped; NaN/inf position refused (`print_fit_element_invalid`); report `coordinate_unit` = `mm_unverified` |
| PR CI at review time | Signing Material Guard success; Windows Python Quality run 47284526028 still in progress (NOT_VERIFIED here) |

## Mutation probes (mine; each restored with `git checkout`, tree clean afterwards)

| Mutation | Result |
|---|---|
| EAN-8 quiet zones 7X -> 6X | killed |
| UPC-A quiet zones 9X -> 7X | killed |
| per-side quiet-zone `before` comparison inverted | killed |
| `records_of(..., active_only=False)` (inactive record used) | killed |
| picket-fence quiet-zone projection disabled (`project = False`) | **survived** |
| ladder quiet zone measured on x instead of y | **survived** |
| ITF-14 stop pattern `w n n` -> `n w n` | **survived** |
| ITF-14 digit-7 pattern changed | **survived** |
| `_L[7]` changed (duplicates digit 8) | **survived** |
| EAN-8 left/right halves swapped | **survived** |
| EAN-13 parity row for leading digit 9 changed | **survived** |

## Findings

### MEDIUM-1: most of the encoding tables are not pinned by the tests
`tests/core/test_gs1_placement.py:96-103,118-135`. Only one EAN-13 reference pattern
(4006381333931) is pinned. UPC-A is compared only with the module's own EAN-13 output
(line 129, self-referential). EAN-8 and ITF-14 are checked only for element count and size.
Any of these errors would print a symbol that scans as the wrong GTIN or does not scan, and all
24 tests would still pass: the ITF-14 start/stop or digit table, the EAN-8 halves, the L/G codes
other than those used by 4006381333931, and the parity rows other than the one for 4. The code
is currently correct (0 mismatches above), so this is a regression-protection gap, not a
defect. The builder's "5 mutations killed" does not cover the encoder.
Required: independent reference vectors (an EAN-8 and a UPC-A module string, an ITF-14
narrow/wide element sequence), plus one test where every digit appears in the L, G and R sets
and all ten parity rows are used.

### MEDIUM-2: the ERP field source is cited but not recorded
`docs/implementation/PL-0518_GS1_PLACEMENT.md:10` says `data.barcode` comes from "(ERP lead,
contract 1.3.0)". There is no contract 1.3.0, `product` entity or `barcode` field anywhere in
the repo at this head or on `feat/pl-0520-0521-contract-130`; `erp_contract.py` has no product
schema. The POVU audit (`docs/audits/POVU_590_PACKLAB_MATRIX.csv` row 091) names ERP
`ProductGS1Config (gtin, barcode_type, packaging_level, carton_gtin)` as a separate GS1 source
from `Product.barcode`. The PL-0518 line asks for "GTIN **and symbol data** from the ERP
projection", but the symbology is taken from the GTIN length (a documented PackLab choice) and
ERP `barcode_type`/`packaging_level` are not read.
Required: either record the ERP lead's contract message (path or ID) that defines
`product.data.barcode`, or reword the doc as an assumption pending the ERP contract. State
explicitly that ERP symbol data (`barcode_type`) is not consumed yet.

### LOW-1: two GS1 quiet-zone checks are not covered by the tests
`gs1_placement.py:339,349`. The projection mutation and the ladder-axis mutation survive.
Neither can cause a false overall PASS, because PL-0519 still requires 11X, projected, on all
four sides. The `gs1_quiet_zone_*` rows of the report could still be wrong without any test
failing. Add one wrap test where the lay-flat gap passes and the projected gap fails, and one
ladder test where only the y gap is short.

### LOW-2: the ITF-14 wrap arc leaves out the bearer frame
`gs1_placement.py:360`. For picket fence the arc uses `width_with_quiet_zones_mm` (142.75 mm at
100 %, not 152.4 mm). Probe: R 400 mm, magnification 0.5, measured 10.224 deg against 10.9 deg
with the frame included. Use `overall_mm[0]` for ITF-14.

### LOW-3: the "only a projection GTIN" guarantee is nominal
`gs1_placement.py:98-103,316-317` and doc `:12-13`. `Gtin` is a public, freely constructible
dataclass: `Gtin("4006381333931", "typed", 0)` passes the `isinstance` guard. `gs1_symbol()`
also accepts a plain string. Soften the doc, or make the provenance unforgeable, for example
with a private construction token.

### LOW-4: all-zero GTINs are accepted
`gs1_placement.py:116-125`. `0000000000000` and `00000000` pass the check digit. GS1 does not
allocate them. Refuse them, for example with a `gtin_reserved` code.

### LOW-5: the provenance can be overwritten by ERP data keys
`gs1_placement.py:138` relies on `erp_sync.records_of` (`erp_sync.py:214`), which merges
`**value["data"]` after `record_id`/`version`. A product whose data carries `record_id` or
`version` keys changes the reported `erp_product_record_id`/`erp_product_version` (probe:
`spoof`, 99). The cause is pre-existing in `erp_sync`. PL-0518 should take the ID and version from
the projection key/value, not the merged dict.

### LOW-6: a PASS does not reserve space for HRI or the guard-bar extension
The element is the bar area only (22.85 mm high at 100 %). The doc limits (`:81-82`) say HRI and
extended guards are not drawn, but they do not say that the safe-margin and overlap PASS leaves
no room for them. State this in the doc, or add an optional HRI allowance.

### INFO
- Private helpers `_edge_gaps`, `_gaps`, `_project` are imported from `print_fit`. They are in
  the same package and unchanged, and a rename would fail loudly at import, not silently.
  Acceptable. Better: give them public names in `print_fit`.
- PL-0519 strictness is described honestly (doc `:32-35,41-43`). The combined `passed`
  (`gs1_placement.py:253`) requires both. A ladder symbol is checked by PL-0519 as if it were a
  picket fence: the bar height as the wrap arc, the X foreshortened by `cos(H/2R)`, and 11X on
  all sides. That is stricter, and I found no false PASS.
- The SVG fragment uses raw dieline coordinates with no y flip, the same as
  `label_dieline_svg.py:162-165`. "Lower-left" and "counter-clockwise" therefore hold in the y-up
  panel frame and appear vertically flipped in an SVG viewer. Bars are symmetric along their
  length and no HRI is drawn, so the symbol is unaffected. The fragment has no
  `data-coordinate-unit`; `as_dict()` carries `mm_unverified` through `print_fit`.
- GS1 values, checked from my own knowledge of the GS1 General Specifications (the current
  edition was not consulted offline):
  - EAN/UPC: X 0.330 mm, range 0.264-0.660 (80-200 %), general retail POS. Correct.
  - EAN-13 quiet zones 11X/7X, UPC-A 9X/9X, EAN-8 7X/7X. Correct.
  - Bar heights 22.85 mm (EAN-13 and UPC-A) and 18.23 mm (EAN-8). Correct.
  - ITF-14: X 0.495-1.016 mm, minimum height 31.75 mm, quiet zones 10X, wide:narrow 2.25-3.0
    (2.5 is labelled a PackLab choice). Correct.
  - The 4.83 mm bearer, scaled with X, is labelled a PackLab choice (`:83`, doc `:75`). GS1
    requires a full bearer frame only for plate printing and otherwise allows horizontal
    bearers; the module always draws a full frame, which is conservative.
  - Not modelled: EAN/UPC symbols that are also scanned in general distribution (Symbol
    Specification Table 3: larger X and 31.75 mm height). The doc does say general retail POS.

## Limits

- Geometry only. No print, scan or ISO/IEC 15416 grading. No real ERP feed, GS1 Kenya allocation
  or real product data was used; all GTINs were public example or random numbers.
- The GS1 values were checked from my knowledge, not against the current published edition.
- The CI quality run had not finished when this review was written.
- No Studio entry exists. The task scope says core and CLI only.

## V01-R1: fix verification (head `d6b8f727dca30a78287a6267adba57f38c191955`)

I checked the diff `5d29d48f..d6b8f727` myself, in a fresh detached worktree. Beyond my V01
record, it changes `gs1_placement.py` (+8/-4), the doc (+22/-9) and the tests (+106).

### Verdict: PASS (source, tests, docs)

The release condition is the CI quality run: Windows Python Quality run 47287732961 on
`d6b8f727` was still pending when this section was written (CI NOT_VERIFIED). The coordinator
should confirm it is green before marking PL-0518 accepted. The Signing Material Guard run
47287732994 passed.

### Evidence (my own runs)

| Command | Result |
|---|---|
| `pytest tests/core/test_gs1_placement.py` | 31 passed |
| `pytest test_gs1_placement.py test_print_fit.py test_erp_sync.py` | 53 passed |
| `ruff check core apps server tools tests` | All checks passed |
| `ruff format --check` (CI line-ending setting, 2 files) | already formatted |
| `mypy --no-incremental core apps server tools` | no issues in 357 source files |
| `python -m tools.ci.ci_data_safety --repository . --tracked --check-workflows`, and with `--check-signing-secrets` | `PACKLAB_CI_DATA_GUARD=PASS` (both) |
| `gh pr checks 130` (head `d6b8f727`) | signing-material scan pass; Python Quality pending |
| New test reference tables `REF_L`/`REF_G`/`REF_R` and both ITF-14 narrow/wide strings, compared with my own encoder (L built from the ISO element-width table, 2-of-5 from weights 1-2-4-7-0) | all equal. The test tables are independent of the module, not copied from it. |

### Mutation probes (re-run, each restored; tree clean afterwards)

- **My original 11 V01 probes: all killed now.** Earlier the M4, M5, M7, M8, M9, M10 and M11
  probes survived; they no longer do.
- **Three new probes, all killed:**
  - going back to the old wrap arc (without the bearer frame);
  - removing the `gtin_reserved` refusal;
  - swapping the arc axes.
- **Single-character sweep, done in process:** I replaced each table with a mutant and re-ran
  the three reference-pattern tests. 0 survivors:
  - `_L`: 70 mutants
  - `_G`: 70 mutants
  - `_R`: 70 mutants
  - `_EAN13_PARITY`: 60 mutants
  - `_ITF`: 50 mutants

### Status of the V01 findings

| Finding | Status |
|---|---|
| MEDIUM-1 encoding tables not pinned | **Closed.** 13 GTIN-13s with leading digits 0-9 are tested; the test asserts that every L/G/R code is used. Hard-coded reference patterns for UPC-A and EAN-8; ITF-14 sequences for 15400141288763 and 09590000000007 (all ten digits). |
| MEDIUM-2 ERP contract citation | **Closed.** "Contract 1.3.0" is removed. The doc and docstring now say `data.barcode` is an assumption pending the ERP `ProductGS1Config` contract (row 091), and that `barcode_type`/`packaging_level` are not read. |
| LOW-1 GS1 quiet-zone checks not tested | **Closed.** One test covers the projected picket-fence gap: 2.4 mm lay-flat is seen as 2.264 mm, below 7X, so the check fails on the `projected_front_mm` basis. Another covers ladder quiet zones along panel y. |
| LOW-2 ITF-14 arc without the bearer frame | **Closed.** `gs1_placement.py:364` now uses `overall_mm[1 if ladder else 0]` (76.204 mm, 10.9 deg in the test). |
| LOW-3 nominal `Gtin` guard | **Open, disclosed** in the doc Limits. Acceptable for LOW. |
| LOW-4 all-zero GTIN | **Closed.** `gtin_reserved` at `gs1_placement.py:125-126`; tested for 13 and 8 digits. |
| LOW-5 provenance overwritten by data keys | **Open, disclosed** in the doc Limits. The cause is pre-existing in `erp_sync`. Acceptable for LOW; a follow-up belongs to `erp_sync`. |
| LOW-6 no space reserved for HRI/guards | **Closed** with a doc note in Limits. |

### New observations: none blocking

- The ladder arc now also includes the ITF-14 bearer bars (`overall_mm[1]` = bar height +
  2 x bearer). This is consistent and conservative.
- The `gtin_reserved` check runs before the check-digit check, so an all-zero value gets the
  more specific code. Correct.

### Limits

Same as V01. Additionally, CI Python Quality was not complete at this head when this section
was written.
