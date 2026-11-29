# CLAUDE_PEER_REVIEW - free-space filter (PR #53)

Recorded by the main session from the independent reviewer's hand-back reports (the reviewer
agent could not write files). Reviewer: packlab-reviewer, separate from the author.

- V01 CHANGES_REQUIRED: H1 damaged cache broke loading; M1 method not recorded; M2 no safety
  valve (surfaces many depth maps look through are carved); M3 height ~0.4 mm lower from
  end-face points; M4 tests did not pin thresholds; L1-L6.
- V02 CHANGES_REQUIRED: only B1 (shared temp file name: PermissionError when two threads
  first-load one build); M-a depth maps pinned in memory (peak 1.8 GB); M-b valve only
  catches wholesale loss; M-c method not in measurement/promotion digests.
- V03 PASS at head a0c11c76: B1 fixed (140 concurrent loads, 0 errors); peak memory
  985 -> 502 MB and 1,769 -> 843 MB; real pair removal unchanged: 7,637 of 1,347,803 and
  9,670 of 2,436,712 points; 15 tests pass; mutation set 16/17 killed.

Verified on the owner's real pair (read-only, METRIC_UNVERIFIED): dmap parsing on 156 files,
mat/scale unaffected (-4.8e-6), no coherent holes, confirmed merge still valid, listed
differences 27 -> 10.

Open follow-ups: M-c (record the method in measurement/promotion digests and placement
source; mark pre-filter records stale) before any METRIC_VERIFIED promotion; object-level
removed-share bound (a small fin missing from half the maps is still carved); L1 first load
on the UI thread (14-25 s, cached after); L2; L6; cache checksum. The ~0.4 mm height shift
and smaller-part bias have no physical ground truth.
