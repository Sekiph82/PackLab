# CLAUDE_PEER_REVIEW PL-0518 V03: contract 1.5.0, carton/pallet symbols (PR #135)

- Reviewer: independent Claude Code peer reviewer (not the builder). Own findings only.
- Head reviewed: `4c2da0c0b904a3ace37080d14073e8d8beeb5fb4` (`feat/pl-0518-contract-150`).
  Base: origin/main `ad91bd94`. Diff `ad91bd94..4c2da0c0`, one commit.
- Changes: the vendored contract renamed from 1.4.0 to 1.5.0 (RELEASE.json and schema changed,
  fixtures unchanged), the `erp_contract.py` pin, `gs1_placement.py`, tests and docs.

## Verdict: CHANGES_REQUIRED (one MEDIUM)

The pin, the vendoring, the carton/pallet lookup, the GTIN-14 rule and the refusals are
correct. My answer to the coordinator's residual-risk question is yes: when the record's own
level is the requested level and `data.gtin` and the level GTIN disagree, the module should
refuse. Today it silently picks one value, and a test pins that as a success (MEDIUM-1).

## Evidence (my own runs; fresh detached worktree)

| Check | Result |
|---|---|
| ERP repo read with `git ls-tree`/`git show` only. Blobs of `56b9aba2:contracts/` vs `HEAD:contracts/erp/povu-ecosystem-1.5.0/` | All 35 vendored blobs identical. Only `release.py` is not vendored, the same as for every earlier pin. |
| Release hash recomputed with ERP `release.py`'s algorithm, over git blobs and over the checkout | both `d2995bc87a01092ae4203f42147627faf3407edc8686353c25e01c25361d2a11`, equal to `RELEASE.json` and `CONTRACT_CONTENT_SHA256` |
| Schema diff, 1.4.0 to 1.5.0 | only the `entity` description gains the sentence "1.5.0: data.carton_barcode_type and data.pallet_barcode_type (same values as barcode_type; null or absent = not set in the ERP, so no carton/pallet barcode may be derived)". Additive. |
| ERP `56b9aba2` own feed test | sets `carton_barcode_type=ITF14` for a GTIN-14 `carton_gtin`, then `pallet_barcode_type=GS1_128` through the API; both appear in the feed. This matches PackLab's reading of the fields. |
| `pytest tests/core/test_gs1_placement.py` | 84 passed |
| Every test file that touches `erp_*`/the contract, plus `test_print_fit` | 389 passed |
| `ruff check core apps server tools tests` | All checks passed |
| `ruff format --check` on the 4 changed .py files (CI line-ending setting) | already formatted |
| `mypy --no-incremental core apps server tools` | no issues in 360 source files |
| `ci_data_safety --tracked --check-workflows`, and `--check-signing-secrets` | `PACKLAB_CI_DATA_GUARD=PASS` (both) |
| `gh pr checks 135` | signing-material scan pass; **Locked Python quality pending** (run 47306906094, NOT_VERIFIED) |
| Leftover `povu-ecosystem-1.4.0` references in .py files | none |

## Mutation probes (mine; each restored, tree clean afterwards)

Killed (9):
- W1: a null `*_barcode_type` opens the carton/pallet path;
- W2: the GTIN-14 length rule removed;
- W3: the carton read with the unit `barcode_type`;
- W4: the pallet reading `carton_gtin`;
- W5: the record's level reported instead of the requested level;
- W6: the length consistency check removed;
- W7: the type source always reported as `barcode_type`;
- W8: other levels opened;
- W9: the level enum check removed.

Survived (1), harmless:
- **W10** (`is not None` changed to truthy): an empty-string type gives
  `symbology_not_recorded_for_level` instead of `barcode_type_invalid`. It is refused either way.

## Judgements requested by the coordinator

- **EAN13/UPC_A on a 14-digit carton/pallet GTIN is refused: correct.** The schema says
  `carton_gtin`/`pallet_gtin` are "GTIN-14" and that the types use "the same values as
  barcode_type". It does not say how a GTIN-14 maps onto a 13- or 12-digit symbol. EAN-13 and
  UPC-A encode 13 and 12 digits. Printing a `0`-indicator GTIN-14 as EAN-13 would mean dropping
  digits, a transformation ERP did not record. Refusing (`gtin_does_not_match_barcode_type`) is
  the right fail-closed choice. If ERP ever wants that mapping, it needs a contract rule.
- **`packaging_level` is now validated before `barcode_type`: acceptable.** A record with a
  malformed level is refused for every request, including carton/pallet requests. This is
  conservative.
- **A bad unit `barcode_type` no longer blocks a carton request: acceptable.** The schema ties
  each type to its own GTIN. A legitimate unit `QR_CODE` must not stop an ITF-14 carton (tested).
  The side effect: a malformed, off-enum unit type no longer refuses a carton request (INFO).
  The fields are independent, and the carton type and GTIN are still fully validated.
- **Null or absent carton/pallet type is still refused** (W1 killed). This matches "null or
  absent = not set in the ERP, so no carton/pallet barcode may be derived".

## Findings

### MEDIUM-1: a CARTON/PALLET-level record silently prefers `carton_gtin`/`pallet_gtin` over a different `data.gtin`

Where: `gs1_placement.py:196-200`, the test pinning it at
`tests/core/test_gs1_placement.py:309-318`, and the doc limits in `PL-0518_GS1_PLACEMENT.md`.

For a record with `packaging_level` CARTON, the schema makes both of these describe a carton:
- `data.gtin` with `barcode_type`: the record's own trade item;
- `carton_gtin` with `carton_barcode_type`.

When both are set and they differ, the ERP data contradicts itself. The PR prints
`carton_gtin` without a cross-check or a warning. The test
`test_contract_1_5_type_on_a_carton_record_reads_carton_gtin` uses exactly this conflict:
`gtin=09590000000007` and `carton_gtin=15400141288763` on a CARTON record, and it asserts
success. Picking one of two conflicting ERP values is the kind of inference the PL-0518 series
removed elsewhere, and a wrong carton GTIN goes straight to print.

Required:
- When `level == record["packaging_level"]` and the level's type is set, and `data.gtin` is
  non-null, refuse if `data.gtin != carton_gtin` (resp. `pallet_gtin`) or if `barcode_type`
  differs from the level type. Use a stable code such as `erp_level_gtin_conflict:<level>`.
- When they agree, either path gives the same result.
- Turn the conflicting test into a refusal test, add an agreeing-values success case, and
  update the doc limits.

### INFO

- The step 1 doc text "`erp_sync` needed no change" is still there (`records_of` changed in
  #133). Optional wording.
- `gtin_length_invalid` for a non-14-digit carton/pallet GTIN is checked before the symbology
  consistency check. That gives the clearer code. Correct.
- V01 LOW-3 (`Gtin` can be built by hand) is still disclosed.

## Limits

Synthetic projections only. The ERP repo was read at `56b9aba2` only, and not fetched or
modified. CI Python quality was pending when this record was written.
