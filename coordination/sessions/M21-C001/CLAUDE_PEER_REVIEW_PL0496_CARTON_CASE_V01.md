# CLAUDE_PEER_REVIEW PL-0496 carton case V01

Reviewer: Claude Code independent peer reviewer (subagent). Not CHATGPT_AUDIT, not CODEX_PEER_REVIEW.
Scope: branch feat/pl-0496-carton-case, commit c33b335c on origin/main 85158ae4.
Files: core/src/packlab_core/carton_case.py, tests/core/test_carton_case.py.

## Verdict: CHANGES_REQUIRED

## Evidence I ran myself
- pytest tests/core/test_carton_case.py: 13 passed.
- ruff check on both files: all checks passed. mypy carton_case.py: no issues.
- Own segment-intersection probe (default, 1x1x1 mm with zero clearance, caliper 20 / tab 60): 32 cut segments, 0 self-intersections, 0 crease/cut crossings.
- Shoelace area reproduced by the test's independent rectangle-minus-slots formula (0.337376 m2 default).
- SVG parses with ElementTree; DXF has even group-code/value pairing, LINE count matches. ezdxf/shapely not installed, so no third-party DXF/geometry validation (NOT_VERIFIED in a CAD tool).

## Checked and OK
- Panel order tab|L|W|L|W, glue tab on the L-panel side, 3 interior slots of width t centred on folds, closed outline, tapered tab (taper = min(tab, body_h/4), so tapers never cross).
- Creases: 4 vertical (glue score + 3 folds) and 8 horizontal flap scores stopping at slot edges.
- inside = count*size + clearance; panel = inside + t; body = depth + 2t; outside = (L+2t, W+2t, D+4t): consistent nominal allowances, flagged by ponytail comment and DESIGN_DISCLAIMER.
- McKee: 5.874 * ECT[N/m] * sqrt(t[m] * Z[m]) gives N; units consistent (outside perimeter used).
- Mass = area_m2 * gsm = g. Correct.
- Honesty: manufacturing_authorized=false, print_ready=false, supplier_confirmation_required=true, disclaimer in SVG desc and visible text.
- Revision digest: sha256 over canonical JSON of contract + full spec + rounded inside; deterministic, int/float-insensitive, input-sensitive.
- SVG: mm width/height, viewBox 1 unit = 1 mm, y flipped; DXF stays y-up (correct for DXF).

## Findings

1. HIGH - core/src/packlab_core/carton_case.py:132 - flap depth = (width + t)/2 uses the declared width, not min(L, W). When the inside width exceeds the inside length, the inner (W-panel) flaps overlap each other. Probe: product 62x200, count 1x3 gives inside L=64, W=606; each flap is 305 mm, so the two inner flaps together span 606+t against a 64 mm opening (542 mm collision). This is silently emitted as a valid dieline. Fix: use the shorter inside dimension, i.e. flap = (min(length, width) + t)/2, or canonicalise or refuse W > L. Add a test.
2. MEDIUM - carton_case.py:214-223 - The DXF carries no revision identity or disclaimer. The task asks for revision identity on the dieline output, and the SVG has it, but an exported DXF loses traceability. Add a 999 comment, or a TEXT entity with revision_id and the not-print-ready note.
3. LOW - carton_case.py:216 - The docstring says "R12", but $INSUNITS is an R2000+ header variable, and there is no $ACADVER or TABLES/LAYER section. Most readers tolerate this, but the version claim is inconsistent. I did not verify it in a CAD tool or ezdxf.
4. LOW - carton_case.py:59 - The glue tab has a lower bound only. glue_tab_mm=5000 is accepted (1.02 m2 blank). With the default tab of 35 mm, a 1 mm box gives a tab larger than every panel. Consider an upper bound relative to body_h or panel size.
5. LOW - carton_case.py:53 - isinstance(True, int) lets bool counts through (count_length=True is accepted). Reject bool explicitly.
6. LOW - acceptance text "board/flute allowances": only the caliper is modelled. Flute profile and flute direction are not declared or emitted, and nothing marks the print side or the inside face. This is acceptable for a first slice if the tracker evidence states the limit.
7. LOW - tests/core/test_carton_case.py:54 - sorted(starts)==sorted(ends) is near-tautological for a cyclically built list. It does not detect self-intersection or wrong vertex order. The 1x1x1 edge case, large caliper, count_layers>1, the W>L case and the DXF/SVG coordinate y-flip are not tested.

## Limits
No physical, supplier or CAD-tool validation. The design output is nominal only, consistent with print_ready=false. These findings are this reviewer's own; I relied on no builder or tester report.
