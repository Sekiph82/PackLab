# CLAUDE_PEER_REVIEW - PL-0494 Library supplier comparison / shelf lineup - V01

Reviewer: independent Claude Code peer reviewer (did not author the change). Not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
PR: https://github.com/Sekiph82/PackLab/pull/79
Base: a369b6bd  Head: 10fbcf35757f4293b8087f13816a326b3c064ea5 (single commit)
Worktree: .claude/worktrees/pl0494-review (detached, read-only; no repo files edited)

## Verdict: CHANGES_REQUIRED

One regression in accepted behaviour (Finding 1) blocks acceptance. The identity/rebuild core is sound.

## Evidence I ran myself

Python .venv, PYTHONPATH forced to the worktree core/src, apps/windows-studio/src and root (I confirmed the imports resolve to the worktree; the editable install points at the Desktop checkout). QT_QPA_PLATFORM=offscreen.

- pytest test_library_compare_lineup.py, core/test_packaging_asset.py, test_packaging_library_browser.py, test_shelf_lineup.py, test_supplier_comparison.py: 71 passed.
- pytest on every studio test that mentions library browser/selection/i18n (12 files): 92 passed, 1 skipped, 1 FAILED: test_studio_visual_polish.py::test_every_page_fits_1280x720_without_horizontal_overflow, AssertionError ("en", Route.LIBRARY), the horizontal scrollbar is visible.
- The same test on a clean git archive export of base a369b6bd: 1 passed. So the PR causes the failure.
- ruff check (5 touched files): All checks passed. ruff format --diff on the committed blobs: clean. (The working copy shows CRLF-only diffs from autocrlf; that is not a defect.)
- mypy on packaging_library_browser.py, packaging_asset.py, i18n.py: no issues.
- PR CI at review time: "Locked Python quality" still IN_PROGRESS. Signing-material scan: SUCCESS.
- Ad-hoc probes (scratch scripts outside the repo) for rebuild edge cases and the UI behaviour. Results are cited below.

## Findings

1. HIGH - layout regression: the Library page overflows 1280x720.
   packaging_library_browser.py:1000-1001 adds two more buttons to the single top toolbar row. The accepted test test_studio_visual_polish.py:180-195 now fails for ("en", LIBRARY): the horizontal scrollbar appears. It passes on the base commit. The PR body says "existing library/comparison/lineup tests pass", but this accepted UI test was not run or not reported. Fix: move the two buttons to a second row or the filter row, or shorten the labels. Then re-run the test for both en and tr.

2. MEDIUM - with ExtendedSelection, the "current" item and the "selected" items can now differ.
   packaging_library_browser.py:957, 1037-1038, 1379-1390, 1438-1441. The details pane, the "Selected X" text, the selection_changed signal, Create SKU and refresh preservation all use currentItem(). Probe: click A, Ctrl+click B, then Ctrl+click B again. selectedItems = [A], but current = B, the summary reads "Selected Bottle B", and Create SKU would act on B even though B is not selected. Under SingleSelection this state could not happen. Also, refresh keeps only the current item, so a multi-selection is silently lost on refresh. Fix: drive details and Create SKU from the selection (for example, only when exactly one item is selected and it is the current one, or disable Create SKU for 0 or 2+ selected), and add a test.

3. MEDIUM - shelf lineup pairing.
   packaging_library_browser.py:352-366, 1411-1423.
   a) Every SKU of the exact revision is included, including ARCHIVED and INACTIVE ones. A probe with 2 assets, each with one ACTIVE and one ARCHIVED SKU, produced 4 entries. Decide on a policy, for example exclude ARCHIVED or label the status, and test it.
   b) The 12 limit counts SKUs, not assets. The UI text says "2 to 12 assets". 3 assets with 5 SKUs each are refused with the raw code shelf_lineup_requires_2_to_12_skus, which contradicts the wording. Also, one asset with 2 or more SKUs is refused by len(summaries) < 2 even though the plan could be built.
   c) An asset whose SKUs reference an older revision gets "library_asset_has_no_sku", which is misleading. It means "no SKU for the current revision".
   The new UI test checks only that the widget exists (one SKU per asset). It never checks the entries, their order or their pairing.

4. LOW - a new dialog is leaked on every click.
   packaging_library_browser.py:1425-1436. The QDialog is parented to the view, has no WA_DeleteOnClose and is never deleted. Probe: 3 lineup opens left 3 live QDialog children. self.last_dialog keeps only the newest one, and it is not declared in __init__ (an AttributeError before the first open). Set WA_DeleteOnClose, or reuse or delete the previous dialog, and declare the attribute as None in __init__.

5. LOW - two of the new Turkish entries are dead.
   i18n.py:710 and :712 (the tooltip strings) are never shown. packaging_library_browser.py:949 and :952 call setToolTip() without tr(), and translate_widget_tree does not translate tooltips. The button labels, messages, dialog titles and "Close" are translated (through the tree walk or tr()). The dialog content (the comparison table and lineup labels from the existing widgets) stays English in Turkish mode. That is pre-existing, but it is now user-visible. Error suffixes are raw codes, consistent with the existing pattern. The Turkish wording itself is correct.

6. LOW - the error contract of packaging_asset_from_canonical_json leaks.
   packaging_asset.py:673-676. The final json.dumps(doc, allow_nan=False) is outside the try. A document with NaN in a key the model does not use (for example authority_semantics set to NaN) raises a plain ValueError instead of PackagingAssetError (probe confirmed). This cannot be reached from the store path, because _parse_asset_entry already re-dumps with allow_nan=False. Move it inside the try.

7. INFO - identity safety: this is good.
   Probed packaging_asset_from_canonical_json. Exact round trip: accepted, same revision. Integer measurement values (500 versus 500.0): refused, not_canonical. Missing constant key, flipped physical_accuracy_verified, an extra top-level, nested or provenance key, and reordered field_provenance: all refused. Bool/enum/type errors, an empty object, an empty array and non-JSON: refused, document_invalid. Key order and whitespace in the text are accepted, because the check compares against a re-dump of the parsed doc, not the raw text. A duplicate-key text is accepted with a different revision_id. Both are harmless here, because the store re-canonicalises on load (packaging_library_audit.py:863-878), and PackagingLibraryBrowserService._assets (packaging_library_browser.py:367-381) refuses stale summaries (asset id missing or revision differs) and refuses a rebuilt revision that does not equal the stored one. No reconstructed-differently asset can reach either widget. Suggested hardening, not blocking: say in the docstring that callers must compare revision_id, as the browser does.

8. INFO - test gaps (no tautologies found).
   The compare test does assert the revision ids against the summaries. Still missing: a browser-level stale-summary refusal (store changed after listing), a revision-mismatch path, multiple SKUs per asset, more than 12 SKUs, the Ctrl+deselect behaviour, a Turkish-mode check of the new strings, and the 1280x720 fit (already covered by the failing test in Finding 1).

## Not verified
- Real-app (OwnerDev) check of the dialogs, keyboard multi-select and the Turkish UI on a real display.
- Final CI result of "Locked Python quality" (in progress at review time; Finding 1 suggests it may fail if that suite runs the layout test).

## Required before PASS
Fix Finding 1 and show test_studio_visual_polish passing for en and tr. Address Finding 2 (with a test) and Finding 3 (policy plus a test of the pairing contents). Findings 4-6 are recommended.
