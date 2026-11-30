# CLAUDE_PEER_REVIEW - PL-0497 shrink sleeve model and lay-flat dieline - V01

Reviewer: independent Claude peer reviewer (did not author the change). Findings below are my own; no builder/tester claims are relied on unless I re-ran them.
PR: https://github.com/Sekiph82/PackLab/pull/80, head 84d46e4b063017a1a60acad5a26d2bae8a1232dd (one commit on origin/main 5777fc69).
Worktree: C:\Users\sekip\Desktop\PackLab\.claude\worktrees\pl0497-review (detached, read-only; only this file added, uncommitted).

## Verdict: CHANGES_REQUIRED

The core arithmetic is right and the mesh sectioning is correct and well vectorised, but the output does not carry Design Model provenance (task line says "on the existing label dieline contract"), the geometry source is the snapped label host rather than the exact Design Model mesh (systematic under-sizing up to ~3 mm circumference), the task-line "stretch sleeve" scope is absent, and the dialog refuses its own end-of-range values. PL-0497 must stay [ ] until findings 1-4 are fixed or explicitly re-scoped and re-reviewed.

## Evidence I ran (PYTHONPATH forced to the worktree core/src;apps/windows-studio/src, verified via __file__; QT_QPA_PLATFORM=offscreen)

- pytest tests/core/test_sleeve_label.py tests/studio/test_sleeve_view.py tests/studio/test_shipping_case_view.py: 21 passed.
- pytest tests/studio/test_label_open_off_ui_thread.py test_label_steps_off_ui_thread.py test_label_top_disc.py test_labels_export_library.py test_labels_per_part.py: 45 passed, 1 skipped (no Labels-page regression).
- ruff check (changed files): all passed. ruff format --check on the committed (LF) blobs: clean (working-tree CRLF from autocrlf gives a spurious diff on sleeve_view.py; not a finding).
- mypy sleeve_label.py sleeve_view.py labels_view.py: no issues.
- CI on PR #80 at review time: "Locked Python quality" IN_PROGRESS, signing-material scan SUCCESS. CI result: NOT_VERIFIED.
- Probes (scratch scripts, not committed): real nominal jar Design Model session (50 x 85 mm) has z in [0, 85], z-up mm, 196 triangles; mesh_stations gives 86 stations, perimeter 156.976 vs pi*50 = 157.080 (-0.066 %, inscribed tessellation). mesh_stations timing on synthetic revolved meshes: 50.7k tris 0.65 s; 203.8k tris 2.25 s; 202.8k tris (1024 around) 2.94 s; 200.7k tris (2048 around) 4.11 s; 408.6k tris 4.64 s.
- Edge probes: horizontal edges, vertices exactly at z, caps at z=0/5 on a prism: correct (34.142 at 0, 2.5, 5). Collinear section: skipped. Out-of-range triangle index: IndexError. z-centred mesh: SleeveLabelError station_height_invalid. Spin ends: top=maximum and bottom=minimum both refused (finding 4).

## Findings

1. [HIGH] No Design Model / BREP provenance in the sleeve output; not on the existing label dieline contract.
   core/src/packlab_core/sleeve_label.py:181 revision = digest(contract + spec) only; :247-276 the SVG carries only revision_id + disclaimer. apps/windows-studio/src/packlab_studio/labels_view.py:798-813 has session.model.revision_id, session.document_sha256 and the representation geometry_sha256 available but passes only stations and part_name. Compare core/src/packlab_core/label_dieline_svg.py:135-144,171 (source-design-model, source-brep, DEFERRED_OWNER_VALIDATION metadata). Two different models with identical sampled perimeters produce indistinguishable files, and an exported sleeve SVG cannot be traced back to its Design Model revision. TASKS.md:994 explicitly requires "on the existing label dieline contract (AUD-25)". The as_dict flags (print_ready False, manufacturing_authorized False, converter_confirmation_required True) are never exported: only the SVG is written. Required: include the source Design Model revision id and geometry sha in the spec identity and SVG metadata (ideally also a JSON sidecar of as_dict), and make the unit label consistent (dialog says mm_unverified at sleeve_view.py:93; contract says mm_design_nominal at sleeve_label.py:143; the label dieline contract uses mm_unverified).

