# CLAUDE_PEER_REVIEW — PL-0491 Delete scan (PR #159) — V01

Reviewer: Claude Code independent source reviewer (subagent; did not author the change).
Base: origin/main 3a287eb6. Head: 9421dcce7a53a675b47fcf435daeb7cbc050988c (branch pl0491-delete-scan).
Scope: `git diff origin/main...HEAD` (7 files, +555): scan_delete.py (new), project.py, provenance.py,
build_model.py, shell.py, i18n.py, tests/studio/test_scan_delete.py.

## Verdict: CHANGES_REQUIRED

One HIGH data-loss finding (unvalidated state paths fed to rmtree). Everything else is MEDIUM/LOW.

## Tests run by reviewer

`QT_QPA_PLATFORM=offscreen .venv python -m pytest -q -p no:cacheprovider --basetemp .claude/scratch/r491
tests/studio/test_scan_delete.py tests/studio/test_build_model.py tests/studio/test_project.py tests/studio/test_history.py`
-> 32 passed in 8.92 s (Python 3.12.10, Windows 11). Basetemp deleted afterwards. No CI run inspected.

## Findings

### HIGH-1 Path escape: tampered/foreign project state can make Delete scan rmtree anything
- project.py:1167-1191 (`forget_scan`) collects `artifact_path` / `mesh_artifact_path` /
  `photo_artifact_path`, `part_placement.artifacts.*` and `interior_merge.artifact_path` straight from
  the raw state read by `_read_authority` (project.py:1641-1680, no schema validation of these fields).
- scan_delete.py:157 `files += [layout.root / item for item in forgotten["files"]]`, then
  scan_delete.py:169 `_remove(path)` which `shutil.rmtree`s directories and chmods read-only files
  (scan_delete.py:57-68).
- `Path(root) / "C:/Users/x"` yields `C:\Users\x`; `root / "../../x"` escapes the root (verified in the
  venv). The regexes in `record_part_merge` (project.py:1277), `record_part_placement` (1304) and
  `record_interior_merge` (1329) only guard the write path; a hand-edited, corrupted, restored or
  received project folder (authority.json + state.json mirror) bypasses them. Result: deleting one scan
  can recursively delete arbitrary owner folders, including other projects. Also start() hashes those
  paths recursively (scan_delete.py:125-126, `rglob("*.ply")` over arbitrary dirs) — read-only, but
  can be slow/unbounded.
- Required fix: at the destructive boundary, re-validate each path with the same fullmatch regexes
  (or `ProjectLayout.path`/`safe_relative_path` + `resolve().is_relative_to(root/"derived"/"parts")`),
  skip/refuse anything else, and only `unlink` files there (never rmtree a state-supplied path). Add a
  negative test with a tampered `artifact_path` ("../../victim", absolute path) proving the victim
  survives.

### MEDIUM-1 Project switch / build start not blocked while a deletion is in flight
- shell.py:1184-1191 `new_project`/`open_project`/`close_project` and `ProjectManager._ensure_close_allowed`
  (project.py:1691) consult only `job_manager.active_jobs()`; the deleter is not a job.
  `ScanDeleter._forget` (scan_delete.py:146-158) re-reads `self.projects.layout` after the hashing
  worker returns. If the owner opens another project during hashing, the delete is applied to the
  *new* project (its raw copy of the same scan, its builds, its Combine records) — contradicting the
  confirmation text "other projects keep their own copy".
- `start_build` (shell.py:970-986) and Combine starts do not check `scan_deleter.busy`; a build of the
  same scan started between the busy-job check (shell.py:997) and the file-deletion worker would have
  its workspace/raw input deleted underneath it.
- Fix: capture `layout` in `start()` and abort in `_forget` if `self.projects.layout` is not that
  layout; make start_build/Combine/project switch refuse while `scan_deleter.busy` (or register the
  deletion as a job so existing guards apply).

### MEDIUM-2 Partial-failure ordering in the inbox can fail-close the whole inbox
- scan_delete.py:73-77 deletes `raw/{sha}.packscan` before `raw/{sha}.json`. If the package unlink
  succeeds and the metadata unlink fails (AV/indexer lock is common on Windows), the next
  `IngestIndex.verify_against_raw_metadata` (ingest_index.py:103-114) raises
  `raw_metadata_digest_mismatch` for that orphan metadata, failing the inbox authority closed for every
  scan. Delete the `.json` metadata first (then a leftover package is a harmless orphan). Conversely,
  if both raw files survive, the rebuild resurrects the scan (index record was already removed,
  scan_delete.py:160-163); acceptable only because "Could not delete" is shown — say so in the status.

### MEDIUM-3 "Archived" is a write-only label
- `archived_scan_master_revision_ids` is read nowhere except `forget_scan` itself (grep). The archived
  Scan Master stays selected (test_scan_delete.py:93 asserts this), Design Model fitting
  (project.py:698-714) and `part_design_frame` (project.py:883) accept it unchanged, and no UI shows it
  as archived. There is no dangling pointer (the Scan Master keeps its own mesh), so the acceptance
  wording is met only formally. Either surface the archived state (Scan Master list / Design Model
  warning) or document that archive = provenance note only; record in TASKS evidence.

