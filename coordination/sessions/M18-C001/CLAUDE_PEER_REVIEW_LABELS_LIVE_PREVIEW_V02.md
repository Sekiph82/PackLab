# CLAUDE_PEER_REVIEW - Labels live preview (PR #54)

Recorded by the main session from the independent reviewer's hand-back reports (the reviewer
agent could not write files). Reviewer: packlab-reviewer, separate from the author.

- V01 CHANGES_REQUIRED: H1 labels made in the Assembled fallback / Part None were never
  persisted (lost on reopen, part switch, undo/redo); M1 previous project's model stayed
  open after a project switch; M2 stale preview after a document closed; M3 preview
  recomputed label points on every action (2.4 s per redraw on the oval); L1-L5.
  Passed: frame/orientation, label side, no mirrored text, back labels hidden, camera
  handling, placed Body + Closure composite unchanged.
- V02 PASS: H1 fixed (labels saved under the "assembled" slot, restored on reopen / part
  switch, STALE + Re-apply after a model change; invalid documents refused or reported);
  M1, M2, M3 (81 ms redraw), L1 fixed. Reviewer tests: 40 passed, 1 skipped.

After V02 the main session fixed N1 (Part None <-> Assembled re-opened the model and rebuilt
every label, 11.9 s); that small change is covered by the extended test but was not
separately reviewed. Head a00ae97b: Locked Python quality SUCCESS, signing scan SUCCESS;
local tests/studio 542 passed, 3 skipped.

Follow-ups: N2 adding a label while saved ones are stale overwrites them; N3 suggest/add on
the oval take 2.4 s / 5-7 s on the UI thread; N4 raw Python error text for tampered label
documents; N5 two label sets possible on one model; N6 stale status after a project switch;
L2 default wrap label on a round jar faces away from the default camera; L3; L5.
