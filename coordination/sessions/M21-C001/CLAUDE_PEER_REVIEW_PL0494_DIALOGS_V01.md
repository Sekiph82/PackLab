# CLAUDE_PEER_REVIEW - PL-0494 dialogs (Turkish UI, column fit) - V01

Reviewer: independent Claude peer reviewer (read-only on the worktree; this file is my only write).
Scope: `git diff 9cdc60fe 5332187c` (branch pl0494-dialogs). These findings are mine, not the builder's or tester's.

## Verdict: CHANGES_REQUIRED

The translation half is correct and well done. The column-fit half does not do what the commit message and the test name say: three assets still do not fit in the 900 px dialog, and the middle elide is never drawn for the three-line header.

## Evidence I ran
- Focused tests (offscreen): `test_library_compare_lineup.py`, `test_supplier_comparison.py`, `test_shelf_lineup.py` -> 18 passed.
- A probe script in the scratch folder (now deleted) that opened the real browser -> compare dialog in Turkish with the two test assets:
  - offscreen: column widths [247, 340, 340]. With the cap removed: [247, 964, 964]. So the new `<= 340` assertion does catch removal of the cap (not tautological).
  - native Windows platform (`QT_QPA_PLATFORM=windows`, grabbed to PNG): widths [111, 340, 340], viewport 848 px, header 56 px tall.
- AST check of the `TURKISH` dict keys: there are no duplicate keys. "Package family" and "Overall height" already had Turkish entries.

## Findings

1. MEDIUM - `apps/windows-studio/src/packlab_studio/supplier_comparison.py:22,174-178` and `packaging_library_browser.py:1474`: three assets still do not fit. On native Windows the Field column is 111 px, so 111 + 3 x 340 = 1131 px against an 848 px viewport in the 900 px dialog. About 2.2 asset columns are visible, up from about 1.5, and three assets still need horizontal scrolling. Defect (1) from the real-app check is improved but not fixed. To fit three columns the cap needs to be about 240 px or less, or the dialog needs to be wider (for example about 1200 px), or the width needs to come from the viewport (`(viewport - col0) / n`, with a minimum).

2. MEDIUM - `supplier_comparison.py:157` (`setTextElideMode(ElideMiddle)`): the elide does not take effect for these headers. The header text has three lines (`name\nid\npackaging-asset:<64 hex>`). In the native render the revision line is center-aligned and clipped at both ends with no ellipsis, for example `t:cf384ad51b3c...d35853` with no "packaging-asse" prefix and no hash tail. A user sees a bare slice of the hash that looks like a complete id, which is worse for traceability than a visible "…". The full id is still in the header text and the tooltip (`:155`), so nothing is lost from the data. Fix: build the visible header line yourself (for example `packaging-asset:cf384ad5…<last 8>`) and keep the full id in the tooltip. Note that this would break `tests/studio/test_supplier_comparison.py:125`, which asserts the full id is in the header text; changing it to check `toolTip()` or the report object would keep the exact id covered.

3. LOW - `tests/studio/test_library_compare_lineup.py:139`: the test name says "fit_three_assets", but `_view` creates only two assets and the test only asserts each column is `<= 340`. It never checks that three columns fit the dialog viewport, so it could not have caught finding 1. Either add a third asset and assert that the sum of column widths is at most the viewport width after `processEvents`, or rename the test.

4. LOW - `test_library_compare_lineup.py:148-151`: `table` and `lineup` are read after `last_dialog.close()` on a `WA_DeleteOnClose` dialog. This works only because no event loop runs between close and the asserts, which makes it fragile. Asserting before `close()` would be safer. Language state does not leak: `set_language("en")` is in `finally`.

5. LOW - `test_library_compare_lineup.py:120-134` (`test_new_texts_have_turkish`): the commit adds 17 new `tr()` keys, but this completeness test does not list them. The new test checks only four of them (authority, Field, Supplier name, Provenance, plus the lineup authority and `asset`). Adding the new keys there, or deriving them from `_FIELDS`, would prevent silent English fallbacks.

6. INFO - `i18n.py:922` (`"asset": "varlık"`): this generic one-word key is global. `translate_widget_tree` would also translate any button or label whose whole text is exactly "asset". I found no current collision (the only `tr('asset')` call is `shelf_lineup.py:227`), and "varlık" matches the existing "{count} varlık seçildi". It is acceptable, but a more specific key would be safer.

7. INFO - Turkish quality and preserved meaning: the authority banner (TANIMLAYICI KARŞILAŞTIRMA · BAĞLAYICI DEĞİL · SIRALAMA VEYA ÖNERİ YOK), the limitation sentence (eligibility -> uygunluk, compliance -> mevzuata uyum, suitability -> elverişlilik) and the lineup banner and tooltip (ŞEMATİK ÖNİZLEME · ÜRÜN GEOMETRİSİ DEĞİL · RAFA SIĞMA ONAYI DEĞİL) keep the non-authoritative, no-ranking and no-certification meaning. "BAĞLAYICI DEĞİL" (not binding) is a fair rendering of NON-AUTHORITATIVE; "YETKİLİ KAYNAK DEĞİL" would be more literal. Enum values (USER_DECLARED, BOTTLE, ACTIVE, SCREW_CAP), units and ids stay untranslated, which is correct for traceability. The revision and asset ids are unchanged in the shelf-lineup rows and the comparison cells.

8. INFO - Resize order is correct: `resizeColumnsToContents` -> cap -> `resizeRowsToContents`, so row heights are computed at the capped width. `setWordWrap(True)` covers the capped cells, and the current two-line cell values fit within 340 px without wrapping.

## Not verified
- I did not run CI or GitHub Actions for this commit.
- My screen check was my own native grab of the dialog with two synthetic assets, not the coordinator's real-app session with three assets.
