# ERP gate end-to-end run with the POVU Keycloak realm — 2026-12-04

Setup:
- PackLab main 85f90a83+ was run against the gate ERP at 127.0.0.1:8270, which has its own disposable DB `idp_gate`; the owner's dev DB was not used.
- The ERP is wired to the real local Keycloak realm `povu` (issuer http://localhost:8180/realms/povu). The owner chose this IdP in FormuLab decision D-ECO-03-1.
- Secrets were read at runtime from the ERP repo's local `.env`, outside PackLab. They were never printed or committed.
- The person is the synthetic user `povu-test-logistics`, linked to ERP user m52_logistics_officer. This user cannot approve.

| Check (real HTTP calls) | Result |
|---|---|
| Keycloak discovery: issuer matches, revocation endpoint advertised | PASS |
| `packlab-server` client_credentials with explicit ERP scopes (aud povu-erp-api, azp packlab-server) | PASS |
| feed (634 events), snapshot, `erp_sync` first run, then incremental run with no new snapshot | PASS |
| Service load solve (PackingSolver through the ERP) | PASS, feasible, 1 pallet |
| Artifact upload, then a repeat answered `already_stored` | PASS |
| Packaging release import with a synthetic approver | refused 422 `approver_not_linked` (correct: only an IdP identity linked to an active ERP user may approve; synthetic accounts never approve) |
| Bad token | refused 401 |
| Warehouse page (offscreen Qt): PKCE sign-in with `openid offline_access`, password plus TOTP | PASS. aud [povu-erp-api, packlab-server], amr [pwd, otp], auth_time present, offline refresh token |
| Device registration (fresh amr otp plus auth_time) | PASS (201) |
| Staff load solve from the page with X-Device-Id | PASS, 12 cases on 1 pallet |
| Person token without a device | refused 401 (correct) |
| Token refresh through TokenSource; RFC 7009 revocation at Keycloak; sign-out drops the ERP token | PASS |

Findings fixed on the ERP/IdP side during the run (by the ERP lead):
- Users had no `offline_access`, so PackLab's saved sign-in got `not_allowed`.
- The load optimizer was not wired.
- There was no packaging item in `idp_gate`.

Keycloak returns acr "1" for `acr_values=urn:povu:acr:mfa`. The ERP step-up relies on amr otp plus auth_time instead.

Limits:
- A script played the browser for the synthetic user, generating the TOTP from its test seed. No human sign-in was done.
- The packaging-release import with a real approver needs the owner, the only human linked in the IdP. It stays an owner gate. The m57 gate run (ERP_GATE_E2E_V01.md) proved the import path itself.
- The PL-0514 server publisher was not run against this gate.
- PL tasks stay [ ].
