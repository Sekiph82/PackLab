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

## R1 - re-review of 44d80fbe (on 5332187c)

### R1 verdict: PASS_WITH_FINDINGS

All five V01 findings are addressed, and the defects found in the real-app check are fixed. Three assets now fit the 900x600 dialog, and the revision header is a readable head…tail form with the full id in the tooltip. One rendering flaw remains: the first fit when the dialog opens uses a stale viewport (R1-1). It is cosmetic and does not lose traceability, so I don't consider it blocking, but it is worth fixing.

### R1 evidence (my own runs)
- Focused tests (offscreen), the same three files: 19 passed.
- Native Windows probe (`QT_QPA_PLATFORM=windows`): the real browser compare dialog in Turkish, opened at 900x600, then resized. Grabbed to PNG; all scratch is deleted.
  - 3 assets at 900: widths [111, 160, 160, 160], sum 591, viewport 848, no horizontal scroll. All three columns are visible.
  - 3 assets resized to 1400: [111, 221, 221, 219], sum 772, viewport 1230. Each column is limited to its content width, which is correct.
  - 3 assets resized to 700: [111, 179, 179, 179], sum 648, which equals viewport 648. This is exactly the share.
  - 6 assets at 900 and 700: columns stay at the 160 px floor and scroll sideways, as intended.
- The header's last line is `packaging-asset:cf384ad5…718598eb`. The tooltip holds the exact full revision id, and both tests now assert that.

### V01 findings status
- V01-1 (three assets don't fit): FIXED (`supplier_comparison.py:199-209`, sharing the viewport width with a minimum).
- V01-2 (elide had no effect): FIXED. `_short_revision` (`supplier_comparison.py:26-31`) builds the visible head…tail. `ElideMiddle` is removed. The exact id is in the tooltip, and `test_supplier_comparison.py:125` now checks `toolTip() == revision_id`.
- V01-3 (test name vs. what it checks): FIXED. The new test `test_three_assets_fit_the_comparison_dialog_with_short_revision_headers` creates three assets and asserts the summed column widths are at most the viewport width. The 5332187c cap would fail it (247 + 3 x 340 > 854 offscreen), so it is not tautological.
- V01-4 (reads after close): FIXED. The asserts now run before `close()`.
- V01-5 (completeness test missing keys): FIXED. The new keys are listed, and the `_FIELDS` labels are derived.

### Remaining findings
R1-1. LOW - `supplier_comparison.py:192,207-209`: the first fit when the dialog opens uses a stale viewport. `_fit_columns` runs in `__init__` and in the widget's `resizeEvent`. `_show_dialog` calls `resize(900, 600)` while the widget is still hidden, so the table viewport has not been laid out yet, and no new resize arrives after `open()`. In the native run at 900 px, the columns open at the 160 px floor although the share is (848 - 111) / 3 = 245 and the content needs 221. As a result the short revision line is still clipped at both ends on first open (`aging-asset:cf384ad5…71859`), with 257 px of empty space to the right. Resizing the dialog later gives the correct widths (179 at 700 px, 221 at 1400 px). Fix: also call `_fit_columns` on `showEvent` or on the table viewport's resize (an event filter on `self.table.viewport()`), or defer it with `QTimer.singleShot(0, ...)`. The new test cannot catch this because it asserts only `sum <= viewport`. Adding `min(content, share)` per column after show would catch it.

R1-2. INFO - `_MIN_COLUMN_WIDTH = 160` (`supplier_comparison.py:23`) is narrower than the short header line (about 221 px native), so with many assets the revision line is clipped at both ends again. The full id remains in the tooltip. Using the header's short-line width as the floor, or left-aligning the header, would keep the visible head…tail intact.

R1-3. INFO - In the 6-asset run at 1400 px, the horizontal scrollbar maximum was 117 although the column sum (1227) is below the viewport (1230). This looks like the same ordering issue as R1-1: the widget resizes before the table viewport. It is cosmetic.

V01-6 to V01-8 (INFO) are unchanged. Not verified: CI or GitHub Actions for 44d80fbe.

## R2 - re-review of 2f34d8ed (on 44d80fbe)

### R2 verdict: PASS

R1-1 is fixed, and that was my only remaining LOW finding. R1-3 is also gone. R1-2 stays INFO.

### R2 evidence (my own runs)
- Focused tests (offscreen), the same three files: 19 passed.
- Native Windows probe (`QT_QPA_PLATFORM=windows`): the real browser compare dialog in Turkish, first open at 900x600, then resized and closed. All scratch is deleted.
  - 3 assets, first open at 900: widths [111, 221, 221, 219], which equal the content widths. Sum 772, viewport 848, no horizontal scroll. The short revision line is no longer forced down to the 160 px floor (it was in R1).
  - 3 assets at 1400: unchanged at the content widths. At 700: [111, 179, 179, 179], sum 648, which equals the viewport.
  - 6 assets at 900 and 700: the 160 px floor plus sideways scrolling, as intended. At 1400: 186 each, sum 1227 against viewport 1230, and the scrollbar maximum is now 0 (R1-3 is resolved).
  - Closing the dialog and running the event loop gave no errors from the viewport event filter during teardown.

### Status
- R1-1 (stale first fit): FIXED. `supplier_comparison.py` installs an event filter for Resize on `table.viewport()` and calls `_fit_columns` from it. `test_library_compare_lineup.py:198-200` asserts that each column equals `min(content, max(160, share))` against the opened dialog's viewport.
- R1-2 (INFO, 160 px floor below the header line width with many assets): unchanged. The full id stays in the tooltip.
- R1-3 (INFO, stale scrollbar maximum): no longer seen.

Not verified: I did not run a mutation check showing the new assertion fails on 44d80fbe's resizeEvent-based fit under offscreen. CI and GitHub Actions for 2f34d8ed were not checked.
