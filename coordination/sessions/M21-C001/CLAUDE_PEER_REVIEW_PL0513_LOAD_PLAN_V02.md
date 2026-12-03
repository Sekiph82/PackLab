# CLAUDE_PEER_REVIEW PL-0513 load plan, V02 (re-review of fix 8b1c26e9)

Reviewer: separate Claude reviewer subagent (not the builder). This is not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
Scope: commit 8b1c26e9 on top of bc05eee8. The commit changes core/src/packlab_core/load_plan.py and two test files, and adds my V01 report under coordination/sessions/M21-C001/. erp_client.py is unchanged. ERP ground truth: fmcg-erp-system origin/main 47b2f3dd (unchanged since V01).

## Verdict: PASS (F1 closed; no regression found). Low residuals are noted below and do not block.

## Evidence I ran myself
- In a temp worktree at 8b1c26e9, test_load_plan.py, test_erp_client.py and test_carton_case.py gave 55 passed in 9.29 s (V01: 46). I removed the worktree afterwards.
- I re-ran the V01 one-field-at-a-time cross-check against a copy of ERP validate(). No request PackLab builds is refused by ERP. The only cases where PackLab is stricter are the same intentional ones as before: a whitespace-only id, an 81-char id, and copies of 2.0. A case design request still passes, with a 76-char id.
- I probed parse_load_plan with 24 answers and 6 requests (results below).

## V01 findings
- F1 (Medium): CLOSED. load_plan.py:212 now also catches OverflowError, and `_count` (load_plan.py:222) refuses any count that is not a non-negative int. Infinity in bins_used, in a bin's copies or in an unplaced count now gives `load_plan_bad_counts`. A position of 10**400 gives `load_plan_malformed`, and a NaN position gives `load_plan_bad_position`. Nothing crashes.
- F2: CLOSED. `_flag` (load_plan.py:229) refuses "false" and 0.
- F3: CLOSED. Copies of 2.7, 2.0 and True, and a bins_used of -1, are refused. Real ERP sends ints and bools (app.py:111-115), so it is not affected.
- F4: PARTLY CLOSED, as the commit message says. An unplaced count of 0, a count above the requested copies, or an unknown id is refused (load_plan.py:216-218). Positions are still not checked against the bin size. This is acceptable for a proposal.
- F5: PARTLY CLOSED. A request with no bins or items, or a non-dict request, now gives `request_not_built_by_load_plan_request` (load_plan.py:181-185).
- max_weight_above_kg: CLOSED. "abc", "120", True and NaN are refused with LoadPlanError, and 120 and 0 are sent as floats. ERP accepts them.
- Test gaps: CLOSED. There are tests for non-finite and odd answers, stacking-limit inputs, NaN, inf and 5000.0001 sizes, a string rotation "XYZ" in both fixtures, and the 422 `invalid_load_request` path through the client.

## Remaining (LOW, non-blocking)
- R1, load_plan.py:216. `requested = {entry["id"]: entry["copies"] ...}` sits outside both try blocks. A hand-built request whose items lack "copies" raises KeyError, and copies given as "2" raise TypeError at line 217. Both escape as a crash rather than `request_not_built...`. Fix: compute `requested` inside the first try (line 181), or catch it there.
- R2, erp_client.py:243-248. solve_load_plan still POSTs a request it has not validated. The refusal happens only after ERP answers. ERP validates on its side and answers 422, so this is safe. Still, "refused cleanly" means after sending, not before.
- R3. Positions are float()ed, so a string "1" is accepted; the solver field is str()ed. This is harmless.
- Positions are not checked against the bin size (the remaining part of F4).

## Not verified
No real PackingSolver or ERP backend run. GitHub Actions for PR #91 not inspected. No real-app check.
