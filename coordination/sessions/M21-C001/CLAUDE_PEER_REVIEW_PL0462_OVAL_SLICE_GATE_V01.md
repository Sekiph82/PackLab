# CLAUDE_PEER_REVIEW PL-0462 oval slice residual gate (PR #172) V01

Reviewer: independent Claude source reviewer (not the builder, not CHATGPT_AUDIT / CODEX_PEER_REVIEW).
Date: 2026-12-06. Source: origin/pl0462-oval-bad-slice @ a606d836 vs origin/main (1 commit, 2 files, +27/-1).

## Verdict: FAIL (changes required; one-token fix verified below)

The gate is correct for the stated real-data defect and the regression test is non-tautological,
but the purely relative threshold silently corrupts the neck of small-neck bottles under
realistic scan noise. With an absolute floor (`max(0.10 * max(a, b), 1.0)`) every check below passes.

## Evidence (reviewer's own runs)
Scratch: %USERPROFILE%/Desktop/PackLab/.claude/scratch/rev172 (git archive of the head; `nogate` = head
with the gate line removed; `floor` = head with a 1.0 mm floor). Isolated pytest.ini, .venv python,
QT_QPA_PLATFORM=offscreen, PYTHONPATH=<archive>/core/src;<archive>/apps/windows-studio/src.

- head: tests/core/test_oval_section_fit.py 19 passed (100.9 s).
- nogate: 1 failed / 18 passed; the new test fails with width 71.47 vs 62.0 -> the test proves the fix.
- floor (1.0 mm): 19 passed (95.8 s).
- Real data (read-only, scratch/pl0462): proj-r-921e3aee depth 54.43 (nogate) -> 33.54 (head), slice 0
  now unobserved; proj-r-5d48b0eb 33.88 and proj-r-5a30cb6a 33.74 unchanged. Floor variant: 33.54.
- Synthetic probes (head vs nogate): oval 31x17, rounded rectangles n=4 and n=8, ribs 0.03, hole,
  12 mm neck with 1 mm thread, 6 mm neck with 1.2 mm thread: identical results, no slice dropped
  (max slice ratio 0.030-0.063). ribs 0.06/0.10/0.15 and noise 2 mm: refused
  section_not_round_or_oval in both.

## Findings

1. MEDIUM core/src/packlab_core/oval_section_fit.py:403 - relative-only threshold drops every slice of
   a small noisy neck; the ends then clamp to the last observed (shoulder) slice via np.interp
   (:691-695), so neck_diameter (:161-163) is silently wrong, and it feeds the family scaling
   (apps/windows-studio/src/packlab_studio/package_families.py:725) and Measure & Design.
   Synthetic, noise 0.5 mm: neck radius 4 -> neck_diameter 26.28 (head) vs 8.38 (nogate), true 8;
   neck radius 3 -> 25.28 vs 6.48, true 6. 10 % of a 4-5 mm radius is 0.4-0.5 mm, at the scan noise
   level; the 10/12 mm neck families (package_families.py:295, :307) are in this range. No refusal,
   only the generic "interpolated" note. Fix verified: `max(MAX_SLICE_RESIDUAL * max(a, b), 1.0)`
   (consistent with the absolute floors at :397 and :723); add a small-neck + noise regression test.
2. LOW core/src/packlab_core/oval_section_fit.py:701-707 - the MAX_RELATIVE_RESIDUAL median now runs
   only over slices that passed the 10 % gate, so a body where a minority of slices fit badly
   (e.g. a handle) is no longer counted against the 3 % refusal. Probe: handle tube over z 30-60 mm
   was accepted in both versions (nogate W=94.22 wrong, head W=62.00 with slices 8-14 dropped);
   accuracy improves but the handle is silently ignored rather than refused. Consider counting
   gated-out body slices (e.g. refuse when more than N of the middle slices fail the gate).
3. LOW core/src/packlab_core/oval_section_fit.py:789-790 and module docstring :12-14 - the note and
   docstring still say unobserved slices had "too little of the circumference observed"; a
   gated slice is unobserved for a bad fit. Wording/provenance only.
4. INFO core/src/packlab_core/oval_section_fit.py:629-630 - height still comes from z percentiles,
   so the mat band still sets z0: proj-r-921e3aee H=171.35 vs ~151.8 on the sibling builds. Out of
   this PR's scope; the gate only stops it setting width/depth. Track under PL-0462 repeatability.
5. INFO core/src/packlab_core/oval_section_fit.py:392-403 - `rms` is the trimmed (3 x 1.4826 MAD)
   inlier RMS from the previous mask and `ellipse[3]` the final-mask RMS; the gate therefore only
   catches structure the trim keeps (enough for the real case). Acceptable, but documented here.

## Checked and fine
- Pass 1: the gate applies before the axis swap and uses max(a, b), so it is symmetric; gated slices
  leave `trusted`, `_orientation` and `_axis_drift`; pass 2 uses the body axis for them (:671).
- Pass 2: the same gate on the fixed frame; a partial offset ring fitted about the body axis is now
  dropped instead of producing wrong sizes; the >= MIN_BODY_SLICES check (:675) still guards.
- End-slice handling: interior holes interpolated, ends take the nearest observed (behaviour unchanged;
  see finding 1 for its interaction with a gated neck).
- Shoulder/neck zones unchanged when nothing is gated (rounded rectangles, ribs <= 0.03, threads).
- Test tests/core/test_oval_section_fit.py:218-234 is seeded, asserts class, width and depth, and fails
  without the gate.
