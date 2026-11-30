# CLAUDE_PEER_REVIEW - PL-0497 shrink/stretch sleeve label and lay-flat dieline - V02

Reviewer: independent Claude peer reviewer (did not author the change). Findings are my own; I re-ran all evidence below and did not rely on builder/tester claims.
PR: https://github.com/Sekiph82/PackLab/pull/80, head 413fded68f4e93704673a7fa4b4ca4313ac9780d (fix commit on top of 84d46e4b reviewed in V01).
Worktree: C:\Users\sekip\Desktop\PackLab\.claude\worktrees\pl0497-review (read-only; only this file added, uncommitted).

## Verdict: PASS_WITH_FINDINGS

All V01 blockers (F1-F4) are fixed and verified. F5, F6, F8, F9 and F10 are fixed. F7 (UI thread) is consciously kept and is acceptable for the current Design Model mesh sizes. The new stretch-sleeve model is a correct first-order model, but it has three low-severity gaps (V02-1..3) that should be fixed or disclosed. None of them blocks acceptance as a nominal design tool. CI on the new head is NOT_VERIFIED: only the signing scan had reported when I checked. Ticking PL-0497 still needs green CI. The real-app check is required by owner policy before delivery claims.

## Evidence I ran (PYTHONPATH forced to the worktree core/src;apps/windows-studio/src; QT_QPA_PLATFORM=offscreen)

- pytest over these files: 72 passed, 1 skipped.
  - test_sleeve_label.py
  - test_sleeve_view.py
  - test_shipping_case_view.py
  - test_label_open_off_ui_thread.py
  - test_label_steps_off_ui_thread.py
  - test_label_top_disc.py
  - test_labels_export_library.py
  - test_labels_per_part.py
- ruff check on the 6 changed source/test files: passed. ruff format --check on the committed blobs: clean.
- mypy on sleeve_label.py, sleeve_view.py and labels_view.py: no issues.
- gh: PR #80 head 413fded6. The signing-material scan passed. "Locked Python quality" had not reported for this head yet, so CI is NOT_VERIFIED.
- My own probes (scratch scripts, not committed):
  - Real nominal jar session uses session.preview: 86 stations, heights 0.001..84.999, geometry id cad-preview:aee9...
  - Dialog range ends: spin min/max are now accepted and clamped to (0.001, 84.999).
  - Mesh frame: a z-centred mesh gives 86 stations (base shift works). A metre-scale mesh is refused with mesh_not_in_millimetres. A bad triangle index is refused with mesh_triangle_index_invalid.
  - Provenance: the revision id changes when only the source Design Model id changes. The SVG desc carries the Design Model and geometry ids. The JSON sidecar carries every flag: coordinate_unit mm_unverified, DEFERRED_OWNER_VALIDATION, print_ready False, manufacturing_authorized False, converter_confirmation_required True, artwork_predistortion_applied False, not_modelled, and the uncalibrated threshold.
  - Shrink with a wider ring above the sleeve top: obstruction reported at 110 mm, usable False.
  - Stretch on a straight 62 mm body with 3 % hold: C = 189.106 = pi*62/1.03, required 3.0 %, feasible.
  - SVG: 4 marks over 150 mm (10 mm step plus the last band), 3 rects (outline, seam, one shaded distortion band). The distortion span now starts at the last station below the threshold (110 mm), so it is symmetric.
  - Turkish UI: stretch summary and refusals are translated.

## V01 findings: status

