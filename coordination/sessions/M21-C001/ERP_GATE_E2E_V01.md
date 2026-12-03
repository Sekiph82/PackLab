# ERP gate stack end-to-end run — 2026-12-03

PackLab main at the commit recorded with this file was tested against an isolated stack built from the real ERP code by the ERP lead session. The stack had its own Postgres DB `m57_packlab`, Redis db 5 and a stand-in OIDC IdP. The owner's dev ERP DB was not used. Company: POVU Demo Kenya Ltd (gate seed). The client secret was read from a file outside every repo and never printed or committed.

| Check (real HTTP calls) | Result |
|---|---|
| Service account client_credentials token (aud povu-erp-api) | PASS |
| `feed_page` / snapshot / `erp_sync` first run, then incremental run (no second snapshot) | PASS (22 events) |
| Service load solve (`/sync/load-plans/solve`, PackingSolver) | PASS, feasible, 1 pallet |
| Artifact upload grant + PUT, repeat answers `already_stored` | PASS |
| `packaging_spec_release` import 201, same release again 200 (idempotent) | PASS |
| Release with wrong packaging item code | refused 422 `reference_code_mismatch` (correct) |
| Seeded `packaging_item` upsert reaches the local projection through the feed | PASS |
| Bad token | refused 401 (correct) |
| Warehouse page (offscreen Qt), PKCE sign-in with MFA step-up, device registration | PASS (201) |
| Warehouse page staff load solve with X-Device-Id | PASS, 12 cases on 1 pallet |
| Person token without a device | refused 401 `a_registered_device_x_device_id_is_required_for_desktop_access` (correct) |
| Sign out drops the ERP token; device remembered after a restart | PASS |

Limits:
- The IdP is a stand-in. The company IdP choice is still gate E3/E4.
- A script played the person in the browser step (`login_hint=logistics`); no human second factor was used.
- The PL-0514 server publisher (PR #107) was not run against the stack. It uses the same `upload_artifact` and `import_packaging_release` calls verified above.
- QC results are not sent; the contract has no inspection message.
- The stack was torn down after the run.
