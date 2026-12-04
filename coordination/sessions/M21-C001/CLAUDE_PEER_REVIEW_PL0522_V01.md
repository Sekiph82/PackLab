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
