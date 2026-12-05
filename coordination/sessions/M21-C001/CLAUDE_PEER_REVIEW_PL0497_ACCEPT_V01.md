# CLAUDE_PEER_REVIEW - PL-0497 sleeve label / sleeve dieline - acceptance re-review V01

Reviewer: independent Claude peer reviewer. I did not write the PL-0497 code. The findings below are my own. I re-ran the evidence myself and did not rely on the builder or the earlier V01/V02 reviews.
Code reviewed: origin/main f7ff042b (PR #80 413cbde7 + fix 5593dc23). The sleeve files are identical in the review worktree (fix/measure-hint-labels): `git diff origin/main HEAD` touches only i18n.py, measure_view.py and test_closure_thread_view.py.
Files: core/src/packlab_core/sleeve_label.py, apps/windows-studio/src/packlab_studio/sleeve_view.py, apps/windows-studio/src/packlab_studio/labels_view.py:806-830, tests/core/test_sleeve_label.py, tests/studio/test_sleeve_view.py.

## Verdict: PASS_WITH_FIXES

The V02 lows are fixed. The model matches the task: lay-flat, seam overlap and shrink allowance, for both shrink and stretch sleeves, with Design Model provenance and the no-print-ready flags. The remaining findings are low. None of them blocks a nominal design tool, but they should be fixed or disclosed. Ticking [x] still needs a real-app check of the dialog (owner policy) and the PL-0517 reconciliation row.

## Evidence I ran
- pytest tests/core/test_sleeve_label.py tests/studio/test_sleeve_view.py with the project venv, offscreen Qt and the given PYTHONPATH: 25 passed (18 test functions, some parametrised).
- Mutation run: 15 single-line mutants, each test run, each file restored. 14 KILLED and 1 SURVIVED (M15, see finding 1). The killed mutants were:
  - stretch obstruction off
  - shrink obstruction off
  - lay-flat = C
  - shrink circumference from min
  - hold-stretch check removed
  - print width without seam
  - reserve ignored in feasibility
  - labels page uses label_preview
  - Design Model id dropped from the SVG
  - source not in the hashed spec
  - kind defaults removed
  - range clamp removed
  - print_ready True
  - mesh base shift removed
- Probe, stretch sleeve (body pi*62, ring 12 % wider at 110-120 mm, sleeve 0-100 mm, hold 5 %, reserve 5 %):
  - C = 185.504, lay-flat = 92.752, print width = 193.504.
  - The ring needs 17.6 % stretch. Film 22 % (17 % after the reserve) is obstructed. Film 23 % is usable. Correct.
- Probe, shrink sleeve on the same body: C = 200.622 (max perimeter x 1.03). The ring (218.1) is reported as an obstruction at 110-120 mm. Correct.
- Tree left clean. Scratch basetemp deleted. No commit, push or network.

## V02 findings: status after 5593dc23
- V02-1 stretch slide-on check: FIXED, sleeve_label.py:236-242. Tested by test_stretch_tube_must_get_over_a_wider_part_above_it, which kills mutant M1.
- V02-2 hold stretch 0 % / shrink default carried into stretch:
  - Hold stretch: FIXED. MIN_HOLD_STRETCH_PCT = 1.0 is enforced at sleeve_label.py:124-125, with a test, and the dialog shows a translated refusal.
  - Defaults: FIXED. KIND_DEFAULTS at sleeve_view.py:55 and _kind_changed at :149-155 load stretch 20 % / 5 % and shrink 70 % / 3 %. Tested; the test kills M11.
- V02-3 stretch disclosures: FIXED, sleeve_label.py:48-50. NOT_MODELLED is exported in the JSON sidecar. Note: the module docstring at :16-19 does not list the three new items. Cosmetic only.
- V02-4 Labels page source test: FIXED by tests/studio/test_sleeve_view.py (last test). The test kills M8 (label_preview).
- V02-5 / V01 F9 raw codes: improved. mesh_shape_invalid and mesh_triangle_index_invalid are now translated. station_height_invalid and station_perimeter_invalid can still show raw, but the mesh path cannot produce them in practice.

## Task text vs code
- Lay-flat: C/2 (sleeve_label.py:254). Print width: C + seam overlap (:255). Seam overlap: 2-30 mm, shown as the grey seam band in the SVG.
- Shrink allowance: slide-on clearance on the largest perimeter (:225). The film's declared TD shrink, less the reserve, must cover the largest need (:248-260). Per-band required shrink. Obstruction check above the sleeve.
- Stretch: C = min perimeter / (1 + hold). The film's declared max stretch, less the reserve, must cover the largest need and every wider part above the sleeve.
- Provenance: SleeveSource (Design Model revision, document sha256, exact preview geometry id) is part of the hashed revision. It appears in the SVG desc and visible text, and in the JSON sidecar.
- Flags in the sidecar:
  - coordinate_unit mm_unverified
  - DEFERRED_OWNER_VALIDATION
  - print_ready False
  - manufacturing_authorized False
  - converter_confirmation_required True
  - artwork_predistortion_applied False
  - the uncalibrated 30 % threshold
- Geometry comes from session.preview (exact), not label_preview (snapped): labels_view.py:813-818.

## Findings (this review)

1. [LOW] The reserve in the stretch obstruction limit is untested.
   - Where: sleeve_label.py:237 `limit = spec.film_capacity_pct - spec.reserve_pct`.
   - Repro: mutant M15 changes it to `limit = spec.film_capacity_pct`. All 25 tests still pass.
   - Fix: add one assertion near the boundary. With the probe stations above and hold 5 %, film 22 % / reserve 5 % must be obstructed. Film 22 % / reserve 0 % must be usable.

2. [LOW] The sleeve SVG/JSON uses fewer markers than the existing label dieline contract it is supposed to follow (TASKS.md:994 "on the existing label dieline contract").
   - Where: sleeve_label.py:317-361 and :173-204, compared with label_dieline_svg.py:173-180.
   - The label dieline SVG carries:
     - data-coordinate-unit="mm_unverified"
     - data-scale-state="METRIC_UNVERIFIED"
     - a 10 mm SCALE_VERIFICATION mark
     - data-source-* provenance attributes
     - an svg_sha256
   - The sleeve SVG has:
     - none of these machine-readable attributes
     - no scale mark
     - no bleed
   - The sleeve JSON has no scale_state METRIC_UNVERIFIED field and no sha256 of the SVG it accompanies, so the pair can be separated or edited without detection.
   - The human-readable disclaimer does say mm_unverified and DEFERRED_OWNER_VALIDATION. The honesty is there, but not in the contract's machine-readable form.
   - Fix (small):
     - Add data-coordinate-unit, data-scale-state and data-source-design-model / data-source-geometry attributes and a 10 mm scale mark to the SVG.
     - Add "scale_state": "METRIC_UNVERIFIED" and "svg_sha256" to the sidecar.
     - Either add bleed or list "print bleed and trim margins" in NOT_MODELLED.

3. [LOW] Export is not atomic and is unchecked at the pair level.
   - Where: sleeve_view.py:229-231.
   - If the SVG write succeeds and the JSON write fails, an SVG is left without its flag sidecar, while the status reports a failure. Same-stem files are silently overwritten. This is acceptable because the stem is the content digest.
   - Fix: write the JSON first, or remove the SVG on failure.

4. [INFO] The obstruction summary shows only first-last.
   - Where: sleeve_view.py:210-213.
   - Non-contiguous obstruction heights are merged into one "a-b mm" span. The JSON keeps the full list.

5. [INFO] Carried over and accepted:
   - Sections are computed on the UI thread (V01 F7).
   - z-up is assumed.
   - The module docstring is missing the new stretch not-modelled items.

## Real-app check (Labels page, a Design Model open, e.g. the owner's jar or bottle)
1. Click "Sleeve label…". The dialog opens with the title "Sleeve label · <part>", type "Shrink sleeve (heat-shrink film)", film 70 %, clearance 3 %, reserve 5 %, seam 8 mm. Bottom is about 5 % and top about 98 % of the model height.
2. Summary: sleeve height = top - bottom. Lay-flat = circumference / 2. Print width = circumference + 8.0. A "Largest shrink needed" value is shown, with "film with reserve: 65.0 %" and "The film can do it." Revision line: "sleeve-label:<hash>".
3. Move the top up into a wider cap, shoulder or ring, or move it below a wider part. The summary shows "NOT usable: the tube cannot pass the wider part above the sleeve at X-Y mm". Set the film to 5 %: "NOT feasible…".
4. Change the seam from 8 to 12. The print width rises by exactly 4.0. The lay-flat is unchanged.
5. Switch to "Stretch sleeve (elastic film)". Film jumps to 20 %, the clearance label becomes "Minimum hold stretch" at 5 %, and the summary says "Largest stretch needed". Set hold to 0.5: "Cannot design this sleeve: a stretch sleeve needs at least 1 % hold stretch." Export is disabled.
6. Set top <= bottom: refusal "the sleeve top must be above its bottom." Export is disabled. Drag both spins to their min and max: no refusal.
7. Export to an empty folder. Expect sleeve-<12hex>.svg and .json, with the status "Dieline saved: …". Open the SVG and check:
   - width = print width + 20 mm
   - the red cut outline
   - the grey seam band at the right
   - dashed blue lines every 10 mm with "% shrink/stretch"
   - the footer text with the Design Model id and the disclaimer
   Open the JSON and check: print_ready false, manufacturing_authorized false, coordinate_unit mm_unverified, DEFERRED_OWNER_VALIDATION, the source ids, and not_modelled.
8. Switch the UI to Turkish and reopen. Labels and refusals should be in Turkish.

## Not verified
- CI on the current main for these files (I did not query Actions).
- The real-app window (offscreen only).
- Any physical accuracy. These are nominal values, and film, converter and physical validation remain external.
