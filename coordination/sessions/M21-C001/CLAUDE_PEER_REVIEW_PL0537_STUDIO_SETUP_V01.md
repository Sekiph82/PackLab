# CLAUDE_PEER_REVIEW PL-0537 Studio Setup page V01

- Reviewer: Claude Code independent peer reviewer (subagent). It did not write the implementation and did not change source or TASKS.md.
- Subject: commit `3ed7da52` on branch `pl0525-station-setup`, which adds `apps/windows-studio/src/packlab_studio/studio_setup_view.py` and `tests/studio/test_studio_setup_view.py`, and changes `navigation.py` (`Route.STUDIO_SETUP`, first in Scan), `i18n.py` (+107 TURKISH entries) and the PL-0537 "As built" note in `docs/development/PL-0525_AUTOMATED_CAPTURE_STATION_PLAN.md`. Compared with the TASKS.md line 1042 and plan sections 2, 4 (PL-0536/PL-0537) and 6.
- Verdict: **PASS_WITH_FOLLOWUPS** (software side only). The owner real-app check named in TASKS.md has not been done, so PL-0537 stays `[ ]` until it is.

## Evidence run by this reviewer
- `pytest -q tests/studio/test_studio_setup_view.py tests/studio/test_studio_visual_polish.py tests/studio/test_navigation.py tests/core/test_station_formats.py`: 28 passed (exit 0). Basetemp deleted afterwards.
- `ruff check` and `ruff format --check` on the four changed .py files: clean.
- AST scan of the `TURKISH` dict: no duplicate keys. The new short keys ("Camera", "Model", "Yes", "No", "PC", "Head", "manual", "jpeg", ...) did not overwrite earlier entries.
- Widget walk with a scratch script (offscreen, 1280x720, `tr` then `en`, both kinds, every tab). In Turkish every visible string is translated: QLabels, the 5 tab titles, the combo items, the group-box titles, the placeholder, the 7 table headers, the table Yes/No/USB cells, all `format_lines` for both kinds (iPhone 7 lines; camera 12 lines including ISO, shutter, aperture, Kelvin and shutter-cable signal), the recipe summary ("... = 81 fotoğraf") and the source line. No English text was left. The nav label and page header show "Stüdyo Kurulumu" with the Turkish description, and the nav tooltip carries the description (`navigation.py:505`). In both languages, all 10 kind/tab combinations kept the window at 1280 wide with no horizontal scroll bar on the route.
- Rich-text injection: rich text is only used in `_section` (`studio_setup_view.py:220-227`), and only with module constants passed through `tr()`. None of them contains `<` or `&`. Camera make/model (third-party list data) goes into `QTableWidgetItem` (plain text). The source URL label is AutoText, with a constant that is not rich. No user input or external text is rendered as rich text. PASS.
- Public-repo hygiene: no secrets, owner personal data, supplier contracts or private paths. Only public product names, a public URL and approximate retail prices. PASS.
- The guide text makes no claim of tested hardware. The page says "Guide only ... not bought yet ... answers are pending". The camera list says "Listed by digiCamControl, not tested by PackLab". The format says "Starting values for a first test shot, not measured settings". The step to start the 81-shot run says "coming in a later version".

## Findings

### P2-1 Turkish page name does not match the nav: "Çekim Gelen Kutusu" vs "Tarama Gelen Kutusu"
`i18n.py:1205` and `i18n.py:1217` tell the owner to pair in "Çekim Gelen Kutusu". The nav entry for Capture Inbox is translated "Tarama Gelen Kutusu" (`i18n.py:76`). A Turkish owner following step 5 will not find a page with that name. Use "Tarama Gelen Kutusu" in both strings. Also consider a test that every page name a step mentions equals `tr(ROUTE_TEXT[route][0])`.

### P2-2 An open vendor question is stated as fact on the Connections tab
`studio_setup_view.py:121`: "Bluetooth LE (edelkrone SDK); the two work as one unit." The plan (section 2 and section 6, questions 1 and 5) says it is unknown whether SDK 0.1 can drive a JibPLUS v2 under a head and whether the jib and head are seen as one unit. The Shopping tab marks exactly this as "To confirm" (lines 49 and 67), so the two tabs contradict each other. Mark the row as "to confirm (vendor questions 1 and 5)" and mention the manual-elevation fallback, or drop the claim.

### P3-1 Other open vendor questions are not marked
- Question 2 (top-down shot reachable over a 40 cm product): the JibPLUS row says it "Moves the camera up and down for the five rings and the top-down shot" (`studio_setup_view.py:48`) and is marked only for question 1.
- Question 7 (delivery and price in Turkey): not shown anywhere. The USD prices could be read as the cost to the owner.

