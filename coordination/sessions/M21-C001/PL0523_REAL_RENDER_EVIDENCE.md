# PL-0523 real Blender batch render evidence (2026-12-04)

These renders are **visual only, not dimensional truth**. They prove that the batch path runs end to end with the real Blender on the owner machine. They do not show physical accuracy, print fit, colour or material fidelity.

- **Base:** origin/main `3cb4ce197ab6896dc00aa325510e2f17ebcf67dc` plus the branch `feat/pl-0523-studio-entry` (the Studio dialog).
- **Inputs:** synthetic only. There are two nominal jars from `nominal_jar_design_document`: 50 mm x 85 mm with clear PET, and 90 mm x 70 mm with the default material. Each jar has one WRAP label and the inline test SVG (a red band with a blue dot). Labels > Render mockup (`DesignWorkbench.prepare_mockup`) prepared each one into a scene folder. The SKU ids and revisions are invented (`sku:synthetic-jar-*`). No supplier, private or Kenya data was used.
- **Blender:** found by `packlab_core.blender_capability` (`discover_blender`: READY) at `C:\Program Files\Blender Foundation\Blender 5.2\blender.exe`. The provenance is version `5.2.2 LTS`, build hash `d13f752e3b9c`, branch `blender-v5.2-release`, build date 2026-09-15, executable SHA-256 `f141a3c5754500e6f84361099a4cd53f0bb7662b6a0d2cfaaa8fbb63e92234a0`.
- **Scratch:** `<owner workspace>\.claude\scratch\pl0523real`. It was deleted afterwards, and no PNG was committed.

## Run 1: CLI, 2 SKUs x 2 presets

```
python .claude/scratch/prep_real.py <scratch>            # 2 scene folders + items.json
python -m packlab_core.blender_batch_render <scratch>/items.json <scratch>/dam \
  --preset studio-white --preset shelf --size 512 --samples 16 \
  --packlab-commit 3cb4ce197ab6896dc00aa325510e2f17ebcf67dc --zip
```

- **Exit code:** 0.
- **Status:** `COMPLETED`.
- **Renders:** 4 of 4, all `RENDERED` with no failures.
- **Engine:** `BLENDER_EEVEE`, 512 x 512 RGBA PNG, transparent background, 16 samples.

| SKU | Preset | PNG SHA-256 | Bytes |
|---|---|---|---|
| sku:synthetic-jar-50x85 | studio-white | `4e29ede3be248bacd2a96ae978286e7649bbcabe299744c68a1ec999d346460a` | 117285 |
| sku:synthetic-jar-50x85 | shelf | `81a2521107bbb0a67667b79c4b12c247b83b3f96172910ace41eee2e0d230c28` | 130438 |
| sku:synthetic-jar-90x70 | studio-white | `746dce51c2cb669a89dfb7941669a449e81ee2e3d34379360bd384c10f6cf79e` | 96491 |
| sku:synthetic-jar-90x70 | shelf | `4edcf80327135745caaaf9dbd6398851c76f79d873dd44df0267032961a0c0ec` | 135569 |

- Every PNG's SHA-256 was recomputed from the file and matches `dam_manifest.json` and its per-render JSON.
- **`dam_manifest.json` SHA-256:** `c8eb9a5cfad5ca9951feebd663dcd588ccd371ca1e06958f25668181dc5ff2ef`.
- **`dam.zip` SHA-256:** `43365ca1e88989f116c8c1c2e6eb2caa094b6c8845ad03c57cfcb47f6e3241b5`.
- **Visual check:** one PNG (90x70 shelf) was opened. It shows the jar with the red wrap band on a transparent background.
- **Timings:** each Blender process is one render. The renders finished at 08:36:37.9, 08:38:57.1, 08:41:01.4 and 08:43:15.6 (+03:00), so the gaps between them were 139 s, 124 s and 134 s. The whole batch took about 8.5 minutes. The CLI start time was not captured to the second.

## Run 2: Studio from source, Labels > Batch render SKUs (offscreen)

`.claude/scratch/ui_real.py` builds `StudioMainWindow`, selects the Labels route, clicks `packlab.labels.batch-render` and adds the 50x85 scene folder through the dialog. It types a SKU revision, keeps only `studio-white`, chooses an empty export folder and clicks **Render batch**. The run is offscreen (`QT_QPA_PLATFORM=offscreen`). It used no visible screen and did not launch the published `PackLab.exe`, which does not contain this change yet.

