# CLAUDE_PEER_REVIEW: PR #126 (ERP gate PL-E2E-CASE-24 owner-approver evidence) V01

Reviewer: independent Claude reviewer (not the author). Date 2026-12-04. Read-only SELECTs on the disposable gate DB `idp_gate` (container m49-gate-pg); no writes, no .env read.

Verdict: PASS (docs-only; every checked claim matches live state; no overclaim; no secrets).
Reviewed head SHA: d8114d6cede9ead3973cb18855e5be0dbddcf482 (diff vs origin/main: 1 file, +23, the evidence record only).

## Evidence (live DB)
packaging_specs (2 rows, both status DRAFT, 0 rows with status<>DRAFT):
- 01826ceb-1cd7-4459-9e3a-af1545575274 | source_revision_id carton-case:0000...0 | needs_first_article 0 | approver_subject = owner subject 5c783de2-... | content_sha256 dc0a1da28fbe...41d3b
- 25e00f78-bcb2-45dc-a51b-0b146426e27a | release_id c3f66e21-0500-4b47-b374-99a69dadfc63 | source_revision_id carton-case:1111...1 | needs_first_article 2 | approver_subject = owner subject | content_sha256 3f1db7c611eb...c46be14

identity_links for subject 5c783de2-6ff4-47bd-ae18-078cab7f338d: issuer http://localhost:8180/realms/povu, linked to users.username povu_owner.

Import 2 release_body: both dimensions (inside_length 248 mm, inside_width 207.8 mm) have tolerance_minus/plus 0.5 mm, evidence provenance=designed, scale_state=not_applicable; artifacts list holds one sha256 (b8f3d8c9...a6813). Matches the record.
Import 1 release_body: both dimensions provenance=measured, scale_state=metric_verified, calibration_ref CAL-CALIPER-07. Matches the record's correction (false label, superseded).

## Findings
- No blocking findings.
- LOW: the record calls the artifact "the dieline `case.svg`"; the DB holds only the sha256, so file name and type are not verifiable from the DB.
- LOW (not checked here, outside DB): the ERP commit 28551318 and the Keycloak owner account state (password+otp, no required actions) were not re-verified by this review; the Keycloak details are only as good as the referenced ERP_GATE_E2E_KEYCLOAK_V01.md.
- Overclaiming: none. The record states no release was made (four-eyes), DB shows nothing released, says synthetic gate data with no physical accuracy claim, PL tasks stay [ ].
- Secrets/personal data: none (no passwords, tokens, OTP, emails, personal names). The owner subject UUID is not in the record; username povu_owner and the local issuer URL are non-secret gate values. Note: this review file contains the owner subject UUID (an IdP subject id for a disposable local realm, not a credential); redact it if the repo policy prefers.
