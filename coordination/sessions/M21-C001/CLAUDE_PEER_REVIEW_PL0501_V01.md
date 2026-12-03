# CLAUDE_PEER_REVIEW PL-0501 V01
Reviewer: Claude (independent subagent; not the builder).
PR #117, head fbb4130f5d64c3d01aa455fce413c0281f5c8339, base dd828dc2.
Verdict: CHANGES_REQUIRED (minor). Honesty and math PASS; frozen bundle NOT_VERIFIED.
Reviewer-run evidence: pytest tests/calibration + tests/studio/test_measure_design.py + tests/ci/{test_pl0517_capability_reconciliation,test_owner_dev_launcher_contract,test_ci_data_safety}.py = 179 passed; ruff check clean; mypy clean (353 files); CI-mode ruff format clean on changed files.
Independent math: synthetic A4 seed 1, mm/px 0.237038 reported vs 0.237076 from true-homography Jacobian (0.02%); residual 0.15 mm. Single-marker shift trips LAYOUT_INCONSISTENT at 4 mm (about 0.28-0.29 mm residual per mm); documented in code and docs/calibration/mat-assets.md.
Honesty: metric_status METRIC_UNVERIFIED and physical_evidence PHYSICAL_EVIDENCE_PENDING are unconditional; no metric or physical pass possible from synthetic or photo data.
Mutations: threshold and nearest-match killed; mm_per_px inversion and spacing x/y swap survived.
Required: F1 CLI exit 0 despite ruler REJECTED_SCALING (mat_photo_check.py:196); F2 assert mm_per_px_at_mat_centre against ground truth.
Recommended: F3 catch PrintScaleSensitivityError in CLI; F4 pin failed_readings; F5 per-size page corners in test; F6 static spec/bundle assertion or build_smoke check (packaged build is dispatch-only, not run); F7 SVG filter in save dialog.
Limits: no packaged or frozen build run; no real photo or print; PL-0068/PL-0220..PL-0224 hardware evidence stays BLOCKED.
Separate note: 46 untouched files on main fail ruff format even with line-ending=auto (real drift); CI only checks changed files, so CI passes.