- **First attempt:** this used 1024 px with 32 samples and the core's 300 s per-render timeout. The dialog reported `Batch COMPLETED_WITH_FAILURES: 0 of 1 rendered ... Failures by error code: blender_render_timed_out ×1` after 302.9 s. The timeout killed Blender, and no blender.exe was left running. This is real evidence that the failure-by-code display works. Because of it, the dialog now uses Render mockup's 640 px and 16 samples, with a 600 s limit per render.
- **Second attempt (640 px, 16 samples, 600 s limit):** the dialog reported `Batch COMPLETED: 1 of 1 rendered into <scratch>\ui-dam.` The elapsed time was 302.2 s from Run to done; the source Studio ran alone. SKU id `jar-50x85-mockup` came from the folder name, which the dialog fills in by default. The preset was `studio-white`, 640 x 640, 16 samples. The PNG SHA-256 is `bd07a146635132d3aef514dc9049d4264756b4168ec0875750996e6a8092d73b` (174813 bytes). It matches the manifest, the build hash is `d13f752e3b9c` and `packlab_commit` is `3cb4ce19...`. The `dam_manifest.json` SHA-256 is `0f3f39d1ee675db107acc9077248d690c899271aaf04e6a1510105c7f0e9ce69`. The PNG was opened and shows the clear-PET jar with the red wrap band on a transparent background. The SVG's blue dot is not visible from the front in either run; it sits at the label's left edge, near the seam. No blender.exe was left running.

## Provenance of the code that ran, and how to reproduce it

- **Run 1** ran the merged core CLI at base `3cb4ce19`. The scene folders were prepared with the merged `prepare_mockup`.
- **Run 2** ran **uncommitted** dialog code. That code is the working copy of `batch_render_dialog.py` and its Labels button, before commit `984a1902`; the second attempt ran it with the 640 px / 600 s change. The `packlab_commit` value `3cb4ce19…` in Run 2's manifests is the base commit, not the code that ran. The dialog takes this value from `git rev-parse HEAD` of the source checkout. Later review fixes (V01: the cancel race, Jobs progress) were not re-run against real Blender.
- The helper scripts were not committed. They were kept in `.claude/scratch` and deleted afterwards. To reproduce the run:
  - **`prep_real.py <scratch>`:** creates a `QApplication`. For each jar (50x85 mm with `material-pet-clear-visual`, and 90x70 mm with the default material) it does the following:
    - writes `nominal_jar_design_document(height_mm, diameter_mm, created_at_utc="2026-12-04T00:00:00Z")`;
    - `DesignWorkbench.open_document`;
    - `add_label_zone(suggest_label_zone(WRAP))`;
    - `import_artwork` with the SVG `<svg width=200 height=40><rect fill=#d22/><circle cx=20 cy=20 r=15 fill=#22d/></svg>`, which is the same as `tests/studio/test_labels_export_library.py::SVG`;
    - `prepare_mockup(<scratch>/scenes/<name>)`.

    It then writes `items.json` with `sku_id` set to `sku:synthetic-<name>` and `sku_revision_id` set to `synthetic-sku-rev:<name>`.
  - **`ui_real.py <scratch> <scene folder>`:** works offscreen. It does the following:
    - builds `StudioMainWindow`;
    - runs `navigation_panel.select_route(Route.LABELS)`;
    - replaces `labels.choose_directory` with the scene folder, then `<scratch>/ui-dam`;
    - clicks `packlab.labels.batch-render` and then `packlab.batch.add`;
    - sets row 0's SKU revision to `synthetic-sku-rev:ui`;
    - unticks `shelf` and `hand-held`;
    - clicks `packlab.batch.export` and then `packlab.batch.run`;
    - calls `processEvents` until the batch is no longer running, then prints the elapsed time, the status text and the batch status.

## Limits

- The renders are visual only, not dimensional truth, and the inputs are synthetic jars, not POVU or factory parts.
- EEVEE is slow on this machine: about 2 minutes per 512 px render and about 5 minutes per 640 px render in the Studio. The 1024 px x 32 samples attempt timed out at 300 s. Large batches will take hours. They run one at a time and can be cancelled. The 600 s limit per render may still be too short on slower machines; in that case the render fails as `blender_render_timed_out` and the batch continues.
- Cancel was not exercised against a real Blender process. The offscreen tests cover it: they kill a real sleeping Python child process, cover the cancel-before-handle race and close the dialog mid-run. The timeout-kill path was exercised with real Blender in the first Run 2 attempt.
- The offscreen Qt platform has no fonts, so dialog grabs show glyph boxes. Run 2 checks the behaviour and the status text, not the visual look.
