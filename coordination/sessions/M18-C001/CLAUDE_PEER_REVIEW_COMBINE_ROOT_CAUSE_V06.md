# CLAUDE_PEER_REVIEW: PR #47 combine root cause (V06)

Head `174f3524`; the PR branch was not modified. Imports were verified from the worktree.

## Evidence (fresh probes)
1. **Depth and direction.** Walled lugs and pits 3/5/8/12/20 mm deep, in either scan, at d0.5/0.2, noise 0/0.35, seeds 1/3: 130 offers.
   - Depth error is 0.0-1.0 mm (mean 0.34, n=111).
   - Every direction is correct.
   - Nothing deep is understated or omitted.
2. **"Depth not measurable"** appears only for:
   - a lug inside the 6 mm glare band at the foot (listed as a patch at the correct height);
   - a walls-free recess (a synthetic artifact).
   Acceptable.
3. **Wrong direction** appears only on walls-free recesses (4.9-5.0 mm). Location and depth are right, so the owner is still sent to the right spot.
4. **Grouping.** The real pair has 0 unmerged mirror pairs. Features 90 degrees apart stay separate.
5. **Unchanged decisions.** V05 vs V06 code on 84 wrong/hard/genuine cases: verdicts, offers and merged-point hashes are identical.
6. **Real pair, app input path, record persisted and reloaded:** "27 differences, deepest 21.1 mm at 137-166 mm height". Heights 173.2/173.2, neck 28.0x39.8, closure 31.8x43.2.
7. **Tests and data.** 124 passed; CI green. No owner data in the scratchpad (no .npy/.pkl/.ply); git holds only synthetic fixtures.

## LOW
- A distinct pit 20 degrees from a lug, with overlapping heights, merges into the lug entry.
- "both scans show it" can read as agreement.
- A patch inherits depth by height, ignoring azimuth.
- Pre-existing on main: at d0.2, pits 12-20 mm deep and a 3 mm neck-top lug auto-accept.

**Verdict: PASS**
