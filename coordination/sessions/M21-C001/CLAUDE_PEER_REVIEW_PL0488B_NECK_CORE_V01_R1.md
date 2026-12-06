# CLAUDE_PEER_REVIEW PL-0488 (b) neck finish core, V01-R1 (re-review)

Reviewer: Claude Code independent peer reviewer (not the builder; not a CHATGPT_AUDIT or CODEX_PEER_REVIEW)
PR: Sekiph82/PackLab#170, branch pl0488b-neck-finish-core, head 9b1f8bed42672ae19989d6788de3c71d0efbba09
(previous review V01 at 3fbbb200: FAIL)
Date: 2026-12-06

## Verdict: PASS_WITH_FINDINGS
(For a binary PASS / FAIL: PASS for the core slice. The two MEDIUM findings below should be fixed in this PR or
carried as tracked follow-ups before the Studio slice wires it up. CI Locked Python quality: NOT_VERIFIED.)

## Evidence the reviewer ran
- Head archived with `git archive` into .claude/scratch/rev170/full, isolated pytest.ini: 22 passed.
- probe.py / probe2.py (V01 probes) on the new head:
  - dense ring Ø33 over neck Ø28: T=28.0, H=18.05, {28/18, 33/20} -> matched "Finish 28" (0.03); ring-sized entry 6.25. Fixed.
  - conical shoulder + ring: T=28.0, H=18.05 -> matched. Fixed.
  - negative radius / 3-tuple / string -> typed profile_invalid; NaN context -> record_invalid.
- probe3/probe4/probe5 (new): taper, coarse 2 mm bands, smooth cone without ring and long 80 mm cone all match.
  A closure Ø30 left on -> T 30, H 23.25 -> no_match (safe). 38 mm on Ø50 -> no_narrow_neck.
  A lip that drops <=1.2 mm in the top 1 mm is fine; a 1.5 mm drop -> H 0.42 (no_match).
  Gaussian radius noise on the dense ring profile: sigma 0.05 mm OK (H 18.03-18.07); sigma 0.10 mm -> 19/100 seeds not matched
  (H as low as 2.89); sigma 0.15 mm -> 86/100 not matched.
  ScaleState.METRIC_UNVERIFIED (enum, value "metric-unverified") -> refused scale_not_metric; "METRIC_VERIFIED" -> accepted.
- `gh pr checks 170`: only "Scan tracked repository for signing material" pass reported for the new head; Locked
  Python quality not shown -> NOT_VERIFIED.

## Status of V01 findings
1. HIGH T took the ring/shoulder - FIXED (neck_finish_match.py:126-143; median of the run above the first step).
2. HIGH H to the 0.75 x body crossing - FIXED (edge interpolation, :139-143).
3. MEDIUM test geometry too easy - FIXED (test file :27-48, :92-107: dense ring, cone, ring-sized catalogue entry must not win).
4. MEDIUM scale labelling - PARTIAL: RELATIVE refused (:109-113, :57-61) and the record now carries envelope.scale_state
   (:163), but see new findings A and C.
5. MEDIUM cap left on - ACCEPTED AS DOCUMENTED (:106-108, :124); the probe gives a safe no_match. No test.
6. LOW unreachable code - no_body removed. INFO: the `r0 != r1` guard at :142 still cannot be false (r1 <= edge < r0).
7. LOW untyped bad input - FIXED (_point :85-96, NeckEnvelope.__post_init__ :56-65; tests :128-130, :149-153).
8. LOW seal - FIXED (allow_nan=False and record_invalid :185-188; recompute test :110-120).
9. LOW fixed NECK_RATIO - OPEN, accepted as a safe refusal (only the comment at :22 mentions it).
10. LOW missing tests - mostly FIXED (uncertainty_invalid :141-146; a single-entry catalogue is exercised at :87). No cap-on test.
11. INFO uncertainty message - FIXED (:210).

## New findings
A. MEDIUM - core/src/packlab_core/neck_finish_match.py:29, :100, :109
   The SCALE_STATES vocabulary ("METRIC_UNVERIFIED", "METRIC_VERIFIED") does not match packlab_core.reconstruction.ScaleState,
   whose values are "metric-unverified" / "metric-verified". Passing a DesignProfile's real `profile.scale_state`
   is refused as scale_not_metric. A caller has to pass `.name`, which is an easy integration trap.
   It also accepts "METRIC_VERIFIED", although DesignProfile only allows RELATIVE or METRIC_UNVERIFIED (design_profile.py
   scale-state guard), so a caller can stamp the record METRIC_VERIFIED. The default "METRIC_UNVERIFIED" (:100, :54)
   lets a caller that forgets the argument bypass the RELATIVE refusal.
   Fix: accept ScaleState (or a DesignProfile), allow only METRIC_UNVERIFIED for now, and make the argument required.
B. MEDIUM - core/src/packlab_core/neck_finish_match.py:139-140
   The finish-height edge is the first single sample, going down from the top, whose radius is more than 0.25 mm above the
   neck median (EDGE_RATIO x the 1 mm step). With 0.10 mm Gaussian radius noise, 19 % of seeds put the edge high on the
   neck (H down to 2.9 mm), and at 0.15 mm 86 % do. The step test at :131 is also single-sample. The failure is safe
   (no_match; it did not cause a false match in the probes), but it makes recognition fragile unless the fitted profile is
   smoother than 0.1 mm. Fix: require 2-3 consecutive samples over the edge, or use a residual-based edge threshold.
   Add a seeded-noise test.
C. LOW - core/src/packlab_core/neck_finish_match.py:126-131
   A rounded or chamfered lip whose top sample is more than about 1 mm under the neck radius makes the walk stop at
   once (probe: 1.5 mm drop -> T 25.75, H 0.42, no_match). Safe failure. Either ignore the top 1-2 samples or use a
   median of the top few samples to seed the run.
D. LOW - tests/core/test_neck_finish_match.py: there is no test for noise (B), lip rounding (C), a closure left on (5),
   or ScaleState enum input (A). The ring test's abs=0.2 on H is fine.

## Checks that pass
- Still no embedded thread standard data: GPI/PCO appears only as the docstring example (:4), and the test finishes are
  synthetic. No owner, supplier or private data.
- Provenance OWNER_ENTERED, standard_table_embedded False, DERIVED_FROM_FITTED_DESIGN_MODEL. METHOD is bumped to v2.
- Ranking, status and tolerance math are unchanged and still correct and conservative.
