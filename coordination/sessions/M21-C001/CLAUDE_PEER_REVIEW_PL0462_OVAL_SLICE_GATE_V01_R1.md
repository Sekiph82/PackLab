# CLAUDE_PEER_REVIEW PL-0462 oval slice residual gate (PR #172) V01-R1

Reviewer: independent Claude source reviewer (same reviewer as V01; not builder, not CHATGPT_AUDIT / CODEX_PEER_REVIEW).
Date: 2026-12-06. Source: origin/pl0462-oval-bad-slice @ 32a7eeb2 (on top of a606d836), reviewed
incrementally (a606d836..32a7eeb2) and in full against origin/main.

## Verdict: PASS_WITH_FINDINGS (no blocking findings; two LOW items remain)

## Evidence (reviewer's own runs)
Fresh archive %USERPROFILE%/Desktop/PackLab/.claude/scratch/rev172/r1 (git archive of 32a7eeb2), isolated
pytest.ini, .venv python, QT_QPA_PLATFORM=offscreen, PYTHONPATH=r1/core/src;r1/apps/windows-studio/src.
- tests/core/test_oval_section_fit.py: 22 passed (97.9 s).
- probe.py: neck radius 4 with 0.5 mm noise gives neck 8.38 (V01 head 26.28); radius 3 gives 6.48 (V01 25.28);
  radius 4 with 0.3 mm noise gives 8.12. The oval, rounded-rectangle n4/n8, ribs 0.03, threads, hole and noise 0.5 cases
  are the same as V01 (W/D 62/34 or 64/40).
- probe2.py: ribs 0.06/0.10/0.15 and noise 2 are refused (section_not_round_or_oval); a handle over z 30-60 mm is
  now refused (V01: silently accepted W=62); a handle over z 20-110 is accepted (W=62, no slice gated, the same as before).
- real.py: proj-r-5d48b0eb D=33.88, proj-r-921e3aee D=33.54 (slice 0 unobserved), proj-r-5a30cb6a D=33.74, none
  refused; the same as V01 head.
- New tests are not tautological: the small-neck test would fail on a606d836 (neck 26.28 / 25.28 vs 8 / 6 +-1)
  and the handle test would fail there too (it was accepted, not refused).

## Status of V01 findings
1. MEDIUM small noisy neck: RESOLVED. oval_section_fit.py:45 MIN_SLICE_RESIDUAL_MM = 1.0, applied at :408;
   regression test tests/core/test_oval_section_fit.py:237-242.
2. LOW gated slices escape the 3 % median refusal: MOSTLY RESOLVED. oval_section_fit.py:680-686 refuses when
   more than 25 % of the 20-80 % slices have coverage but fail the fit. Remaining, see R1-2 below.
3. LOW note/docstring wording: RESOLVED (:13-14, :801-803).
4. INFO height still set by the mat band (921e3aee H=171.35): OPEN, out of scope, unchanged.
5. INFO the gate measures the trimmed inlier RMS: unchanged, acceptable.

## New / remaining findings
R1-1. LOW tests/core/test_oval_section_fit.py:259-262 with oval_section_fit.py:681. The handle test has a
   margin of one slice: the z 30-60 handle gates 7 middle slices (8-14) against a limit of 0.25 x 24 = 6.
   A small change to slicing or a threshold could flip it. A taller handle (for example z 30-90) would make it robust.
R1-2. LOW oval_section_fit.py:681. A short handle is still silently interpolated over. With the refusal
   disabled, I measured: handle z 40-60 gates 5 middle slices and z 30-50 gates 5 (slice 7 is below 20 %); both
   are below 6, so they are accepted as W=62 with the handle ignored and only the generic "interpolated" note.
   This is a design choice; record it as a known limit, or refuse on any contiguous run of >= 3 bad-fit middle slices.
R1-3. INFO oval_section_fit.py:680-686 runs before the insufficient_observed_sections check (:687), so a body
   that mostly fits badly now reports section_not_round_or_oval instead; that wording is more accurate.
   The refusal uses the pass-2 (common-frame) fits only; pass 1 has the coverage refusal only, which is consistent.
