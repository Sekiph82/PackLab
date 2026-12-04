# CLAUDE_PEER_REVIEW PL-0501 V02 (packaged-build check)
Reviewer: Claude (independent subagent; not the builder). Not a CHATGPT_AUDIT or CODEX_PEER_REVIEW.
Source: origin/main e9ae7abbe92615070cb130bfd0b9d2b703d3286c (worktree clean, read-only review).
Verdict: PASS (software). The remaining open condition ("button seen in a packaged build") is met by a local frozen PyInstaller build. Physical/hardware evidence (PL-0068, PL-0220..PL-0224) stays BLOCKED.

## Evidence inspected
- Builder evidence folder (outside Git, side-session notes `pl0501-packaged/`): EVIDENCE.md, build.log (PyInstaller 6.22.3, repo spec tools/packaging/packlab_studio.spec, COLLECT completed, only warning: hidden import tzdata not found), measure.png, after-save.png, provenance JSONs.
- Screenshots viewed: Measure & Design page of the frozen app shows "Save printable mat (A4 SVG)..." and "Mat print check: 100 mm bar measures" spin box; after-save.png shows the status "Printable mat: wrote exported-mat.svg: print at 100 % (actual size, no fit to page), then measure the 100 mm bar with a ruler and enter it below".
- Reviewer-run hashes (sha256): repo assets/calibration/a4 = db4aabcb...0583, staged _internal/assets/calibration/a4 = same, .claude/scratch/pkg/exported-mat.svg = same; a3 repo = staged = 20f50423...72ad.
- Staged _internal/packlab-build-provenance.json: revision e9ae7abb..., studio 0.1.0; numpy-runtime-normalization.json is a stub labelled LOCAL_CHECK_BUILD_NOT_NORMALIZED (honest).
- Source: core/src/packlab_core/resource_paths.py:12-14 returns sys._MEIPASS when frozen (no repo fallback), and mat_photo_check.py:48 resolves the mat through it, so the exported file came from _internal, not from the source tree. Spec line 75 bundles assets/calibration.
- Reviewer-run tests: pytest tests/calibration tests/studio/test_measure_design.py = 124 passed (uv run --frozen).
- Wording: mat_photo_check.py:9,82-83,160 and docs/calibration/mat-assets.md:21-27,41 keep METRIC_UNVERIFIED / PHYSICAL_EVIDENCE_PENDING unconditional and disclaim printer/camera/scale accuracy. No overclaim found. TASKS.md PL-0068 and PL-0220..PL-0224 remain [ ] with OWNER/BLOCKED gates.

## Answers
1. Yes. The condition asks for the button in a packaged build, not a release artifact. A frozen PyInstaller bundle from the repo spec at the reviewed SHA, running from _MEIPASS, exercises exactly the frozen-resource path that was NOT_VERIFIED in V01. The deviations (local not CI, OCP from dev venv, numpy normalized on the staged copy only) do not touch the calibration asset path or the button code.
2. Yes, per V01/V01-R1 plus this check: printable A4/A3 target, one-photo mat check and CLI, Studio mat scale and ruler gate exist and are tested on synthetic renders only; hardware evidence correctly stays in PL-0068/PL-0220..PL-0224.
3. No overclaiming wording found.

## Findings
- LOW-1: This is not the controlled windows-studio-build artifact (OCP source, numpy normalization, signing differ). The tracker entry must say "local PyInstaller check, not a release/CI build" and must not be cited as release or installer evidence.
- LOW-2: The first launch crashed until the numpy MSVC normalization was applied by hand; the spec alone does not yield a runnable bundle outside CI. Known CI step, not a PL-0501 defect, but worth noting for anyone repeating a local build.
- LOW-3: Evidence lives outside Git and the screenshots show an OS user name in the Scan Master Actor field. Record hashes and this summary in the repo; do not commit the screenshots unredacted (public repo).
- INFO: Flipping PL-0501 to [x] needs the PL-0517 reconciliation row 081 '(checked)' update and its test, otherwise main goes red.

## Limits
Reviewer did not launch the exe (instructed); UI behaviour is taken from the builder screenshots, corroborated by matching hashes and source. No physical print, ruler, caliper or iPhone capture exists.
