# CLAUDE_PEER_REVIEW: PR #50 combine edge fringe (V01)

- PR: Sekiph82/PackLab pull 50, branch `fix/combine-edge-fringe`
- Head reviewed: `8082577a0aa7c8253e96ea5223f1e52ce1d9fce7`, base `6d4e9aec` (main is now `12a08c04`; its `core/` and `tests/core/` are byte-identical to the base)
- Reviewer: Claude Code distinct peer reviewer, read-only on the branch. These are the reviewer's own findings and probes.
  They are not the builder/tester report, and not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
- **Verdict: PASS.** No P0 or P1 findings.
  - Four P2/P3 findings below. They concern the accuracy of the PR evidence, the documented limits, and the depth of traceability.
  - None of them requires a code change before merge.
  - F1 (a corrected real-pair number) must go into the TASKS.md evidence instead of the PR's 0.26 mm claim.

## Scope inspected

- `core/src/packlab_core/multiscan_alignment.py`:
  - new `_without_fringe` (lines 1537-1603);
  - call sites `align_scans` (line 1749) and `_owner_confirmed_merge` (line 2322);
  - `MultiScanAlignment.fringe_removed` (line 151);
  - module docstring.
- Helpers it reuses (unchanged): `_dense` (523), `_normals` (203), `_centre` (234), `_azimuth_offset` (1972), `_surface_coverage` (1506).
- `tests/core/test_multiscan_alignment.py`: 12 new test cases.
- Consumers (unchanged):
  - `apps/windows-studio/src/packlab_studio/project_parts.py` 1059-1129 (record) and 705-713 (details);
  - `measure_design.py` 836-892 (scale provenance) and 1230-1379 (Scan Master manifest and promotion).
- The rule runs strictly after every gate and only replaces the output fields:
  - it replaces `points`, `colors`, `source_index`, `point_index`, `surface_coverage` and `fringe_removed`, and appends one note to the last alignment's `limitations`;
  - `verification`, `metric_status`, `disagreements`, poses and every refusal path are untouched by construction.

## 1. Genuine geometry: reviewer probes (not the PR tests)

**Probe design.** `_without_fringe` was called directly on synthetic merged clouds:
- mat frame, mm, off-origin axis;
- 0.15 mm noise (also 0.3 and 0.5);
- 1 mm voxel-first merge, as in production;
- r 30 x 120 mm body;
- merged wall densities 0.6, 1.0 and 3.0 pts/mm^2;
- each feature also sampled at a "share" of the wall density (1.0, 0.5, 0.3, 0.2, 0.12).

**Body points.** 0 removed in every run (about 60 runs, 13k-45k body points each).

**Features at wall density.** 0 points removed for:
- 10x20x4 lug, 2x30x3 rib, handle bar 10-16 mm off the wall, 0.4 mm thick 3 mm fin, 1 mm thick 8 mm pull tab, 4x4x3 nub;
- neck support ring (r 14 -> 18, 1.5 mm thick);
- 1.5 mm helical thread;
- 5-lobe petaloid foot (+4 mm);
- outward step r 30 -> 34;
- the same parts with only the ring top face, or only the foot or upper step, sparse.

**Features at share 0.5.**
- 0 removed at densities 1.0 and 3.0.
- At density 0.6: 1/464 handle points and 1/328 fin points removed, with no change to the extent.

**Features at share 0.3 and below (the documented ponytail limit).** Partial loss. Examples at density 1.0:

| Feature | Share | Points removed | Outer radius (mm) |
|---|---|---|---|
| Lug | 0.3 | 3/127 | unchanged |
| Handle | 0.2 | 36/314 | unchanged |
| Handle | 0.12 | 103/189 | 46.58 -> 46.34 |
| Pull tab | 0.12 | 6/23 | 38.10 -> 36.25 |
| Rib | 0.12 | 5/27 | 33.19 -> 32.95 |

At density 0.6, a 4x4 mm nub at share 0.15 lost 2 of 4 points (33.18 -> 31.53).

Loss starts slightly above `SPARSE_SHARE` (0.25), at 0.3: the feature's edge and corner points have half or quarter neighbourhoods. See F3.

**End-to-end, main vs head.** In 44 synthetic pairs, run through `align_part_pair` on both modules, the rule removed points only in `waisted_bump [confirmed]`: 2 points, the corner of a floating 4 mm bump sheet. This matches the builder report. These pairs include:
- `handled`, `lug_both`, `necked`, `bottle`, `flared_white_halo` and `spout`;
- mixed density, with the upright scan at 0.15 against the flipped scan at 1.0, also with a handle.

## 2. Fringe removal: reviewer probes

Probe setup:
- bleed on both sides of the body (+-0.6 rad), z 3-117;
- radial jitter +-0.5 mm;
- n = 50 / 200 / 800 points.

