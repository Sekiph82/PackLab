# CLAUDE_PEER_REVIEW PL-0488 (b) Studio slice, commit 57cb6c6b (V01)

Reviewer: independent Claude reviewer (own findings; not CHATGPT_AUDIT / CODEX_PEER_REVIEW).
Tests run: tests/studio/test_neck_finish_view.py + tests/core/test_neck_finish_match.py -> 171 passed (6.6 s).

## Verdict: PASS_WITH_FOLLOWUPS

Verified OK
- Sampling: measure_view.py neck_finish_match samples profile.domain every 0.5 mm, both ends included (count>=2); scale_state passed from session.model, core refuses non-METRIC_UNVERIFIED.
- Seal: project.py record_neck_finish recomputes sha256 over json.dumps(sort_keys=True) of the record minus record_sha256; matches core (core adds allow_nan=False; project checks the 4 numeric fields finite, so equivalent for sealed records). Also checks method, provenance, status, revision in project's design_model_revisions, non-empty candidates.
- Body-first pick: part_design_model("body") else selected_design_model; source recorded as body_part / selected_design_model.
- Refusals: no project, no Design Model (no dialog), cancel -> None -> nothing stored, empty/blank/non-numeric/negative rows -> typed catalogue_* error in status, no-neck -> no_narrow_neck; revision unchanged in tests.
- Threading: work() only uses captured document/finishes/revision_id/source; no widgets or QSettings. Settings written on UI thread before work. done() runs on UI thread via _background (stale-project guard exists there).
- UI wiring: neck_button enabled in _sync_buttons and disabled while fitting, same as weighing_button. Result shown only when design_model_revision_id equals the current record, so a stale match never displays.
- i18n: all new keys unique (one "Neck finish…" key), "Name" reused existing key. Turkish text fine.
- Hygiene: no owner data, paths or built-in standard table in the diff; catalogue only in per-user QSettings.

## Findings
- LOW (measure_view.py ~1060): the catalogue is persisted to QSettings before the match runs, so a catalogue that then fails (no neck, non-metric scale) is still saved. Arguably desirable (owner does not retype), but contradicts "cancel/refusal -> nothing stored" if read strictly; only cancel and bad rows avoid saving. Document or move the setValue into done().
- LOW (tests): no test for the non-metric scale-state refusal passthrough, nor for the real worker-thread path (view.background=True); tests exercise the in-place _run branch only. Core covers scale refusal, but the Studio passthrough of session.model.scale_state is untested.
- LOW (tests): no test that a catalogue persisted in QSettings is pre-filled into the dialog on second open beyond the stored-value assertion (acceptable), and the ask_neck_catalogue QTableWidget dialog itself is untested (monkeypatched out).
- LOW (project.py ~1405): validation of candidates is shallow (non-empty list only); malformed candidate entries are handled at display time by _neck_text's except clause (tested). Acceptable since the seal covers content.
- LOW: _neck_catalogue accepts comma decimals; "1,234" thousands style would parse as 1.234 mm. Negligible for mm values.

No HIGH or MEDIUM findings. Tests are not tautological: expected matches derive from a synthetic profile with independent T/H and the tamper cases mutate sealed fields.
