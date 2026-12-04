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

## V03-R1: fix verification (head `9efb03501c63262344ae8e87f668ebe227ba1ae6`)

Scope: the one fix commit `8adb2651..9efb0350`, which changes `gs1_placement.py` (+8), the
PL-0518 doc and `test_gs1_placement.py`.

### Verdict: PASS (source, tests, docs)

The release condition is the CI quality run: Locked Python quality run 47308160173 on
`9efb0350` was pending when this section was written (CI NOT_VERIFIED). The coordinator should
confirm it is green before acceptance. The signing-material scan run 47308160271 passed.

### Evidence (my own runs, fresh detached worktree, absolute `--basetemp`)

| Check | Result |
|---|---|
| `pytest tests/core/test_gs1_placement.py` | 87 passed |
| Every test file that touches `erp_*`/the contract (server and studio included), plus `test_print_fit` | 392 passed |
| `ruff check core apps server tools tests` | All checks passed |
| `ruff format --check` on the 2 changed .py files (CI line-ending setting) | already formatted |
| `mypy --no-incremental core apps server tools` | no issues in 360 source files |
| `ci_data_safety --tracked --check-workflows`, and `--check-signing-secrets` | `PACKLAB_CI_DATA_GUARD=PASS` (both) |
| `gh pr checks 135` (head `9efb0350`) | signing-material scan pass; Python quality pending |

### Mutation probes (mine; each restored, tree clean afterwards)

Killed (5):
- X1: the check applied to any record level;
- X4: only the GTINs compared;
- X5: only the types compared;
- X6: the `raise` removed;
- X7: the whole check turned off.

Survived (2):
- **X2** (drop the `own[0] is not None` guard): a CARTON/PALLET record with a null `data.gtin`
  and set level fields would be refused as a conflict. The doc (Limits) promises that "with a
  null `data.gtin` the level fields are used alone", but no test pins that. See LOW-1.
- **X3** (drop the `record.get(gtin_field) is not None` guard): a null level GTIN would give
  `erp_level_gtin_conflict` instead of `gtin_missing_in_erp_projection`. It is refused either
  way, only the code differs. Harmless.

### V03 MEDIUM-1: closed

`gs1_placement.py:201-208` refuses, with `erp_level_gtin_conflict:<level>`, a CARTON/PALLET
record asked for its own level when its non-null `gtin` + `barcode_type` differ from the
level's GTIN + type. The earlier test that pinned the conflict as a success is now
`test_contract_1_5_own_level_conflict_is_refused`. It covers both levels, and both "GTINs
differ" and "types differ". The agreeing case succeeds (`..._agreeing_values_succeed`, both
levels). The doc's step 1 wording about `erp_sync` is fixed, and the refusal code and Limits are
updated.

### New findings (LOW, not blocking)

- **LOW-1: the null-`data.gtin` path is not tested.** Add one test: a CARTON (or PALLET) record
  with `gtin=None` and the level GTIN and type set, asked for its own level, succeeds from
  `carton_gtin` (resp. `pallet_gtin`). This pins the documented behaviour and kills X2.
- **LOW-2: the default call does not cross-check.** With `level=None` on a CARTON/PALLET record,
  the module returns `data.gtin` + `barcode_type`, reported as that level, without comparing
  them with the level fields. The check runs only when the level is passed explicitly. The same
  ERP contradiction therefore passes silently through the default API and CLI call (no
  `--level`). The value printed is still the record's own recorded GTIN with its own recorded
  symbology, so nothing is inferred, which is why this is LOW. For consistency, consider running
  the same conflict check when `level is None` and the record's own level is CARTON/PALLET with
  the level type set.

### Limits

Synthetic projections only. CI Python quality was pending when this section was written. The
ERP repo was not re-read; the contract is unchanged since `56b9aba2`.

## V03-R2 (PR #136)

