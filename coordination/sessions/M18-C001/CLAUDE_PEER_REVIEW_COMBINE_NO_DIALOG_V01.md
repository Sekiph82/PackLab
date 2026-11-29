# CLAUDE_PEER_REVIEW - combine same-part scans without a confirmation dialog (PR #58)

Recorded by the main session from the independent reviewer's hand-back report (the
reviewer agent cannot write files itself). Reviewer: packlab-reviewer, separate from the
author (main session). Reviewed: the working tree later committed as `69f4c3a7`.

Owner decision behind the change (2026-11-30, in the session): two scans the owner gave to
the same part are merged without a confirmation dialog; the result stays labelled
unverified. The decision itself was not under review.

## V01 - PASS_WITH_FOLLOWUPS (no HIGH)

- MEDIUM 1: `confirmation_kind` existed only on the Combine record; placement sources,
  interior-merge sources and the Scan Master promotion copied the verification status
  without it.
- MEDIUM 2: display texts still said "owner-confirmed" (tree status, Measure badge, scale
  details); paired with UNVERIFIED, so not false, but the weakest wording left. The record
  key `owner_confirmed_at` and the evidence class `owner_confirmed_unverified_combine` keep
  their names.
- MEDIUM 3 (consequence of the decision, reproduced by the reviewer on synthetic bodies):
  wrong-part pairs inside the override offer's bounds now merge with nobody asked - e.g. a
  body of radius 40.0 against one of 40.6 mm (1.5 %, same height and boss). Radius 41.2,
  42, 44, a 6 mm height difference, bottle against jar and a body without its boss got no
  offer and stay refused. Bounds: only coverage / patch / section / scale failures are
  overridable, scale within 2 %, section offset within 4 mm, a mid-body band agreeing
  within 2 mm; height, missing end, overlap, free-space conflict, rmse and undetermined yaw
  block the offer. There is no explicit upper bound on patch size or count. Every such
  merge is recorded and shown as OWNER_CONFIRMED_UNVERIFIED with its differences.
- LOW 4: one stale comment in `reconstruction.py`. LOW 5: older dialog-confirmed records
  now read "the owner gave both scans to this part" (weaker than what happened). LOW 6:
  the dialog and its button stay reachable for stored refusals with an offer.

Verified correct by the reviewer: a pair the gates accept is unchanged (identical points,
GATE_PASSED, no confirmation fields); a pair with no offer still raises and is stored as
refused; `align_part_pair` is the only production aligner; nothing downstream treats the
status as "a human looked at it"; METRIC_UNVERIFIED is kept; no text claims a physical
check outside the dialog path; the Turkish strings match the English.

## After the review (main session, NOT re-reviewed)

Second commit: MEDIUM 1 - the kind is copied into placement and interior sources and into
the promotion digest input (only when the record has it, so older records keep their
digest). MEDIUM 2 - display texts now say "combined on the scan roles, UNVERIFIED". LOW 4
fixed. Tests added: a gate-passed record carries no confirmation fields; the dialog path
for a stored refusal end to end (`confirmation_kind == "dialog"`); the kind in a placement
source. MEDIUM 3 is the accepted cost of the owner's decision and is reported to the owner.

Tester (packlab-tester) on `69f4c3a7`: ruff and mypy clean, 214 tests passed. Main session
on the second commit: ruff and mypy clean, 27 tests (project parts, closure placement,
interior merge) passed.

Not verified by anyone at the time of this record: the real OwnerDev app (done by the main
session after deployment, with screenshots).
