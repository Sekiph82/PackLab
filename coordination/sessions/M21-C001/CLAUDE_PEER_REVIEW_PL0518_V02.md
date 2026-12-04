# CLAUDE_PEER_REVIEW PL-0518 V02: contract 1.4.0 pin and symbology from product_barcode (PR #133)

- Reviewer: independent Claude Code peer reviewer (not the builder). Own findings only.
- Head reviewed: `8538ba80a955793537217de2c6975f61dea02f70` (`feat/pl-0518-contract-140`).
- Scope: only the PR's own diff `43518cd4..8538ba80`. `43518cd4` merges origin/main `c3b2892b`
  into the stacked PR #131 (`9c039bd0`), whose changes are not reviewed here. The PR's GitHub
  base is `main`, so #131 must merge first, or #133 brings #131 along.
- Changes: vendored contract renamed from 1.3.0 to 1.4.0 (RELEASE.json and schema changed, the
  33 fixtures unchanged); `erp_contract.py` pin; `erp_sync.records_of` key order;
  `gs1_placement.py` (+119); tests (`test_gs1_placement.py` +221, `test_erp_qc_evidence.py`);
  three docs.

## Verdict: CHANGES_REQUIRED (one MEDIUM)

The vendoring, the pin, the `product_barcode` lookup, the refusals, the `records_of` fix and the
tests are correct. The one blocking item is the CARTON/PALLET reading of `barcode_type`
(MEDIUM-1).

## Evidence (my own runs; fresh detached worktree at the head)

| Check | Result |
|---|---|
| ERP repo read with `git ls-tree`/`git show` only (not fetched or modified): blobs of `937b5925:contracts/` vs `HEAD:contracts/erp/povu-ecosystem-1.4.0/` | All 35 vendored blobs identical. The only ERP file not vendored is `release.py`, the same as in the 1.3.0 pin (35 files there too). |
| Release hash recomputed with ERP `release.py`'s algorithm (from `git show`), over the git blobs and over the checkout | both `867fd5833a9ec1d95014134ac3567fe19e3086394fcbd98617c55c0d3daf90b6`, equal to `RELEASE.json` and `erp_contract.CONTRACT_CONTENT_SHA256` |
| Schema diff, 1.3.0 to 1.4.0 | one change: `product_barcode` added to the `entity` enum, plus its description. Additive. |
| `pytest tests/core/test_gs1_placement.py` | 57 passed |
| `pytest` of every test file that touches `erp_*`/the contract, plus `test_print_fit` (server and studio included) | 362 passed |
| `ruff check core apps server tools tests` | All checks passed |
| `ruff format --check` on the 5 changed .py files (CI line-ending setting) | already formatted |
| `mypy --no-incremental core apps server tools` | no issues in 360 source files |
| `tools.ci.ci_data_safety --tracked --check-workflows`, and `--check-signing-secrets` | `PACKLAB_CI_DATA_GUARD=PASS` (both) |
| `gh pr checks 133` | signing-material scan pass; **Locked Python quality pending** (run 47294784812, NOT_VERIFIED) |
| Leftover 1.3.0 references | only the intended `previous` assertion in `test_erp_qc_evidence.py:93-94` |

## Mutation probes (mine; each restored with `git checkout`, tree clean afterwards)

All 12 were killed:

| # | Mutation | Result |
|---|---|---|
| V1 | `is_active is True` relaxed to `is not None` | killed |
| V2 | tombstoned `product_barcode` records used (`active_only=False`) | killed |
| V3 | `product_id` match removed | killed |
| V4 | ambiguity check removed (first record taken) | killed |
| V5 | CARTON mapped to `gtin` | killed |
| V6 | PALLET mapped to `carton_gtin` | killed |
| V7 | length consistency check removed | killed |
| V8 | GS1_128 mapped to ITF-14 | killed |
| V9 | UPC_A mapped to EAN-13 | killed |
| V10 | `records_of` key order reverted (the LOW-5 regression) | killed |
| V11 | INNER_PACK falls back to `gtin` | killed |
| V12 | raw `gs1_symbol` infers the symbology from the length | killed |

