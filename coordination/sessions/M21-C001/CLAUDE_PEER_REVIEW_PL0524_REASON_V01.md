# CLAUDE_PEER_REVIEW PL-0524 follow-up (PR #132): disabled closure button says why, V01

- Reviewer: independent Claude Code reviewer subagent (did not author the change).
- Scope: PR #132, branch `feat/pl-0524-closure-disabled-reason`, head `2ae95792`, base `origin/main` `70e77f65`.
- Files changed (3, +68/-0): `apps/windows-studio/src/packlab_studio/measure_view.py`,
  `apps/windows-studio/src/packlab_studio/i18n.py`, `tests/studio/test_closure_thread_view.py`. Nothing else changed.

## Verdict: PASS (one LOW non-blocking finding; CI "Locked Python quality" NOT_VERIFIED at review time)

## What was checked

| Case | Result |
|---|---|
| No Design Model (`design is None`) | disabled; tooltip, accessible description and visible hint = "No Design Model yet: fit one first (4. Fit Design Model)." (`measure_view.py:501-502`). The referenced label matches the real button (`measure_view.py:212`). |
| Lofted (`FamilyDesign`, non-`DesignState`) | disabled; lofted reason (`measure_view.py:503-507`). |
| Revolved (`md.DesignState`) | enabled; tooltip, accessible description and hint cleared, hint hidden (`measure_view.py:508-513`). |
| During fit | button forced disabled by the existing fitting block (`measure_view.py:514-529`); see F1. |
| Language | language is applied at construction (`shell.py:199-200`, restart to change); `tr()` is evaluated on every `_sync_buttons`, so tooltip/hint follow the active language; `translate_widget_tree` re-running `tr()` on an already Turkish hint is a no-op. Verified in a Turkish-started window. |
| Layout 1280x720 (en + tr, none + lofted reasons) | window stays 1280 wide; hint stays inside its parent (en 594/618 px, tr 654/678 px), wraps to 40 px for the lofted text after relayout; controls column `minimumSizeHint` width identical with hint shown or hidden (en 636, tr 696), so the hint adds no width. The controls scroll area already shows a horizontal scrollbar at 1280x720 (column min 636/696 > viewport 416): pre-existing, not introduced here. |
| Turkish wording | "oturtun / 4. Tasarım Modelini oturt" matches the existing button translation (`i18n.py:337`); "Tasarım Modeli", "dönel", "loft" consistent with existing entries. Natural. (Some older entries use "uydur" for fit, e.g. `i18n.py:684,698`; pre-existing inconsistency, the PR follows the button label, which is the right choice.) |
| Authority / units / provenance | UI-only change; no Scan Master / Design Model / PackScan data path, metric or provenance touched. |

## Findings

- F1 LOW (non-blocking), `apps/windows-studio/src/packlab_studio/measure_view.py:500-529`: the reason is computed
  before the fitting block, so while a fit runs over an existing revolved `DesignState` the closure button is
  disabled with an empty tooltip/accessible description and hidden hint, i.e. a disabled control without a reason
  (with `design is None` during a first fit, the "fit one first" text is shown, which is acceptable). Consistent
  with the other controls disabled during fit (none of them explain either), and the fit status line reports the
  running fit, so not blocking. Optional: set a "Fitting in progress…" reason inside `if fitting:`.
- F2 INFO, `tests/studio/test_closure_thread_view.py:117-155`: the test does not cover the during-fit state
  (consequence of F1). It restores the global language in `finally` (`i18n.set_language("en")`), so no leak.

## Evidence (reviewer-run, own worktree `.claude/worktrees/pr132r` at `2ae95792`)

- `pytest tests/studio/test_measure_design.py tests/studio/test_closure_thread_view.py tests/studio/test_studio_visual_polish.py tests/studio/test_measure_status_wraps.py`: 56 passed (64.6 s).
- `ruff check core apps server tools tests`: All checks passed.
- `mypy --no-incremental core apps server tools`: Success, no issues in 359 source files.
- `tools/ci/ci_data_safety.py --check-signing-secrets`: `PACKLAB_CI_DATA_GUARD=PASS`.
- `gh pr checks 132`: "Scan tracked repository for signing material" pass; "Locked Python quality" in progress
  (run 47290507819) at review time: NOT_VERIFIED by this review.
- Mutation probes on `test_disabled_closure_button_says_why`, each killed (1 failed), source restored by
  `git checkout` after each, worktree clean afterwards:
  M1 drop `closure_hint.setVisible`; M2 drop `setAccessibleDescription`; M3 change Turkish lofted text;
  M4 `if self.design is None` -> `if False`; M5 enabled reason "" -> "x"; M6 drop `closure_hint.setText`;
  M7 tooltip always "".
- Layout probe (scratch test, deleted): StudioMainWindow started in en and tr via settings file, Measure & Design
  page at 1280x720, none and lofted reasons, geometry assertions above all passed.

## Limits

- Offscreen Qt platform renders no glyphs, so the visual wording was checked as strings and geometry, not as
  rendered text; no real-app screenshot on the owner desktop was taken by this reviewer.
- 150% DPI scaling and other window sizes not probed for this label.
- CI "Locked Python quality" was still running.
