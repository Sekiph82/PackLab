# CLAUDE_PEER_REVIEW PL-0523 V01-R1 (fix verification)
PR #121, head 4e399c40c0519802d1df9852ae3e54bd155799bd (fixes in bd7ef219), against V01 at d4a65caa. Reviewer: independent Claude reviewer (not the author); findings below are the reviewer's own.
Verdict: PASS (V01 H1, M1, M2, L1-L4 resolved; 3 LOW advisories open). Real Blender render: NOT_VERIFIED by the reviewer (mocked only). Task stays [ ] (no Studio entry, no reviewer-seen real render).

Evidence (reviewer-run, Windows, venv Python):
- pytest tests/core/test_blender_*.py tests/studio/test_labels_export_library.py: 109 passed, 7 skipped. ruff check core apps server tools tests: pass. mypy --no-incremental core apps server tools: 354 files clean.
- Escape probes (mocked Blender): asset paths `\Users\x.png`, `C:x.png`, `assets\..\x.png`, `assets//x.png`, `./assets/...`, trailing `/` -> batch_scene_asset_path_invalid, export holds only dam_manifest.json; `CON` / `assets/CON.png` -> FileNotFoundError (fail-safe). `assets` replaced by an NTFS junction (mklink /J) to an outside folder with digest-matching files -> batch_scene_file_not_regular_inside_folder (is_symlink False, caught by resolve().is_relative_to). Scene folder itself given as a junction -> COMPLETED (legitimate use kept).
- Error codes: executor raising AttributeError / ValueError with a local path -> recorded as "AttributeError" / "ValueError" only; no path in dam_manifest.
- Cancel after 3 renders with --zip: CANCELLED, 3 complete json+png pairs kept, .work removed, no zip. Existing <export>.zip refused before anything is created (test).
- Mutations (restored, git clean): evidence raise -> 7 failed; safe-relative raise -> 5 failed; byte_length -> 1 failed; casefold -> 1 failed; pair cleanup -> 1 failed; _error_code -> 16 failed. SURVIVED: symlink-component check and resolve-inside check in _read_regular (symlink test skips without privilege; no junction test); behaviour confirmed by the reviewer's junction probe instead.

Open LOW advisories (not blocking):
- R1-L1 tests: add a junction-based test (mklink /J needs no privilege) so _read_regular's resolve-inside check is guarded on Windows CI; the symlink test skips there.
- R1-L2 blender_batch_render.py run_batch_renders: `except Exception` per SKU/render records programming errors by type name only, with no traceback or log; acceptable for the hand-off (status COMPLETED_WITH_FAILURES is not silent) but diagnosis needs a local log line.
- R1-L3 an interrupt landing after _render_one has written the pair but before renders.append leaves one complete pair on disk that dam_manifest does not list (tiny window).
- Carried: real Blender render and owner reachability (no Studio entry) remain open; ruff format diffs in this checkout are CRLF artefacts.
