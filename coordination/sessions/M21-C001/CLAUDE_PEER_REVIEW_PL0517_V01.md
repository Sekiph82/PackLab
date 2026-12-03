# CLAUDE_PEER_REVIEW PL-0517 V01

PR #112, branch feat/pl-0517-capability-reconcile, head a2bd42c5 (base origin/main e9b5d4a1).
Reviewer: independent Claude reviewer subagent (not the builder). Date 2026-12-04.
Verdict: PASS_WITH_FIXES.

Checked:
- CSV: 590 rows, ids 1..590 once, titles = docs/POVU_SOFTWARE_CAPABILITIES_590.md and the audit matrix (0 differences); counts partial 28 / external 8 / not_started 6 / out_of_scope 1 / not_packlab 547 (ERP 507, FormuLab 23, ERP+Brand Vault 17); the 38 matrix PackLab rows kept, plus 010/098/204/534/542; the MD 43-row table matches the CSV; MD not-PackLab id ranges = CSV.
- Every cited task id parsed against TASKS.md: (checked) groups are [x]; IMG-V3 and PL-POVU-VAULT ids exist and are open; milestones M03-M05, M07-M08, M11-M12 fully checked.
- Source spot checks: no GS1/GTIN code; bom proposal payload only (erp_contract.py:565); human approval bound to digest (erp_contract.py:304-314) and gate 422 approver_not_linked (ERP_GATE_E2E_KEYCLOAK_V01.md:16); acr_values step-up (desktop_signin.py:144, warehouse_erp.py:159); QC results stored only (server store.py:38); no Brand Vault or AI image code.
- Evidence files and PR numbers resolve to real files and M21 STATE lines.
- Test: 3 passed (venv, -p no:cacheprovider, basetemp under .claude/scratch, deleted); ruff check clean; committed blob ruff-format clean. Mutations: 81->done, duplicate id, title change, unknown status all fail the test.
- Public hygiene: no secrets, paths, supplier or owner data.

Findings:
- HIGH-1 row 081 external -> partial (PL-0501 "software support not started" in its own evidence; PL-0387/PL-0446 have software parts). Update the summary to 29 partial / 7 external; PackLab-owned rows to 10 partial / 1 external.
- MED-1 row 359 cites PL-0503 whose S3 adapter is unbuilt: remove PL-0503 or set partial.
- MED-2 rows 493/497 external while PL-0500 is open for its unreviewed fixes (row 095): re-review or justify.
- MED-3 row 010 cites PL-0504 whose remainder is a PackLab real-app check: remove it or note it.
- LOW-1 rows 098/532 partial with only external reasons in evidence: name the software gap.
- LOW-2 rows 083/088/541 "(checked)" annotation reads as only the last id checked.
- LOW-3 PL-0493/0494/0495/0502/0515 mapped to no row; PL-0494 fits row 424.
- LOW-4 gap 5: contract already carries a declared recyclability_class; gap 7: say thread/seal (PL-0262 covers the cap exterior).
- LOW-5 test_done_rows_have_no_open_task is vacuous (0 done rows); add a cited-id existence and (checked)-state check and an MD-count check.

Limits: not_packlab rows reviewed by a 44-row keyword sample, not exhaustively; ERP/FormuLab implementation not assessed; the full suite was not run (docs + one test only).
PL-0517 may be ticked after HIGH-1 and MED-1..3 are fixed and re-checked.

Fixes: bac7406ff20db3531cbd6323bd5e58c65b3d1d24
