# CLAUDE_PEER_REVIEW_PL0481_PL0482_REAL_DEVICE_V01

Independent packlab-reviewer subagent, read-only, 2026-12-06. Source: origin/main 322d6e16.
The reviewer report is copied below unchanged, except that local paths are shortened.
The real-app check that the reviewer marked NOT_VERIFIED was done afterwards by the builder
session. PackLab.exe was launched unvirtualized on the owner real data. The Capture Inbox
Parts summary showed Body upright present (from phone) and Assembled upright and upside down
present (from phone); Closure, Body upside down and interior were missing. Screenshots are
kept outside Git.

CLAUDE_PEER_REVIEW: PL-0481 / PL-0482 real-device acceptance (independent reviewer, read-only; worktree povu-mandate-f058dc at 322d6e16). I made no repo edits and no commits, and changed nothing under %LOCALAPPDATA%\PackLab. I deleted the scratch folder .claude\scratch\rev0481 and the worktree is clean.

## Verdicts

**PL-0481: PASS (CLAUDE_PEER_AUDITED_PASS may be recorded).** Its open condition was "OPEN until the owner's real 80-photo recapture registers well". It is met three times over on real iPhone17,3 data. The pose data shows the device really ran the 5-height x 16, strict-order guide. The Fast-pair LOW should become a separate follow-up, but the stated reason for that needs correcting (see F2).

**PL-0482: PASS (CLAUDE_PEER_AUDITED_PASS may be recorded).** Its open condition was "OPEN until real device scans". Real device packages carry part_role body and assembled_flipped, and leave it out for assembled, as designed. The inbox reports show the role. On the real project data the Studio missing-parts summary computes correctly. The two LOWs are follow-ups, not blockers. Not verified: I did not see the phone wizard UI or the Studio screen myself.

## Evidence I reproduced (my own measurements, not the builder's)

**Packages** (transfer-inbox\raw). For all three, the sha256 of the file equals its file name. Each manifest has device iPhone17,3, iOS 27.2.1, capture_mode freehand. Reports carry device_summary, image_count and part_role.

| Package | Created | part_role in manifest | Report part_role | Images / photos.json / accepted-records |
|---|---|---|---|---|
| e0d52d11 | 2026-11-27T11:26:41Z | key absent | null | 81 / 81 / 81 |
| 3b5fd66e | 2026-11-27T11:52:26Z | "assembled_flipped" | assembled_flipped | 83 / 83 / 83 |
| bc161323 | 2026-11-27T12:11:07Z | "body" | body | 82 / 82 / 82 |

- **photos.json sequence:** exactly 0..N-1 in all three.
- **photos.json fields:** exposure, focal_length_mm, image_path, iso, orientation, original_filename, photo_id, pixel_dimensions, sequence, white_balance_kelvin. There is no ring or band field, as claimed.
- **Accepted-record timestamps:** acceptedAt rises with every photo. Capture took 11.3, 8.7 and 8.3 minutes.

**Strict 5-height x 16 order on the device.** The guide's own data cannot be seen directly, so I checked it from the ARKit poses (poseBinding.aligned.transform in each accepted record).
- I solved for the point all camera rays aim at by least squares. Median ray miss is 9 to 13 mm and camera distance is about 0.58 to 0.61 m. Tracking was "normal" on every photo.
- In all three captures, azimuth rises in steps of about 22 degrees through five full laps, in sequence order.
- Elevation rises lap by lap in five distinct bands. For e0d52d11 they sit at about 23, 29, 36, 47 and 55 degrees, with similar bands in the others.
- Laps hold 16 to 17 photos. The 1 to 3 extra photos are near-duplicates where one ring changes to the next (for example, azimuth 122 then 120 at sequence 15 to 16).
- My elevations are measured from the object's aim point, not from the app's 10 to 50 degree band reference. The absolute values differ from nominal, but there are five clearly separated rings.
- Not verified: whether the device refuses out-of-order shots. Refused shots are not stored, so only CI evidence (45023213814) covers that path.

**COLMAP registration** (projects\default\working\reconstruction). Registered count is the first uint64 of sparse\0\images.bin; images is the file count in outputs\colmap\images. Every build has exactly one sparse model, "0", so none split into pieces. Reprojection error and track length come from fully parsing points3D.bin.

