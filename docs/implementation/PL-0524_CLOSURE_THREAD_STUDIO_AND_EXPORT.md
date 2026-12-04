# PL-0524 Closure thread: Studio entry point and STEP/GLB export

Everything here is **nominal, mm_unverified and not for mould use**. There is no tolerance stack, no thread standard table and no physical validation. `physical_accuracy_validation_status` stays `DEFERRED_OWNER_VALIDATION` and `mold_use_authorized` stays `false`.

The core contract is in `core/src/packlab_core/closure_thread_profile.py` (PR #122): `BottleFinishThread`, `CapThread`, `check_closure_fit`, `attach_closure_thread` and `closure_thread_stale_codes`. This document covers the parts added on top of it.

## Studio entry point

Measure & Design > Design Model (editable) > **Neck finish / closure…** opens `ClosureThreadDialog` (`apps/windows-studio/src/packlab_studio/closure_thread_view.py`).

- **When it is enabled:** only for a revolved (round) Design Model (`md.DesignState`). A lofted section model has no revolved neck.
- **What the owner enters:**
  - the finish: T, E, I, H, S, pitch, turns, thread starts, flank angle, seal land width and seal diameter;
  - optionally, the cap thread: major diameter, minor diameter and pitch.
- **Attach:**
  - Attach calls `attach_closure_thread` on the current revision. That is the revolved fit with the latest model, including any overall-dimension edits.
  - The new revision is adopted by the view. It is unsaved until the owner presses Save Design Model revision.
  - The dialog shows the fit status, the fit codes, the review codes and the stale codes, verbatim.
- **Refusals:** a refusal shows `Refused: <code>`, for example `thread_depth_must_be_positive`, and nothing is attached.
- **Opening on a model that already carries a closure thread:**
  - The dialog pre-fills the recorded finish values.
  - It shows `Stale codes: closure_thread_neck_geometry_changed` if the neck profile or feature zones changed since the thread was attached.
  - Re-attaching clears the stale state.
- **Warning:** the text "mm_unverified, not for mould use" is always visible, and it is repeated after every attach and export.
- **Turkish:** the strings are in one contiguous block in `i18n.py`, marked "PL-0524 neck finish / closure".

## STEP / GLB export

`packlab_core.closure_thread_export.export_closure_thread(model, folder)` writes three files, create-only: `closure-thread.step`, `closure-thread.glb` and `closure-thread.json`. In Studio, the dialog's **Export thread geometry (STEP + GLB)…** button calls it after an attach.

### Dependency inventory

OCCT 7.9.3, through `cadquery-ocp-novtk==7.9.3.1.1`, is already a selected dependency. It is in `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md` (PL-0289, LGPL-2.1 with the OCCT exception, binding Apache-2.0, redistribution still gated). It already backs `cad_step_export`, `cad_mesh_export` and `cad_stl_export`. No new dependency was added.

### Geometry

The geometry comes only from the `BottleFinishThread` values recorded on the revision. `finish_from_model` rebuilds and re-validates them, and nothing else is read.

- **Frame:** finish-local. z is the bottle axis, z = 0 is the finish base (H below the top) and z = H is the top (seal plane). The export is not yet placed on the Design Model's axial frame.
- **Finish wall:** a closed solid of revolution from I/2 to E/2, over the height 0..H.
- **Thread:** one closed V ridge per start, from the root radius E/2 to the crest radius T/2.
  - The tooth base is `2 * depth * tan(flank / 2)`. The parameters carry no crest or root flat.
  - The centre line starts S below the top and runs `turns` turns of lead `pitch * starts`. Starts are 360/starts degrees apart, so adjacent ridges are one pitch apart.
  - The thread is right-hand. This is an assumption, because there is no handedness parameter.
- **Seal land:** an open annulus surface on the top plane, at `seal_diameter / 2 ± seal_land_width / 2`. It is a marker only: it has no thickness and it is coincident with the wall top where they overlap.
- **Approximation:**
  - Both formats use the same stations: 64 per turn by default.
  - The STEP thread is a ruled loft (`BRepOffsetAPI_ThruSections`) through the V sections, so it is piecewise-ruled, not an exact helical sweep. The maximum crest chord sagitta is recorded in the metadata.
  - The STEP wall and seal land are exact revolutions.
- **Bodies are separate:** the wall and the ridges are not fused. No boolean union is made.

### Files and metadata

- **STEP:**
  - The unit label is `MM`. The values are numerically the mm_unverified design values.
  - The product name is `closure-thread-mm-unverified-not-for-mould-use`.
  - The file is written as one product, not as an assembly, with the FILE_NAME timestamp taken from the model's `created_at_utc`. This keeps the output byte-identical across runs and processes.
  - The OCCT write settings are changed under the same lock as `cad_step_export` and are restored afterwards. Each setting call is checked; a failure refuses with `closure_thread_step_option_configuration_failed`.
  - A failed ridge loft refuses with `closure_thread_loft_failed`, and nothing is written. Studio shows `Refused: <code>`.
  - The intermediate STEP is written to a uniquely named temporary file in the target folder, so an existing file is never overwritten.
  - After writing, the file is reopened with `STEPControl_Reader`. The export fails unless the reopened units are `millimetre` and the solid count is 1 + starts.
- **GLB:**
  - The GLB is written by the existing `cad_mesh_export` GLB encoder.
  - The buffer is in mm_unverified, with a reversible 0.001 node scale to metres.
  - The node extras carry the full metadata.
- **JSON metadata:**
  - the contract `packlab.closure-thread-export.v1`;
  - the source revision id and the finish values;
  - the frame, the thread form and the handedness;
  - the approximation and the body triangle ranges;
  - `unit`/`coordinate_unit` = `mm_unverified` and `scale_state` = `metric-unverified`;
  - `tolerance_stack_applied: false`, `mold_use_authorized: false` and `not_for_mould_use: true`;
  - the review codes;
  - `bottle_finish_provenance`: the unit, scale state and provenance (ENTERED or OWNER_MEASUREMENT) of each value, as recorded at attach time; `owner_measured` lists the owner-measured names; `cap_thread` is copied as recorded;
  - `stale_codes` and `source_revision_saved`, as passed by the caller. Studio passes the current stale codes and whether the source revision is the one it last saved. `null` means the caller did not check;
  - the STEP and GLB SHA-256 values and the STEP reopen summary.
- **Review codes:**
  - `thread_tooth_extends_above_finish_top` when half a tooth base is more than S;
  - `thread_tooth_extends_below_finish_base` when the last tooth runs past z = 0.

## Tests

`tests/core/test_closure_thread_export.py`:

- **Thread invariants (one start and two starts):**
  - crest radius T/2 and root radius E/2;
  - the centre line runs from S to S + turns·pitch·starts below the top;
  - one turn equals one lead along the axis;
  - right-hand direction;
  - tooth base;
  - adjacent starts are one pitch apart.
- **Closed bodies:**
  - every edge is shared exactly twice, with consistent winding;
  - the signed volume is positive;
  - the wall volume matches the analytic polygonal annulus.
- **The seal land is open.**
- **Deterministic output:** STEP, GLB and JSON are byte-identical across two exports, and the OCCT write settings are restored.
- **Independent readers:**
  - OCCT `STEPControl_Reader`: millimetre units, two solids, bounds ±T/2 and 0..H;
  - Open3D on the GLB: metre scale, and each closed body is watertight and orientable.
- **Refusals:** a model without a closure parameter, a destination that already exists, and a failed loft (patched). A user file with the old fixed temporary name is left untouched.
- **Provenance:** the owner-measured name and the per-value provenance appear in the JSON and in the GLB extras.

`tests/studio/test_closure_thread_view.py` runs offscreen Qt:

- the section is reachable from Measure & Design;
- a valid input attaches and the view adopts it;
- the export button writes the three files;
- an invalid input shows the refusal code;
- a cap pitch mismatch shows `PITCH_MISMATCH`;
- an attach works on a dimension-edited revision;
- stale codes are displayed after a neck edit and are cleared by re-attaching;
- the Turkish strings exist.

## Limits and follow-ups

- **Nominal geometry only:**
  - no tolerance stack;
  - no thread run-out or end taper;
  - no crest or root radii;
  - no buttress or modified forms;
  - no lugs or bead;
  - no tamper band.
- **Not physically validated:** this is not a seal-performance or mould-ready model.
- **Neck and frame:**
  - The thread is not placed on the Design Model's neck axial frame.
  - The thread values are not rescaled when the overall dimensions are edited after an attach. The stale check compares profile and feature-zone ids only.
- **Drafts:** an unsaved attach is not part of the autosave draft, which re-fits and re-applies dimensions. Save Design Model revision persists it in the model JSON.
- **Fused solid:** an exact helical sweep and a fused single solid (wall ∪ ridges) are a follow-up. Neither is needed for viewing or reference, and both are fragile in OCCT booleans.
- **Redistribution:** OCCT redistribution remains gated by the licence register.
