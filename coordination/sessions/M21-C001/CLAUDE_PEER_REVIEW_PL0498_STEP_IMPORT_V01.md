# CLAUDE_PEER_REVIEW PL-0498 STEP import, V01

- Reviewer: Claude Code independent peer reviewer (packlab-reviewer role). Not the builder; not CHATGPT_AUDIT or CODEX_PEER_REVIEW.
- Date: 2026-12-01
- PR: https://github.com/Sekiph82/PackLab/pull/83, head 2d3e0c2c4e4299a889ad9f92372f869f95ff09ce (one commit on origin/main 00398aa6)
- Worktree: read-only detached .claude/worktrees/pl0498-review; no repo files edited (this record is uncommitted).
- Scope: core/src/packlab_core/cad_step_import.py (new), tests/core/test_cad_step_import.py (new), apps/windows-studio/src/packlab_studio/viewport.py (load_geometry STEP branch), apps/windows-studio/src/packlab_studio/model_viewer.py (filter, upright, note), tests/studio/test_model_viewer_step.py (new).
- Task: TASKS.md line 995, PL-0498 "STEP import into a Design Model reference and one recorded round-trip interoperability check (AUD-24)".

## Verdict

PASS_WITH_FINDINGS for merging this PR as a first slice. PL-0498 must stay [ ]: the import is not attached to a Design Model reference yet (finding 6), and there is no interoperability check with a STEP file written by another CAD system (the PR and commit message say so honestly).

## Evidence I ran myself

- pytest tests/core/test_cad_step_import.py tests/studio/test_model_viewer_step.py tests/core/test_cad_step_roundtrip.py tests/studio/test_model_viewer.py: 16 passed (5.7 s), venv Python, PYTHONPATH core/src;apps/windows-studio/src, QT_QPA_PLATFORM=offscreen.
- ruff check on the 5 files: all checks passed. ruff format --check on the committed blobs (git show HEAD:file via stdin): all 5 OK. The working-tree check fails only because this checkout has CRLF line endings, not a source defect.
- mypy on the 5 files: no issues.
- CI on PR #83: "Scan tracked repository for signing material" pass; "Locked Python quality" still pending when I looked. CI result: NOT_VERIFIED by me.
- My own probes (scratch scripts, not committed):
  - Cylinder r31 h120 baseline: size (62, 62, 120), volume exact, mesh signed volume +360800 mm3 (positive, so face orientation is handled and normals point outward; 0.4 % below exact at 0.2 mm deflection, as expected).
  - File written with write.step.unit=M: declared unit metre, size still (62, 62, 120) mm. Correct.
  - Compound with the same box shared twice, one instance moved by a TopLoc_Location: BREP bounds and mesh bounds both [0,0,0,110,20,30], mesh volume 12000. Location transforms in _mesh are correct.
  - Two-root file (two Transfer calls): OneShape returns both, 2 solids, one length unit, bounds cover both. Correct.
  - Reversed solid: volume 6000, mesh volume +6000. Correct.
  - Non-ASCII Windows path (Turkish folder and file name): imports fine.
  - Large file: compound of 5000 cylinders, 32.5 MB STEP, 15000 faces: import + mesh 31.3 s, RSS +305 MB, process peak working set 1.04 GB, 700k triangles. A 2000-cylinder 6.5 MB file: ReadFile 1.0 s, TransferRoots 3 s, BRepCheck 1.05 s, mass properties 0.8 s, mesh 4.9 s (mostly the Python per-node loop); total about 10 s.
  - Model Viewer open_model() on the 6.5 MB file: 13.6 s, synchronous (see finding 2).

## Findings

1. MEDIUM - millimetre claim depends on an unchecked process-global OCCT setting. cad_step_import.py:95-99 and the module docstring (line 8: "OCCT converts lengths to millimetres on transfer"). OCCT converts to the unit in Interface_Static "xstep.cascade.unit", which is process-wide. With xstep.cascade.unit=M set by any other code in the process, the same mm cylinder imports as size (0.062, 0.062, 0.12), and with INCH as (2.44, 2.44, 4.72), still labelled bounds_mm/volume_mm3. Nothing in the repo sets that key today (only write.step.unit is changed, by cad_step_export.py:186-272 and tests/core/test_cad_step_roundtrip.py:53-64, and I checked that write.step.unit does not affect reading), so this is a latent defect, not a live one. Fix: call reader.SetSystemLengthUnit(1.0) before TransferRoots(). I checked that with xstep.cascade.unit=M set, this gives z max 120.0 mm. Add a test that sets xstep.cascade.unit to M, imports, checks mm, and restores the setting.

