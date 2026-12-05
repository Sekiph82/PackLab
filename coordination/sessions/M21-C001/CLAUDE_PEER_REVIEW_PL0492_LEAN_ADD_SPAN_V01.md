# CLAUDE_PEER_REVIEW - PL-0492 designed-lean refusal + Add-without-Suggest span (V01)

Reviewer: independent Claude Code reviewer subagent. I did not write this change. Everything below
comes from my own reading of the code and my own runs. Builder claims are marked as such.
Scope: staged, uncommitted diff in worktree `povu-mandate-f058dc` on HEAD 7f10e644
(`git diff --cached` sha256 fe10909d...e9177, the same before and after my mutation runs).
Files: core/src/packlab_core/oval_section_fit.py, apps/windows-studio/src/packlab_studio/labels_view.py,
tests/core/test_oval_section_fit.py, tests/studio/test_oval_bottle_family.py.

## Verdict: PASS_WITH_FINDINGS

Both open items are implemented correctly for their intended cases. The tests are not
tautological, and two mutations were killed. On the owner's real Scan Masters, nothing new is
refused. I found no blocking defect. One medium finding is a false refusal that also gives the
wrong cause for it. It fails closed, so no wrong geometry is produced, but the message should
be reworded before closure.

## Evidence (my own runs)

- Focused tests: `pytest tests/core/test_oval_section_fit.py tests/studio/test_oval_bottle_family.py`
  (venv, QT offscreen, -p no:cacheprovider, basetemp .claude/scratch/rv492b, now deleted): 30 passed, 158 s.
- ruff on the 4 files: clean. mypy oval_section_fit.py: clean.
- Mutation 1: `MAX_LEAN_DEG = 100.0` makes both `test_a_designed_lean_is_refused_not_straightened[0/5]` fail. Killed.
- Mutation 2: removing `boundary = None` (labels_view.py:741) makes the add-without-suggest test fail
  with `(75.16, 88.0) != (48.16.., 77.0)`, which reproduces the reported bug. Killed.
  Both files were restored with `git checkout --`. The staged diff hash is unchanged and the working tree is clean.
- Owner Scan Masters (READ-ONLY, 8 `derived/scan_master/*/mesh.json`): all OVAL, lean 0.30-0.70 deg,
  which confirms the builder's numbers. Caveat: they are only 4 distinct meshes (several duplicates), so
  the real-scan margin rests on a small sample.
- Synthetic probes (`fit_oval_sections` with a spy on `_base_lean_deg`; test-helper bottle 62x34x160 mm):

| case | lean deg | result |
|---|---|---|
| upright / noise 0.3 + hole | 0.00 / 0.20 | OVAL |
| no underside (open bottom) / + noise 0.5 | 0.00 / 0.21 | OVAL |
| punted base 4 mm / + 8 deg tilt | 0.07 / 0.04 | OVAL |
| petaloid 5 feet 3 mm / + noise | 0.72 / 0.16 | OVAL |
| rounded-rect n=4, noise, tilt 12 | 0.05 | ROUNDED_RECTANGLE |
| small 24x14x50 mm | 0.00 | OVAL |
| round 60 mm / round leaning 8 deg | 0.00 / 8.04 | ROUND / refused |
| lean 1.9 / 2.1 / 3 noisy | 1.91 / 2.11 / 2.86 | OVAL / refused / refused |
| lean 20 deg | n/a | scan_not_upright (tilt gate first) |
| lower rim missing on half the circumference | None | OVAL (no check) |
| 1-bin debris spike 3 mm under base (200 pts) | 0.00 | OVAL |
| **10 mm wide debris 3 mm under base, 200 pts** | **2.48** | **refused body_leans_on_base** |
| 10 mm wide debris, 50 pts | 1.29 | OVAL |
| **open bottom cut by a 2.5 / 4 deg crooked plane** | **2.35 / 3.75** | **refused** |

## Findings

### MEDIUM-1: debris under the base or a crooked bottom cut is refused as a "designed lean"
core/src/packlab_core/oval_section_fit.py:574-581, 603-606.
- A clean upright bottle with a small ground or turntable fragment under one side (about 4 of 36 bins,
  200 points, 3 mm low) is refused at 2.48 deg. The single trimmed refit (`3*median + 0.5 mm`) removes a
  1-bin spike but not a cluster that covers several bins.