2. [MEDIUM] Sleeve sized from the snapped label-host mesh, not the exact Design Model geometry.
   labels_view.py:804 uses session.label_preview. design_workbench.py:134-138: the label host revolves any body band whose radius varies within +/-0.5 mm "as one exact cylinder at its mid-range radius". The largest perimeter can therefore be under-estimated by up to 2*pi*0.5 = 3.1 mm (about 1.6 % of a 62 mm body, half the default 3 % slide-on clearance), on exactly the scan-fitted profiles this is meant for. The circumference is a slide-on fit, so under-sizing is the unsafe direction. Required: use session.preview (the unsnapped exported geometry) or the exact BREP. Related simplification to disclose (no fix needed): tessellated sections are inscribed polygons, under-reading perimeter by ~0.07 % on the real jar (0.1 mm linear deflection).

3. [MEDIUM] Task-line scope not met: stretch sleeves absent.
   TASKS.md:994 says "shrink/stretch sleeve lay-flat, seam overlap, shrink allowance". Only shrink is modelled (clearance >= 0, required shrink = 1 - P/C). A stretch sleeve needs C < min perimeter, a declared film elastic stretch limit and usually no seam overlap (seamless tube). Implement it or have the coordinator re-scope the task line; do not tick PL-0497 as written.

4. [MEDIUM] Dialog refuses its own range ends.
   sleeve_view.py:45 insets the stations by 1e-3 mm; :67-68 with :164 (decimals=1) round the spin range to 0.0..85.0 (probe: minimum 0.0, maximum 85.0 for stations 0.001..84.999). Setting top to its maximum or bottom to its minimum gives "Cannot design this sleeve: sleeve_range_outside_the_stations" (verified). Fix: clamp bottom/top into the station range in recompute (or set the spin range to ceil/floor at 0.1), plus a test that drives both spins to their limits.

5. [LOW] Slide-on circumference ignores the application path.
   sleeve_label.py:162-169 takes the largest perimeter only inside [bottom, top]. A tube applied from above must pass over every section above its final bottom edge (shoulder ring, wider top, or a closure if part of the mesh). For a container wider above top_mm the lay-flat is too small with no warning. Use max over [bottom, container top] for the clearance, or flag a wider section above the sleeve as infeasible/warning.

6. [LOW] Heights are not robust to the mesh frame.
   sleeve_view.py:41-46 uses absolute z; SleeveStation rejects height < 0 (sleeve_label.py:48). Current Design Model meshes start at z=0 (verified on the nominal jar), so no live bug, but a z-centred model fails the whole dialog with station_height_invalid, and the UI says "from base". Subtract z.min() in mesh_stations (one line). Units/axis (z-up mm) are assumed, not checked: a metre-scale mesh silently yields 2 stations with perimeters below 1 mm.

7. [LOW] UI-thread cost.
   open_sleeve runs mesh_stations synchronously (labels_view.py:806). Measured 0.65 s at 50k and 2.3-4.1 s at ~200k triangles (pure-Python hull per section dominates for dense rings). Current Design Model label host meshes are small (196 triangles for the jar), so acceptable now; the M21 mandate lists UI-thread freezes as a known problem class, so move it off the UI thread (existing _run pattern) if dense meshes (oval loft, imported STEP) reach this path.

8. [LOW] SVG is effectively hatched and its labels overlap.
   sleeve_label.py:258-266 draws one dashed line plus a 2.5 mm text per station; at the 1 mm station step that is ~150 lines and overlapping texts across the print area. Thin out to shrink-change bands or 5-10 mm steps; per-station data belongs in the JSON sidecar (finding 1). _bands_above (279-290) reports spans asymmetrically (start at first station above the limit, end at first station at/below it); fine at 1 mm, document it.

