# CLAUDE_PEER_REVIEW PL-0507 ERP contract v1 pin (contract part) - V01

Reviewer: Claude Code independent reviewer subagent (not the builder). Date: 2026-11-30.
Scope: PR #78, branch feat/pl-0507-erp-contract-v1, head 83ab5a894f9ec806cb63c7be46e94e9acbdf7913 (base a369b6bd).
Files: contracts/erp/povu-ecosystem-1.0.0/, core/src/packlab_core/erp_contract.py, tests/core/test_erp_contract.py,
docs/ecosystem/PL-0507_ERP_CONTRACT_V1_PIN_AND_CONFLICTS.md.

## Verdict: CHANGES_REQUIRED

Blocking reason: the packaging_spec_release approval digest scope differs from the one the released ERP contract
uses and tests (finding 1), so every PackLab release would carry a content_sha256 ERP cannot reproduce; conflict
claim 1 in the doc is false. Findings 2-4 are correctness issues that should be fixed in the same round.

## Evidence produced by this reviewer

- ERP repo Sekiph82/fmcg-erp-system (public) main = 60fb01e5b4d72da748a6eeea8549c77f4372eae1; b77a43f =
  b77a43f4c4966fd2343a209c55d7768d18666d16, the only commit touching contracts/ (no contracts/ diff b77a43f..main).
  Sparse clone in reviewer scratch dir.
- Vendored tree: all 20 files (RELEASE.json + 19 under v1/) byte-identical to ERP contracts/ modulo CRLF (sha256 per
  file after CR strip). ERP contracts/release.py is the only ERP contract file not copied (fine, not in the hash).
- The ERP script "python contracts/release.py --check" prints 9ad4385e56a0bfb5c493df0d4faa6b1be1aa299f1abe89e66662ebd54942dad6
  = RELEASE.json = CONTRACT_CONTENT_SHA256. Pin 1.0.0 / hash CORRECT. PackLab release_hash() is algorithmically identical.
- pytest tests/core/test_erp_contract.py: 27 passed. ruff check: pass. ruff format --check on the committed (LF)
  blob: pass (the worktree CRLF copy reports diffs, as do 204 other repo files; checkout artifact). mypy on the
  module: no issues.
- All 6 invalid golden fixtures fail for their intended reason (checked jsonschema error messages), so the invalid
  fixture test is not tautological.
- PR #78 checks at review time: "Scan tracked repository for signing material" SUCCESS; "Locked Python quality" had
  no conclusion yet -> NOT_VERIFIED.

## Findings

1. HIGH - Approval digest scope contradicts ERP; doc conflict claim 1 is false.
   core/src/packlab_core/erp_contract.py:219 hashes the whole spec_content (company_id, packaging_item, source,
   family, dimensions, supplier, nominal_volume, empty_weight, artifacts). I brute-forced every non-empty subset of the
   12 non-digest top-level fields of the golden fixture with 5 serialisations: the fixture value 7d623412...dd205 is
   exactly canonical_sha256({packaging_item, source, family, dimensions}) (sorted keys, "," ":" separators). ERP
   enforces this: backend/tests/test_m57_contract_v1.py:44-51 @60fb01e5 asserts content_sha256 == canonical hash of
   ("packaging_item", "source", "family", "dimensions") == approval.content_sha256 (formula_release analogously
   {product, source, basis, lines}, which also reproduces). The doc (lines 39-44) says the value "matches no subset ...
   all combinations of up to five excluded fields tried": the matching subset excludes eight fields, so the search was
   too narrow and the conclusion is wrong.
   Required: compute the digest over exactly {packaging_item, source, family, dimensions}; add a test that reproduces
   the golden fixture digest; rewrite conflict 1 as the real question for ERP: under the v1 scope, company_id,
   supplier, nominal_volume, empty_weight and artifacts (drawing hashes) are NOT bound by the approval - ask ERP
   whether that is intended (extending the scope is a breaking change). The schema text still does not state the
   scope (true, keep that ask).

2. MEDIUM - Content-derived idempotency key collapses legitimately repeated commands.
   erp_contract.py:271 keys on {company_id, type, payload, source_system, target, expected_version}; issued_by and
   issued_at excluded. Reproduced: two stock.movement commands (same item/warehouse/10 pcs/in/receipt) from two
   different users on different days get the same idempotency_key and command_id. Untargeted commands
   (stock.movement, stock.count, supplier_price.propose without id) therefore deduplicate real second events: ERP
   answers with the first result and the second receipt is silently lost. The test only proves retry stability and
   change-sensitivity. Collision risk of the 192-bit truncation itself is negligible; the design, not the hash, is the
   problem. Required: key derived from a client intent id created once when the command is created/queued and
   persisted with it (for example a caller-supplied client_command_id, uuid4), reused on retry; command_id from the
   same. Add a test that two distinct intents with equal payload get distinct keys.