- An open-bottom scan whose bottom was cut by a plane more than about 2.2 deg off the axis is also refused.
  Here the rim is the cut edge, not a base.
- In both cases the message says "a bottle designed to lean", which is a wrong diagnosis, and it gives no remedy.
  The refusal fails closed (no wrong geometry is produced), and the owner's scans are not affected.
- Recommended:
  - Reword the message: "the base is not square to the body (X deg): a bottle designed to lean, or
    stray points / an uneven cut under the base; clean the base of the Scan Master or ...".
  - Optionally, reject rim heights by MAD before the plane fit, or use a small RANSAC.

### LOW-2: the 2 deg threshold is a heuristic and still lets small leans be straightened silently
oval_section_fit.py:48.
- The threshold is defensible against the measured noise: about 0.2 deg synthetic noise, real scans at most 0.70 deg (4 meshes), so roughly a 2.9x margin.
- But a designed lean of 0.5-2 deg is still re-levelled without notice. 2 deg means about 5.9 mm of top
  offset on a 170 mm body, which is large compared with the fit's mm claims.
- Record this as a known limit in the TASKS evidence. Do not present it as "leans are handled".

### LOW-3: other routes for leaning bottles
- A lean above 15 deg is caught first by `scan_not_upright` ("level the Scan Master base"). That is the wrong
  advice for a designed lean.
- From reading measure_design.py:1855-1866 (not executed): after any oval-fit refusal,
  `fit_design_automatically` falls back to the revolved fit. A ROUND bottle designed to lean can therefore
  still get a revolved model, with the "designed to lean" refusal text embedded in its "detected" note.
  This is no worse than before the change, where it was classified ROUND and revolved, but the note is contradictory.

### LOW-4: before Add, the spins do not show the placement Add will use
labels_view.py:737-741.
- With no Suggest and no owner edit, the spins show the default 0..1 / 0.1..0.9, but Add uses the
  suggested arc. The spins are corrected only after Add (761-762).
- An owner who actually wants the default whole band has to change a spin and change it back, because
  setting the same value emits no `valueChanged`.
- Fix options: a status or tooltip hint in `_kind_changed`, or show "(suggested on Add)".

### LOW-5: `boundary_owned` is not reset when the model or part changes
labels_view.py:246, 702-708, 900-908, show_part/_open.
- An owner edit on part or model A stays "owned" after switching to B or opening another model, so Add on B
  uses A's typed placement.
- This matches the old behaviour (the spins were always used, and they are visible), so it is not a
  regression. Resetting the flag in `_set_kinds` or `_open` would follow the intent of the new default more closely.

### LOW-6: owner edits made while Add is running are overwritten
labels_view.py:761-762.
- The spins stay enabled while the worker runs (refresh() only disables buttons).
- When Add-without-Suggest finishes, `_show_boundary` overwrites any spin edits made in the meantime and
  clears `boundary_owned` without notice. Suggest's done (716) already behaved this way before.

### INFO
- Threading is correct. `boundary_owned` and the spin values are read on the UI thread (737-741) and
  captured before `_background`. `done` runs on the UI thread through `_work_done`. TOP disc passes
  `boundary=None` with `disc` and skips the redisplay (761).
- No other code path sets the spins (grep: only `__init__` and `_show_boundary`). Re-apply, zone
  selection and refresh do not touch them.
- The levelled frame is consistent: at `break`, `stage` was computed from `points @ rotation.T` with
  the same `rotation` that is passed to `_base_lean_deg`.
- Pre-existing, not caused by this diff: small 24 mm bottle + noise 0.3 + the fixture's 40 uniform
  outliers in a +/-80 mm box gives OVAL **w=134.9**. The lean check can only refuse, so this comes from the
  existing section fit's outlier handling. Worth a separate look under PL-0492 robustness.
- The tests are synthetic proxies. They are not physical or real-lean evidence, and no real leaning bottle was scanned.

---

## R1 re-check (same reviewer, independent runs). Verdict: PASS_WITH_FINDINGS

