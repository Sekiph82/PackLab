# CLAUDE_PEER_REVIEW PL-0507 ERP contract v1 pin (contract part) - V02

Reviewer: Claude Code independent reviewer subagent (not the builder). Date: 2026-11-30.
Scope: PR #78, branch feat/pl-0507-erp-contract-v1, head ce85335327280b0f30af46c9837cfe6c4df0fa64 (fix commit on top of
83ab5a89 reviewed in V01). Diff reviewed: git diff 83ab5a89 ce853353 (erp_contract.py, test_erp_contract.py, conflict doc,
V01 review record).

## Verdict: PASS_WITH_FINDINGS

All V01 blocking findings (1-4) are fixed and covered by tests; the remaining items are LOW/INFO. PL-0507 stays [ ]
(crosswalk consumption from the live feed, ERP gate E3 auth), which the doc now states.

## Evidence produced by this reviewer

- pytest tests/core/test_erp_contract.py: 37 passed. ruff check: pass. ruff format --check on the committed blobs of
  both files: pass. mypy core/src/packlab_core/erp_contract.py: no issues.
- release_hash of the vendored v1 tree after the sort change still = 9ad4385e56a0bfb5c493df0d4faa6b1be1aa299f1abe89e66662ebd54942dad6
  (pin unchanged, vendored tree unchanged in the fix commit).
- No other caller of erp_contract.command / load_snapshot in core/ or apps/, so the signature changes break nothing.
- PR #78 checks for ce853353 at review time: only "Scan tracked repository for signing material" SUCCESS is listed;
  "Locked Python quality" is not reported for this head -> NOT_VERIFIED.

## V01 finding re-verification

1. FIXED. spec_digest hashes exactly SPEC_DIGEST_FIELDS = (packaging_item, source, family, dimensions), the scope ERP
   asserts in backend/tests/test_m57_contract_v1.py; test_spec_digest_reproduces_the_erp_golden_fixture reproduces
   7d623412...dd205 from the vendored fixture (a real external test vector, not tautological). packaging_spec_release
   binds the approval with it; the existing test still shows a family change breaks the binding. Doc conflict 1 is
   rewritten correctly: company_id, supplier, nominal_volume, empty_weight and artifacts are not bound by the
   approval; the ask to ERP is right, and the earlier false claim is openly corrected.
2. FIXED. command_id = normalised caller intent UUID, idempotency_key = "packlab-" + intent (44 chars, inside 16..128).
   Retry with the same intent reuses key and id; distinct intents with an equal payload differ (tested); non-UUID
   intents (string, int, None) are refused. A changed payload under the same intent now yields ERP
   idempotency_conflict, which is the contract semantics. Persisting the intent with the queued command is the
   caller's duty (PL-0509), documented in the docstring.
3. FIXED. load_snapshot checks company_id, builds into a local dict and assigns records/last_sequence/cursor only after
   every record parsed; KeyError/TypeError/ValueError become snapshot_record_invalid. Test proves the old projection
   (sequence 10, cursor, records) survives a malformed snapshot and another company is refused.
4. FIXED. FAMILY_MAP is keyed on packaging_asset.PackagingFamily values (StrEnum members also look up correctly);
   UNKNOWN is refused; test iterates the whole enum. Doc conflict 4 is now accurate: PackagingFamily has no jerrycan /
   cap / trigger / pump / label member (PUMP/TRIGGER exist only as ClosureType on an asset), so those items go as
   other. design_model.PackageFamily lower-case values (cylindrical-container, flexible-pack, jerrycan) are now refused
   rather than guessed - safe.
5. FIXED. SpecDimension refuses invalid name, non-positive or non-finite nominal, negative/non-finite tolerances and
   uncertainty; nominal_volume only mL or L; approval needs approver.user_id and display_name. Tested.
6. FIXED. Non-canonical decimal strings ("1_000", " 1.5 ", "+5", "1e3") refused; canonical strings normalised
   ("210.0" -> "210", "-0" -> "0").
7. FIXED. test_measured_but_not_applicable_scale_is_not_releasable.
8. CHANGED, see new finding N1.
9. ACKNOWLEDGED. Doc "Still blocked" names crosswalk consumption; PL-0507 stays [ ].

## New findings (V02)

N1. LOW - release_hash now sorts by posix path strings (erp_contract.py, release_hash). ERP release.py sorts Path
    objects, i.e. by path parts. The two orders differ when a directory name is a prefix of a sibling followed by a
    character below "/" (reproduced: strings give [a-b/x, a/x], PurePosixPath parts give [a/x, a-b/x]). The current
    tree hashes correctly, and the pin test would fail loudly on a future mismatch, so not blocking. My V01 suggestion
    (sort by as_posix strings) was imprecise; the exact mirror is sorted(files, key=PurePosixPath) on the posix
    relative path, which is case-sensitive and platform-independent.
N2. INFO - SpecDimension with a non-numeric nominal_mm (e.g. "5") raises TypeError from math.isfinite rather than
    ErpContractError. The type annotation says float, so callers are typed; optional hardening.
N3. INFO - Doc line 25-26 still says the approval carries "the digest of exactly this content"; since the digest covers
    only four fields, "of the ERP digest fields of this content" would be precise (conflict 1 already explains it).
N4. INFO - intent_id accepts any UUID spelling (upper case, braces, no hyphens) and normalises it; the persisted intent
    and the wire command_id may differ textually but are the same UUID. Fine; store the normalised value.

## Status summary

PASS: pin and vendored copy (unchanged); ERP digest scope with external golden vector; intent-based idempotency;
atomic company-scoped snapshot; family mapping; input validation; tests/lint/types.
PASS_WITH_FINDINGS: N1 (LOW), N2-N4 (INFO).
NOT_VERIFIED: PR #78 "Locked Python quality" CI for ce853353; ERP-side runtime acceptance (no ERP endpoint yet).
Task state: PL-0507 must stay [ ] (crosswalk consumption, E3 auth); this review covers the contract part only.
