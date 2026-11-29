# CLAUDE_PEER_REVIEW: PR #51 viewport object depth (V02)

- PR: Sekiph82/PackLab pull 51, branch `fix/viewport-object-depth`
- Head reviewed: `216c30163a5abee42945d118620768f090c29a86` (commits `4d2528bb`, `216c3016` after V01 head `98798b4c`)
- Reviewer: Claude Code distinct peer reviewer, read-only on the branch. These are the reviewer own
  findings and probes. They are not the builder report or its numbers, and not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
- **Verdict: PASS.** The V01 P1 is closed and both V01 P3s are fixed. No P0, P1 or P2 is open.
  The low/info notes below need no change for this PR.

## 1. V01 P1 closed in the real Labels > Assembled path

Probe `probes/v2_assembled.py` (scratchpad, not in git) builds the real LabelsView scene.
It uses the same steps as `test_labels_per_part.py` (body wrap, closure skirt, top disc,
placement) and calls `labels.assembled_viewer.redraw()`.
It then takes `labels.assembled_viewer.service` exactly as shown: render mode, real fit camera and
the same adapter. Only yaw/pitch are varied, over 72 views (12 yaws x pitch -60/-30/0/20/45/75).
Each label point gets ground truth from an open3d ray cast.

- The real service reports `render_mode = shaded` and opens at yaw 0 / pitch 20 (distance 141.8).
- **Leaked pixels: 0 in total, over all 72 views.** That includes default 0/20, 0/45 and 300/-30.
  At V01 those three were 709, 2,163 and 4,251 px.
- Front-label retention: median 0.995, p5 0.967. The worst is 0.760, on a 792 px view at 0/-60.

My original V01 `label_probe.py` (bounds-fit distance 170, SHADED) reproduces the author numbers
exactly: 3,655 px in total, worst 529 at 240/75, worst retention 0.849.

- **Residual leak.** Rendered at 240/75, it is a 1-2 px fringe at the closure rim silhouette.
  It comes from skirt points lifted 0.2 mm past the edge (sub-mm geometry, cosmetic).
  - It scales with splat size: point_size 1 gives 1,230 px, 2 gives 2,660, 3 gives 3,655, 6 gives 7,765.
  - point_size is not user-settable in apps/ (default 3).
  - Main leaks 597,565 px on the same probe.
- **Retention losses are silhouette-only.** `probes/falsehide.py` maps every lost front pixel back to
  its points. All of them have facing cosines between -0.105 and -0.031: points just past the tangent,
  visible only because of the 0.2 mm lift.
  The diff image shows the losses only on the silhouette edges. No front label is hidden mid-surface.

## 2. Measure & Design overlay keeps the scan visible

`probes/overlay.py` (scan r 40 against a SOLID design of r 38/40/41/42):

| Design radius | 38 | 40 | 41 | 42 |
|---|---|---|---|---|
| Cyan scan pixels | 44,046 | 44,046 | 42,857 | 41,620 |

These are pixel-for-pixel the main values. The new test
`test_measure_scan_stays_visible_inside_a_larger_translucent_design` asserts the same thing, and the
opaque case as its negative.

## 3. No false hiding of on-surface points

`probes/edge.py`, SHADED quad, D 200, tolerance 2 mm:

| Cloud position | yaw 0 | yaw 60 | yaw 80 | yaw 85 |
|---|---|---|---|---|
| On the surface (z = 0) | 361 px | 209 px | 76 px | 93 px |
| 1 mm behind | 361 px (inside tolerance) | partly hidden, as expected (2 mm along the ray) | 0 px | 0 px |
| 4 mm behind | 0 px | 38 px | 76 px | 76 px |

On-surface clouds stay visible at every yaw. At yaw 60/80/85 the pixels still lit 4 mm behind are
the part of the cloud that projects outside the quad silhouette, which is correct.

Other checks in the same probe:
- mesh/mesh: the near face wins in either object order.
- cloud/cloud: the near cloud wins.

## 4. V01 P3s fixed

- **Zero size:** `viewport.py` `render` returns a null image for width or height < 1, before any painting.
  My probe: QSize(0,0) and QSize(0,50) with mesh plus cloud now return OK (V01 raised TypeError).
  Export already raises on a null image with a clear "empty image" error, and Model Viewer substitutes 640x480.
- **Cache:** `_CACHE_BUDGET = 1_000_000` points + faces, LRU via pop/re-insert in `_cached`.
  `_trim_cache(drawn)` never evicts geometry drawn this frame.
  - `probes/v2_cache.py`: after 5 Model Viewer loads of 400k each, it holds 2 entries (800k), within budget.
    The latest load is kept.
  - A single 1.5M cloud over budget is kept while drawn (no per-frame re-conversion).
  - The test `test_array_cache_is_bounded_by_points_but_keeps_the_drawn_scene` is meaningful, not tautological.

## 5. Option A (only SHADED occludes): no regressions found

- **Who sets render modes:** across apps/ the only callers are Package Families (SHADED, meshes only, no
  points) and the new `labels_view.py:817` call.
  - Nothing else resets the mode: there is no mode UI, and no `restore_state` caller outside `viewport.py`.
  - The Assembled clear path at `labels_view.py:684` creates a SOLID service, but it is empty (no geometry).
    `_show_assembled_geometry` (both the fresh and the cached branch) then always sets SHADED.
    `test_labels_per_part.py` asserts this.
- **Assembled look:** I rendered the real service at 0/20, 330/45 and 300/-30 and inspected each.
  Opaque lit body and closure, artwork readable and unmirrored. No back label anywhere, and the grid
  stays underneath.