Scope: the re-staged diff (`git diff --cached` sha256 0eabd67b...b2622, the same before and after my mutation).
labels_view.py and the studio test are unchanged since V01. The R1 changes are in
`_base_lean_deg` (oval_section_fit.py:589-620) and in the refusal message (574-582), plus the new
test `test_a_stray_fragment_under_an_upright_base_is_not_read_as_lean`.

### My evidence
- Focused suite: core oval-fit and studio oval-family tests give 31 passed (128 s). ruff and mypy are clean. basetemp deleted.
- Mutation: I replaced the R1 MAD seed and refit loop in the working tree with the V01 two-pass trim. The new fragment
  test fails (1 failed, 17 passed), so it is killed. The file was restored with `git checkout --` and the staged hash is unchanged.
- Owner Scan Masters (READ-ONLY, 8 directories, about 4 distinct meshes): all OVAL, lean 0.29-0.47 deg, which confirms the builder's numbers.
- My V01 repros:
  - The 10 mm wide fragment 3 mm under the base (200 pts): was 2.48 deg and refused, now 0.00 deg and OVAL.
    Fragments of 0.3 to 2.0 rad width and 1 to 8 mm depth under an upright base: all 0.00 and OVAL.
  - The 1-deg crooked cut now reads 0.04 deg.
  - Open bottom cut by a 2.5 or 4 deg crooked plane: still refused (2.35 / 3.75 deg). That is expected, because the cut is a
    consistent plane that cannot be told apart from a lean. The message now names "stray points or a slanted
    cut under the bottom" and the remedy "clean the base in the Scan Master and fit again". This resolves **MEDIUM-1**.
- Designed leans are still refused:
  - Clean leans of 2.1 / 2.5 / 3 deg (noise 0.3 and 0.5), and 8 deg with noise 0.5 (reads 7.40).
  - 3 deg combined with each of: petaloid feet, punt, no underside, small 24 mm bottle, rounded rectangle.
  - Leans of 1.9 deg and below fit, and the half-missing rim gives None, both as before.

### New finding R1-LOW-7: a fragment under one side can hide a moderate lean (fails open)
oval_section_fit.py:589-620.
- With a designed lean of 3 deg plus a multi-bin fragment (0.6-1.2 rad wide, 1.5-3 mm deep) under the
  side the body leans towards, the estimate drops to 0.52-1.64 deg. The bottle is then fitted and straightened
  without notice.
- With 5 deg plus a 1.2 rad fragment, the estimate is 1.36 deg and the bottle is fitted. Other 5-8 deg cases are still refused,
  but the estimate is biased low (5 deg reads 2.31, 8 deg reads 4.20).
- The same fragment under the opposite or a perpendicular side does not hide the lean.
- **Not a regression:** I ran the V01 two-pass algorithm on the same inputs and got identical results
  (0.52 / 1.64 / 0.80 / 1.36). The weakness is that a residual-trimmed least-squares fit starts from all bins.
- This is a compound case (designed lean plus debris), and the owner's scans are clean. Record it as a known limit.
- Upgrade path, if wanted: fit the plane robustly (RANSAC or least-median-of-squares over rim-bin triples) instead of
  a least-squares seed.

### Disposition of earlier findings
- MEDIUM-1: resolved, as above.
- LOW-2, LOW-4, LOW-5, LOW-6: acceptable to record as known limits. None is a defect that can produce wrong geometry
  without either a visible status or the owner's own input.
- LOW-3: **not must-fix for PL-0492**, in my view.
  - The scope of this item is the oval/flat loft. For round bottles the revolved fallback (measure_design.py:1855-1866)
    behaves exactly as before the change; a round bottle designed to lean was never detected before either.
  - The only new effect is a contradictory note: the lean-refusal text appears inside the "detected" string of a
    revolved model.
  - Recommended: record it as a limit, and either word the note neutrally or open a follow-up so the
    revolved fit also checks the base plane. The >15 deg `scan_not_upright` advice is a wording limit only.
- INFO (pre-existing, not this diff): the small bottle with the fixture's uniform outliers still gives OVAL w=134.9.

### Limits of this review
- All evidence is synthetic proxies plus 4 distinct real meshes of upright bottles.
- No real bottle designed to lean was available.
- Not physical validation.
