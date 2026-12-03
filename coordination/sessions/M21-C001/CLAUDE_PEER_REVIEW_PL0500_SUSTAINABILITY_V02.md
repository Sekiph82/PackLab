# CLAUDE_PEER_REVIEW - PL-0500 per-pack sustainability figures - V02 (re-review of V01 fixes)

Reviewer: Claude Code independent peer reviewer (subagent), 2026-12-04. Read-only review; did not author the code.
Source: origin/main 89ccec8a. Fix commit b0089c20 (in PR #77, merge b5859149).
Scope: TASKS.md PL-0500 only (pack-to-product ratio, material mass split, declared recycled content). Recyclability class out of scope.

Verdict: PASS_WITH_FIXES (code). Task stays [ ] (no consumer; see Integration).

Evidence (reviewer-run): pytest tests/core/test_pack_sustainability.py tests/core/test_erp_contract.py: 73 passed. GitHub Actions on b0089c20: Python Quality and Signing Guard success. 12 mutations: 11 killed, 1 survived (pct lower bound 0.0 <=).

V01 findings: V01-1 enum normalisation FIXED (lines 68-75); V01-2 product_contact bool FIXED (line 66); V01-3 non-str id/name FIXED (lines 63-65); V01-4 NITs accepted documented limits.

New findings:
1. LOW lines 76, 81, 110: non-number mass/pct/product mass -> TypeError, not PackSustainabilityError (fails closed; breaks error contract).
2. LOW same lines: bool accepted as mass/percentage (silent wrong figure).
3. LOW test gap: negative recycled_content_pct untested (surviving mutation).
4. NIT line 108: component_id not stripped for duplicate check.
5. NIT lines 56-58: optional text fields not type-checked (fails closed in json.dumps).

Integration: no app/server consumer; key mismatch with erp_contract.py:272-286 and no adapter; passing declared-mass % straight through would overstate pack recycled content when coverage < 100 %. Keep PL-0500 [ ] until a consumer and coverage-aware mapping exist.
