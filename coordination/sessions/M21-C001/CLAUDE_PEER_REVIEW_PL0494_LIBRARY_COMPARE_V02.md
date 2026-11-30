# CLAUDE_PEER_REVIEW - PL-0494 Library supplier comparison / shelf lineup - V02

Reviewer: independent Claude Code peer reviewer (did not author the change). Not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
PR: https://github.com/Sekiph82/PackLab/pull/79
Head reviewed: 371f8fe97e45a75f56963b00da8a4f281d05bcf1 (fix commit on top of 10fbcf35, reviewed in V01)
Worktree: .claude/worktrees/pl0494-review (detached, read-only; no repo files edited)

## Verdict: PASS_WITH_FINDINGS

All V01 blocking and recommended findings are resolved, and I verified each one myself. The remaining items are cosmetic or informational.

## Evidence I ran myself

PYTHONPATH forced to the worktree sources, QT_QPA_PLATFORM=offscreen.
- pytest, 86 passed:
  - test_library_compare_lineup.py
  - core/test_packaging_asset.py
  - test_packaging_library_browser.py
  - test_shelf_lineup.py
  - test_supplier_comparison.py
  - test_studio_visual_polish.py (including test_every_page_fits_1280x720_without_horizontal_overflow, which loops over en and tr)
  - test_packaging_library_contact_sheet.py
- ruff check on the 5 touched files: All checks passed. ruff format --diff on the committed blobs: clean.
- mypy on packaging_library_browser.py, packaging_asset.py and i18n.py: no issues.
- PR checks at review time: only the signing-material scan is reported for 371f8fe9 (SUCCESS). I saw no "Locked Python quality" result for this head.
- Probes (scratch scripts outside the repo) using real QTest mouse and keyboard events. Results are below.

## V01 finding status

- F1 RESOLVED. Compare suppliers and Shelf lineup now sit on their own row (packaging_library_browser.py:1031-1035). The 1280x720 test passes for en and tr.
- F2 RESOLVED.
  - The new itemSelectionChanged handler (browser.py:1414-1425) moves current onto the single remaining selected item, and shows "N assets selected." when 2 or more are selected.
  - Create SKU now requires exactly one selected item that is also the current item (browser.py:1479-1486).
  - Real mouse probe: click A, Ctrl+click B gave "2 assets selected.". Ctrl+click B again gave selection [A] with current A and "Selected Bottle A". Ctrl+click A gave "No asset selected.", and Create SKU was refused with "Select exactly one...". An arrow key then gave a single selection that matches current.
- F3 RESOLVED.
  - Only ACTIVE SKUs whose packaging_asset_revision_id equals the exact stored revision are used (browser.py:367-372).
  - One asset with several active SKUs is now allowed. The ShelfLineupPlan 2..12 SKU bound still applies, and its refusal is mapped to readable text.
  - The new test checks the pairing contents: ARCHIVED excluded, revision ids match, 3 plan entries.
- F4 RESOLVED. The dialog has WA_DeleteOnClose, and last_dialog is declared as None in __init__. Probe: 3 opens then close, and 1 open then reject(), left 0 live QDialog children.
- F5 RESOLVED. Tooltips go through tr(). Language is set at shell.py:196, before the pages are built. A test asserts that every new text has a Turkish entry.
- F6 RESOLVED. The re-dump is inside the try. A NaN probe now gives PackagingAssetError packaging_asset_document_invalid.

## Remaining findings (non-blocking)

1. INFO - refresh drops a multi-selection and keeps only the current item. I do NOT consider this blocking:
   - Refresh reloads revisions anyway, so keeping a multi-selection would have to re-check it.
   - The service still refuses stale summaries (library_asset_detail_revision_stale, now mapped to "the library changed; press Refresh and select again.").
   - The behaviour is explicit, not silent data loss.
   Optional: preserve the selected ids on refresh.
2. LOW (cosmetic) - when nothing is selected after a Ctrl+deselect, the current item and the details pane still show the last asset, while the summary reads "No asset selected.". Create SKU is correctly refused, so no action can target the wrong asset.
3. LOW (wording) - the Turkish text for library_asset_detail_revision_stale uses "kitaplik". Everywhere else (7 occurrences) the UI calls the library "Kutuphane" (Ambalaj Kutuphanesi). Suggest using the same term.
4. INFO - supplier comparison refusals are still shown as raw codes. This matches the existing pattern, and only the lineup refusals are mapped. Unmapped lineup codes (for example library_asset_revision_mismatch or shelf_lineup_overall_height_missing) also fall back to the raw code.
5. INFO - after a dialog closes, last_dialog points at a deleted C++ object, so accessing it raises RuntimeError. Only the tests read it, and they read it before closing. Acceptable.
6. INFO - the Ctrl+deselect test drives setCurrentItem(..., Deselect) rather than real mouse events, and uses the magic number data(256) instead of Qt.ItemDataRole.UserRole. My mouse-event probe confirms the same behaviour.

## Not verified
- Real-app (OwnerDev) check of the dialogs, multi-select and Turkish UI on a real display.
- CI "Locked Python quality" for head 371f8fe9 (no result reported at review time).

## Conclusion
PASS_WITH_FINDINGS for the source and tests at 371f8fe9. Acceptance should still record the CI result and the real-app check per policy.
