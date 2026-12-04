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

## V02-R1: fix verification (head `fdf5d67161bf7788051be6c57b3b7c2e5a1ae6bd`)

Scope: the PR's own fix commit, `1a428ef1..fdf5d671`. `1a428ef1` merges origin/main `dffece07`,
which brings in the PL-0524 files only. #131 is still unmerged. The fix changes
`gs1_placement.py`, `erp_sync.py`, the PL-0518 doc and `test_gs1_placement.py`.

### Verdict: PASS (source, tests, docs)

The release condition is the CI quality run: Windows Python Quality run 47296414820 on
`fdf5d671` was pending when this section was written (CI NOT_VERIFIED). The coordinator
should confirm it is green before acceptance. The Signing Material Guard run 47296414821
passed.

### Evidence (my own runs, fresh detached worktree)

| Check | Result |
|---|---|
| `pytest tests/core/test_gs1_placement.py` | 60 passed |
| Every test file that touches `erp_*`/the contract, plus `test_print_fit` | 365 passed |
| `ruff check core apps server tools tests` | All checks passed |
| `ruff format --check` on the 3 changed .py files (CI line-ending setting) | already formatted |
| `mypy --no-incremental core apps server tools` | no issues in 360 source files |
| `ci_data_safety --tracked --check-workflows`, and `--check-signing-secrets` | `PACKLAB_CI_DATA_GUARD=PASS` (both) |
| `gh pr checks 133` (head `fdf5d671`) | signing-material scan pass; Python quality pending |

### Callers of `records_of`

`records_of` is shared, so I re-checked every caller. The production caller is
`gs1_placement.py:169,178`, and it now uses `feed_record_id`/`feed_version`. The test callers
are:
- `test_erp_client.py:445` and `test_erp_sync.py:101-143`: they read `code` or count rows, so
  the key rename does not affect them;
- `test_gs1_placement.py`.

No caller in core, apps, server or tools reads `record_id` or `version` from a `records_of` row.
All of these suites pass.

### Mutation probes (mine; each restored, tree clean afterwards)

Killed (8):
- R1: the level check turned off;
- R2: falling back to `carton_gtin`/`pallet_gtin` when `gtin` is null;
- R3: the `packaging_level` enum check loosened;
- R4: INNER_PACK dropped from the levels;
- R5: feed metadata placed before the payload (payload could override it);
- R6: the payload `version` hidden again;
- R9: the SKU matched against the payload `record_id`;
- R10: the product version taken from the payload.

Survived (2), both equivalent or harmless:
- **R7** (report the requested level instead of the recorded one): an equivalent mutant. A level
  that is not `None` must already equal the recorded one, or the call is refused.
- **R8** (match `product_id` against the product payload's `id` field): equivalent in practice.
  ERP feed payloads carry `id` equal to the record id. The test payloads carry no `id`, so the
  mutant is not observable.

### V02 findings

| Finding | Status |
|---|---|
| MEDIUM-1, the unit `barcode_type` applied to carton/pallet GTINs | **Closed** (option a). `data.gtin` is always used with its `barcode_type` (`gs1_placement.py:196`). `carton_gtin`/`pallet_gtin` are never read; R2 confirms a null `gtin` is refused, with no fallback. Asking for another level gives `symbology_not_recorded_for_level:<level>`. The test that accepted a 13-digit carton GTIN is gone. The doc quotes the pinned schema text and no longer cites an unrecorded ERP-lead rule. |
| LOW-1, `records_of` hides a payload `version` | **Closed.** Feed metadata is now `feed_record_id`/`feed_version`, set after the payload. A supplier_price `version` and a payload `record_id` survive, which `test_records_of_keeps_a_payload_version` pins. A payload key named `feed_*` cannot override the metadata (test at `:237-250`). |

### Is INNER_PACK with its own gtin acceptable?

Yes. ERP `ProductGS1Config` is one row per product. Its `packaging_level`, `gtin` and
`barcode_type` describe the same trade item, and the contract calls `barcode_type` the
"symbology of that GTIN". An INNER_PACK row's `gtin` and its recorded symbology are therefore
read as recorded, with nothing inferred, and the level is reported.

The contract text also calls `gtin` the "GTIN of the unit". If ERP meant "always the consumer
unit", a CARTON or INNER_PACK row with a `gtin` would be an ERP data inconsistency, not a
PackLab inference. I recommend that ERP clarifies this wording in a later 1.x release (INFO).

### INFO

- Doc `PL-0518_GS1_PLACEMENT.md` step 1 still says "`erp_sync` needed no change". That is true
  for ingesting the entity, but `records_of` did change in this PR. Optional wording fix.
- V01 LOW-3 (`Gtin` can be built by hand) is still disclosed in the doc limits.

### Limits

Synthetic projections only. CI Python quality was pending when this section was written. The ERP
repo was not consulted again for R1 (no contract change since `937b5925`).
