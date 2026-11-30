# CLAUDE_PEER_REVIEW PL-0496 carton case V02

Reviewer: Claude Code independent peer reviewer (subagent). Not CHATGPT_AUDIT, not CODEX_PEER_REVIEW.
Scope: branch feat/pl-0496-carton-case, HEAD 69b3bd49 (fix for V01) on c33b335c on origin/main 85158ae4.
Files: core/src/packlab_core/carton_case.py, tests/core/test_carton_case.py (diff c33b335c..69b3bd49 inspected).
The untracked files in the worktree (server/, ADR-0006) are outside this review.

## Verdict: PASS_WITH_FINDINGS (low/informational only; no blocker)

## Evidence I ran myself
- pytest tests/core/test_carton_case.py: 23 passed. ruff on both files: clean. mypy carton_case.py: no issues.
- I re-ran my own crossing probe, which checks proper crossings plus collinear overlaps of cut segments and crease-vs-cut crossings. I also recomputed the shoelace area, checked flap fit and parsed the SVG.

| case | inside_mm | blank_mm | inner flaps 2f <= L+t | cut self-crossings | crease/cut crossings | area matches |
|---|---|---|---|---|---|---|
| default 62x62x173, 4x3 | 250,188,175 | 927x375 | yes | 0 | 0 | yes |
| 62x200, 1x3 (V01 F1) | 602,64,175 | 1383x251 | yes (68 <= 606) | 0 | 0 | yes |
| 1x1x1 mm, caliper 1, tab 3 | 3,3,3 | 19x9 | yes | 0 | 0 | yes |
| caliper 20, tab 60 | 250,188,175 | 1016x423 | yes | 0 | 0 | yes |
| count_layers 3 | 250,188,521 | 927x721 | yes | 0 | 0 | yes |
| tab 100 (upper bound) | 250,188,175 | 992x375 | yes | 0 | 0 | yes |

- Refusals confirmed: tab 101 is refused; count_length=True and count_layers=False are refused; a 1x1 box with zero clearance, caliper 1 and tab 3 is refused (W panel 2 mm < tab 3 mm) with glue_tab_wider_than_panel.
- Swapped orientations (62x200 1x3 against 200x62 3x1) give identical inside_mm and cut_lines. The revision IDs differ because the declared spec differs, which is acceptable for traceability.
- The DXF now starts with a 999 comment carrying revision_id and the disclaimer, encoded as ASCII.

## V01 findings status
- F1 HIGH flap collision when W > L: RESOLVED (carton_case.py:128-133 swaps so L >= W; flap = (min+t)/2; test added).
- F2 MEDIUM DXF lacked revision: RESOLVED (carton_case.py:224, 999 comment; test asserts it).
- F3 LOW R12 docstring: RESOLVED (docstring no longer claims R12).
- F4 LOW glue tab unbounded: RESOLVED (100 mm cap at :59; tab <= W panel at :141-142).
- F5 LOW bool counts: RESOLVED (type(c) is int at :53).
- F6 LOW flute/print side not modelled: the coordinator accepted it as a documented limit. It must appear in the tracker evidence.
- F7 LOW weak tests: RESOLVED. The tests now check for crossings, W>L, a tiny box, a large caliper, layers and the SVG y-flip.

## Remaining findings (new, low)
1. LOW - carton_case.py:59-61 - A tab above 100 mm raises "glue_tab_too_narrow". The error code is misleading; use, for example, glue_tab_out_of_range.
2. LOW / informational - carton_case.py:131-133 - After the swap, inside_mm[0] is always the longer side and no longer follows the count_length axis, while as_dict()["spec"] keeps the declared orientation. This is documented in a code comment but not in as_dict. Downstream consumers that map inside_mm to count axes could misread it. Consider a "length_is_longer_side": true key or a note.
3. LOW - tests/core/test_carton_case.py:158 - The flap check compares 2*flap against width + t. That is the outer-flap meeting condition, and it equals flap by construction, so it is near-tautological. Because L >= W is also asserted, it still implies the inner flaps fit, so I do not count it as a defect.
4. LOW - tests/core/test_carton_case.py:126-134 - _segments_cross detects proper crossings only, not collinear overlaps. My probe covered collinear overlaps separately and found none.

## Limits
- No CAD-tool or ezdxf validation of the DXF (ezdxf is not installed); I only checked the group-code pairing.
- No physical, supplier or print validation. print_ready=false and manufacturing_authorized=false stay correct.
- These are this reviewer's own findings; I relied on no builder or tester report.