9. [LOW] Raw error codes and coupled strings in the UI.
   sleeve_view.py:120 and labels_view.py:809 show snake_case codes (sleeve_value_out_of_range, station_height_invalid) untranslated in the Turkish UI. sleeve_view.py:132 hard-codes "with 5 % margin" while the margin is SleeveSpec.shrink_margin_pct (defaults match now; drifts if exposed). open_sleeve catches SleeveLabelError/ValueError but not IndexError from a malformed triangle index (upstream meshes are validated; informational).

10. [LOW] Turkish wording.
   i18n.py "Shrink sleeve (cekmeli etiket)" (with c-cedilla in source): "cekmeli" reads as "pull/drawer type", not heat-shrink. Suggest "Shrink sleeve (isiyla daralan etiket)" with proper Turkish characters. Other strings are acceptable ("enine cekme" for TD shrinkage is standard plastics usage). Coverage: all dialog strings incl. "Revision: ", "Dieline saved: ", "Export failed: ", "Close" have keys; tests/studio/test_sleeve_view.py:51-77 checks key presence, adequate for this codebase pattern.

## Physics / engineering assessment

Sound as a first-order nominal model:
- Convex-hull perimeter as resting outline: correct first-order assumption (film bridges concavities). Simplification: real film partially draws into shallow concavities and around tight radii depending on shrink force.
- Circumference = max perimeter x (1 + clearance), lay-flat = C/2, print web width = C + seam overlap, required TD shrink = 1 - P/C: correct definitions (verified in tests and by hand: 62 mm body, 28 mm neck -> 56.2 % needed).
- Feasibility = worst required shrink <= declared TD max - margin (percentage points): reasonable; the margin is absolute points, not relative, and only loosely stands for residual hold-shrink.
- 30 % high-distortion threshold: an uncalibrated heuristic; correctly reported as a warning, no pre-distortion claimed.
Not modelled (must stay disclosed; the disclaimer covers them only generically): MD (vertical) shrink and therefore cut length / printed-height compensation, film thickness and fold allowance at the lay-flat edges, shrink curve vs temperature and free vs constrained shrink, neck/tamper-band sleeves and perforation lines, minimum hold-shrink at the widest section, non-uniform circumferential distortion on oval/flat sections, seam position/orientation, stretch sleeves (finding 3).

Mesh sectioning (stations_from_mesh): unique undirected edges; crossing test za*zb <= 0 with horizontal edges excluded, so no division by zero; vertices exactly at z are captured through their non-horizontal edges; duplicates removed by set() before the hull; open/non-manifold meshes are fine because only the convex hull of crossing points is used; caps are excluded by the 1e-3 inset. Monotone-chain hull with <= 0 pops collinear points; fewer than 3 hull points skipped. Correct.
Interpolation (perimeter_at): linear, inclusive bounds; max over samples is exact for the piecewise-linear model; 1 mm sampling can miss sub-mm ribs between stations (minor).
SVG: 1 unit = 1 mm, y down, band heights measured from the sleeve bottom (bottom edge at the bottom of the sheet); seam band at x = C .. C + seam inside the C + seam outline. Correct.
Revision identity: deterministic sha256 over canonical JSON of contract + spec; changes with any spec field (tested). Lacks source identity (finding 1).
Dialog lifetime: window-modal open(), WA_DeleteOnClose, Python reference kept in self.sleeve_dialog (stale wrapper after close is never dereferenced). OK.
Honesty: SVG and dialog state design-only / converter must confirm; as_dict sets print_ready and manufacturing_authorized False. No print-ready or manufacturing claim found (flags not exported: finding 1).

## Not verified
- PR #80 CI completion (in progress at review time).
- Real-app window check of the Labels page button and dialog (offscreen tests only).
- Any physical accuracy: all values are nominal design values; no film, converter or physical sample evidence exists.