3. MEDIUM - FeedProjection.load_snapshot is not atomic; company not checked.
   erp_contract.py:316 clears records before parsing. Reproduced: a malformed second record (missing version)
   raises KeyError after records were replaced by a partial set while last_sequence/cursor keep their old values
   (health: last_sequence 1, cursor x1, only record b present, record a lost). Following the feed from the old cursor
   never restores the lost record: silent data loss. Also no snapshot company_id check (company isolation is enforced
   for pages only). Required: build into a local dict, validate all records, then assign records/last_sequence/cursor
   together; take and check the snapshot company_id. apply_page itself is fine: strict +1 ordering, duplicates
   skipped, a gap leaves the cursor unchanged so earlier events re-read as duplicates, older/equal versions ignored,
   tombstone keeps data inactive, a newer upsert reactivates.

4. MEDIUM - FAMILY_MAP is not keyed on the real PackLab family vocabularies; doc conflict 4 partly inaccurate.
   erp_contract.py:31-45 keys sachet, closure, shipping_case, trigger, pump, label, cap, pouch, carton. The PackLab
   enums are packaging_asset.PackagingFamily (BOTTLE, JAR, TUBE, POUCH, CAN, CARTON, OTHER, UNKNOWN - upper case) and
   design_model.PackageFamily (bottle, jar, cylindrical-container, jerrycan, tube, flexible-pack, other). Reproduced:
   BOTTLE, can, other, cylindrical-container, flexible-pack all raise family_not_mapped although the contract has
   bottle/can/other. sachet/shipping_case/closure are not PackLab family values, so doc line 56 (PackLab has ...
   sachet ... closure ... shipping_case) overstates. Required: map from the actual enum(s) explicitly, decide
   UNKNOWN (refuse) and cylindrical-container/flexible-pack honestly, test exhaustiveness over the enum; correct the
   doc. (jerrycan -> other is disclosed; acceptable as an interim.)

5. LOW - Builder emits schema-invalid or physically meaningless content without refusing.
   spec_content/SpecDimension accept name "Bad Name" (schema pattern ^[a-z][a-z0-9_]{0,63}$), nominal -3 mm, negative
   tolerances/uncertainty, nominal_volume in any unit (for example mm); packaging_spec_release (line 210) does not
   check that the approval names an approver although the doc (line 25) says it must. Suggest: positive nominal,
   non-negative tolerances, name pattern, volume unit in {mL, L, m3}, approver required; or validate the built
   message against the vendored schema before returning.

6. LOW / INFO - decimal_text (line 95) accepts string forms such as "1_000", " 1.5 ", "+5", "1e400" and passes float
   arithmetic noise straight into the wire and digest. Output always matches the decimal pattern (checked: -0, -0.000,
   1e-7, 1e22; NaN/inf/bool refused), so not blocking; consider rejecting non-canonical strings and documenting that
   callers round to measurement resolution.

7. INFO - releasable() (line 135) refuses measured + not_applicable, which the independent schema enums would
   accept; this matches the schema description and is the safer reading. Add a test pinning it.

8. INFO - release_hash (line 64) sorts WindowsPath objects case-insensitively on Windows while ERP sorts on POSIX;
   identical for the current all-lowercase tree. Sorting by as_posix() strings would remove the platform dependency.

9. INFO - Task scope: PL-0507 text also requires ERP UUID/code crosswalk consumption; the module has none (crosswalk
   fixtures only validated), and auth stays BLOCKED by ERP E3. PL-0507 must stay [ ].

## Doc claim check

- Pin table: TRUE (hashes, commits, unmodified copy).
- 1: FALSE (see finding 1).
- 2: TRUE - command.payload is a free object; the only payload $def is stock_movement_payload; no $def for
  bom.propose_draft or packaging_spec.import_release payloads.
- 3: TRUE - release dimensions allow only measured/supplier_fact.
- 4: PARTLY FALSE (see finding 4); jerrycan absent from the contract enum is true.
- 5: TRUE - unit enum lacks g/m2, kN/m, N.
- 6: TRUE - no sustainability/product-contact fields in packaging_spec_release.
- 7: TRUE - actor.user_id is a uuid; the builder takes the approval as input and fabricates none.
- 8: TRUE - artifact is by reference, no upload endpoint in the schema.
- 9: TRUE - no load-planning $def.
- 12 valid and 6 invalid fixtures: TRUE.

## Status summary

PASS: vendored copy and pin; feed apply_page ordering/dup/gap/version/tombstone; refusal of estimate/unknown/unverified
geometry; decimal/unit wire format; lint/type/tests.
CHANGES_REQUIRED: findings 1-4.
NOT_VERIFIED: PR #78 "Locked Python quality" CI result; ERP-side runtime acceptance (no ERP endpoint exists yet).
