# CLAUDE_PEER_REVIEW PL-0496 acceptance V01

Reviewer: Claude Code independent peer reviewer (subagent), 2026-12-05. This is not a CHATGPT_AUDIT or a CODEX_PEER_REVIEW.
Scope: worktree pl0496-markers, branch pl0496-dieline-markers, HEAD 7352c9fd on origin/main 9cdc60fe.
(A) The new commit 7352c9fd. (B) Acceptance of the whole feature: core/src/packlab_core/carton_case.py,
apps/windows-studio/src/packlab_studio/shipping_case_view.py, tests/core/test_carton_case.py and
tests/studio/test_shipping_case_view.py, plus the never re-reviewed fix commits d1022909 (core V02 lows)
and 704911fb (UI V01). Everything below was run or read by this reviewer. I relied on no builder or tester report.

## Verdict: PASS_WITH_FINDINGS (low and informational only; no blocker)

## Evidence I ran myself
- The requested pytest command (worktree modules via the pyproject pythonpath): 29 passed. Basetemp deleted.
- ruff on the 4 files: clean. mypy on carton_case.py: no issues.
- Mutation probes on scratch copies (deleted afterwards). Note: the venv has an editable packlab_core that
  points at the Desktop main checkout, and pyproject `pythonpath` overrides PYTHONPATH. To run the mutants I
  had to use `-o pythonpath=<copy>` with a repo-shaped copy (core/src plus schemas/), and I confirmed the
  copy was imported. The unmutated copy passes; all 5 mutants are killed by the new or extended test:
  data-print-ready="true"; a 9 mm mark; the mark moved inside the blank (h+m-4); the DXF print_ready 999
  comment removed; the revision attribute hard-coded.
- XML with odd revision ids (dataclasses.replace): `a"b<c>&d'e` and `x\ny\tz` both parse with ElementTree,
  and data-carton-revision-id round-trips exactly. quoteattr is correct.
- Placement: the blank occupies SVG y in [m, h+m]. The mark is at h+m+3..h+m+5. The footer text glyph top
  is about h+m+11.5 (baseline h+2m+5, font 3.5). The viewBox height is h+2m+8. Tiny case 1x1x1/caliper 1/tab 3:
  the blank is 19x9 mm, the mark runs x 10..20 and y 22..24, the lowest line is y 19 and the footer baseline
  is y 34. There is no overlap, and everything is inside the viewBox (39x37).
- DXF: an even group-code/value pairing; the first three pairs are (999, revision|disclaimer),
  (999, print_ready=false scale_state=METRIC_UNVERIFIED), (0, SECTION). The DXF reference allows any number of
  999 comments before SECTION. ezdxf is not installed, and the repo has no DXF reader, so I did not run a
  third-party reader (NOT_VERIFIED in a CAD tool).
- UI preview probe (offscreen, count_layers 4 so the height limits the preview): resizing 900x1600 -> 900x700 ->
  900x1600 -> 900x600 gives preview heights 1257/357/1257/260 and pixmaps 1076/349/1076/252. The preview
  shrinks and grows in both axes.
- CI on the pushed branch: Signing Material Guard success. Windows Python Quality was still in_progress when I
  looked (run 47499333589), so its result is NOT_VERIFIED by me.

## Acceptance against the task text
| Requirement | Status |
|---|---|
| FEFCO 0201 RSC | met: panels tab, L, W, L, W; slots; flaps (min side + t)/2; tapered glue tab |
| Internal dimensions from product footprint and count layout | met (count*size + clearance; L>=W canonicalised, as_dict "inside_axes") |
| Board/flute allowances | partial and disclosed: caliper-only nominal allowance (panel + t, depth + 2t). Flute profile, flute direction, print side and plant scoring allowances are not modelled (see F1) |
| Panels, flaps, glue joint | met; crossing tests plus the earlier reviewer probes |
| Cut/crease dieline as SVG in mm | met (1 user unit = 1 mm; cut solid, crease dashed; DXF also) |
| Revision identity | met: SVG desc/text plus the root attribute, DXF 999, as_dict, UI summary and export file name |
| print_ready=false until physical verification | met: in-memory record plus, since 7352c9fd, the exported SVG root and the DXF comment, and a 10 mm scale mark for proof checking |

## Earlier findings status
Core V01 (F1-F7): resolved in V02, except F6 (flute/print side), which is an accepted limit (see F1 below).
Core V02:
- V02-1 misleading tab error code: RESOLVED in d1022909 (glue_tab_out_of_range, carton_case.py:63).
- V02-2 inside axes undocumented: RESOLVED in d1022909 (as_dict "inside_axes", carton_case.py:110).
- V02-3 near-tautological flap check and V02-4 proper-crossings-only helper: these were informational. The tests are unchanged and remain acceptable.
UI V01 (A):
- A1 MEDIUM preview never shrinks: RESOLVED in 704911fb (_DielinePreview, horizontal Ignored, renders to its own size
  on its own resizeEvent; shipping_case_view.py:237-260; test :66-78; my probe also confirms vertical shrink).
- A2 LOW untranslated refusal codes: RESOLVED (_REFUSALS :224-234 through tr(); test :86-89 checks a Turkish key for every
  sentence). Unknown future codes still fall back to the raw code, which is acceptable.
