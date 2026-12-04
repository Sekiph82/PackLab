# CLAUDE_PEER_REVIEW PL-0522 V01 (PR #119)
Reviewer: independent Claude reviewer subagent (not the builder). Date: 2026-12-04.
Base 906f261a, head 9525f70405a7e1b54bc097fcdde84b22c2d1a108; files core/src/packlab_core/pack_sustainability.py, tests/core/test_pack_sustainability.py.
Verdict: code PASS_WITH_FINDINGS; task acceptance NOT_VERIFIED core-only (keep [ ]).

Evidence (reviewer's own runs): pytest tests/core/test_pack_sustainability.py tests/core/test_erp_contract.py: 88 passed. ruff check clean; mypy no issues (353 files). Base vs head revision_id for _bottle_pack() at 200 g and 1000 g identical (packs without a class unchanged). Probe: 40 chars (padded) accepted, stripped, carried through erp_sustainability and spec_content; 1 char accepted; 40 non-BMP code points accepted (matches JSON Schema maxLength); estimated pack with class still refused at release. No inference: only writers are the declared keyword and its pass-through. Mutations: 40->41, min 1->0, no strip, always-add-key, drop ERP mapping, no type check killed; 40->39 SURVIVED.

Findings:
- LOW-1 tests/core/test_pack_sustainability.py:225-228: no test accepts the 40-char maximum.
- LOW-2 core/src/packlab_core/pack_sustainability.py:122-124: control characters inside the class accepted; optional fix: refuse them.
- INFO-3 pack_sustainability.py:193-194: erp_sustainability does not re-check a hand-edited figures dict; spec_content enforces <=40 but silently drops an empty class (pre-existing).
- INFO-4: no Studio/server/tools code calls pack_sustainability/erp_sustainability; PL-0522 stays [ ] until an entry point is wired to the spec release and checked in the real app.
Limits: no CI run inspected by this reviewer; no real-app check.

## Fix verification (V01-R1)
Reviewer: independent Claude reviewer subagent (not the builder). Date: 2026-12-04.
Head 4b5f567574f55e226bc627ac41113813eefdd789 (fixes in 1d4ec23f; 4b5f5675 adds this record only). Diff since 9525f704: pack_sustainability.py +3, test_pack_sustainability.py +17, this record; erp_contract.py and contracts/ unchanged.
Verdict: code PASS; task acceptance unchanged: PL-0522 stays [ ] (INFO-4: no Studio/server/tools entry point).
- LOW-1 FIXED: tests/core/test_pack_sustainability.py:225-233 carries a padded 40-char class through erp_sustainability and spec_content. Mutation 40->39 now killed (1 failed).
- LOW-2 FIXED: core/src/packlab_core/pack_sustainability.py:126-127 refuses Unicode category Cc after strip (recyclability_class_must_be_printable_text); tests :236-239 (\n, \x00, \x7f, \x85 embedded). Mutation dropping the check killed (4 failed); extra mutation Cc->Cf killed (4 failed).
- Re-run: pytest tests/core/test_pack_sustainability.py tests/core/test_erp_contract.py 93 passed; ruff check core apps server tools tests clean; mypy --no-incremental core apps server tools no issues (353 files).
- Probe: non-ASCII printable text accepted; leading NUL refused; zero-width space (Cf) accepted, schema-legal, informational only.
- INFO-3 and INFO-4 unchanged. Limits: no CI run inspected; no real-app check.
