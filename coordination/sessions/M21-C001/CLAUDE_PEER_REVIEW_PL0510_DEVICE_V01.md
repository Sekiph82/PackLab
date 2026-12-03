# CLAUDE_PEER_REVIEW PL-0510 X-Device-Id (PR #103) V01

Reviewer: Claude Code independent reviewer subagent (not the builder or the tester; this is not CHATGPT_AUDIT or CODEX_PEER_REVIEW).
Range: origin/main...origin/feat/pl-0510-device-id = 1 commit cdf88610. 2 files changed, +34 lines.
ERP reference (read-only): fmcg-erp-system origin/main eeafbd73. Contract section 7a, and backend/app/services/ecosystem_identity.py resolve(), lines 180-205.

## Verdict: PASS (2 LOW, 1 INFO; none blocks the merge)

## Evidence
- Tests run in a temp worktree at cdf88610 (.claude/worktrees/rev-pl0510-tmp, since removed): `pytest tests/core/test_erp_client.py tests/core/test_erp_sync.py tests/core/test_load_plan.py` gave 39 passed in 9.75s.
- Validation probes against `_is_uuid` (core/src/packlab_core/erp_client.py:295-299):
  - Accepted: uppercase canonical, nil UUID.
  - Rejected: `{...}` braces, the 32-character hyphen-free form, `urn:uuid:`, a leading space, and the empty string.

## Checks
1. **Validation and normalisation** (erp_client.py:174-177, 295-299). The value must be the canonical 8-4-4-4-12 hex form. Case is not significant. The stored value is lowercased.
   - ERP origin/main ecosystem_identity.py:194-196 parses the header with `uuid.UUID(raw_device)`, which accepts either case. Then `db.get(IdentityDevice, device_id)` compares UUID values, not strings.
   - So lowercasing is harmless and matches ERP's canonical output form. ACCEPTABLE.
   - PackLab is stricter than ERP: it refuses braces, urn and hyphen-free forms. That is fine because the ERP returns canonical ids.
2. **Which calls get the header** (erp_client.py:278-281). The header is added under the same `_origin(url) == _origin(self.base_url)` gate as X-Client-Version. Covered calls:
   - releases, upload-requests (grant), feed, snapshots, load-plans.
   - A PUT to a foreign signed upload host gets no header.
   - Service-account clients (`device_id=None`, the default) send no header.
   CORRECT.
3. **Other changes.** None. The diff only adds `import uuid`, the keyword-only parameter (default None, so existing callers are unchanged), the validation, the two header lines and `_is_uuid`. The test adds `device_ids` recording to the mock plus one test. No production caller passes device_id yet: this is library-only.
4. **Tests.** test_erp_client.py:455-468 shows three things:
   - uppercase input reaches the server lowercased;
   - a service client sends no header;
   - a malformed id raises `erp_device_id_must_be_a_uuid`.
   The assertions are not tautological: they read what the mock HTTP server actually received.

## Findings
- **LOW-1 (test gap).** test_erp_client.py:245-247: the mock `do_PUT` records only `Authorization`, not `X-Device-Id`. No test uses a device_id client together with a foreign upload origin.
  - Removing the origin gate around X-Device-Id would still pass every test.
  - The behaviour is correct today only because it shares the X-Client-Version gate. Even so, X-Client-Version is not checked on the foreign PUT either: line 370 checks `client_versions[-1]`, which is the grant call.
  - Suggest: record `X-Device-Id` (and `X-Client-Version`) in `do_PUT`, and assert None for the foreign-origin upload in a device-id client test.
- **LOW-2 (comment/claim precision).** erp_client.py:278: the comment says "not signed URLs", and the PR text says "never to signed upload URLs".
  - That holds only when the signed URL is on a foreign origin. A signed upload URL on ERP's own origin (test line 320 case) does receive X-Client-Version and X-Device-Id.
  - This is harmless: it is the same server, the device id is not a credential without the Bearer, and the ERP upload route ignores it.
  - The wording should say "not foreign signed upload hosts".
- **INFO.** A non-str device_id (for example an int) raises AttributeError from `uuid.UUID`, not ErpContractError. The type hint says str, so this does not matter.

## Owner's reading: "a person Bearer cannot call POST /identity/devices before it has a registered device"
- **CONFIRMED for ERP origin/main eeafbd73.** In ecosystem_identity.py:192-200, every linked person token goes to the device branch. A missing or invalid X-Device-Id gives 401 "A registered device (X-Device-Id) is required for desktop access". This includes POST /api/v1/identity/devices, whose route uses `get_current_user` (endpoints/ecosystem_identity.py:68-69).
- Today the first device can only be registered through a non-Bearer session, such as the web UI cookie.
- **CAVEAT.** The local ERP working tree has UNCOMMITTED edits (`M backend/app/services/ecosystem_identity.py`, `endpoints/ecosystem_identity.py`, `tests/test_m57_identity_bearer.py`). They add a `device_bootstrap` path: a person Bearer with NO X-Device-Id may call POST /api/v1/identity/devices, guarded by IdP step-up.
  - If that lands, the reading changes.
  - The PackLab client must then omit X-Device-Id on the enrolment call. That already happens with `device_id=None`, because the bootstrap requires the header to be absent.
  - It is not on origin/main and was not reviewed here.

## Not verified
- Real IdP / real ERP behaviour. Everything here was tested against the local mock only.
- The ERP device-registration flow from PackLab (no PackLab code for it exists).
- CI for PR #103 (not inspected by this reviewer).