**Bleed 4-8 mm out, n 50-200.**
- Densities 1.0 and 3.0: 100 % removed.
- Density 0.6: 97-100 % removed.

**Bleed 4-8 mm out, n 800** (about 10 % of the wall density, so local clusters pass `_dense`):

| Wall density | Bleed removed | Box after the rule |
|---|---|---|
| 1.0 | 80-86 % | still inflated (max r 34.7-38.9 vs wall 30.6) |
| 0.6 | 61-70 % | still inflated |
| 3.0 | 99-100 % | not reported |

**Bleed close to the wall.**
- At 2.0 mm: up to 5 % removed.
- At 2.5 mm: 25-49 % removed.
- At 3.0 mm: 40-90 % removed.

**Bleed that survives** (0 % removed at densities 0.6 and 1.0; 25-28 % removed at 3.0):
- bleed within about 3 mm of either end (z 0-3, z 117-120);
- bleed above the top.

Cause: an above or below probe with no wall becomes NaN, and NaN becomes "not proud". See F2.

**Dense curtains.** A 1-6 mm curtain of 600 or more points in an 18x30 mm patch survives (0-7 % removed). This is expected, because the rule only removes sparse points.

**Honesty of the stored note.** The note states what was removed and the threshold:
> sparse and over 2.0 mm proud ... (mixed-pixel bleed)

It makes no completeness claim. Acceptable.

## 3. Gates, offer and listing vs main (44 pairs; main module loaded from the main checkout)

**Refused pairs.** Every refused pair is identical on main and head: message, `override_disagreements`, `override_refusal`, `heights_mm`.
- Refused with an offer: spout, fuzz_vs_lug, waisted_bump, mod_lug_base and all 9 `ov_*` cases.
- Refused without an offer, also when `owner_confirmed=True`: radius+3, height+-10, scale+3/+5, body_vs_closure, closure_scale, mod_groove, mod_top, bottle_vs_body_cut, oval_nolabel_yaw, curtained_cut8, curtained_wide.

**Successful merges, gate-passed and owner-confirmed.** For every successful merge:
- the head (source, row) set is a subset of main's, and the kept rows hold identical coordinates;
- every `ScanAlignment` field is equal, and limitations differ only by the appended note;
- the note is present exactly when points were removed;
- `verification`, `metric_status` and `disagreements` are identical.

## 4. Traceability

- **Studio record and details.** The note reaches the stored record through `alignments[-1].limitations` (`project_parts.py:1125-1128`). It is shown in the details panel (`project_parts.py:712`), followed by "METRIC_UNVERIFIED" (line 713).
- **`fringe_removed` field.** It is not serialized as its own record field; only the note carries the count. The PR does not claim otherwise.
- **Unchanged status flags.**
  - `OWNER_CONFIRMED_UNVERIFIED` and `GATE_PASSED`, stored as `record["verification"]`, are untouched.
  - The status flags shown in Scan Master (`measure_design.py:1259-1278`) are untouched.
  - The scale provenance `scale_state=METRIC_UNVERIFIED` is untouched.
- **Scan Master.** It does not carry the fringe note. See F4.

## 5. Owner real Assembled pair (in memory, read-only)

Run setup:
- upright Fast `r-921e3aee...` (built 11/28 01:50) and upside-down High `r-0c2153f1...` (built 11/27 21:02);
- scale from `marker_scale`: 128.371 and 126.306 mm/unit, with relative uncertainty 0.78 % and 0.69 %.

Nothing was written to the owner project. Nothing was dumped to disk; only numbers were printed.

**Matches the builder report:**
- **Gate and offer.** The gate refuses with "section mismatch at z=166 mm, wall -1.4 mm" and offers the override. The owner-confirmed merge on main is identical to the stored `derived/parts/assembled-00e94b33dbdd5088.ply` (41,128 points, exact match).
- **Removed points.**
  - The head removes **117** points (`fringe_removed` 117); 87 come from the upright scan and 30 from the flipped scan.
  - 44 % are white (min RGB channel > 0.75).
  - By azimuth they concentrate in two opposite sectors: 45 at -180..-120 deg and 49 at 0..60 deg. That is consistent with both-sides silhouette bleed.
- **Evidence that they are bleed.**
  - Only 22 % of the removed points have a raw point of the other scan within 1 mm.
  - For randomly chosen kept points the share is 57 %.
  - So they are mostly view-dependent, which is consistent with bleed.
- **Box Y extent.** 51.40 -> 49.24 mm (PR: 51.38 -> 49.24). Matches.
- **Widest body section.** Unchanged: 64.81 mm, 36-direction 1-99 % caliper. The PR's 60.65 mm "max body diameter" uses another definition, but "unchanged" is confirmed.
- **Section at 164 mm.** 42.90 -> 42.91. Matches.