### P3-2 Prices have no source or date in the repo
`studio_setup_view.py:66` ("about $15") and `:114` ("about $23 on sale, $29 regular"): no file in the repo backs these numbers, and a sale price goes out of date quickly. They are worded as approximate. Add "(vendor site, retrieved 2026-12-14; price in Turkey to confirm)" or drop the sale price.

### P3-3 Small guide inaccuracies
- `studio_setup_view.py:137` "capture format below": the format is on the "Recipe and capture format" tab, not below the step. Say "on the Recipe and capture format tab".
- `studio_setup_view.py:124` and `:133`: the camera branch always says USB to the PC, but the page itself says Sony is Wi-Fi only (`:102`, the camera table). Add "(Sony: Wi-Fi, see Supported cameras)".
- `studio_setup_view.py:139` / `i18n.py:1221`: "Put the A4 scale mat ... for scale" / "Ölçek için A4 ölçek matını" repeats "scale". Suggested: "Put the A4 scale mat on the turntable." / "A4 ölçek matını tablaya koyun."

### P3-4 Turkish number format is mixed
Hand-written translations use a decimal comma ("22,5 derecelik", "3,5 kg", `i18n.py:1171`). Values formatted by the code keep the dot in Turkish: recipe "22.5 derecelik" (`studio_setup_view.py:246`), "Her hareketten sonra bekleme: 1.5 sn" and "Deklanşör kablosu sinyali: 0.3 sn" (`:160`, `:171`). Use a comma in Turkish, or accept it consistently.

### P3-5 Tests are weaker than their names
- `test_every_page_text_has_a_turkish_entry` (`tests/studio/test_studio_setup_view.py:71-87`) checks a hand-written `view_texts` set, so a new string added to the view would not be caught. The `format_lines` template keys ("Lens: {value}", "Shutter: 1/{value} s", ...) and the recipe/source templates are not in the checked set at all; the call to `format_lines` only proves it returns something. My widget walk found no gap today. A regression guard would walk the built widget tree in `tr` (labels, tabs, headers, combo items, placeholder) and check that no text is still the English source.
- `test_turkish_page_builds` line 95, `assert "ISO: 100" not in ... format_lines("iphone")`, holds in any language because the iPhone format has no ISO. It does not test translation.

### P3-6 Tab strip scrolls in Turkish at 1280x720
In the offscreen render at 1280x720 (TR), the five tab titles do not fit: the tab bar shows scroll arrows and the last tab ("Desteklenen makineler") is partly hidden. There is no page overflow, but the owner may miss the camera tab. Use shorter titles (for example "Plan ve format", "Makineler") or `setUsesScrollButtons(False)` with eliding. Check this in the owner real-app check, because offscreen font metrics differ.

### Note: the nav title is shorter than the task name
"Studio Setup" / "Stüdyo Kurulumu" is shown first in SCAN/TARAMA with an info icon, and the tooltip and page header describe it as the automatic photo station guide. The owner can find it. A small risk remains that "Stüdyo Kurulumu" reads as "PackLab Studio installation". If the 1280x720 nav width allows, "Foto Stüdyosu" / "Photo Studio" would remove the ambiguity. Not blocking.

### Note: global widget-tree translation
`shell.py:360` `translate_widget_tree(self)` translates any QLabel, button or combo item whose whole text matches a key. The new generic keys ("No", "Yes", "Model", "Make", "Control", "Head", "PC", "Lights", "manual", "jpeg", "USB", "Connection") will now also translate such exact texts on other pages. A grep found no constructor that uses these literals elsewhere, so there is no effect today. Keep this in mind for dynamic data labels.

## Acceptance criteria check (TASKS.md 1042)
| Criterion | Result |
|---|---|
| iPhone or camera choice | PASS (combo; items, steps, connections and format switch; steps renumber) |
| Shopping list: edelkrone units, cables, camera items, PC, lighting, open vendor items | PASS, with followups P2-2 and P3-1 |
| Connection list | PASS, with followup P2-2 |
| Step-by-step setup | PASS (numbered per kind), with followups P2-1 and P3-3 |
| Searchable supported-camera table | PASS (132 rows, case-insensitive search, source and date shown) |
| 81-shot recipe and capture format for the chosen device | PASS (from `owner_recipe()` and `capture_format()`; labelled as starting values) |
| TR/EN | PASS (complete), with followups P2-1 and P3-4 |
| Guide only, no device control | PASS (no imports of rig, camera or SDK code) |
| Owner real-app check | NOT_VERIFIED (pending, owner) |
