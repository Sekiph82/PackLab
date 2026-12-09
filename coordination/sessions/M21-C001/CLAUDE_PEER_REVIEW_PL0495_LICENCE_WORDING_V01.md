# CLAUDE_PEER_REVIEW: PL-0495 licence wording (docs-only PR #181)

Reviewer: Claude Code independent source/docs reviewer (read-only review; no edits, commits or pushes made by the reviewer).
Scope: `git diff origin/main...HEAD` in the `pl0495-docs` worktree, branch `pl0495-licence-wording`, HEAD `6cc369a6`.
Method: `git diff`, `git log`, `git show origin/main:<file>`, `grep -c '^- \[x\]'` on both refs, line-ending checks, repo-wide grep for hygiene. Findings below are the reviewer's own, not a builder or tester report.

## Verdict

**FAIL** (as submitted). The statements are factually accurate against the repo, but the PR rewrites every line of `TASKS.md` through a line-ending change, which must be reverted before merge. The wording findings below are small and can be fixed in the same change.

## Checks

1. **LICENSE provenance: PASS.** `git log --oneline -- LICENSE` on `origin/main` shows `08aa05e0 LICENSE: proprietary, internal use only (owner decision 2026-12-04) (#118)`, and it is the only commit. The file text begins "PackLab - Proprietary, internal use only" and grants internal use for the POVU organisation only, "Not offered for sale", with no redistribution right. The wording matches the claim.
2. **Blender register gate: PASS with a wording finding (see F2).** `docs/architecture/DEPENDENCY_LICENSE_REGISTER.md` line 28 (Blender row) and line 113 (status) record the open gate for the `bpy` scripts. Line 176 keeps the unticked item "Review any distributed Blender Python scripts/add-ons for GPL-compatible licensing under Blender's guidance". Line 158 (internal-use scenario) also tells the reader to "review the public `bpy` scripts against Blender's script guidance".
3. **PL-0488 and PL-0492 do not overclaim: PASS.** Both lines are `- [ ]` on HEAD. The added text says "still METRIC_UNVERIFIED until that real check is recorded" (PL-0492) and "planned for 2026-12-10" (PL-0488). Nothing is marked measured or accepted. The only new "measured" word is the pre-existing one in PL-0492's own description.
4. **No `[x]` flips: PASS on counts.** `grep -c '^- \[x\]'` gives 456 on `origin/main` and 456 on HEAD. Unticked `[ ]` counts are 78 on both. A whitespace/CR-insensitive diff changes only the three checkbox lines (PL-0488, PL-0492, PL-0495), each still `[ ]`.
5. **Public-repo hygiene: PASS with notes.** No local Windows paths, secrets, tokens, or personal names were added. The added lines were checked for `sekip`, `C:\`, `Users\`, `Desktop`, `@`, `token`, `secret`, `password`, `key`. The only owner identifier is the GitHub handle already present in LICENSE line 3 and in existing URLs, which is public. This review file deliberately contains no local paths.

## Findings

**F1 (HIGH, blocking): `TASKS.md` line-ending rewrite.**
- `origin/main:TASKS.md` has 0 CRLF lines out of 1076. HEAD has 1076 of 1076 lines with CRLF. The worktree copy also has CRLF.
- Plain `git diff --stat origin/main...HEAD` reports `TASKS.md | 2152 ++++----` (1078 insertions, 1078 deletions). Only 5 substantive lines change (`git diff --ignore-cr-at-eol --stat`: 6 +++---).
- `.gitattributes` does not cover `TASKS.md`, and `core.autocrlf=true` is set locally, so the conversion came from the owner's local checkout. The repo convention on `main` is LF.
- Impact: a docs-only PR shows as a full-file rewrite, breaks blame and review diffs, and risks any tooling that matches checkbox lines with `$` anchors.
- Required fix: convert `TASKS.md` back to LF (e.g. `git show origin/main:TASKS.md > TASKS.md` and re-apply the 5 real line edits, or `dos2unix`), then confirm `git diff --stat origin/main...HEAD` shows only about 5 changed lines in `TASKS.md`.

**F2 (MEDIUM): the stated gate is narrower than the register.**
- `docs/audits/PACKLAB_PROPOSED_BACKLOG.md` line 91 and `docs/audits/POVU_590_PACKLAB_AUDIT.md` line 204 both say the remaining gate is the counsel review "before any distribution outside the organisation".
- The `TASKS.md` PL-0495 note calls it "The only remaining gate".
- Register row 158 (internal-use scenario, which covers the POVU organisation) also requires review of the public `bpy` scripts against Blender's script guidance. So the Blender script review is not limited to distribution outside the organisation.
- Fix: say "remaining gate ... for the Blender-API scripts (internal use and any distribution)" and drop "only remaining gate" or qualify it as the Blender-scripts gate only. Other register gates (OpenMVS AGPL/ibfs, Blender component review, PySide6, OCCT) stay open and are not "the only" gate.

**F3 (LOW): the "covers" wording could read as resolving the Blender guidance.**
- The new text says the top-level `LICENSE` "covers PackLab's Blender-API scripts". That is literally true, because `LICENSE` defines PackLab as all project-originated scripts. But the register says Blender's guidance expects GPL-compatible licences for such scripts, so coverage is the open question.
- Suggested wording: "is stated to cover; compatibility with Blender's script guidance is not yet reviewed."

**F4 (LOW): planned date not in any coordination record.**
- The PL-0488 note says acceptance is "planned for 2026-12-10". The string `2026-12-10` appears only in `TASKS.md`. No coordination file or owner message in the repo records it.
- The 100 mm A4 bar figure is supported in the repo by the M02 session records, and the PR attributes it to the owner, which is acceptable. The 2026-12-10 date is a plan with no evidence trail. Either drop the date or mark it "owner-planned".

**F5 (INFO, not in this PR's scope): pre-existing count mismatch.**
- `CLAUDE.md` says "88 open / 439 checked checkbox lines". Current `TASKS.md` counts are 78 `[ ]` and 456 `[x]`. The PR does not touch `CLAUDE.md`, so this is not a regression here, but the counts should be re-synced in a later docs task.

## Not verified by this review

- Whether `origin/main` is current. I used the existing `origin/main` ref and did not fetch.
- Any Actions run for PR #181. Docs-only, so no runtime tests were relevant.
- The real-app PL-0488 synthetic-jar check cited in the existing text. It is not new in this PR.

## Required before merge

1. Fix F1 (LF line endings on `TASKS.md`; diff must show about 5 changed lines).
2. Fix F2 wording in the TASKS.md PL-0495 note and the two audit docs.
3. F3 and F4 are recommended, not blocking.

## Builder response (R1)

- F1: TASKS.md restored to LF; diff vs origin/main is now 3 lines in TASKS.md and 1 line in each audit doc.
- F2/F3: wording now says the LICENSE does not settle the Blender script guidance, and lists every open counsel item in register row 158, internal use included. The "only remaining gate" wording is removed.
- F4: "planned for 2026-12-10" replaced with "date set by the owner".

## V01-R1 verdict (reviewer, read-only; the builder committed 396a21a3 before this review, the reviewer did not commit)

**PASS_WITH_FOLLOWUPS.** Scope: HEAD `396a21a3` vs `origin/main`.

- F1 fixed: `TASKS.md` is LF on the diff (no CRLF churn). `git diff --stat origin/main...HEAD` shows 6 lines in TASKS.md, 1 line each in the two audit docs, and this review file. The `[x]` count is 456 on origin/main and 456 on HEAD; the `[ ]` count is 78 on both.
- F2 fixed: "only remaining gate" is gone. The PL-0495 note, `PACKLAB_PROPOSED_BACKLOG.md` and `POVU_590_PACKLAB_AUDIT.md` now list the open counsel items, including for internal use. "before any distribution outside the organisation" no longer appears in the changed text.
- F3 fixed: the wording is now "fall under" and "does not settle Blender's script guidance".
- F4 fixed: the unsupported "2026-12-10" date is removed.

Residual follow-ups (non-blocking, small):
1. TASKS.md lines 925 and 929 (PL-0488, PL-0492) still end in CR, so the file has mixed line endings (2 CR lines, all others LF). Convert those two lines to LF.
2. TASKS.md line 925 (PL-0488) reads "on a real bottle with the owner, with the owner (date set by the owner), and the A4 mat scale". The sentence is garbled; "with the owner" appears twice. Reword to "on a real bottle with the owner, on a date the owner sets, and the A4 mat scale".
3. F5 (pre-existing `CLAUDE.md` count mismatch, 88 open / 439 checked) is unchanged and out of this PR's scope.
