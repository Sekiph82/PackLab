# CLAUDE_PEER_REVIEW: PR #49 viewport handedness (V01)

- PR: Sekiph82/PackLab pull 49, branch `fix/viewport-handedness`
- Head reviewed: `91a54fba7f2ebf2fa19fb6272c84a5f2deffeae5`, base `6d4e9aec2c945ecd4b970c5bc12c219f66663d8a`
- Reviewer: Claude Code distinct peer reviewer (read-only on the branch). These are the reviewer own
  findings. They are not the builder/tester report, and not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
- **Verdict: PASS** (no P0/P1). One pre-existing P2 follow-up is recorded below; this PR does not introduce it.

## 1. Handedness derivation (independent)

Rotation R = pitch(x-axis) . yaw(y-axis) is proper (det +1) in both versions. The difference is only the depth axis:

- **Before** (base `viewport.py` `_project` plus copies in `_shade_mesh` and `_splat_points`):
  depth = distance + z_view, screen x = +x_view, screen y = +y_view. The camera sits at -Z_view looking +Z.
  For a right-handed world, that viewer right is f x u = (+z) x (+y) = -x, but +x was drawn on the right.
  The net model->screen map was a reflection, so every right-handed model was drawn mirrored.
  The same flip also inverted the perceived pitch: default pitch 20 showed the model from below, and both
  orbit-drag directions ran against the mouse.
- **After** (`viewport.py:657-680`): depth = distance - z_view, so the camera is at +Z_view looking -Z.
  Right = (-z) x (+y) = +x matches screen right, so the chain is proper.
  Pitch +20 now shows the model from above, and drag-right / drag-down move the visible surface with the mouse.
- **Display mappings** (`measure_view.py:41-48`, `labels_view.py:72-79`): old (x, z, -y) and new (-x, z, y)
  are both proper rotations (det +1), with +Z -> viewer +Y (up stays up).
  The change is a 180 deg turn about the up axis that keeps FRONT_AXIS (+Y) facing the camera, which moved from -Z to +Z.
  Net: Design-Model z-up -> screen is proper. Default view still faces the front.
  `package_families_view.py:44` imports `measure_view._display`, so it follows the same mapping consistently.
- **Raw PLY (Model Viewer)**: no mapping. It is now proper (was mirrored).

## 2. Reviewer-authored chiral probe (not the PR F test)

The probe script lived in the session scratchpad and was not committed.

Setup:
- A real `DesignWorkbench` nominal jar with three real WRAP labels (back, +X side, -X side).
- Each label gets a quadrant PNG (TL blue, TR red, BL green, BR yellow) and goes through
  `label_preview_points`, i.e. the production mirror_u/mirror_v path.
- The jar wall is added as grey occluder points in the same cloud, so the renderer near-wins logic decides what is visible.
- Rendering goes through `ViewportService` + `QtRasterViewportAdapter` via both `measure_view._display` and `labels_view._display`.
- Views: yaw 0..330 step 30 x pitch -35/-10/0/20/45.
- Raw Model-Viewer path: a y-up box with readable panels on +Z and -Z (columns along +X / -X), yaw 0..330 x pitch -35/0/20/45.

Each visible view checks two things:
- blue is left of red and green is left of yellow (not mirrored);
- blue is above green and red is above yellow (upright).

| Code | measure _display | labels _display | raw Model Viewer |
|---|---|---|---|
| PR head 91a54fba | 72 ok / 0 bad / 108 hidden | 72 ok / 0 bad / 108 hidden | 40 ok / 0 bad / 56 hidden |
| base 6d4e9aec | 0 ok / 69 bad (all mirrored, all upright) / 111 hidden | same | 0 ok / 40 bad (mirrored) |

What this shows:
- The probe catches the old defect (mirrored in every visible view on base) and passes on head.
- In those visible views, the near surface occludes the far one (label hidden behind the wall from the other side).
- Up stays up at all tested pitches.

Owner file `assembled-00e94b33dbdd5088.ply` was checked read-only. It is an Open3D binary colored cloud, 41128 points, z-up mm.
- Rendered head vs base at yaw 0 and +/-20 through the z-up mapping. The two renders are exact horizontal mirror images of the same physical side.
- Point density is too low for a definitive human read of the print, so correctness rests on the synthetic probe.
- All temporary renders were deleted. No owner data was copied anywhere.

## 3. Consistency across paths