## Findings

### MEDIUM-1: the unit `barcode_type` is applied to carton and pallet GTINs without contract support

Where: `core/src/packlab_core/gs1_placement.py:59,186-191`, doc
`docs/implementation/PL-0518_GS1_PLACEMENT.md:117-121`, tests
`tests/core/test_gs1_placement.py:175-207`.

The pinned 1.4.0 schema text says:
- `data.gtin` is the "GS1 GTIN of the unit";
- `data.barcode_type` is the "symbology of **that** GTIN";
- `data.carton_gtin` and `data.pallet_gtin` are "GTIN-14, may be null", with no symbology of
  their own.

The ERP data supports the same reading:
- ERP `ProductGS1Config` (`backend/app/models/gs1.py:97-121` at `937b5925`) is one row per
  product. `gtin`, `barcode_type` and `packaging_level` describe that row's own trade item;
  `carton_gtin` and `pallet_gtin` are extra columns.
- ERP's own 1.4.0 feed test (`backend/tests/test_m57_change_feed.py:231-270`) records
  `barcode_type=UPC_A` and `packaging_level=UNIT` together with a GTIN-14 `carton_gtin`. So
  `barcode_type` is not the carton's symbology.

The PR reads it differently. `packaging_level` is used to choose which GTIN field is read, and
the unit `barcode_type` is then applied to the carton or pallet GTIN. That is an inference, the
thing 1.4.0 was made to remove. The doc calls it "ERP lead rule for this task", but no message,
commit or contract text recording that rule exists in either repo.

Concrete consequences:
- The test at `test_gs1_placement.py:199-204` **pins as a success** a CARTON record with a
  **13-digit** `carton_gtin`, drawn as EAN-13. This breaks the contract's "carton_gtin …
  GTIN-14".
- For a CARTON-level row whose own item GTIN is `data.gtin` (the ERP model's natural reading),
  PackLab ignores `data.gtin` and prints `carton_gtin` instead. That is a different number if
  both are set; if `carton_gtin` is null, PackLab refuses.

Required, either of:
- (a) Use only `data.gtin` with `barcode_type`. Refuse a record that asks for carton or pallet
  GTINs, with a code such as `symbology_not_recorded_for_level`, until ERP records a symbology
  per level (a 1.x additive field).
- (b) Commit the ERP lead's written rule (message or commit reference) and cite it in the doc.
  At minimum, require exactly 14 digits for `carton_gtin`/`pallet_gtin`, and replace the
  13-digit carton success test with a refusal test.

### LOW-1: `records_of` now hides a data field named `version`

Where: `core/src/packlab_core/erp_sync.py:214`. The fix (projection key and version win) is
correct for LOW-5. I checked the callers: the only production caller is `gs1_placement`; the
others are tests that read `code`, and all pass. But the contract's `supplier_price` payload has
its own required `version` (the price revision). Through `records_of` that value is now replaced
by the feed record version. Nothing reads it today. Document this in the `records_of` docstring,
or expose the feed metadata under keys that cannot collide, before a supplier-price consumer
uses `records_of`.

### INFO

- The `product_id`/`is_active` filter, the single-record rule and the refusal of
  `INNER_PACK`, GS1_128, GS1_DATAMATRIX, CODE128 and QR_CODE are correct and pinned by tests.
  The length is used only as a consistency check (V7 and V12 killed).
- `product.data.barcode` is no longer read and is not cross-checked against
  `product_barcode.gtin`. The doc says so.
- If ERP ever stores a UPC-A GTIN zero-padded to 13 or 14 digits, it is refused as
  `gtin_does_not_match_barcode_type`, not re-typed. That fails safe. ERP's own test uses the
  12-digit form.
- V01 LOW-3 (the hand-buildable `Gtin`) is still disclosed in the doc limits. V01 LOW-5 is
  fixed (V10 killed).

## Limits

- Synthetic projections only. No live ERP feed was exercised against this head.
- CI Python quality was pending when this record was written.
- The ERP repo was read at `937b5925` only.
