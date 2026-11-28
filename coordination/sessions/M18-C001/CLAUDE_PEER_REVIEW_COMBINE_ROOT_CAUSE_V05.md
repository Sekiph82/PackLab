# CLAUDE_PEER_REVIEW: PR #47 combine root cause (V05)

Head `56ea6c0e`; fresh probes; real data read-only.

## HIGH
1. `:1887` `_surface_offset` (the 6 mm `seen` window) cannot list differences deeper than about 6 mm. Depth caps at 5.4 mm and area shrinks:
   - a 20x20x8 lug reads 46-114 mm2 at 5.0 mm;
   - a 25x20x8 recess reads 40-47 mm2;
   - a 15x15x12 lug gets only a "patch, no counterpart" entry.
   9 of 49 offered wrong parts have no depth or direction; one 5 mm recess has its direction flipped. On the real pair every entry reads 2.5-5.4 mm, so a gross difference would look like noise.

## MEDIUM
None.

## LOW
- Hard blocks hold. The checkbox is always required (code plus test).
- (b) Real merge: 73 flipped points sit over 2 mm inside the wall by my cell test. 32 are exempt as flat-normal (`:2045`) and 14 lie beyond the window. Median 3.4 mm, ~0.2 % of points: negligible.
- (c) The 36 entries are sorted by area and mirrored between scans: noisy but readable. Group them by height.
- (d) Badges and fields are consistent; no tier remnants; nothing turns verified.
- (e) Reproduced 36 differences, 173.2/173.2, neck 28.0x39.8, closure 31.8x43.2. No .npy/.pkl.
- (f) 182 passed from the worktree; CI green.

**Verdict: CHANGES_REQUIRED** (listing depth only)
