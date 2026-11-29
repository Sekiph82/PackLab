# PL-0483: can camera evidence explain the neck disagreement of the real Assembled pair?

Author: main session (Claude). Not an independent review. 2026-11-30.
Data: the owner's two builds (upright `r-921e3aee`, upside-down `r-0c2153f1`) read in place,
in memory; nothing copied. Everything here is METRIC_UNVERIFIED (no caliper truth).

## Question

The owner asked why the combine reports "18.3 mm" between the upright and the upside-down
scan of one bottle. The main session first answered that the upright scan cannot see under
the cap and invents a wall there. The owner then asked that surface a scan invents where
its cameras cannot see should, in general, not count as a difference and should be taken
from the scan that sees it. This note records what the data say about that idea.

## Findings

1. The 18.3 mm is a surface offset (in/out) in the neck band, 144-165 mm above the base,
   not a height difference. Heights agree. The summary line read like a height difference;
   it is reworded in this change.
2. **The first explanation was wrong.** Both scans photographed the band well. Line of
   sight from each scan's own camera centres through its own geometry: a median of 18-34
   cameras see the disagreeing wall points of either scan, and 19-32 of each scan's own
   depth maps agree with its own wall there. It is not an unseen area.
3. Which scan is right there: the upright scan shows the neck recess; the upside-down scan
   (bottle standing on its closure, neck 13-27 mm above the mat, in shadow) closes it with
   a straight wall. Its own depth maps are consistent with that wall, so the reconstruction
   engine filled the recess in every view.
4. Direct evidence across scans exists but is partial. Voting the upside-down scan's wall
   points with the upright scan's depth maps (relative depth tolerance 0.012): in the neck
   band the disagreeing points are seen through by a median of 17 maps, but a median of 17
   upright maps also agree with them (the upright scan's steeper views fill the recess
   too). A rule "seen through by at least 8 maps and by twice as many as agree, and inside
   the other scan's convex hull" removes 396-404 of 1,208 disagreeing neck points, 7 of
   5,003 agreeing neck points and nothing on the body (50,501 points). Looser settings
   remove up to 806 neck points but also 118 agreeing ones.
5. A prototype of that rule in the combine (points removed before the gate and the merge)
   changed nothing that matters on this pair: the difference list went from 10 to 11
   entries, the largest from 18.3 to 14.4 mm; the automatic gate still refused; the
   owner-confirmed merge was the same cloud (38,145 vs 38,140 points), because that merge
   already takes everything above mid-body from the upright scan.
6. Removing one scan's filled-in wall does not by itself remove the disagreement: the
   other scan's recess surface then has no counterpart and is still counted. Excusing that
   surface too needs a second rule tied to the removed wall; without that tie a smaller
   part inside a larger one would be excused as well.
7. The automatic gate refuses this pair for reasons that have nothing to do with the neck:
   the closure section at 166 mm (upside-down scan 1.2 mm narrower: it stands on that end),
   a 1.2 % size difference on the shared walls (limit 1.0 %), differences at 6-45 mm (the
   upright scan's own mat-contact end) and yaw known only to +-5.5 deg.

## Decision

The rule was not shipped: on the only real pair it removes a third of the invented wall,
leaves the refusal and the merged result unchanged, and it is a change to what the gate
accepts. Only the summary wording changed. The prototype and the probe scripts were
session scratch files and are not in the repository.

## What would actually remove the owner's confirmation step

Not better evidence about the neck: each scan is unreliable at its own mat-contact end and
the two scans differ by 1.2 % in size, so the software cannot verify on its own that they
show the same part to the gate's tolerance. Options, an owner decision:

- merge without the dialog when the owner has given both scans the roles of one part and
  the bounded override is on offer, keep the result OWNER_CONFIRMED_UNVERIFIED-like and
  list the differences as information; or
- keep the dialog.
