# CLAUDE_PEER_REVIEW_LICENCE_V01 - PR #118 (docs/internal-use-licence)
Reviewer: independent security/licence reviewer (Claude subagent, non-implementing). Date: 2026-12-04.
Source: head fe82246c2f149808ce745ac79d232398185038ac, base 906f261a.
Files: LICENSE (new); docs/architecture/DEPENDENCY_LICENSE_REGISTER.md:28 (Blender row). Not legal advice.

Verdict: CHANGES_REQUIRED (minor text) + EXTERNAL_PENDING_REVIEW (legal). No secrets/scans/supplier/binary content in diff.

F1 CHANGES_REQUIRED LICENSE:11-13 absolute "no licence to anyone else / public viewing grants no right" ignores GitHub ToS D.5 (view/fork on GitHub). Add carve-out.
F2 CHANGES_REQUIRED LICENSE:7-9 descriptive only; add explicit internal-use grant to the POVU organisation and its people.
F3 minor "listed below" -> register; "set up ... by the copyright holder" vs tools/packaging/windows_licenses/PackLab-PROPRIETARY-INTERNAL-USE.txt:3 (identity/entity unverified); align scope with that notice.
F4 INFO no conflicting licence claims in README.md, pyproject.toml (no license field), docs.
F5 PASS register:28 accurate; gates stay open, Not cleared, HIGH LICENSE ATTENTION. Lawyer: public bpy scripts under proprietary terms vs Blender GPL guidance.
F6 Final tree has no personal name; an earlier PR commit stays reachable via PR #118 refs after squash-merge (full purge needs GitHub Support, owner choice).
F7 INFO pre-existing: docs/packaging/GITHUB_ACTIONS_ARTIFACT_RETENTION_POLICY.md says the repo must be private (it is PUBLIC); public-repo workflow artifacts (OCCT SDK/OCP runtime, preview EXE) are downloadable by signed-in users. Track under PL-0350/0352.

Internal-use obligations: OpenMVS AGPL-3.0 unmodified separate process - none internally, s13 not triggered (server/ has no OpenMVS); conveying to a separate entity needs the prepared LICENSE/COPYRIGHT/SOURCE_OFFER; ibfs "research purposes only" open even internally (lawyer). COLMAP BSD, OCCT LGPL, Qt LGPLv3 - none internally, notices/relinking/source on conveying. Blender, SAM 2.1, PyTorch, FFmpeg owner-installed, not bundled. VGGT-1B-Commercial model licence before activation. cryptography/OpenSSL, segno notices missing from the component registry (pre-existing). Gap: distribution matrix lacked an "internal use by a separate organisation" row.

Lawyer items: copyright holder vs entity and written grant; conveying to the POVU entity; bpy scripts; OpenMVS ibfs; liability limitation; GitHub ToS carve-out wording.
Public/factory/installer release remains BLOCKED pending genuine legal review.

## Fixes (coordinator, same PR)
F1 GitHub ToS carve-out added; F2 explicit internal-use grant to the POVU organisation and owner-authorised personnel on owner-controlled/managed computers; F3 register reference fixed, owner identity/entity stated as not verified, scope aligned with and pointing to the installer notice; matrix gap row added. F6/F7 and lawyer items left open (owner/legal).

## Fix verification (V01-R1)
Reviewer re-checked head 40630c52 (diff fe82246c..40630c52: LICENSE, register matrix row, this record) on 2026-12-04.
- F1 RESOLVED: LICENSE:20-24 adds the GitHub ToS carve-out (viewing and forking on GitHub); "No other licence is granted".
- F2 RESOLVED: LICENSE:13-17 explicitly permits the POVU organisation and owner-authorised personnel to use, copy and modify PackLab for internal operations only, on owner-controlled/managed computers.
- F3 RESOLVED: LICENSE:7-11 points to the register; LICENSE:3-5 states owner legal name/entity are not stated or verified; LICENSE:17-18 references and aligns with tools/packaging/windows_licenses/PackLab-PROPRIETARY-INTERNAL-USE.txt.
- Matrix gap: new register matrix row (internal use by a separate organisation/company) is accurate and lists the lawyer items.
- No new issue introduced; no accidental grant, no false claim, no third-party licence overridden; no secrets in the record.
- Personal name: 0 hits in the 40630c52 tree and the new commit message. F6 note stands.
Verdict V01-R1: PASS (F1-F3). F6/F7 and the lawyer items remain open: EXTERNAL_PENDING_REVIEW. Public/factory/installer release remains BLOCKED pending genuine legal review. Not legal advice.
