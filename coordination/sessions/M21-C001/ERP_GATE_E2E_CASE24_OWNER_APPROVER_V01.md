# ERP gate: PL-E2E-CASE-24 release import with the owner as PackLab approver (2026-12-04)

Environment: isolated gate ERP at 127.0.0.1:8270 (UI 127.0.0.1:3270) on the disposable DB `idp_gate`, wired to the local Keycloak realm `povu` (see `ERP_GATE_E2E_KEYCLOAK_V01.md`). The owner's dev ERP DB was not used. Secrets were read at runtime from the ERP repo's local `.env` and never printed or committed. The owner typed his own password and OTP; no agent typed or saw them.

Owner instruction (in chat, relayed by the PackLab coordinator session): "onaylayalim".

| Step | Result |
|---|---|
| Owner Keycloak account | user `owner`, enabled, credentials password + otp, no pending required actions |
| IdP link | `identity_links`: issuer `http://localhost:8180/realms/povu`, owner subject, linked to the active ERP user `povu_owner` |
| Import 1 (gate script) | spec `01826ceb-1cd7-4459-9e3a-af1545575274`, release digest `dc0a1da2…41d3b`, status DRAFT, repeat import idempotent (`created=false`) |
| Import 2 (honest re-import) | spec `25e00f78-bcb2-45dc-a51b-0b146426e27a`, release `c3f66e21-0500-4b47-b374-99a69dadfc63`, digest `3f1db7c6…46be14`, revision `carton-case:1…1`, status DRAFT, `needs_first_article`=2, repeat import idempotent |
| Owner sign-in to the ERP UI | Keycloak password + OTP, PASS |
| Release attempt | not made. The ERP rule "a quality approver other than the PackLab approver releases with a second factor" (four-eyes) applies, and the owner is the PackLab approver |

Correction for import 1: the gate script built its dimensions with the unit-test fixture `tests/core/test_erp_contract.py::_measured`, which invents `measured` / `metric_verified` evidence (calibration ref CAL-CALIPER-07). Spec `01826ceb` therefore shows a false `metric_verified` label. It is superseded by import 2 and can never be released (DRAFT, four-eyes; the ERP has no discard path and the gate DB is not hand-edited). No PackLab product code builds `SpecDimension`; PR #125 marks the fixture as synthetic. Import 2 uses `provenance=designed`, `scale_state=not_applicable`, tolerances ±0.5 mm and the dieline `case.svg`, so the ERP asks for first-article measurements.

ERP side during the run (ERP lead, commit 28551318): the web UI now accepts Keycloak OTP as the second factor through a fresh re-authentication ("Confirm with POVU sign-in": prompt=login, max_age=0, same user, amr otp, auth_time within 300 s, one-action 5-minute token).

Open:
- Release by a second, real person (four-eyes). The owner has not named one. Two accounts run by one person would be a false four-eyes record; the ERP lead and the PackLab side both declined to set that up without the owner confirming it to the ERP lead.
- The carton is synthetic gate data; no physical accuracy is claimed.
- `idp_gate` is dropped at gate cleanup. PL tasks stay [ ].

## Closure (2026-12-04)

- Owner decision, in his own words to the ERP lead: "Stay draft for now". PL-E2E-CASE-24 spec `25e00f78` stays DRAFT until a real second person exists. No second account is created for the owner.
- ERP step-up for SSO users is live (ERP commit 28551318): "Confirm with POVU sign-in" re-authenticates at Keycloak with prompt=login, max_age=0; the callback needs the same user, amr otp and auth_time within 300 s and issues a one-action, 5-minute step-up token.
- Four-eyes held: the PackLab approver (the owner) cannot also release in the ERP. The ERP lead records this refusal as the rehearsal evidence. PackLab made no release attempt itself and does not claim one beyond the ERP lead's report.
- Honest re-import: designed dimensions (`not_applicable`, ±0.5 mm) with the dieline artifact; the ERP requires first-article measurements.
- PackLab cleanup: the gate scripts folder `.claude/scratch/kc` is deleted and the ERP browser tab is closed. Teardown of the Keycloak gate realm, `idp_gate` and the gate ports belongs to the ERP lead.
- The real packaging release import stays an open owner gate, waiting for a second real person.