### LOW-1 Private-attribute coupling
- scan_delete.py:91-97 uses `index._lock/_read/_write`; scan_delete.py:164 `session._summaries`;
  shell.py:1027-1030 `inbox._shown_records/_known_imports`. Works today; add public
  `IngestIndex.remove(sha)` / `ReceiverSession.forget(sha)` / `CaptureInboxView.forget(sha)` to avoid
  silent breakage.

### LOW-2 Halfway failure in `_forget`
- If `ProvenanceManager.forget_input` or `remove_from_index` raises after `forget_scan` committed
  (scan_delete.py:150-163), the project records are gone but no file is deleted and the inbox still
  lists the scan. Retry is idempotent so no data loss, but the status should say records were dropped.
  Undo/redo of the archive pointer otherwise checks out: `before` None vs list is handled by
  `_plan`'s equality check and `archived_scan_master_revision_ids()` treats None as [] (verified in test
  and by reading project.py:1383-1442).

### LOW-3 Test gaps
- No test proves a *second* scan (its inbox files, raw copy, builds, Combine records, provenance) is
  untouched after deleting the first — the core "project integrity after delete" claim. No tampered-path
  negative test (HIGH-1). No test for metadata-deletion failure / index rebuild after delete. No test that
  a Scan Master promoted from a Combine result (not a build cloud) is archived (code path exists via the
  dry-run file list, scan_delete.py:125-126, but untested).

## Checked and OK
- Build workspaces selected only as direct children of working/reconstruction with manifest
  `source_digest == sha` (scan_delete.py:29-39); package digest regex-validated (project.py:1149).
- Provenance key `raw/captures/{sha}.packscan` matches `register_raw_capture` + workspace
  `input_digests` (build_model.py:913-923, reconstruction_workspace.py:943); downstream closure removal
  correct; ReconstructionWorkspaceManager instances are short-lived so stale in-memory records are not
  re-merged in practice.
- Worker threads only hash/unlink; results return via a main-thread `_Bridge` QObject (queued
  connection). `shutil.rmtree(onexc=)` OK on the pinned Python 3.12.
- Combine with another scan: removed (cannot exist without this scan); placement/interior derived from
  it removed.
- Turkish strings present and consistent with existing "Düzen"/"Geri al"/"Tarama Gelen Kutusu".

These are this reviewer's own findings; no builder/tester claims were adopted without reading source.

---

## R1 — head af9a3d8a4a77c18a745b88e8028db4c325da36cc (`git diff 9421dcce HEAD`, 5 files +200/-38)

### R1 Verdict: PASS_WITH_FINDINGS (no blocking findings left)

Tests run by reviewer: `pytest -q -p no:cacheprovider --basetemp .claude/scratch/r491
tests/studio/test_scan_delete.py tests/studio/test_build_model.py tests/studio/test_project.py tests/transfer`
-> 125 passed, 1 warning (zipfile write warning from a transfer test, pre-existing) in 27.0 s. Basetemp deleted.

### Resolution of V01 findings
- HIGH-1 RESOLVED. Two independent guards: project.py:1194-1195 filters state-supplied paths to
  `_PART_FILE` = `derived/parts/[a-z]+(-[a-z]+)?-[0-9a-f]{16}\.ply` (covers body/closure, -mesh, -photo,
  -placed, -interior; rejects `..`, absolute, folders); scan_delete.py:57-65 `_remove` resolves the path
  (following junctions/symlinks) and refuses anything not strictly inside the project root or inbox
  data root, and the roots themselves. A build folder that is a junction to elsewhere now resolves
  outside and is refused. Test `test_a_tampered_project_file_never_steers_a_deletion_outside_the_project`
  covers `../../outside.txt`, an absolute path, `root/../x` and the root itself; the record is still
  dropped. Not tautological: it fails against the V01 code (forget_scan would return both paths).
- MEDIUM-1 RESOLVED for the dangerous window. scan_delete.py:146-155 aborts in `_forget` with nothing
  dropped or deleted if the project root differs from the one captured in `start()` or a
  build/Combine job is active (uses `ProjectManager.job_manager`). Test with a real project switch
  between hash and forget. Residual (LOW-R1-1 below) for the file-deletion phase.
- MEDIUM-2 RESOLVED. scan_delete.py:80-85 deletes `raw/{sha}.json` before `raw/{sha}.packscan`; a
  leftover package without metadata is ignored by `verify_against_raw_metadata` (it globs *.json).
