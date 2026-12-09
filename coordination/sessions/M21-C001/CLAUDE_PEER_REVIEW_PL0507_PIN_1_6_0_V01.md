# CLAUDE_PEER_REVIEW PL-0507 pin 1.6.0, V01 (PR #182, head dd081782)

Verdict: PASS_WITH_FOLLOWUPS (my own findings; not a builder/tester report, not CHATGPT_AUDIT/CODEX_PEER_REVIEW)

## Checks
1. Blobs: `git ls-tree -r 2ce2e06b contracts/` (ERP, read-only) vs `git ls-tree -r HEAD contracts/erp/povu-ecosystem-1.6.0/`: 36 vs 35 entries, blob hashes identical for all 35; sole difference is release.py (c4115eab), intentionally excluded. Index is LF; worktree CRLF is autocrlf only.
2. content_sha256 45ffcb34...a17bd4 is the same in RELEASE.json and erp_contract.py. `verify_vendored_contract` (PackLab release_hash recomputation) runs in test_pinned_contract_is_1_6_0_with_product_barcode and passes.
3. Constants, tests, docs correct. Schema $defs differ from 1.5.0 only in `entity` (enum + description); the old description is an exact prefix of the new one, so product_barcode text is unchanged ("unchanged for GS1" is true). The new test pins the 1.5.0 `previous` entry and checks all 5 entities in the enum plus 14 field names in the description. Docs state "no PackLab view reads the new entities yet"; no overclaim.
4. No code or tests read povu-ecosystem-1.5.0 (grep; 0 tracked paths). Remaining "1.5.0" strings are historical (gs1_placement.py comments on when fields arrived, doc history, TASKS.md).
5. No CRLF in the non-contract diff (0 CR bytes, `git diff --check` clean).
6. pytest (tests/core -k "erp or gs1 or contract" tests/server): 272 passed, 2965 deselected, 0 failed. Basetemp rev182 deleted.

## Findings (all LOW, none blocking)
- L1: The pin doc says 1.6.0 adds entities `bom` and `stock_balance`; both names were already in the 1.5.0 entity enum. New enum values are only bom_line, lot, filling_target; bom/stock_balance gained their described data shapes. Wording only.
- L2: The new test checks name presence in prose description text (the contract defines no structured schema for these), so it guards the pin, not payload validity. Acceptable; do not read it as validating shapes.
- L3: tests/core/test_erp_qc_evidence.py:88 comment says "still in the 1.5.0 pin"; cosmetic, stale.
- L4: PL-0520 doc line is long and orders 1.6.0 before 1.4.0/1.5.0; cosmetic.
- Limit: the 272-test run included only the -k selection; the full suite was not run by me.

## Builder response

- LOW 1 fixed: pin doc now says only bom_line, lot, filling_target are new enum names; bom and stock_balance gain published fields.
- LOW 2 fixed: test_erp_qc_evidence.py comment says "current pin".
- LOW 3/4 accepted as is (doc line length; schema publishes fields only as description prose, payload fixtures are a PL-0508 consumer follow-up).
