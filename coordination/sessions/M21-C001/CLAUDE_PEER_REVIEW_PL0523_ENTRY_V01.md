# CLAUDE_PEER_REVIEW PL-0523 Studio entry V01
PR #127, branch feat/pl-0523-studio-entry, head 984a19020dd1917a673155cc95a7386b91ce50a4, base 3cb4ce19. Reviewer: independent Claude reviewer (not the author). The findings below are the reviewer's own; builder claims are marked as such.
Verdict: CHANGES_REQUIRED (minor: E-M1 and E-M2, about 10 lines). Behaviour is correct in every reviewer probe except the E-M1 race. Real render digests: NOT_VERIFIED (the PNGs were deleted; the reviewer did not re-render). Task stays [ ].

## Evidence (reviewer-run, Windows, venv Python, offscreen, detached worktree at the head)
- pytest tests/studio/test_batch_render_dialog.py tests/core/test_blender_batch_sku_render.py tests/core/test_blender_render_batch.py tests/studio/test_studio_visual_polish.py tests/studio/test_labels_per_part.py tests/studio/test_labels_export_library.py tests/studio/test_label_open_off_ui_thread.py tests/studio/test_label_top_disc.py: 88 passed, 3 skipped. This includes test_every_page_fits_1280x720_without_horizontal_overflow (en and tr) and the Turkish start-up test.
- ruff check core apps server tools tests: pass. mypy --no-incremental core apps server tools: 356 files clean.
- Reviewer probes (temporary, not committed), 9 of 10 passed:
  - A real child process (a sleeping python) is killed by cancel() within 5 s, and the runner raises KeyboardInterrupt.
  - Closing the dialog while it runs gives CANCELLED.
  - A Jobs-panel request_cancel ends the job as CANCELLED.
  - A non-empty export folder gives "Not done: batch_export_folder_not_empty" with no render.
  - SKU id "..." gives "Not done: batch_sku_id_unusable" with nothing created. "../evil" is sanitised by the core to the folder `_evil` inside the export folder; the core refusals are reused, not bypassed.
  - A blank revision is refused in the UI.
  - The zip is written only on COMPLETED.
  - A folder without blender_scene_manifest.json is refused.
  - In Turkish the dialog's minimumSizeHint width is 762 px, which fits 1280.
  - Every new tr() literal, the preset descriptions and BLENDER_MISSING have a Turkish entry, and the placeholders match.
  - The probe that failed is the E-M1 race.
- Real Blender 5.2.2 kill probe (no render): BatchRenderDialog._runner started `blender.exe --background --factory-startup --python-expr <sleep 120>`. Its only child was conhost.exe. cancel() returned the worker in 0.03 s with KeyboardInterrupt. Neither blender.exe nor its child was alive afterwards, and no PackLab-started Blender process was left.
- Mutation probes (all restored; the worktree was clean afterwards):

  | Mutation | Builder tests | Reviewer probes |
  |---|---|---|
  | cancel() does not set the event | KILLED | KILLED |
  | UI missing-Blender guard removed | KILLED | - |
  | failure grouping removed | KILLED | - |
  | cancel() does not kill the process | SURVIVED | KILLED |
  | reject() does not cancel | SURVIVED | KILLED |
  | runner ignores the cancel after the process exits | SURVIVED | KILLED |
  | batch button not added to render_form | SURVIVED | SURVIVED |

- Threading: the worker emits only the class Signals `_progress` and `_finished`. These are queued to the dialog's slots on the GUI thread, and the worker touches no widget. The KeyboardInterrupt from the runner is not an Exception, so it passes the per-render `except Exception` and reaches the core's `except KeyboardInterrupt` (CANCELLED). The worker catches every Exception and emits it, so `_done` always runs. Shell shutdown calls request_cancel on active jobs, and the dialog gets the shell's JobManager through LabelsView, so closing the app kills Blender.

## Findings
- **E-M1 MEDIUM** apps/windows-studio/src/packlab_studio/batch_render_dialog.py:265-275, 288-294. There is a cancel race. If cancel() runs after the pre-check at :265 but before `self._process = process` at :275, it sees `_process is None` and does not kill Blender. The child then runs to completion or to the 600 s timeout. The batch still ends CANCELLED, but a 600 s Blender keeps running after Cancel, or after the app closes, because the thread is a daemon. The reviewer reproduced this with a delayed Popen: the child was still alive 4 s after cancel and ended with TimeoutExpired. Fix: after `self._process = process`, add `if self._cancelled.is_set(): process.kill()`. MockupJob._runner (design_workbench.py:595-622) has the same pattern, which was accepted earlier; it should be fixed there too.
- **E-M2 MEDIUM (tests)** tests/studio/test_batch_render_dialog.py:138-142. `test_cancel_kills_a_running_blender_process` starts no process. It only checks the pre-set-cancel branch, so its name overstates what it covers. The test_cancel test at :108 uses a fake executor that ignores `runner=`, so it never goes through `_runner`. As a result the builder's claims "Cancel kills a running Blender" and "Closing the dialog cancels" have no regression test: the M1, M6 and M7 mutations survived. Add a test that runs `_runner` on a real sleeping `sys.executable` child and asserts it is dead after cancel(), and a test that closes the dialog while a run is going (the reviewer's probes do both in under 2 s).
- **E-L1 LOW** tests/studio/test_batch_render_dialog.py:70-82. The reachability test checks only findChild and isEnabled. The button would pass even if it were not in the Labels layout (M5 survived). Assert that it is in `render_form` or that its parent layout contains it.
- **E-L2 LOW (duplication)** batch_render_dialog.py:260-286 copies MockupJob._runner (design_workbench.py:595-622) line for line, except for the exception it raises. A shared killable runner would fix E-M1 once for both.
- **E-L3 LOW (provenance)** PL0523_REAL_RENDER_EVIDENCE.md:5 and :42. Run 2 ran the uncommitted dialog code, but its manifest records `packlab_commit` 3cb4ce19, a commit without the dialog. The evidence text says "plus the branch", but the manifest cannot show a dirty tree. The helper scripts `.claude/scratch/prep_real.py` and `ui_real.py` (:13, :39) are not in Git, so the run cannot be reproduced from the repository.
- **E-I1 INFO** The Jobs-panel entry never calls update_progress, so the job shows 0 % until the end. The dialog's own progress bar works.
- **E-I2 INFO** In Turkish the Labels button "Toplu SKU görüntüsü…" drops the "(Blender)" that the sibling "Önizleme oluştur (Blender)…" keeps. Render mockup's own missing-Blender error (design_workbench.py:1125) is still shown untranslated. This is not a regression.

## Evidence file check
- There are no user-profile paths, names or e-mail addresses. The only absolute path is the standard Blender install folder, and scratch paths are given as `<owner workspace>`/`<scratch>`. No PNG was committed. The inputs are synthetic and stated as such, and the claims are explicitly visual only, not dimensional.
- The PNG and manifest SHA-256 values cannot be recomputed because the files were deleted, so they are NOT_VERIFIED. The text is internally consistent: 4 distinct PNG digests with plausible sizes, and 4 of 4 COMPLETED. The 640 px Studio render took 302.2 s, just above the old 300 s limit, which agrees with the stated reason for 600 s. The kill on the 300 s timeout agrees with the core's TimeoutExpired path.

## Limits
- The reviewer did no full EEVEE render; the real-Blender check covered launch and kill only. The Run 1 and Run 2 digests are the builder's.
- Visual look was not checked: there was no visible screen, and offscreen has no fonts. The Turkish fit was measured with minimumSizeHint only.
- No GitHub Actions run was inspected for this head.