| Build | Package | State | Registered / images | 3D points | Mean reprojection error (px) | Mean track length |
|---|---|---|---|---|---|---|
| r-5d48b0eb | e0d52d11 | succeeded | 81/81 | 53,478 | 1.050 | 4.87 |
| r-0c2153f1 | 3b5fd66e | succeeded | 83/83 | 54,286 | 1.125 | 5.34 |
| r-0ce1fb10 | bc161323 | succeeded | 82/82 | 55,209 | 1.137 | 5.38 |
| r-921e3aee | e0d52d11 | succeeded | 81/81 | 41,400 | 1.021 | 4.88 |
| r-6b23d373 | 3b5fd66e | succeeded | 81/83 | 43,646 | 1.095 | 5.38 |
| r-5a30cb6a | e0d52d11 | failed: "stage exited 3221225477" (0xC0000005, crashed after the sparse step) | 81/81 | — | — | — |
| r-95a397a0 | 3b5fd66e | cancelled | 83/83 | — | — | — |
| r-70ecf6d9 | bc161323 | "active" | no outputs | — | — | — |

The six claimed counts (81/81, 83/83, 82/82, 81/81, 81/81, 81/83) reproduce: they are the five succeeded builds plus the sparse output of either failed r-5a30cb6a or cancelled r-95a397a0. Compared with the earlier 3/17, these register "well" without doubt.

**Studio Parts summary on real data.** I ran parts_summary_text from capture_inbox.py:107 against the three real reports. Inputs were the project's real scan_part_roles override (e0d52d11 set to assembled in history.json, 2026-11-27T19:32:59Z) and project_scan_digests of the real project root, which gives all three digests. Output:

```
Closure: upright missing, upside down missing
Body: upright present (from phone), upside down missing, interior missing
Assembled: upright present, upside down present (from phone)
```

This is correct missing-parts behaviour.

## Findings (mine)

- **F1 MEDIUM (outside both tasks; record as a new follow-up, not a blocker).** Every accepted photo in all three captures (246 of 246) has the warning `sharpness_reject` plus `manual_capture_override`. The same is true of `image_blur_low_motion` and `background/framing_object_region_unavailable`. Yet COLMAP registered 100% of them at about 1.1 px reprojection error. The iOS sharpness and object-region gates are rejecting good photos on real data, and the owner overrode the gate on every shot. That makes the quality gate useless in practice, and the overrides would hide any genuinely blurred photo.
- **F2 LOW (correct the proposed record wording for the PL-0481 follow-up).** The claim "fixing it therefore needs an iOS change" is not accurate. Each accepted record already holds the ARKit camera pose, and the rings can be recovered on the Studio side from the pose data alone, as I did above. The fixed-16 assumption in build_model.py:75-81 and around line 223 really does mis-segment these captures, because rings run 16 to 17 photos. That may explain the 81/83 in the Fast build r-6b23d373. Record it as a follow-up with that rationale, not as "needs iOS".
- **F3 LOW (evidence accuracy).** If the six claimed counts are cited, cite the build IDs. One 81/81 comes from a crashed build (r-5a30cb6a, 0xC0000005) or the 83/83 from a cancelled one (r-95a397a0), not from a succeeded build. The five succeeded builds alone are enough. Build r-70ecf6d9 is left in state "active" with no outputs, a stale job record (cosmetic).
- **F4 INFO.** The task text says "80 photos total". The real captures hold 81, 82 and 83 because of near-duplicate shots where one ring changes to the next. The guide does not refuse extras. This is acceptable, since registration is complete, and fits the existing LOW "first wedge of a new ring not forced to overlap".
- **F5 INFO (PL-0482).** Real device evidence covers only 3 of the 7 roles (assembled, assembled_flipped, body). The closure, flipped and interior roles have not been seen from the device. The task's condition is "real device scans", not all six, so this is not a blocker. The role-less e0d52d11 shows as Assembled, which is the designed default for missing part_role.
- **NOT_VERIFIED:** I took no screenshots of the phone role wizard or the Studio Capture Inbox (the project rule calls for a real-app check). The out-of-order refusal on the device is also unverified. Both rest on CI and earlier review evidence.

## Limits

Metric scale stays METRIC_UNVERIFIED (PL-0446). Nothing here is physical or factory validation.

## Paths

- %LOCALAPPDATA%\PackLab\PackLab Studio\transfer-inbox\raw\ and \reports\
- %LOCALAPPDATA%\PackLab\PackLab Studio\projects\default\working\reconstruction\r-*\
- %LOCALAPPDATA%\PackLab\PackLab Studio\projects\default\history\history.json
- apps\windows-studio\src\packlab_studio\capture_inbox.py (lines 81-134)
- apps\windows-studio\src\packlab_studio\build_model.py (lines 75-81, 223-240, 1601)

Reminder: per the project memory, flipping either task to [x] also needs the reconciliation CSV/MD "(checked)" update and its test, or PL-0517 goes red on main.