2. MEDIUM - a large STEP freezes the UI thread. model_viewer.py:252-255 open_model() calls self.load(Path(chosen)) with the default background=False, so _read -> _display -> load_geometry -> import_step_reference runs on the Qt thread. This was already true for other formats, but STEP costs far more per byte (about 1 s per MB in my probes: 6.5 MB took 13.6 s, 32.5 MB took 31 s). A supplier assembly can freeze PackLab for tens of seconds or minutes. The background path (load with background=True) already exists and handles errors (_work catches everything). Use it for the Open button, or at least for .step/.stp.

3. LOW - the 512 MB limit cannot be reached in practice. cad_step_import.py:22 and 89-93. read_bytes() keeps the whole file in Python memory while OCCT parses the same file again from disk, and in my probe memory grew by about 10 times the file size (32.5 MB -> +305 MB, 1 GB peak). Extrapolated, 512 MB means several GB of RAM and about 8 minutes, all on the UI thread (finding 2). Hashing streamed in chunks and a lower limit for the viewer (for example 64-128 MB) would be more honest. Also, the file is read twice (Python for the SHA/product names, OCCT by path). A file replaced between the two reads would give a SHA that does not match the geometry (TOCTOU). Low risk on a desktop.

4. LOW - volume is reported for geometry that has no volume. cad_step_import.py:132 volume_mm3=abs(...). A shell-based surface model (closed box written as ShellBasedSurfaceModel) gives solid_count 0 but volume 6000. A single open face gives volume 0.0. A compound of two coincident boxes gives 12000 (overlap counted twice). abs() also hides a negative (inside-out) result instead of reporting it. as_dict exports volume_mm3 with no flag saying whether it is the volume of closed, non-overlapping solids. Suggest volume_mm3=None (or a volume_basis field) when solid_count == 0, and a note that overlapping solids in a compound are summed.

5. LOW - the status line contradicts itself for non-mm files. model_viewer.py:110 adds "(mm declared by the file, not measured)", then _finish_read adds "Units as stored in the file." For a file declared in centimetres, the viewer shows coordinates converted to mm, so "as stored in the file" is wrong. Wording could also be clearer: the file declares its unit (cm), and PackLab converts that to mm. Suggest "converted to mm from the unit declared by the file" and leaving out the generic sentence for STEP. The UI language is English, like the rest of the Model Viewer (that view has no Turkish translation layer), so there is no Turkish UI regression.

6. LOW / SCOPE - "into a Design Model reference" is not delivered. StepImportReference.as_dict() (with authority_class EXTERNAL_CAD_REFERENCE, measured_by_packlab False, mold_use_authorized False, manufacturing_authorized False) is not called anywhere in the app. Nothing links the import to a Design Model or project record, and the viewer only shows the mesh. The labels are honest: never METRIC_VERIFIED, never a Scan Master, no mould or manufacturing claim, and I found no wording that claims more than this. But the task's "Design Model reference" part is still missing.

7. LOW / TEST QUALITY - the "round-trip" test (test_packlab_design_model_step_round_trip) writes and reads with the same OCCT 7.9 kernel. It shows self-consistency (bounds match to 1e-6, solid count, product name), not interoperability, and should not be counted as the task's "interoperability check". The PR says this correctly. The centimetre test is good and not tautological: it edits the STEP text and expects a 10x size. The cylinder test checks volume and area against closed-form values. Missing tests: an assembly or located-instance file (no defect in my probe, but untested), a shell-only file (finding 4), a non-ASCII path (works), and the xstep.cascade.unit guard (finding 1).

8. INFO - _PRODUCT_NAME (cad_step_import.py:23) captures the first PRODUCT argument, which is the product id, not the name (second argument). OCCT-written files use the same text for both. Other CAD tools often put a part number in the id. There is no word boundary, and the regex also matches inside string literals. Non-ASCII STEP escapes (X2/X0 sequences) are decoded as raw latin-1. Display-only metadata, low impact.

## Things I checked that are fine

- Face orientation: TopAbs_REVERSED faces get their winding swapped, and the signed mesh volume is positive for normal and reversed solids.
- Location transforms: BRep_Tool.Triangulation_s with a location, then Node(i).Transformed, handles located and shared sub-shapes.
- OneShape on multi-root and compound files returns everything; FileUnits returns one length unit for one-context files.
- Bad-input refusals: wrong extension, empty file, non-STEP header, header-only STEP, symlink. ViewportLoadError CORRUPT is shown as "Cannot open ..." in the viewer, not raised.
- The STEP files are not modified; _upright changes only the display.
- No new dependency (OCP is already in the locked runtime); no secrets or private data in the diff.

## Required before PL-0498 can be [x] (not for this PR)

- A recorded import of a third-party STEP file whose licence allows it (for example a NIST CAx-IF/PMI test file), with the source, SHA and expected values from that tool. Not done.
- A Design Model reference record (persisted as_dict linked to a Design Model/project). Not done.
- A real-app check of opening a STEP in Model Viewer on the owner PC (tests are not delivery evidence). Not done.
