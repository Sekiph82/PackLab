# CLAUDE_PEER_REVIEW PL-0486 synthetic part scans (PR #180) V01
Reviewer: Claude (independent of builder). Scope: git diff origin/main...HEAD (3 files, +486).
Verdict: PASS_WITH_FOLLOWUPS (no HIGH, no MEDIUM)

Run: the 2 target test files: 14 passed (41 s). tests/ci: 435 passed, 5 skipped. basetemp removed.

## Checks
1. Geometry: PASS. SEAT 67 + 15 = 82 assembled; neck to 80 sits in the 13 mm recess (67..80), so engaged = 95-82 = 13. Flip = Rx(pi) then +height gives z' = H - z, det +1. Hidden faces are correct: upright hides the bottom or, for the closure, the rim and recess; flipped hides the top. Closure inside is visible when flipped.
2. Truth not tautological: PASS. closure_on_body (closure frame -> body frame) is compared with body_frame @ lift(z=67) @ inv(closure_frame). The frames are alignment_matrix @ object_to_scan, so the construction transform (object_to_mat, mat_to_scan) is independent of the solver. The lift is pure z because the assembled lid yaw equals the body yaw by construction. PL-0483 pair truth is checked separately (<0.5 deg, <0.2 mm).
3. Determinism: PASS. default_rng([seed, index]); tested equal for the same seed and different for another seed.
4. PLY: PASS. Binary LE float32 xyz + uchar rgb, header matches the dtype (packed 15 B/row); open3d reads it and test checks points, colors and sha256.
5. Manifest: PASS. SYNTHETIC_PROXY, CC0-1.0, not_for physical accuracy. 
6. CI data policy: PASS. No binary committed; PLY written to tmp_path only; tests/ci green.
7. Hygiene: PASS. No paths, secrets or personal data.
8. Docstrings: no overclaim. Test docstrings state "says nothing about physical accuracy".

## Findings
- LOW synthetic_part_scans.py:~108 (_body under_lid): the 65 mm shoulder ring (r 35-40) is dropped for the assembled scan, but it faces up and is visible through the 2 mm gap between wall top (65) and lid skirt (67). Also the wall's top edge/lid underside are not modelled. Harmless to the tests; the "only what the seated lid leaves in view" comment is slightly off.
- LOW synthetic_part_scans.py (synthetic_part_scan): seed must be a non-negative int (default_rng rejects negatives); no validation message. Minor.
- LOW tests/core/test_synthetic_part_scans.py:121-144: truth tolerances (0.5 deg/0.2-0.5 mm) are comfortable; only seed 0 is exercised, so robustness across seeds is untested. Studio test asserts engaged depth +-1.0 mm only, with no pose comparison (core test covers pose).
- LOW the in-Studio test feeds points*mm_per_unit in camera pose (not the mat frame), so it exercises the panel's own mat finding; fine, noted.
- INFO "tab over the boss" comment means same azimuth, not same height (tab z 69-80 vs boss z 15-45); wording only.

No physical accuracy implied; metric_status stays METRIC_UNVERIFIED in tests.
