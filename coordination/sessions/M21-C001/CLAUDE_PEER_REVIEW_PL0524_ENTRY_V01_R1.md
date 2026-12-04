# CLAUDE_PEER_REVIEW PL-0524 Studio entry and export V01-R1 (fix verification)

## Summary

- **Task:** PL-0524, closure thread Studio entry point and STEP + GLB export (PR #128).
- **Reviewer:** independent Claude Code peer reviewer, not the author. Findings below are my own; builder claims were re-checked, not copied.
- **Prior review:** `CLAUDE_PEER_REVIEW_PL0524_ENTRY_V01.md` (CHANGES_REQUIRED), recorded at e46b24d2.
- **Reviewed head:** e05ff667eaac56784f4985f507c8ddcc80dea23b (one fix commit on e46b24d2; touches closure_thread_export.py, closure_thread_view.py, measure_view.py, the PL-0524 doc and both test files).
- **Verdict: PASS.**
- PL-0524 stays `[ ]` until the coordinator records acceptance. This review does not edit `TASKS.md`.

## Evidence (reviewer-run, detached worktree at e05ff667)

Run conditions: venv python, `PYTHONPATH=".;core/src;server/src;apps/windows-studio/src"`, `QT_QPA_PLATFORM=offscreen`, `-p no:cacheprovider`, basetemp and helper scripts under `.claude/scratch/pl0524er1` (deleted afterwards).

- Same focused + regression set as V01 (closure export/profile, cad_step_export, roundtrip, pl0390 parse, mesh, STL, STEP import, export manifest, closure dialog, measure_design, measure_status_wraps, measure_steps_off_ui_thread, studio_visual_polish): **146 passed** (V01: 142; +4 new tests in this set).
- Reordered (closure export first, then STEP export, roundtrip, pl0390): 21 passed.
- `ruff check core apps server tools tests`: all checks passed. `mypy --no-incremental core apps server tools`: no issues in 358 source files.

## V01 findings re-checked

| V01 finding | Fix | Reviewer check |
|---|---|---|
| M1 tautological dirty check | `view.dirty = False` before attach (`tests/studio/test_closure_thread_view.py`) | V01 surviving mutant 6 (`_closure_attached` sets `self.design` without `_adopt`) now **killed** (1 failed). |
| L1 gating untested | new `test_closure_button_stays_disabled_for_a_lofted_family_design` (also direct `open_closure_dialog` refused) | V01 surviving mutant 5 (button enabled for any design) now **killed** (1 failed). |
| L2 provenance dropped | `bottle_finish_provenance`, `owner_measured`, `cap_thread` in JSON and GLB extras | Own probe: every per-value `unit`/`scale_state`/`provenance` in the export equals the recorded Design Model parameter, same key set; `cap_thread` equals the recorded value; `owner_measured == ["t_diameter"]`. |
| L3 OCCT failures | `loft.IsDone()` -> `closure_thread_loft_failed`; option set return values checked -> `closure_thread_step_option_configuration_failed`; dialog shows `Refused: <code>` | Own probe with a proxy `Interface_Static` whose `SetIVal_s("write.step.assembly", 0)` fails after both `SetCVal_s` succeeded: raises the new code, statics restored to ('MM', 'Open CASCADE STEP translator 7.9', 2), no files left. |
| I1 stale/saved state, temp name | `stale_codes`, `source_revision_saved` in JSON; unique `NamedTemporaryFile` (delete=False, closed immediately) inside the lock | Temp file is created after `previous` is captured and before the `try`; the `finally` restores the three statics and unlinks it. Own probes: option failure and forced reopen failure both leave the folder empty and statics restored. Builder test keeps a user `.packlab-closure-thread.step.tmp` untouched. |

### Determinism and interleaving

- Two separate interpreters plus one interpreter that first ran cad_step_export + roundtrip tests (11 passed), then exported and ran the failure probes, then ran cad_step_export + roundtrip + pl0390 again (12 passed): identical hashes everywhere. STEP dcec45a1... (unchanged from V01), GLB 7e12e9ad..., JSON 92509af0... (changed only by the new metadata fields).

## Residual (non-blocking)

- **Low:** `core/src/packlab_core/closure_thread_export.py:197` indexes `item["unit"]`, `item["scale_state"]`, `item["provenance"]` directly. A hand-edited parameter that still has `value` (so `finish_from_model` passes) but lacks one of those keys raises `KeyError`, not `ClosureThreadError`, and the dialog only catches `ClosureThreadError`/`OSError`/`ValueError`. Models produced by `attach_closure_thread` always carry these keys. Suggest mapping to `closure_thread_parameter_malformed` in a follow-up.
- V01 info items about overlapping (unfused) bodies and finish-local frame remain documented limits.

## Limits

- Synthetic fixture values only; no physical accuracy, seal performance or mould suitability is shown.
- Offscreen Qt only; no visible-screen or real-app check by this reviewer.
- No GitHub Actions run inspected for e05ff667.
