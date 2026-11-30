# Message lines on every page wrap inside long paths and ids (PR #62, PR #63) - peer review V01

Date: 2026-11-30. Implementer: Claude Code main session. Reviewer: packlab-reviewer subagent
(separate, read-only; three passes: first rollout, follow-up delta, long-id delta). Status:
CLAUDE_PEER_AUDITED_PASS (all three PASS_WITH_FOLLOWUPS, no blocking finding).

## Change
- PR #62 (e7d18b60 + b54e4145, merge b363a96d): `packlab_studio/wrap_label.py` `WrapLabel`
  (word wrap, minimum width 1, zero-width break points after `\ / _ :`, `text()` and copy
  return the original, rich text left alone via the label's text format and
  `QtGui.Qt.mightBeRichText`). Used for 27 message lines: Measure, Exports, Labels, Library
  actions, Packaging Library, Package Families, Scan Master, Scene dock, Model Viewer,
  Build 3D Model, Capture Inbox, Mask Correction, Design Review, Shelf line-up, Settings note.
- PR #63 (0ef0e967, merge 7e8cd76a): also a break point every 16 characters inside a long
  alphanumeric run (a 64-hex revision id was cut off at the edge on the Labels page).

## Evidence
- tests/studio: 583 passed / 3 skipped (#62 head), 584 / 3 (#63); ruff and mypy clean.
- CI "Locked Python quality" and signing-material scan passed on each PR head before merge.
- Reviewer probes (offscreen, real StudioMainWindow, 1400 and 1000 px wide): no converted
  label collapsed or grew absurdly; capture_inbox PlainText honoured.
- Real app (OwnerDev 7e8cd76a, owner project): all pages opened and looked normal; Labels
  model summary now shows the whole 64-hex id on two lines (was cut off at b363a96d);
  Exports authority line wraps.

## Reviewer follow-ups (not done)
- MEDIUM (test): in `test_every_page_line_that_can_show_a_path_wraps` the window-width
  assertion also passes without the fix; only the per-label tests guard the behaviour.
- LOW: no test of Ctrl+C / context-menu copy paths (only `copy_selection`); dragged
  selections may carry zero-width spaces; screen readers get them in the accessible name.
- LOW: a token of 17+ characters may split at 16 when it does not fit the rest of a line.
- LOW: changing a label's text format after setText does not re-process the text.
- Not converted (static text or dialogs): navigation authority_status, project_parts
  confirmation dialog body, design_review captions, disclaimers.

## Limits
- No page was driven to actually produce a long path message in the real app except
  Measure (PR #60/#61) and the Labels/Exports id lines; the other pages were checked for
  normal appearance only. Real Windows high-DPI and other fonts not checked.
