# CLAUDE_PEER_REVIEW: PR #51 viewport object depth (V01)

- PR: Sekiph82/PackLab pull 51, branch `fix/viewport-object-depth`
- Head reviewed: `98798b4cf64661c307858f97319adb98869e525e`. Branch base `12a08c04` (PR #49 merge). Main is now `951012bc`.
- Reviewer: Claude Code distinct peer reviewer, read-only on the branch. These are the reviewer own
  findings and probes. They are not the builder/tester report, and not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
- **Verdict: CHANGES_REQUIRED** (one P1). The PR cuts back-label show-through by 89%.
  But the real Labels > Assembled scene still shows a back label through the closure top at the
  default camera, which is the defect this PR targets.

## P1: the farthest-corner depth stand-in leaks back labels through large and fan faces

`apps/windows-studio/src/packlab_studio/viewport.py:867-871` sets the per-pixel occluder depth to the
nearest face farthest corner plus 1% of the camera distance.
Revolved Design Model preview meshes close their top and bottom with centre-to-rim fan triangles.
Each of those triangles spans the full radius in depth, so label points behind them stay under the limit
and show through.

Reviewer probe (scratchpad `probes/label_probe.py`, not in git). It uses the **real** Labels > Assembled
geometry built exactly as `tests/studio/test_labels_per_part.py` does:

- body 256 faces, closure 264 faces, both closed (0 open edges);
- body wrap 12,720 points, closure skirt 3,840 points, top disc 8,576 points, all from `label_preview_points`.

Each label point is classified visible/hidden by an open3d ray cast against the meshes (ground truth).
Hidden points are recoloured magenta and visible points green. Leaking = magenta pixels in the render.
Views: 12 yaws x pitch {-60, -30, 0, 20, 45, 75}, 480 px.

| SHADED (SOLID identical) | total leak px | default camera yaw 0 / pitch 20 |
|---|---|---|
| main `951012bc` | 597,565 | all back labels drawn |
| PR head | **66,884** | **673 px of the back closure-skirt label through the closure top**, plus 36 px body label |
| PR + per-pixel face-plane depth (reviewer experiment, `probes/plane_patch.py`) | 8,670 | 0 skirt px, 30 body px |

Other PR-head cases:
- yaw 0 / pitch 45: 808 px body label plus 1,355 px skirt.
- yaw 300 / pitch -30: 4,251 px of the back body label through the jar bottom. The render shows magenta
  crescents across the base.
- The quad probe (`probes/edge.py`) shows the same leak: a cloud 4 mm behind a 30 mm quad at yaw 60
  (D 200, tolerance 2 mm) stays fully visible (209 px). At yaw 0 it is hidden correctly.

**Why the tests miss it:** `tests/studio/test_viewport_depth.py:68-111` uses an uncapped 64-segment wall,
only at yaw 0 / pitch 0. The farthest-corner stand-in is exact there.

**Required:**
1. Compute per-pixel depth from the face plane. The face ID already gives the face. Solve the
   camera ray against that face view-space plane and clamp to the face [min, max] corner depth.
   The experiment above needs about 12 vectorised lines.
2. Add a regression test that exposes the leak: a capped jar (or the real Assembled previews), with
   a back label checked at the default camera and at least one high-pitch and one low-pitch view.
   Keep the 1% tolerance or re-tune it: with plane depth my worst front-label retention fell from
   0.918 to 0.825, on a tiny view (yaw 0 / pitch -60, 959 reference px), so check grazing views.

## P3 (Low)

1. **Zero-size render crash (new).** `render(QSize(0, 0))` or a zero-width size with a mesh plus any
   cloud raises `TypeError: a bytes-like object is required, not NoneType`. The cause is
   `np.frombuffer(ids.constBits())` at `viewport.py:864` on a null QImage. Main renders both sizes.
   The current callers guard against it: `model_viewer.redraw` replaces sizes under 2 with 640x480,
   export uses a fixed 960x640, and the library preview uses 480x320. So it is latent; return early
   on an empty size.
2. **Cache retention doubled.** `viewport.py:781` now pins up to 16 geometries, meshes included
   (before: 8 splatted clouds). The adapter outlives every `ViewportService`, so superseded Model Viewer
   loads stay alive. `model_viewer.py:47-48` budgets about 86 MB per 400k colored cloud and caps its
   own cache at about 430 MB. The adapter can now pin about 1.4 GB beyond that budget.
   Suggest keeping 8, or evicting by point count.

## Info (no change requested)

- **Correct occlusion, verified independently:**
  - cloud/cloud: near wins in either ID order (PR test plus my own probe);
  - mesh/mesh: a near selected quad wins in either object order in SHADED and SOLID. Main was
    order-dependent: (76, 201, 240) vs (255, 209, 102);
  - points/mesh: back labels hidden as above;
  - front labels kept: PR SHADED worst green retention 0.918 (tiny view), most views at or above 0.98.
    No z-fighting.
  - Tolerance: points on the surface and 1 mm behind it stay visible; 4 mm behind is hidden (yaw 0, D 200).
- **By-design non-occluding modes:** WIREFRAME and POINT_CLOUD return no depth (`viewport.py:850`,
  meshes become vertex clouds), so back labels show there (about 885k leak px). Same as main.
  NORMALS behaves like SOLID, with normal lines drawn on top.
- **Semantic change:** SOLID faces are drawn translucent (alpha 80) but now occlude points.
  In the Measure & Design overlay probe (scan r 40 vs design r 38/40/41/42), visible cyan scan pixels
  were 38.9k-41.2k on the PR vs 41.6k-44.0k on main. The overlay stays readable.
- The splat loop is not a strict per-pixel nearest for `point_size > 1`: a later offset pass can
  overwrite an earlier, nearer splat edge. This predates the PR; the docstring at
  `viewport.py:881` slightly overstates it.
- **Removed symbols:** `_SPLAT_THRESHOLD`, `_draw_geometry` and `_shade_mesh` have no code, tools or
  test references at the head. Historical review docs only mention `_shade_mesh` as read-only evidence.
  The only adapter subclass, `tests/studio/test_design_review.py:43`, now calls `super().__init__()`.
  There are none in apps/ or tools/.
- Locally, `ruff format --check` flags `tests/studio/test_design_review.py` only because the worktree
  checkout has CRLF line endings. The committed blob is LF and passes the check.

## Regression and gate evidence (reviewer-run)

- **Tests:** 225 passed, 1 skipped, in 257 s, on the PR head with PYTHONPATH pointed at the worktree.
  Files: test_viewport, test_viewport_depth, test_viewport_handedness, test_viewport_lod,
  test_viewport_spike, test_visual_reference_viewport, test_labels_per_part, test_label_top_disc,
  test_labels_export_library, test_measure_design, test_model_viewer, test_package_families,
  test_design_review, test_studio_visual_polish, test_oval_bottle_family, test_build_model,
  test_build_texture_fallback, test_closure_workflow_studio, test_project_parts,
  test_viewer_state_persist, test_packaging_library_browser, test_shelf_lineup.
- **Lint and types:** ruff check passes. mypy: "Success: no issues found in 320 source files".
- **PR #49 handedness:** the handedness tests pass (unmirrored and upright at 20 views, proper display
  mapping). The owner render keeps up as up.