Reviewer: Claude Code independent peer reviewer (did not write PR #136).
Reviewed: branch `fix/pl-0518-default-level-conflict` at `e909285e`, base `75c1f05d`
(`main`). Files: `core/src/packlab_core/gs1_placement.py`, `tests/core/test_gs1_placement.py`,
`docs/implementation/PL-0518_GS1_PLACEMENT.md`.

**Verdict: PASS** (CLAUDE_PEER_AUDITED_PASS for the V03-R1 LOW-1/LOW-2 follow-up).

### Commands and results

Separate worktree from `origin/fix/pl-0518-default-level-conflict`, project venv,
`PYTHONPATH=".;core/src;server/src;apps/windows-studio/src"`, `QT_QPA_PLATFORM=offscreen`,
`-p no:cacheprovider`, absolute `--basetemp` under `.claude/scratch/`.

- `pytest tests/core/test_gs1_placement.py`: 91 passed.
- `pytest tests/core/test_gs1_placement.py tests/core/test_erp_qc_evidence.py`: 125 passed.
- `ruff check` on the two Python files: all checks passed.
- `git show HEAD:<path> | ruff format --check --stdin-filename <path> -` on both: already
  formatted (committed blobs, avoids worktree CRLF).
- `mypy core/src/packlab_core/gs1_placement.py`: no issues.
- `gtin_from_projection` has one non-test caller, the module CLI (`--level` default `None`).

### Base vs head behaviour probe

Both versions were called on the same synthetic records, with `level=None` and `level="CARTON"`.
All `level="CARTON"` results are identical. Results with `level=None`:

| record | base `75c1f05d` | head `e909285e` |
|---|---|---|
| UNIT, no level fields | UNIT, `data.gtin` | same |
| UNIT with carton fields set | UNIT, `data.gtin` | same |
| CARTON, `carton_barcode_type` null / absent (1.4.x) | CARTON, `data.gtin` | same |
| PALLET record with carton fields set | PALLET, `data.gtin` | same |
| CARTON, own == level fields | CARTON, source `data.gtin` | CARTON, same value, source `data.carton_gtin` |
| CARTON, own GTIN != `carton_gtin` | returned own GTIN silently | `erp_level_gtin_conflict:CARTON` |
| CARTON, own `gtin`/type null, level fields set | `barcode_type_invalid` | CARTON from `carton_gtin` |
| CARTON, `carton_barcode_type` set, `carton_gtin` null | CARTON, `data.gtin` | `gtin_missing_in_erp_projection` |

Every head result with `level=None` now equals the head (and base) result for the explicit own
level. UNIT and 1.4.x (level type null/absent) paths are unchanged. So the default call is now
exactly "ask for the record's own level", as the doc states.

### Mutation probes (each reverted after the run)

- M1 `asked = level` (the pre-PR default): 4 failed, both new tests x both levels.
- M2 `asked == recorded` replaced by `True`: 15 failed (existing cross-level tests + CLI).
- M3 `asked == recorded` replaced by `level == recorded`: 2 failed
  (`test_contract_1_5_default_call_checks_own_level[CARTON|PALLET]`).
- M4 drop the `own[0] is not None` guard (V03-R1 survivor X2): 2 failed
  (`test_contract_1_5_null_own_gtin_uses_level_fields[CARTON|PALLET]`).

LOW-1 and LOW-2 are closed. Both new tests are non-tautological: they fail on the pre-PR code.

### Findings

- **LOW-1 (new, not blocking): one default-path change has no test.** A CARTON/PALLET record
  whose `carton_barcode_type`/`pallet_barcode_type` is set but whose `carton_gtin`/`pallet_gtin`
  is null used to return `data.gtin` on a call without a level. It is now refused with
  `gtin_missing_in_erp_projection`, the same as the explicit own-level call. This fails closed on
  inconsistent ERP data and the doc's "treated as asking for the record's own level" sentence
  covers it, but no test pins it.
- **INFO-1: provenance shift.** When the own and level fields agree, a default call now reports
  `gtin_source`/`barcode_type_source` as `data.carton_gtin`/`data.carton_barcode_type` (pallet
  likewise) instead of `data.gtin`/`data.barcode_type`. The value is identical and the source is
  still the real ERP field that was read. This is consistent with the explicit call.
- **INFO-2: the `gtin_from_projection` docstring** still describes only the explicit `level`
  case. It does not state that `level=None` means the record's own level. The implementation doc
  does state it.

### Limits

Synthetic projections only. GitHub Actions results for `e909285e` were not inspected in this
review. The ERP contract repo was not re-read.
