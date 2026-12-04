# CLAUDE_PEER_REVIEW PL-0523 V01
PR #121, head d4a65caa6807a177c20c0e5e5730daab98b5b7f3, base 906f261a. Reviewer: independent Claude reviewer (not the author).
Verdict: CHANGES_REQUIRED (1 HIGH, 2 MEDIUM, 4 LOW). Real Blender render: NOT_VERIFIED by the reviewer (mocked only; builder reported a local smoke run). Task stays [ ].
Evidence: focused pytest (tests/core/test_blender_*.py + tests/studio/test_labels_export_library.py) 89 passed 6 skipped; ruff check pass; mypy 354 files clean; ruff format diffs are CRLF checkout artefacts. Probes with mocked Blender; 5 mutations, restored.
H1 blender_batch_render.py:272-279 _stage_scene: rooted / drive-relative asset paths pass the is_absolute/'..' check on Windows; read from scene-drive root, write to export-drive root outside the export folder, not cleaned. Arbitrary file write. Fix: safe-relative rule + resolve().is_relative_to; refuse symlinks; test.
M1 :246-247 make_archive overwrites an existing <export>.zip. Refuse up front; test.
M2 :299-306, :324-325 AttributeError escapes; one bad SKU aborts the batch, no dam_manifest, orphan renders. Validate or catch; test.
L1 :379 str(OSError) puts absolute local paths incl. user name in dam_manifest; use error codes.
L2 :181-183 case-sensitive folder collision check; :387 dead '.work' check.
L3 KeyboardInterrupt during staging not converted to CANCELLED; png written before json.
L4 test gaps: evidence validation, asset path check, byte_length mutations survive; no tests for path escape, symlink, evidence mismatch, existing zip, load_blender_scene_package negatives, CLI.
OK: fixed PackLab runner only; subprocess list/shell=False/--factory-startup --disable-autoexec/timeout; .work deletion confined; no-Blender no-op; visual-only honest; licence register row accurate. Core+CLI acceptable as a documented slice; owner reachability and real render evidence remain open.
