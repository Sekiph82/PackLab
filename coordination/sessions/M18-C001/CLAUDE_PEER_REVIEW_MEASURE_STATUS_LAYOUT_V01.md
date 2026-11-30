# Measure page: long status text layout (PR #60, PR #61) - peer review V01

Date: 2026-11-30. Implementer: Claude Code main session. Reviewer: packlab-reviewer subagent
(separate, read-only; inspected the diff and ran probes). Status: CLAUDE_PEER_AUDITED_PASS
(both verdicts PASS_WITH_FOLLOWUPS, no blocking finding).

## Change
- PR #60 (a2dbc63f, merge 1374c053): `_StatusLabel` in `measure_view.py` adds zero-width
  spaces after `\ / _ :` so a saved-file path wraps; `text()` returns the original; minimum
  width 1. Before: the path was the label's widest word and widened the right column.
- PR #61 (c406c363, merge 6dfdcd7d): model viewer minimum height 260, stretch 3; `results`
  label inside a frameless QScrollArea (stretch 1), so long texts no longer squeeze the model.

## Evidence
- tests/studio: 579 passed / 3 skipped (#60), 580 passed / 3 skipped (#61); ruff, mypy clean.
- CI "Locked Python quality" and signing-material scan passed on both PRs before merge.
- Reviewer probe (offscreen, real StudioMainWindow): old layout page minimum hint 1664x904,
  viewer 76 px high at 1400x800; new layout 742x370, viewer 341 px. New test fails on the
  old `measure_view.py`.
- Real app (OwnerDev 6dfdcd7d, owner project, Assembled part): after 4. Fit Design Model the
  status wraps inside the window, the path breaks at separators, the model stays visible
  and the results scroll.

## Reviewer follow-ups (not done)
- LOW: `_StatusLabel.clear()`/`setNum` would leave the stored text stale (never called today).
- LOW: viewer minimum 260 is below the viewer's own hint (302); redundant except when squeezed.
- LOW: test imports the `window` fixture from another test module.
- Same unbroken-path risk in other labels: engineering_export.py, labels_view.py (selectable),
  library_actions.py, build_model.py status, model_viewer.py "Loading ...".
- Not checked: high-DPI/other fonts, screen readers (zero-width spaces in accessible name).

## Limits
- Each test press of Fit after an app restart wrote a new Scan Master and Design Model
  revision in the owner project (project revision 31 -> 35); values unchanged
  (OVAL 61.5 x 34.3 x 172.5 mm_unverified). Not caliper-verified.
