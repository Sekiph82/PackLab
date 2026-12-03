# CLAUDE_PEER_REVIEW - PL-0500 per-pack sustainability figures - V03 (re-review of V02 fixes, PR #115)

Reviewer: Claude Code independent peer reviewer (subagent), 2026-12-04. Read-only review; did not author the code.
Source: PR #115 head ebaebc46 (branch feat/pl-0500-v02-fixes), base origin/main 89ccec8a.
Scope: TASKS.md PL-0500 only (pack-to-product ratio, material mass split, declared recycled content). Recyclability class out of scope.

Verdict: PASS (code). CI NOT_VERIFIED at review time (Locked Python quality IN_PROGRESS; signing-material scan SUCCESS). Task stays [ ] unless coordinator accepts closure without a consumer (no producer of erp_spec holds component declarations).

Evidence (reviewer-run): pytest tests/core/test_pack_sustainability.py tests/core/test_erp_contract.py: 82 passed. mypy --no-incremental core apps server tools: no issues (352 files). ruff check core apps server tools tests: clean; ruff format on committed contents of changed files: clean. New tests vs base module: collection fails (no erp_sustainability); with a mass-only stub 8 failed / 15 passed (-1.0 pct passes on base, by design: closes V02 survivor). 12/12 targeted mutations killed (incl. V02 survivor pct lower bound, strip, all-declared -> rounded coverage/any/True, contract and DECLARED guards). spec_content output validated with jsonschema against povu-contract.schema.json sustainability subschema.

V02 findings: 1 FIXED (_is_number, lines 25-26, 80, 85, 114); 2 FIXED (bool rejected); 3 FIXED (negative pct test); 4 FIXED (line 112); 5 accepted NIT. Integration: coverage-aware mapping erp_sustainability (lines 158-175) added; keys/units/rounding match erp_contract.py:272-288 and schema; recycled % emitted only when every component declares (then equals pack-mass-weighted %). No consumer: correctly reported.

New findings:
1. LOW lines 165-174: provenance only by contract string; tampered figures accepted, revision_id not re-verified; malformed dicts raise KeyError not PackSustainabilityError.
2. LOW lines 133/169: pack_mass_g rounded to 3 dp; a sub-0.5 mg pack maps to mass_per_pack "0" g.
3. NIT line 172: assert used for narrowing, stripped under -O; only exception type changes, unreachable from real figures.
4. NIT lines 90/117: ids stripped only for the duplicate check; output/revision keep raw whitespace.
5. NIT integration: no check that packaging_item/empty_weight describe the same pack as mass_per_pack (future consumer's job).

Coordinator decision: merge on green CI; LOW 1-2 deferred to the future consumer (release producer), PL-0500 stays [ ].
