# CLAUDE_PEER_REVIEW - one-press Fit Design Model (PR #52)

Recorded by the main session from the independent reviewer's hand-back reports (the
reviewer agent could not write files itself). Reviewer: packlab-reviewer, separate from the
author (main session). Head reviewed: working tree later committed as `c990f6c4`.

## V01 - CHANGES_REQUIRED

- HIGH H1: Fit on a freshly loaded, not yet isolated model fitted the project's old Scan
  Master and saved it as the loaded part's Design Model.
- MEDIUM M1: Save claimed "already saved ... now the project's current Design Model" after
  that revision was undone.
- MEDIUM M2: promoted-frame identity went stale on undo / project switch (dead-end message,
  or a silent fit of an older Scan Master).
- MEDIUM M3: the section fit runs on the UI thread (7.6 s at 40k vertices, 13-14 s at 400k).
- MEDIUM M4: every Fit press appended a duplicate Design Model revision.
- LOW L1-L8: standalone Promote after Fit; frame carried across projects; old drafts on a
  loft; Apply with unchanged values; refusal texts for handle / 25 deg tilt; large round
  scan falling back to the loft; dead and missing i18n strings; test gaps.

Passed in V01: no shape choice or tick remains; records never claim an owner confirmation
(`classification_source: software_detected, owner_confirmed: false`); METRIC_UNVERIFIED and
DEFERRED_OWNER_VALIDATION unchanged; `scan_master_to_design_matrix` verified numerically
(median 0.09-0.11 mm to the loft on tilted, rotated synthetic bottles); shape coverage
(round, straight jar, oval, flat bottle with wide neck, rounded rectangle, square, partial).

## V02 - PASS (with follow-ups)

Reviewer re-probed with own scripts: H1, M1, M2, M4, L1 fixed; L2 closed (a model opened in
another project is refused). Tests run by the reviewer: 53 passed (measure design, oval
bottle family, project parts) + 18 passed (package families, labels per part, closure
workflow).

Follow-ups to carry (not blocking):

- M3: move the section fit to the worker/JobManager pattern (UI freezes 8-14 s).
- N1: Fit cannot return to the pure fit after a saved edit without Undo.
- N2: unapplied spin edits are ignored by the "already fitted" short-circuit.
- N3: contradictory "press Save" advice after undoing a loft fit.
- N4: Promote button on a frame whose Scan Master was undone shows the bare append-only text.
- N5: wording for a model loaded with no project open; unreachable "no project open" branch.
- N6: stale test comment "(Fit disabled)".
- L3-L8 from V01.

CI on `c990f6c4`: Locked Python quality SUCCESS, signing-material scan SUCCESS.
Not verified by anyone yet: the real OwnerDev app on the owner's project (to be done by the
main session after deployment, with screenshots).
