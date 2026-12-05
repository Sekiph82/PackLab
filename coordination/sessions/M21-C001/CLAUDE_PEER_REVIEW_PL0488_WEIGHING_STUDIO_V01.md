# CLAUDE_PEER_REVIEW - PL-0488 weighing Studio slice ("Interior from weighing…") - V01

Reviewer: independent Claude reviewer subagent (did not author the code). Base 61c75204 (PR #167 core merged) plus the Studio slice diff:
`core/src/packlab_core/cad_adapter.py` (`cad_shape_top_cap_area`), `core/src/packlab_core/interior_from_weighing.py` (`as_dict(**context)`), `apps/windows-studio/src/packlab_studio/project.py` (`interior_weighing` / `record_interior_weighing`), `apps/windows-studio/src/packlab_studio/measure_view.py` (dialog, worker, Design Model line), `apps/windows-studio/src/packlab_studio/i18n.py`, tests.

## Verdict: PASS (no CRITICAL/HIGH/MEDIUM; 5 LOW)

Synthetic wiring evidence only: not physical validation. PL-0488 stays open (part b neck finish, inner offset surface, owner's real weighings).

## Evidence run by the reviewer
- `tests/studio/test_interior_weighing_view.py` + `tests/core/test_interior_from_weighing.py`: 22 passed.
- Regression: test_measure_design, test_measure_status_wraps, test_measure_steps_off_ui_thread, test_labels_per_part, test_project_parts, test_oval_bottle_family, tests/core/test_cad_adapter*, test_cad_label_surface_analysis: 108 passed.
- Math on real Design Model BREPs via `load_design_model_session`: nominal jars 100x60, 50x80, 200x40: outer V = pi r^2 H and the top cap = pi r^2 exactly. Oval-bottle family revisions (`fit_oval_bottle_on_scan_master`): the cap is the planar neck polygon (451.1 vs ellipse 452.4); consistent synthetic weighings give a 1.000 mm wall, mismatch 0.0.
- Dialog driven with a QTimer: a standard material gives density None; Own density gives material "own" plus the value.
- Real worker thread: the result is stored. A project switch during the work gives "not used - the project changed…" and nothing is stored.
- i18n keys match every new `tr()` literal; the Turkish text keeps all placeholders. Nothing claims measured/physical accuracy; no secrets or owner data.

## LOW findings and disposition (by the author, same PR)
1. `record_interior_weighing` checked only method/provenance; a malformed stored record could raise out of `refresh_project_design`. FIXED: the revision must exist in the project, the five numbers must be finite, inputs/warnings typed, and `record_sha256` must recompute (seal). The Design Model line shows "the stored result is unreadable" instead of raising. Test `test_a_tampered_or_foreign_record_is_refused_and_a_bad_stored_one_shows`; seal check mutation-killed.
2. A non-flat top gives a cap area of 0, so the mouth counts as wall silently. FIXED: a warning is added when the cap area is 0 (not reachable with the current jar/oval families, which always have a flat cap; untested for that reason).
3. The record did not say whether the Body part or the selected Design Model was used. FIXED: `design_model_source` (`body_part` / `selected_design_model`) is in the sealed record; asserted in the test.
4. The real dialog mapping and the worker path are covered only by the reviewer's manual drive. OPEN (LOW).
5. The material value "own" is untranslated in the Turkish line. OPEN (cosmetic).

Accepted known limits: no inner offset surface yet; tube and other families are refused by `load_design_model_session` with its message; the weighing line shows only when its revision is the displayed Design Model.
