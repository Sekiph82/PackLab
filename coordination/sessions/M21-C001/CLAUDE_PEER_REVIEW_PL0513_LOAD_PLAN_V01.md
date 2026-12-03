# CLAUDE_PEER_REVIEW PL-0513 load plan, V01

Reviewer: separate Claude reviewer subagent (not the builder). This is not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
Diff: origin/main...origin/feat/pl-0513-load-plan (head bc05eee8). 4 files, +432.
ERP ground truth: fmcg-erp-system origin/main 47b2f3dd. Files: services/load-optimizer/app.py validate()/solve(), backend/app/services/load_optimizer.py, backend/app/api/v1/endpoints/ecosystem_sync.py:73, docs/ecosystem/POVU_INTEGRATION_CONTRACT_V1.md:65.

## Verdict: CHANGES_REQUIRED (small: answer parsing robustness). The request side is PASS.

## Evidence I ran myself
- Temp worktree at origin/feat/pl-0513-load-plan: `pytest tests/core/test_load_plan.py tests/core/test_erp_client.py tests/core/test_carton_case.py` gave 46 passed in 9.16 s. The worktree was removed afterwards.
- I ran ERP validate() from a copy of app.py, which needs no packingsolver import. I changed one field at a time on a valid bin and a valid item, using 0, 0.0004, 0.5, 0.9999, 4999.9, 5000.0001, 5000.4, 20000.3, 60000.0004, NaN, inf, -1, True, 1e300, "5", copies 0/500/501/5000/5001/2.0/True, ids ""/" "/80/81 chars/int, rotate side, and max_weight_above NaN/-0.1/60000.1/True. Result: no request that PackLab built was refused by validate(). Where PackLab refuses and ERP accepts, the cases are only intentional and harmless: a whitespace-only id, an 81-char id (ERP silently cuts it, so ids could collide), and float copies 2.0. I also built a request from a real case design (design_carton_case(70,70,220,4,3)); validate() accepts it, and the revision_id is 76 chars, which is 80 or less.
- I ran parse_load_plan on the real answer shape (rotation "XYZ" as a string, unplaced as a dict, copies per bin) and on 18 garbage answers. Results are below.

## Check 1: requests vs validate(). PASS
- The limits match app.py:26 and :59-81: 50 bins, 200 items, 500 bin copies, 5000 item copies per type and in total, 20000 mm length, 5000 mm width and height, weight 0.001..60000 kg, max_weight_above 0..60000, time 1..60, and the rotate/objective sets. bool is refused by `_positive` and the `type(...) is int` checks (load_plan.py:216-224). NaN and inf are refused by isfinite. An id longer than 80 chars is refused before ERP would cut it (load_plan.py:240-244). Duplicate ids are refused, which parse needs. The endpoint path /api/v1/sync/load-plans/solve and scope load_plan.solve match ecosystem_sync.py:73-74 and the contract at line 65.

## Check 2: rounding. PASS
- Spaces are floored (load_plan.py:55) and cases are ceiled (load_plan.py:87). That is the conservative direction: the optimizer never gets more room or a smaller case than the real one. A space that rounds below 1 mm (0.5) and a case that rounds above a limit (5000.0001 becomes 5001) both fail cleanly with `size_outside_the_optimizer_range`. A space weight of 0.0005 fails with `weight_outside_the_optimizer_range`.
- Info: weights are not rounded to the safe side. ERP rounds both bin and item weights to the nearest gram (app.py:62, :77), so the error is at most 0.5 g. That is negligible, but the module docstring's "safe side" claim covers only sizes.

## Check 3: parse_load_plan. CHANGES_REQUIRED
- [MEDIUM] F1, load_plan.py:208. The except clause catches only (KeyError, TypeError, ValueError). `int(float('inf'))` raises OverflowError, which escapes as a raw crash. I reproduced this for `bins_used`, bin `copies` and `unplaced` values set to inf (lines 196, 204, 205). The client decodes with json.loads (erp_client.py `_exchange`), which accepts the `Infinity` token. ERP's own JSON response would not normally emit it, but the function's contract is to reject garbage as LoadPlanError. Fix: add OverflowError to the except tuple, or reject non-int values explicitly.
- [LOW] F2, load_plan.py:202-203. `bool(answer["feasible"])` turns the string "false" into True, so a garbage answer reads as feasible. Require `isinstance(..., bool)`, as ERP emits real bools (app.py:114).
- [LOW] F3, load_plan.py:196. `int(used.get("copies", 1))` silently truncates 2.7 to 2 and accepts True as 1. The same lenient int() is used at lines 204-205. Require type int (not bool).
- [LOW] F4. These pass without complaint: unplaced counts larger than the requested copies (unplaced {"a": 999} for 2 requested), and positions far outside the bin (x_mm=1e9). There is no cross-check that placed + unplaced equals requested, and no check that a position lies within the bin dimensions. This is acceptable for a proposal, but parse claims "sane numbers".
- Otherwise the parse matches the real shape. rotation is passed through untouched as a string. `placed_copies` multiplies by bin copies, the same as app.py:108. Unknown bin and item ids are refused. Non-dict, None, list and string garbage all end up as `load_plan_malformed`.

## Check 4: claims. PASS
- "Proposal only": solve_load_plan (erp_client.py:243-248) only POSTs and parses. The plan carries PROPOSAL_NOTICE. Nothing in core, server or apps consumes load_plan to write ERP or PackLab state; a grep shows erp_client is the only importer.
- "Never derive the stacking limit from the BCT estimate": `case_load_item` passes `max_weight_above_kg` only from the caller and never reads `design.box_compression_n`. That is true by inspection. The test at test_load_plan.py:31 only proves the default None is omitted, so it is weak but not wrong.

## Check 5: tests. Adequate for the happy path, with gaps
- Untested: the max_weight_above_kg branch (load_plan.py:99-103), covering valid, negative, NaN and the non-numeric string "abc". The string escapes as a plain ValueError from float(), not as LoadPlanError, and True is accepted as 1.0 kg.
- Untested: the clean refusals at the rounding boundary (a space below 1 mm, a case above 5000 after ceil) and NaN/inf sizes.
- Untested: non-finite and negative positions, and the overflow case in F1.
- Fixture fidelity: the mock and fixture answers use `"rotation": 0` (test_erp_client.py:135, test_load_plan.py:73). The real answer is a string ("XYZ", app.py:110). Use the real shape.
- The 422 `invalid_load_request` path is not exercised in test_erp_client; only 503 is.
- [LOW] F5, erp_client.py:243-248. solve_load_plan accepts any Mapping and sends it unvalidated. A raw request without "bins" raises KeyError at load_plan.py:180, outside the try. The docstring tells callers to use load_plan_request, which is acceptable, but consider re-validating or typing the input.

## Required before [x]
F1, plus a test for it. F2 and F3 are cheap and recommended. Test gaps: max_weight_above, the boundary refusals, and the string rotation in fixtures.

## Limits
I did not run real PackingSolver or the ERP backend; validate() was checked offline from a copy. I did not check GitHub Actions results for PR #91. No real-app check.