- A3 LOW stale status: RESOLVED (:157 and :178 clear it; test :81-82).
- A4 LOW test gaps: the export-failure branch and preview resize are now tested. Turkish rendering itself is still only
  key-presence checked, which is acceptable.
- A5 NIT Turkish wording: RESOLVED ("Amerikan koli (FEFCO 0201)", "Açınım (düz kesim)", i18n.py:861/866). The route icon was not rechecked.
- A6 NIT: suffix enforcement RESOLVED (:189-190). The write is still non-atomic (Path.write_bytes :193), which is acceptable for a user-chosen export.

## Findings (this review)
1. LOW - carton_case.py:20-24 (DESIGN_DISCLAIMER) and shipping_case_view.py:106-110. The flute limit is disclosed
   only partly. The exported disclaimer and the UI say that board scoring allowances are not verified. Flute
   profile, flute direction (which panel the flutes run across) and print/inside face are named only in a code
   comment (carton_case.py:137-138) and in the TASKS state line ("caliper-only allowances"). The limit is not
   hidden, but a reader of the SVG/DXF or of the page cannot see that flute direction and print side are absent.
   Recommendation: add "flute direction and print side not specified" to DESIGN_DISCLAIMER, and state the
   limit in the [x] evidence line.
2. LOW - carton_case.py:219, :229. The marker vocabulary is inconsistent with the label dieline contract it
   reuses the constant from (label_dieline_svg.py:170/176). The label root uses data-coordinate-unit="mm_unverified"
   and data-known-spacing-mm-unverified; the carton uses "mm" and data-known-spacing-mm, and as_dict uses
   coordinate_unit "mm_design_nominal" (:116). Each is defensible (carton values are design-exact and only the
   print is unverified), but a consumer keyed on the label attribute names will miss the carton ones. Use one
   spelling or document the difference.
3. INFO - carton_case.py:244. The DXF revision comment carries revision_id unescaped. A revision_id with CR/LF
   would break group pairing. Production ids are always "carton-case:<sha256 hex>", so this cannot happen today.
4. INFO - carton_case.py:221-222. Mark x coordinates use bare `{m}`/`{mark_end}` (10.0/20.0), while the other
   coordinates use :.3f. This is harmless (the test parses floats).
5. INFO - shipping_case_view.py:97-99. The three input group boxes set a minimum body width of about 1114 px, so
   below that the page scrolls sideways. The preview itself no longer causes this.
6. INFO - test environment: the venv's editable packlab_core resolves to C:\Users\sekip\Desktop\PackLab\core\src.
   Running tests outside the repo rootdir (without the pyproject pythonpath) silently tests the Desktop checkout,
   not the worktree. The requested command is correct because pytest's rootdir pythonpath wins.

## NOT_VERIFIED / limits
- No CAD-tool or ezdxf read of the DXF. No real-app (window) check of the Shipping Case page in this review.
- CI Windows Python Quality for 7352c9fd was in progress at review time.
- No physical print/scale proof, supplier die confirmation or board testing. print_ready=false and
  manufacturing_authorized=false remain correct.

## R1 (re-review of aacd3b46 on 7352c9fd), 2026-12-05, same reviewer

### Verdict R1: PASS

Evidence (reviewer-run from the worktree root, so the pyproject pythonpath loads the worktree code; I confirmed
packlab_core.carton_case resolves to the worktree): pytest tests/core/test_carton_case.py and
tests/studio/test_shipping_case_view.py gave 29 passed (basetemp deleted). ruff is clean on carton_case.py,
test_carton_case.py, shipping_case_view.py and i18n.py. The diff is limited to carton_case.py, shipping_case_view.py,
i18n.py and test_carton_case.py, plus the V01 record.

- F1 RESOLVED. DESIGN_DISCLAIMER (carton_case.py:20-25) now reads "Only the board caliper is allowed for; flute profile,
  flute direction, print side and scoring allowances are not modelled". It goes into the SVG desc and footer text and
  into the DXF 999 comment. The page note (shipping_case_view.py:106-112) names flute direction, print side and scoring
  allowances. The Turkish entry (i18n.py:861) is updated and its key matches the new English text: the translation
  test passes, and I checked separately that there is exactly one "Regular slotted case" key and that it contains
  "flute direction". The Turkish wording ("oluk yönü, baskı yüzü ve bigi payları modellenmez") is accurate. Nothing
  else in the repo asserted the old disclaimer text (grep).
- F2 RESOLVED. The root has data-coordinate-unit="mm_design_nominal", equal to as_dict coordinate_unit. The test now
  ties the two together instead of hard-coding the value. The scale layer has data-coordinate-unit="mm_unverified"
  and data-known-spacing-mm-unverified="10", matching label_dieline_svg.py:176. The new assertions read these
  attributes and the desc directly, so they are not tautological.
- F3-F6 remain INFO as stated (no change needed for acceptance).

New notes (INFO only):
- The page note omits "flute profile", which the exported disclaimer includes. This is acceptable because caliper
  stands in for the profile.
- The footer disclaimer is a single SVG text line and is now longer. On small blanks it runs past the viewBox width.
  It always did; the full text remains in the desc and DXF. This is cosmetic.

NOT_VERIFIED in R1: CI for aacd3b46, CAD-tool DXF read, real-app window check.