**Does not match:**
- **Box X extent.** In the mat-frame axis-aligned box, X goes 63.88 -> 61.51 mm. The PR says 62.01 -> 61.29. The PR's box frame is probably a different one. Not confirmable as written.
- **Section at 155 mm.** The widest caliper drops **0.80 mm**: 39.05 -> 38.25 with a +-1 mm band; 0.82 with +-0.5; 0.63 with +-2. The narrowest is unchanged. **The PR claims at most 0.26 mm.** See F1.

## 6. Tests, static checks, CI, mergeability

- **Local tests.** `pytest tests/core/test_multiscan_alignment.py tests/studio/test_project_parts.py tests/studio/test_measure_design.py` on the worktree gave **161 passed** (962 s). The worktree module was the one imported: the new monkeypatch tests would raise on main's module.
- **Ruff.** `ruff check` and `ruff format --check` on both changed files: clean.
- **Mypy.** `mypy core/src/packlab_core/multiscan_alignment.py`: no issues.
- **CI.** Both checks on head `8082577a` succeeded: "PackLab Windows Python Quality" run 46231501428, all steps including the unit tests, and "Signing Material Guard".
- **Mergeability.** `git merge-tree --write-tree origin/main 8082577a` exits 0; PR #49 touched only viewport, Studio and test files. GitHub reports MERGEABLE / CLEAN.
- **Test quality.**
  - The new tests are not tautological. They compare against the same merge with the rule patched out, check the subset and the traced rows, and assert boxes against analytic ground truth.
  - Weak spot: the planted bleed (z 5 to h-5, 3.5-7 mm, +-0.6 rad) avoids exactly the zones where the rule does not act: the end bands, bleed within 3 mm, and dense bleed. Those limits are only partly stated (F2).

## Findings

**F1 (P2, evidence accuracy): the real-pair neck claim is understated.**
- The PR body says the sections at 155 and 164 mm "change by at most 0.26 mm".
- The widest caliper at 155 mm (`_section`) changes 0.80 mm (39.05 -> 38.25).
- The cause is 14 upright-only points removed at z 150-158 (9 of them at az 40-70 deg, r 19-22 mm). The upright neck wall is r about 15-16 mm there and the closure, r about 19-20.8, starts at z about 160.
- Are they genuine? The only corroboration comes from the flipped scan. In that zone (its mat-contact top) it reads 5-9 mm wider everywhere, the known PR #47 disagreement, so it is not trustworthy.
- Reading: the removed points are most likely bleed in the concave neck gap between shoulder and closure. This is not confirmed real-geometry loss.
- Action: record the corrected number in the TASKS evidence. Also record that the rule acts in the neck gap, not only on the two long sides.

**F2 (P3, limitation text): undocumented surviving bleed.**
- The docstring ponytail at lines 1551-1554 mentions only bleed within "the support ball (~3 mm)". The partial survival at 2.5-3 mm actually comes from the 2 mm proud `limit`, not the support ball.
- These cases are not mentioned, though they survive in practice:
  - bleed within about 3 mm of either end of the wall (NaN probe -> kept; stated only in the code comment at line 1570);
  - bleed above the top;
  - locally dense bleed, about 10 % of the wall density or more, of which 14-39 % survives.
- Suggest one sentence in the docstring. Not blocking.

**F3 (P3, limitation text): partial loss starts above `SPARSE_SHARE`.**
- The ponytail says real features "under `SPARSE_SHARE` of the wall density" read as fringe.
- In the probes, loss starts at share 0.3, at feature edges and corners.
- Below that, a thin tab can lose up to about 1.9 mm of extent (share 0.12).
- This only matters for features MVS samples very sparsely; documented in spirit. Not blocking.

**F4 (P3, traceability depth): the filtering is not visible in Scan Master or method versions.**
- The note reaches the Studio record and details, as claimed.
- It does not reach the Scan Master reconstruction manifest `limitations` or `known_limitations` (`measure_design.py:1264-1278`, `1366-1371`). This gap is pre-existing: the end-completion note is not carried either.
- `METHOD` (line 46) and `outlier_policy_version="multiscan_alignment_gate_v1"` (`measure_design.py:847`) are unchanged, although the merge output policy changed.
- When nothing is removed there is no note. A post-PR record with zero removals is therefore indistinguishable from a pre-PR record, except through the part-cloud digest.
- This is consistent with repo precedent: `METHOD` was never bumped through PRs #39-#48. Suggested follow-up, not blocking: bump the version or always record `fringe_removed`.

**Nits.**
- The docstring says "(half white; 4.5 % overall)", but 117/41,128 = 0.28 %. The 4.5 % is unexplained.
- The merged-cloud note is attached to the last per-scan alignment. This matches the existing display path.

## Reviewer artifacts

Probe scripts, uncommitted, are in the session scratchpad:
- `unit_probe.py`
- `compare_main.py`
- `real_pair.py`, `real2.py`, `real3.py`, `real4.py`

The real-pair scripts print numbers only. No owner data was copied to git or to disk.
