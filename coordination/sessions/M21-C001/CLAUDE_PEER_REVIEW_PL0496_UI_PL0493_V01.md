# CLAUDE_PEER_REVIEW - PL-0496 Shipping Case page (A) and PL-0493 draft recovery lows (B) - V01

Reviewer: Claude Code independent peer reviewer (subagent), 2026-11-30. Read-only review; no repo
files edited apart from this record. Builder/tester claims were not relied on; everything below was
re-run or read by the reviewer.

## A) PL-0496 Shipping Case page

Source: branch feat/pl-0496-carton-ui, HEAD 57c71cf8 (worktree povu-mandate-f058dc), diff vs origin/main:
apps/windows-studio/src/packlab_studio/shipping_case_view.py (new), navigation.py, i18n.py,
tests/studio/test_shipping_case_view.py (core carton_case.py already reviewed, V01/V02).

Verdict A: PASS_WITH_FINDINGS (no blocking finding; A1 is worth fixing before owner use).

Evidence (reviewer-run, QT_QPA_PLATFORM=offscreen):
- tests/studio/test_shipping_case_view.py + tests/core/test_carton_case.py: 26 passed.
- tests/studio/test_navigation.py + tests/studio/test_shell.py: 6 passed.
- `pytest tests/studio -k "navigation or i18n or route"` aborts at collection on
  tests/studio/test_reconstruction_execution.py (ModuleNotFoundError test_reconstruction_orchestrator):
  sibling-import collection quirk, not in this diff.
- Hand-check of defaults (62x62x173, 4x3x1, clearance 2, caliper 4, tab 35): inside 250x188x175,
  outside 258x196x191, blank 927x375 mm; McKee with ECT 7 kN/m: 5.874*7000*sqrt(0.004*0.908) = 2478 N.
  The page shows exactly these values (Turkish mode run).
- Every tr() string in shipping_case_view.py is a TURKISH key (scripted check: 0 missing).
- No QWidget method/attribute is shadowed by the view members (scripted dir() check).
- Imports only QtCore/QtGui/QtSvg/QtWidgets: within tools/packaging/qt_module_contract.json.
- Route.SHIPPING_CASE is not in PROJECT_ROUTES (navigation.py:407): usable without a project.
- Geometry/exports come only from packlab_core.carton_case (no duplicated geometry). UI note
  ("nominal design values ... supplier must confirm the die"), "Compression estimate (McKee, not a
  test)" and "Board (declared by the supplier)" are honest; no manufacturing/print-ready claim.
- Invalid input: export buttons disabled, design None, reason shown; export to a non-existent
  directory shows "Export failed: [Errno 2] ..." without an exception.

Findings:
1. MEDIUM - preview never shrinks (shipping_case_view.py:86-89, 177, 180-183). The QLabel size hint
   follows its pixmap, so once the window is enlarged the rendered pixmap pins the label width.
   Measured: resize 1400x1000 -> label 1380x671; resize 700x500 -> label stays 1351x575 (body wider
   than the viewport, horizontal scrolling). The re-render is also driven by the view resizeEvent,
   not the label resize. Fix: preview.setSizePolicy(Ignored, Ignored) (or setMinimumSize(1, 1))
   and re-render on the label resize.
2. LOW - core error codes reach the owner untranslated (shipping_case_view.py:156): the Turkish page
   shows "Bu koli tasarlanamıyor: glue_tab_out_of_range" / "glue_tab_wider_than_panel". Map the few
   CartonCaseError codes to tr() sentences (tab must be >= 3 x caliper and <= 100 mm; tab wider
   than the end panel).
3. LOW - stale export status (shipping_case_view.py:96, 138-178): "Dieline saved: <path>" stays
   visible after inputs change, implying the shown design was saved. Clear status in recompute().
4. LOW - test gaps: no test for the export-failure branch (OSError) or the preview resize; the
   translation test (test_shipping_case_view.py:48-61) checks key presence in English mode only
   (adequate for coverage; does not render Turkish).
5. NIT - Turkish wording: FEFCO 0201 is usually called "Amerikan koli" in Turkish trade
   ("Standart oluklu koli" is understandable); "Açık (düz) kesim" reads better as "Açınım (düz
   kesim)". Other strings (Kalınlık, Yapıştırma kulağı, Kenar ezilme direnci, bıçak kalıbı, bigi)
   are accurate. Route icon SP_DriveHDIcon (navigation.py:137) is a hard-disk glyph.
6. NIT - export writes non-atomically with Path.write_bytes (line 195) and does not enforce the
   .svg/.dxf suffix if a non-native dialog returns a bare name.

Limits: NOT verified in the real app window (offscreen only). No PR/CI run seen for this branch.

## B) PL-0493 draft recovery follow-ups

Source: branch fix/pl-0493-draft-recovery-lows, HEAD db9beed3 (worktree pl0493), PR #75. Diff:
shell.py when_free guard + skip status, i18n.py one string, test_measure_design.py one assertion.
Context: coordination/sessions/M18-C001/CLAUDE_PEER_REVIEW_DRAFT_RECOVERY_OFF_UI_THREAD_V01.md LOWs.

Verdict B: PASS_WITH_FINDINGS.

Evidence (reviewer-run): `pytest tests/studio/test_measure_design.py -k "recovered_draft or
crash_recovery"`: 2 passed, 26 deselected (30.3 s). PR #75 at review time: "Scan tracked repository
for signing material" SUCCESS, "Locked Python quality" not yet concluded.
- Prior LOW 1 (unguarded recovery.inspect() in the QTimer callback) fixed: OSError/ValueError
  (RecoverySession._read raises ValueError for a corrupt/unsupported marker) -> offered=False.
- Prior LOW 2 (status still "waiting" when skipped) fixed: skip now sets a translated status.
- New assertion (test_measure_design.py:951) is not tautological: before the change the status
  stayed "Recover draft: waiting for the step ..." and would fail it.
- Turkish string accurate.

Findings:
1. LOW - the skip message is inaccurate for the unreadable-marker branch (shell.py:1046-1057): it
   says "discarded or saved, or a newer design was made" when the real reason is unreadable recovery
   state. Add "... or the recovery record could not be read" or a separate message.
2. LOW - prior LOW 3 still open: only the "design already on the page" branch is tested; no test
   for the discard/save-supersede branch or the OSError/ValueError branch.
3. INFO (pre-existing, recovery.py:73-90) - inspect() raises AttributeError on a structurally odd
   marker (e.g. a non-dict checkpoint entry); not caught by the new guard. PySide logs it, no crash.

## Not done / limits
- No real-app (computer-use) verification for A or B.
- C (PL-0499/PL-0500) is recorded separately in CLAUDE_PEER_REVIEW_PL0500_SUSTAINABILITY_V01.md.