- **Visible SHADED image:** it still uses the plain mean-depth painter order (the front-faces-last
  order is only for the ID buffer).
  - My ray-cast check measured where the painter-order face ID differs from the true nearest face:
    median 0.8% of covered pixels, max 11% at 330/45.
  - The rendered views show no visible artifact. The differences are between adjacent faces of the same
    surface, which shade the same.
  - Mesh drawing is otherwise unchanged from V01.
- **Elsewhere:**
  - SOLID, NORMALS and WIREFRAME do not occlude, by design: about 830k-889k leak px in the label probe.
    This matches main behaviour for SOLID scenes such as Measure & Design and Model Viewer.
  - The owner merged part (read-only, 41,128 colored points) renders pixel-identical to main
    (11.9 vs 14.3 ms). Temporary renders deleted; no owner data copied.

## 6. Author-flagged edge cases (reviewer-measured)

`probes/v2_winding.py` mutates the real Assembled meshes and runs the same 72-view SHADED ray-cast
leak probe. I ran it once with the head code and once with `probes/nolayer_patch.py`, which turns off
the front-faces-last order (painter order only).

| Mesh variant | Head (front-faces-last) | Painter order only |
|---|---|---|
| Original | 3,655 | 4,198 |
| Fully inverted winding | 3,655 (the signed-volume flip works) | 4,198 |
| 30% of faces randomly flipped | 21,118 | 4,198 |
| Caps removed (open) | 496,438 | 496,447 |

- **L1 (info): inconsistent winding.** Front-faces-last makes mixed winding about 5x worse than painter
  order. It is still 28x better than main.
  It is not reachable today: `tessellate_brep_preview` honours `TopAbs_REVERSED`
  (`core/src/packlab_core/cad_adapter.py:956-964`), so Design Model previews wind consistently.
  If arbitrary scan meshes are ever shown SHADED with points, either gate the reorder on a winding
  check or fall back to painter order for that mesh.
- **L2 (info): open meshes.** The leak is independent of the reorder. Through an opening, a
  zero-thickness wall sits less than 1% of D in front of a label lifted 0.2 mm on its other side,
  so the depth tolerance cannot separate them.
  It is not reachable today: SHADED plus points occurs only in Labels > Assembled, which uses closed
  Design Model previews (0 open edges measured).
- **Splat offsets (`point_size > 1`):** a hidden point draws nothing. The centre pixel of a kept point
  is always written, and the other offsets are depth-tested per pixel against that pixel's own face
  plane. The size sweep in section 1 shows the residual growing only as a silhouette fringe.
  The cross-offset far-overwrites-near approximation predates this PR, and the docstring no longer
  claims strict nearest-per-pixel.

## 7. Timing

960x640, warm median of 7 orbit frames, two runs each. Head vs main (`perf.py`):

| Scene | Head (ms) | main (ms) | Change |
|---|---|---|---|
| 350k cloud alone | 78-86 | 109-122 | faster |
| 350k + 256-face jar, SOLID | 104-138 | 140-143 | faster |
| 350k + 256-face jar, SHADED | 178-186 | 141-145 | **+23-32%** |
| 350k + 10,240-face jar, SHADED | 307-308 | 284-291 | +6-8% |
| 10,240-face jar alone, SHADED | 112 | 171 | faster |
| 10,240-face jar alone, SOLID | 84-87 | 156-195 | faster |

- **L3 (accepted): SHADED with a 350k cloud is slower than the reported 15-20%.** It is not an app
  path: large clouds appear in SOLID views (Model Viewer, Measure & Design), which got faster.
  The only SHADED-plus-points view is the real Assembled scene, measured at 61.6 ms vs 47.7 ms on
  main (which renders it SOLID). That is +14 ms per frame, still interactive. Acceptable.

## 8. Tests, lint, CI, merge

- **Tests:** 236 passed, 1 skipped (209 s), on the PR head with PYTHONPATH pointed at the worktree.
  Files: viewport, viewport_depth, viewport_handedness, viewport_lod, viewport_spike,
  visual_reference_viewport, labels_per_part, label_top_disc, labels_export_library, measure_design,
  model_viewer, package_families, design_review, studio_visual_polish, oval_bottle_family,
  build_model, build_texture_fallback, closure_workflow_studio, project_parts,
  viewer_state_persist, packaging_library_browser, shelf_lineup.
- **New tests reviewed:** the capped-jar test uses real `label_preview_points` at 7 views, including the
  default camera, with a strict 0-magenta check and a 0.97 retention bound. It now catches the V01
  defect class.
- **Lint and types:**
  - ruff check passes.
  - `ruff format --check` on the committed blobs passes for viewport.py, labels_view.py,
    test_viewport_depth.py and test_labels_per_part.py.
  - mypy: "Success: no issues found in 320 source files".
- **CI on the head:** "PackLab Windows Python Quality" (run 46241013713) and "PackLab Signing Material
  Guard" (run 46241013677) both succeeded.
- **Merge:** GitHub reports MERGEABLE / CLEAN. `git merge-tree --write-tree origin/main(3a9875df) HEAD`
  is conflict-free (tree `405de067`). Main gained only the V01 review file since `951012bc`.
- The branch was not modified (HEAD `216c3016`, clean). Probe outputs and synthetic project folders
  were deleted.

## Disposition

**PASS** (CLAUDE_PEER_AUDITED_PASS candidate for the coordinator).
- Open notes L1 and L2 cover inconsistently wound and open meshes. Neither is reachable in current app
  paths. Record them as follow-ups if SHADED-plus-points is extended to scan meshes.
- L3 (SHADED-plus-points timing) is accepted.