- **Grid, axes, banner:** the grid and axes stay under geometry, and the AI banner stays on top (PR test
  plus the owner render).
- **Selection:** recolouring works. The PR also fixes a pre-existing bug where the splat cache pinned
  the first colour of an uncoloured cloud.
- **Owner merged part:** `assembled-00e94b33dbdd5088.ply` (41,128 colored points) was rendered
  read-only. The PR render is pixel-identical to main; warm render 12.5 ms vs 13.0 ms.
  The temporary PNGs were deleted. No owner data was copied.
- **Performance:** 960x640, warm median of 7 orbit frames.

  | Scene | PR (ms) | main (ms) |
  |---|---|---|
  | 350k colored cloud | 77 | 123 |
  | 350k uncolored cloud | 76 | 113 |
  | 350k + 256-face jar, SOLID | 132 | 142 |
  | 350k + 256-face jar, SHADED | 155 | 149 |
  | 350k + 10,240-face jar, SHADED | 233 | 276 |
  | 10,240-face jar alone, SHADED | 104 | 162 |
  | 10,240-face jar alone, SOLID | 76 | 149 |

  No interactive slowdown.
- **CI on the head:** "PackLab Windows Python Quality" (run 46234471682) and "PackLab Signing Material
  Guard" (run 46234471704) both succeeded.
- **Merge:** GitHub reports MERGEABLE / CLEAN. `git merge-tree --write-tree 951012bc 98798b4c` is
  conflict-free (tree `cb7ee09b`). PR #50 only touches `multiscan_alignment.py` and its test.

## Disposition

CHANGES_REQUIRED for P1 (per-pixel plane depth plus a capped-jar, multi-view regression test).
The P3 items can be fixed in the same pass. Re-review needs the label probe leak at the default camera
to be about 0 for the skirt label.