- MEDIUM-3 NOT CHANGED; I do NOT consider it blocking. The acceptance wording ("archived ... with an
  undoable history operation, never a silent dangling pointer") is met: the archive is committed with a
  `scan_deletion_events` record, undo/redo work (tested), and the Scan Master keeps its own mesh, so no
  pointer dangles. Not showing the archived state in the UI / Design Model flow must be recorded as an
  explicit limit in TASKS evidence, as the coordinator plans.
- LOW-1 (private index access) RESOLVED: `IngestIndex.remove(sha)` added. I confirmed the
  ingest_index.py reformat is behaviour-neutral: an AST comparison of 9421dcce vs HEAD with the new
  `remove` method removed shows the modules are identical. `session._summaries` and
  `inbox._known_imports/_shown_records` private use remains (cosmetic).
- LOW-2 RESOLVED: the failure text now says no files were deleted, which is true (files are only
  removed in the second worker, after the try block).
- LOW-3 RESOLVED: the main test now proves another scan's Combine record, its file and its part role
  survive, and that a Scan Master promoted from the Combine result (its own digest) is archived
  (2 archived, undo/redo of both).

### Remaining findings (non-blocking)
- LOW-R1-1 scan_delete.py:186-193: during the file-deletion worker (after records are dropped), project
  switch and Combine start are still not blocked. Paths are fixed and root-guarded, so no wrong-project
  deletion; a re-build of the same scan is impossible because the index record is already gone
  (`ReceiverSession.package_path` reads the index, receiver_session.py:130-135). Acceptable.
- LOW-R1-2: no test injects an unlink failure to check the "Could not delete" status and that the
  inbox index still verifies afterwards. The ordering fix is correct by reading; a test would be nice.
- LOW-R1-3: `_PART_FILE` (project.py:59) duplicates the three write-side regexes
  (project.py:1277/1304/1329); if a new part-file name is added there, deletion silently skips it
  (leaves an orphan file; safe direction).
- Turkish texts for the three new strings are correct and consistent.

These are this reviewer's own findings, from reading the R1 source diff and running the tests above.

---

## R2 — PR #160, branch pl0491-path-guard, head 18724f8f5fa3f5007486a6fd3783ea5946c17362 (base origin/main bcb5be06)

### R2 Verdict: PASS_WITH_FINDINGS (no blocking findings)

Diff (`git diff origin/main...HEAD`, 2 files +39/-5): scan_delete.py `_remove` guard changed from
`resolve()`-based to lexical `os.path.normcase(os.path.abspath(...))` prefix with `os.sep`, and it now
refuses a target that is itself a symlink or junction; one new test.

Tests run by reviewer: `pytest -q -p no:cacheprovider -rs --basetemp .claude/scratch/r491b
tests/studio/test_scan_delete.py` -> 6 passed, 0 skipped, 4.15 s. I removed the basetemp with
`cmd rmdir /s /q`, which does not follow junctions. The scratch folder has no r491b left. I did not
reproduce the MSIX `resolve()` divergence myself. I accept the coordinator's real-app report for the
cause, and the fix does not depend on it.

### Reviewer's own empirical check (Python 3.12.10, Windows 11, scratch folder r491j, removed afterwards)
- Refused: `root/../outside/keep.txt` (normalised by abspath), an absolute path outside, the root itself
  (needs `root + os.sep` prefix), and the sibling-prefix case `<root>x/a`. Note: `<root>x` is a
  different folder whose name starts with the root's name, and `startswith(root + os.sep)` handles it.
- Allowed: an rmtree of a workspace `proj/working/reconstruction/r-1` that contains a directory
  junction `j` pointing to an outside folder with a read-only `keep.txt`. The workspace was removed. The
  outside file survived with its content, and it is still read-only, so the `onexc` chmod handler did
  not touch the target. This confirms Python 3.12 `shutil.rmtree` does not descend into junctions: it
  unlinks the junction instead of recursing.
- `Path.is_junction()` exists on 3.12 (the project pins >=3.12,<3.13), so the `getattr` fallback is
  never used in practice.

### Test review
- `test_the_guard_is_lexical_and_refuses_links` is not tautological. With `resolve` monkeypatched to
  return an unrelated folder, the R1 code would refuse the delete and the test would fail. The link
  half uses a symlink when allowed and otherwise `_winapi.CreateJunction`, and asserts that the outside
  file survives. With `-rs`, no skips were reported. The `../../x` and absolute tampered-path test from
  R1 still passes.

### Remaining findings
- LOW-R2-1 scan_delete.py `_remove`: the lexical guard only checks whether the final path component
  is a link. A junction in an *intermediate* component would redirect the delete to the junction's
  target. Examples: the owner junctioned `derived/parts` or the inbox `raw` folder elsewhere. Every
  deletable name is fixed by code: the `_PART_FILE` regex, `working/reconstruction/<child>`, and
  `raw/` or `reports/` + sha. So such a delete only reaches that scan's own file at its real location,
  never an arbitrary file. I accept this; a comment in the code would help.
- LOW-R1-1/2/3 from R1 still apply. MEDIUM-3 is still a TASKS limit, and I do not consider it blocking.

These are this reviewer's own findings, from the source diff, the test run and the empirical check
above.