- F1 provenance / contract: FIXED. A SleeveSource (Design Model revision id, document sha256, preview geometry id) is required, is part of the hashed spec, and appears in the SVG and the JSON sidecar. Units are mm_unverified with DEFERRED_OWNER_VALIDATION, the same as the label dieline contract. The contract id is packlab.sleeve-label.v1 rather than the label-dieline-svg contract itself. I accept this because the provenance and honesty fields now match.
- F2 snapped geometry: FIXED. labels_view.py open_sleeve uses session.preview.mesh and session.preview.revision_id. There is no LabelsView-level test pinning preview vs label_preview (see V02-4).
- F3 stretch sleeves: IMPLEMENTED (physics below).
- F4 range ends: FIXED. Clamped in recompute (sleeve_view.py:157-158), with a test at tests/studio/test_sleeve_view.py:67-77.
- F5 slide-on obstruction: FIXED for shrink (sleeve_label.py:222-226). Not applied to stretch (V02-1).
- F6 base, units and index: FIXED (sleeve_view.py:53-69, sleeve_label.py:265-266). The z-up axis is still assumed. That is correct for current Design Model sessions.
- F7 UI thread: KEPT by decision. Acceptable at current mesh sizes; revisit if STEP or dense lofts reach this path.
- F8 SVG density and span symmetry: FIXED.
- F9 refusals and reserve: FIXED. Codes outside the REFUSALS map (e.g. station_height_invalid, mesh_shape_invalid, mesh_triangle_index_invalid) still show raw. This is minor.
- F10 Turkish wording: FIXED (heat-shrink / elastic wording now used in the Turkish strings).

## Physics of the stretch model

- Circumference C = min perimeter / (1 + hold stretch). This is correct: the tube must still be stretched by at least the hold amount at the narrowest section, or it slips.
- Required stretch = P/C - 1, and its maximum is at the widest section. Feasible if that maximum <= declared max stretch - reserve. Correct first-order elastic-fit model.
- Lay-flat = C/2 and print width = C + seam. Correct for a seamed printed stretch tube. Seamless blown tubes have no seam; at 2 mm minimum overlap this is conservative, not wrong.
- Not modelled, and not yet listed in NOT_MODELLED: applicator over-stretch during application, elastic recovery / stress relaxation (loss of hold over time), and height loss (Poisson contraction) when the film is stretched circumferentially. See V02-3.
- The shrink model is unchanged from V01 and is still sound as a first-order nominal model.

## New findings (V02)

1. [LOW] Stretch sleeves are not checked against wider sections above the sleeve.
   sleeve_label.py:227-230 sets obstructions = () for stretch. A stretch tube is opened and pulled down over the container from above, so it must also stretch over every section above its final position. Probe: body pi*62 with a ring 15 % wider at 110 mm, sleeve 10-90 mm, film 10 %, hold 3 %. The result is feasible with no warning, although passing the ring needs 18.4 % stretch. Suggested fix: for stretch, report sections above the top whose P/C - 1 exceeds the film capacity minus the reserve, using the same obstruction field.

2. [LOW] Stretch inputs allow physically meaningless or implausible settings.
   - Hold stretch can be 0 % (SleeveSpec clearance_pct low bound 0; sleeve_view.py:100). The design is then "feasible" with zero grip at the narrowest section. Probe: max 0.0 %, feasible True. Suggested fix: require hold > 0 for stretch, or warn.
   - Switching the dialog to stretch keeps the 70 % shrink default in the "film maximum stretch (declared by the film supplier)" field (probe: 70.0). This pre-fills a supplier declaration with a value typical of shrink film, not stretch film. Suggested fix: reset to a conservative stretch default on kind change, or leave it empty until declared.

3. [LOW] Disclosure gaps for stretch.
   NOT_MODELLED (sleeve_label.py:40-48) lists only shrink-side simplifications. Add the following, so the sidecar carries them:
   - applicator over-stretch during application
   - elastic recovery / stress relaxation (hold loss over time)
   - height change of a stretched film

4. [LOW] No LabelsView-level test of open_sleeve.
   Nothing asserts that the Labels page builds the dialog from session.preview (not label_preview) or with the session SleeveSource. A regression back to the snapped host would pass the current tests. One small test, opening a nominal jar session and checking dialog.source.geometry_revision_id == session.preview.revision_id, would pin both.

5. [INFO] UI thread and raw codes, carried over from V01 F7 and F9. Accepted as noted above.

## Not verified
- CI completion for head 413fded6.
- Real-app window check of the Labels page "Sleeve label..." button and the dialog (offscreen only; owner policy requires a real-app check before delivery claims).
- Any physical accuracy: all values are nominal design values. No film, converter or physical sample evidence exists, so factory and physical validation stay open.
