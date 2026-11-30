# CLAUDE_PEER_REVIEW - PL-0507 ERP contract re-pin to povu-ecosystem 1.2.0 (V03)

Reviewer: Claude Code independent peer reviewer (not the builder). Read-only review of PR #81, branch
feat/pl-0507-erp-contract-1.2.0, head 3db76b6f (one commit on origin/main 5777fc69).
Diff reviewed: git diff origin/main...HEAD (vendored contract tree, erp_contract.py, test_erp_contract.py, conflict doc).
Previous reviews: V01, V02 (same folder). Builder/tester claims were not relied on; everything below was re-run here.

## Verdict: PASS_WITH_FINDINGS

The pin, the vendored tree and the 1.2.0 digest rule are correct for every ERP golden fixture. One MEDIUM finding (F1,
digest of a release without artifacts is ambiguous and diverges from the ERP self-test convention) should be closed
or explicitly raised with ERP before PackLab issues any release; it is not reachable today (no release is sent before
E3/PL-0508). PL-0507 stays [ ].

## Evidence produced by this reviewer

- ERP repo cloned to a scratch dir (depth 1): origin/main = 7977e97 "contract 1.2.0 from PackLab PL-0507 decisions";
  no newer commit. Every file of ERP contracts/RELEASE.json and contracts/v1/** compared with
  contracts/erp/povu-ecosystem-1.2.0/** after CRLF->LF: 0 differences, no missing or extra files (28 files).
- ERP contracts/release.py release_hash() on the ERP tree and on the vendored v1 tree: both
  e031a588e6ec0ffa5c11a3a072502b736c49c2ea55693c1ce6219b9fe478efc3 = RELEASE.json = CONTRACT_CONTENT_SHA256.
- Digest rule: ERP docs/ecosystem/POVU_INTEGRATION_CONTRACT_V1.md rev 2026-11-30d item 1 and the schema description of
  packaging_spec_release.content_sha256: canonical JSON of the release without release_id, released_at, approval,
  content_sha256, artifacts replaced by sorted content_sha256. ec.spec_digest reproduces content_sha256 ==
  approval.content_sha256 for all three packaging fixtures: packaging_spec_release, packaging_spec_release__designed_jerrycan,
  and the release inside packaging_spec_import_release_payload (the last one is not asserted by PackLab tests; checked here).
- pytest tests/core/test_erp_contract.py (PYTHONPATH = worktree core/src, module path confirmed): 50 passed.
  ruff check: pass. ruff format --check on the committed blobs: pass. mypy erp_contract.py: no issues.
- Callers: no code outside tests/core/test_erp_contract.py imports packlab_core.erp_contract; the removed
  SPEC_DIGEST_FIELDS and the removed contracts/erp/povu-ecosystem-1.0.0 tree have no remaining code references
  (only historical review/doc text).
- PR #81 checks at 3db76b6f: "Scan tracked repository for signing material" pass; "Locked Python quality" pending at
  review time (NOT_VERIFIED here).

## Checks that PASS

- Pin constants (erp_contract.py:23-27) and verify_vendored_contract; CONTRACT_SOURCE names 7977e97.
- Designed provenance (erp_contract.py:165-176, 250-253) vs schema: schema requires tolerance_minus/plus on a designed
  dimension and an artifact of kind dieline or drawing when any dimension is designed; PackLab enforces both and is
  stricter on scale_state (only not_applicable, schema also allows metric_verified). Stricter is acceptable and is
  stated in the doc. Tested: missing tolerances, wrong scale_state, no dieline, positive schema validation.
- materials / product_contact / sustainability shapes match the schema ($defs packaging_spec_release.properties);
  product_contact type-checked; fields are in the digest (test asserts digest changes).
- packaging_bom_proposal output validates as bom_propose_draft_payload (line_no from 1, item_kind enum, minItems 1,
  bom_kind packaging, source.system packlab); spec_import_command validates as command and its payload as
  packaging_spec_import_release_payload; artifact_upload_request validates (kind passed through when present).
- UNITS and family enum match the schema (g/m2, kN/m, N; jerrycan).
- Golden fixture test now maps "name__variant" stems to the $def (test_erp_contract.py:39); all 19 valid and 8 invalid
  ERP fixtures are exercised.

## Findings

1. MEDIUM - Digest of a release WITHOUT artifacts diverges from the ERP executable reference.
   erp_contract.py:286-289 replaces artifacts only when the key is present. The ERP self-test
   (backend/tests/test_m57_contract_v1.py::test_packaging_digest_covers_every_spec_defining_field) always sets the
   artifacts key to the sorted digest list built from body.get(artifacts, empty list), i.e. it inserts an empty
   artifacts list when the release has none. All ERP golden fixtures carry an artifact, so the tests cannot tell the two
   readings apart. Reproduced on packaging_spec_release.json with artifacts deleted: PackLab digest 91f3cd2bfe86df98...
   vs ERP-test convention cef658ac50c42a87... . spec_content allows an artifact-free release for measured/supplier_fact
   geometry, so the ERP import (S03.T006, recomputes and refuses a mismatch) may refuse it depending on how ERP
   implements it. Fix options: (a) ask ERP to state the absent-artifacts rule (and add a golden fixture) and record it
   as an open conflict in the doc, and/or (b) until then refuse an artifact-free release in spec_content, which is
   unambiguous under both readings. Add a test either way.
2. LOW - Builders do not enforce schema bounds, so a schema-invalid message can be built and approved:
   sustainability.recycled_content_percent below 0 (schema non_negative_decimal), materials[].component over 100 chars,
   recyclability_class over 40 chars, approver.user_id not a UUID (1.2.0 item 7: IdP subject UUID) are all accepted by
   spec_content/packaging_spec_release (reproduced; the result fails schema validation). Negative/zero material mass and
   BOM line quantity are accepted and even schema-valid (decimal allows a sign). Suggest validating the built message
   against the vendored $def before returning, or at least refusing non-positive masses/quantities and non-UUID approvers.
3. LOW - Conflict doc staleness (docs/ecosystem/PL-0507_ERP_CONTRACT_V1_PIN_AND_CONFLICTS.md): the section
   What PackLab implements against v1 (lines 48-64) sits under Earlier pin: 1.0.0 (history) but is not marked as
   1.0.0 state and is now wrong for current code: line 54 says spec_digest covers packaging_item, source, family,
   dimensions; line 63 says 12 valid / 6 invalid fixtures (now 19 / 8); line 71 names the renamed test
   test_spec_digest_reproduces_the_erp_golden_fixture. Lines 45-46 still say three pin constants (cosmetic).
   The 1.2.0 summary (lines 6-31) is accurate against the code and ERP doc items 1-9.
4. INFO - The doc does not record the ERP companion rule from 1.2.0 item 3: the production gate on a designed spec needs
   first-article metric_verified evidence (ERP S03.T006). Worth one line so that designed-releasable is not read as
   production-ready.
5. INFO - test_spec_digest_reproduces_the_erp_golden_fixtures does not include the release inside
   packaging_spec_import_release_payload.json; it reproduces (checked here), adding it is a one-line parametrize.
6. INFO - FAMILY_MAP JERRYCAN key is unreachable until PackagingFamily gains the member (doc states this). V02 N1
   (release_hash sort key) is resolved: PurePosixPath sort key is used (erp_contract.py:72).

## Status summary

PASS: vendored tree byte-identical (CRLF-normalised) to ERP main 7977e97; pin e031a588... correct; 1.2.0 digest for all
three packaging fixtures; designed provenance, materials/product_contact/sustainability, BOM proposal, import command,
upload request vs schema; no orphaned callers; tests/ruff/format/mypy.
PASS_WITH_FINDINGS: F1 (MEDIUM), F2-F3 (LOW), F4-F6 (INFO).
NOT_VERIFIED: PR #81 Locked Python quality CI result (pending at review time); ERP-side import behaviour (S03.T006 not
implemented); E3 identity.
Task state: PL-0507 stays [ ] (crosswalk consumption with PL-0508, E3 auth). F1 should be resolved or logged as an
explicit ERP ask before any PackLab release is issued.