- **Shared transform**: `_project` (points, wireframe, solid, normals, grid, axes), `_shade_mesh` and `_splat_points` all go through `_view` / `_screen`.
- **Old math is gone**: grep found no remaining copy of `distance + z` or `scale / z2`.
  The only remaining `(x, z, -y)` is `core/src/packlab_core/ar_preview.py:76`. That is the RealityKit export frame, a proper rotation into a right-handed renderer, unrelated to this viewport, and correctly left unchanged.
- **Depth sort**: shaded mesh `argsort(-depth)` and splat `argsort(-z2)` are still far-first with the new positive depth. PR test `test_near_surface_wins_...` and the probe both confirm near wins.
- **Lighting**: `abs(normal_z)` is sign-agnostic, so it is unchanged.
- **Orbit / pan / zoom**: orbit now follows the mouse. Pan (`model_viewer.py:315-320`) is unchanged and still moves the model with the drag. Zoom and fit are unchanged.
- **Overlays**: Measure & Design scan/Scan-Master points and the Design Model overlay both use the same `_display` (`measure_view.py:549,594,763,768,778`), so they stay superimposed.
  Labels Assembled body, closure and label points all use `labels_display(placed(...))`.
  `tests/studio/test_labels_per_part.py:329` is updated to the new mapping (the expected value is derived independently from `label_preview_points` plus the placement).
- **Other projection paths**: there are no screen-to-model unprojection/picking paths and no separate cross-section projection in the viewport.

## 4. Regressions

- **Saved camera states**: the `ViewportCamera` dict schema is unchanged. No production code persists or restores camera state; `restore_state` is only a service API.
  Note: an externally stored yaw/pitch now views from the opposite side and pitch sense. That is acceptable, because no persisted states exist.
- **Preview/export PNGs** (`viewport_export.py`, `design_review.py`, `packaging_library_browser.py`): they share the adapter, so they are now unmirrored. There are no golden-pixel fixtures. Previously exported PNGs were mirrored, and this is not retroactive.
- **blender_scene_package `_viewer_orientation`**: unchanged (`blender_scene_package.py:582-633`). `viewer_right = Z x n` is the correct right-handed rule.
  With the fixed viewport, the Studio preview (`design_workbench.py:1332-1336`, same function) now reads the same as the right-handed Blender render, as the probe confirms. Before, the two disagreed only because the viewport mirrored.
- **Measurements**: untouched. The diff changes only display tuples and the view transform; no measurement, fit, Scan Master or Design Model code is changed.

## 5. Tests and CI

Local run (worktree, PR head) of these files:
- `test_viewport_handedness.py`, `test_viewport.py`, `test_viewport_lod.py`, `test_viewport_spike.py`
- `test_visual_reference_viewport.py`, `test_model_viewer.py`, `test_measure_design.py`
- `test_labels_per_part.py`, `test_label_top_disc.py`, `test_labels_export_library.py`
- `test_package_families.py`, `tests/core/test_viewer_orientation_source.py`

Result: **120 passed, 1 skipped** (138 s). The skip is the opt-in `PACKLAB_MEASURE_DESIGN_RECORD` owner-record test. cv2/open3d are present, so measure/families tests ran.

CI on head `91a54fba`: "PackLab Windows Python Quality" run 46227832002 = success; "PackLab Signing Material Guard" run 46227832033 = success.

On the PR tests: `test_view_transform_is_right_handed...` and `test_z_up_to_y_up_display_mapping...` are determinant checks. These are useful, though they are partly a restatement of the implementation. The F-glyph render test and the orbit-direction test are behavioural and non-tautological. The independent probe corroborates them.

## Findings by severity

- **P0 / P1**: none.
- **P2 (pre-existing, not introduced; follow-up)**: cross-object occlusion follows `object_id` order, not depth.
  `SceneModel.visible_objects` returns objects sorted by id, and each object is drawn whole: the splat buffer is per object, and the mesh is drawn before any points.
  Reproduced on head: a far cloud `body-label-1` overwrites a near cloud `body-label-0` at the same pixel, so the far colour wins.
  In Labels / Assembled, a back-side label (higher index) or a label behind the semi-transparent body can therefore paint over the front and read mirrored, because it is genuinely seen from behind.
  The owner may still perceive this as "mirrored text". Suggested follow-up: one depth-merged splat buffer across point objects, and/or hiding back-facing label points.
- **P3**: the camera convention changed (camera now at +Z_view, pitch+ = from above). Any external notes or screenshots describing old yaw/pitch views are now opposite. Documentation only.

**PASS** for PR #49 at `91a54fba7f2ebf2fa19fb6272c84a5f2deffeae5`.
