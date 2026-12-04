# PL-0523 Batch SKU renders and DAM hand-off folder

Renders are **visual only, not dimensional truth**. They never change a Design Model, Scan Master or CAD B-rep.

## What it does

`packlab_core.blender_batch_render` renders N SKUs x M scene presets. Each render is a separate Blender process, run one after another, through the existing render path: the scene runner `BLENDER_SCENE_RUNNER` plus the render stage in `blender_render`, launched by `run_blender_render`. The batch adds no Blender-API code.

- **Input per SKU:** the packaging-library SKU id and revision, plus a prepared scene folder containing `blender_scene_manifest.json` and the assets it references. Labels > Render mockup (`DesignWorkbench.prepare_mockup`) writes this folder. A SKU must have at least one label artwork, otherwise it is recorded as `batch_sku_label_artwork_missing`. Assets are checked against their SHA-256 and byte length and copied to a work folder, so the source folder is never written.
- **Scene presets:** `studio-white`, `shelf` and `hand-held`. A preset sets only the camera direction and the lights. It adds no scene geometry and uses no third-party assets. The render stage frames the camera to the real meshes and always renders a transparent background.
- **Blender** is an optional executable that the owner installs. PackLab never bundles it. If Blender is not found, the batch returns `BLENDER_NOT_AVAILABLE` and creates nothing.
- **Cancel:** `is_cancelled()` is checked before each render, and Ctrl+C in the CLI also cancels. Finished renders are kept, the partial render is removed, and the status becomes `CANCELLED`. A failed render is recorded and the batch continues; the status is then `COMPLETED_WITH_FAILURES`.

## DAM hand-off layout

```
<export folder>/                 new or empty folder; never overwritten
  dam_manifest.json              packlab.dam-handoff.v1: status, presets, every render (or its error)
  <sku folder>/<preset>.png      RGBA PNG, transparent background
  <sku folder>/<preset>.json     packlab.batch-sku-render.v1, one per render
<export folder>.zip              only with --zip and status COMPLETED; an existing zip is refused up front
```

Every asset path follows the scene-package safe-relative rule: no `\`, no `:`, no `..` and no root. An asset must be a regular, non-symlinked file inside the scene folder. A failed render records a stable error code in `dam_manifest.json`, never a local path.

`<sku folder>` is the SKU id with every character other than `A-Z a-z 0-9 _ . -` replaced by `_` (for example, `sku:povu-500ml` becomes `sku_povu-500ml`). The exact `sku_id` is stored in the manifest.

Each per-render manifest records:

- the SKU id and revision;
- the Design Model revision;
- the preset name and its digest revision id;
- the label artwork SHA-256s;
- the image path, SHA-256, size and dimensions;
- the Blender version, build hash and executable SHA-256;
- the render settings, the scene package revision and digest, and the PackLab commit if one is given;
- `"note": "visual only, not dimensional truth"` and the authority limits.

## CLI

```
python -m packlab_core.blender_batch_render items.json OUT [--preset shelf ...] [--blender PATH] [--size 1024] [--samples 32] [--packlab-commit SHA] [--zip]
```

`items.json` has the form `{"items": [{"sku_id", "sku_revision_id", "scene_folder"}]}`. A relative `scene_folder` is resolved against the folder that contains `items.json`.

## Studio

Labels > **Batch render SKUs (Blender)...** opens a dialog (`packlab_studio.batch_render_dialog`) that needs no open Design Model. The owner adds one prepared scene folder per SKU (a folder holding `blender_scene_manifest.json`, as Render mockup writes), types each row's packaging-library SKU ID and SKU revision, ticks the presets, chooses an empty export folder and, optionally, the zip. The batch runs `run_batch_renders` on a worker thread at 640 px and 16 samples (as Render mockup) with a 600 s limit per render, with a progress bar and a Jobs-panel entry. Cancel stops before the next render and kills a running Blender process; the batch ends as `CANCELLED`, and finished renders are kept. Closing the dialog also cancels. When the batch ends, the dialog shows its status, the count of rendered images and the failures grouped by error code. Without Blender it shows the same message as Render mockup and creates nothing.

The real-render evidence is in `coordination/sessions/M21-C001/PL0523_REAL_RENDER_EVIDENCE.md`.

## Out of scope

- Uploading to any service. The hand-off is a local folder or zip only.
- Brand Vault and ERP DAM integration.
- Background or shelf scenery.
- Picking SKUs from the packaging library. The library has no link from a SKU to a scene folder, so the owner types the SKU ID and revision for each row.
- Colour-managed or print-proof output.
