# CLAUDE_PEER_REVIEW PL-0507 ERP contract 1.7.0 pin, V01

Reviewer: independent Claude peer reviewer (did not author the change). Date 2026-12-16.
Scope: worktree `povu-mandate-f058dc`, branch `erp-contract-1.7.0`, HEAD 0a08150a on origin/main 6bd89da9
(`git diff 6bd89da9..HEAD`). ERP source checked read-only at `fmcg-erp-system` 4ce46fc7
(4ce46fc70a7c3bb916b3f37c26f5cbe876b91bb5); nothing in the ERP checkout was edited or checked out.

## Verdict: PASS_WITH_FOLLOWUPS

The pin is correct and reproducible, the code changes are additive, and no 1.7.0 change breaks a PackLab
command. Accuracy follow-ups: the docstrings, the pin doc and one test describe a refusal path
(`packaging_spec_not_approved` / `unit_mismatch` reaching PackLab for `bom.propose_draft`) that ERP
4ce46fc7 does not produce. The GLB check also differs from ERP's `glbCheck` in a few edge cases. None of
these affects shipped behaviour today: PackLab has no production caller of `propose_bom`, and PackLab's own GLB
writers pass both checks.

## Verified by this reviewer

- Vendored tree: `git archive 4ce46fc7 contracts/RELEASE.json contracts/v1` extracted to
  `.claude/scratch/rv17_erp`, then `diff -r` against `contracts/erp/povu-ecosystem-1.7.0`: IDENTICAL. Git
  blob ids of all 44 files also match (`git ls-tree` of both sides), so CRLF conversion cannot hide a
  difference. `release.py` is not vendored, as documented. No 1.6.0 tree is left at HEAD. Scratch deleted.
- Hash: `erp_contract.release_hash(<extracted>/contracts/v1)` =
  `0f1767cf537d54a2148a60c2fda57f32c2aa3f19127c914cfffeb6ce91fedfef`. This equals RELEASE.json `content_sha256` and
  `CONTRACT_CONTENT_SHA256`. The algorithm matches ERP `contracts/release.py` at 4ce46fc7 (sorted relative
  paths, CRLF->LF, `<rel>\n<sha>\n`). `verify_vendored_contract` passes. Note: `release_hash(root)` over the
  whole root (including RELEASE.json) gives a different value. That is expected, because the release hash covers
  `v1/` only.
- Schema diff 1.6.0 -> 1.7.0 (`$defs` walk): no def removed; added coa_result, erp_quantity,
  formula_release_decision, pilot_batch_result, pilot_measurement, product_release_spec,
  stability_study_result_payload. The changed defs are additive and optional: artifact gains `language` and
  `revision_date`; command `type` enum gains `formula_release.stability_result`; entity enum gains 4
  values; error code enum gains `unit_mismatch`; formula_release gains `approved_claim_details` and
  `revoked_claims`; stock_movement_payload gains `reason_code`, `reference` and `to_location_code`. There are no
  new `required` entries, no narrowed enums, and no `expected_version`/sequencing change in `command`.
  `bom_line_proposal.source_ref` is NOT new (present since 1.2.0, `external_id`, 1..200 chars). 1.7.0
  only adds ERP-side semantics to it (M60 INT-125).
- Tests (command from the brief, basetemp deleted afterwards): 258 passed in 34.5 s.
- Stale-reference grep: `CONTRACT_VERSION`, the root name and the tests are updated. Two implementation docs still
  say "now pinned at 1.6.0" (F5).

## ERP 4ce46fc7 behaviour relevant to PackLab (read from source)

- `backend/app/services/ecosystem_commands.py` `_apply` (l.223-227): every `bom.propose_draft` is answered
  `{"status":"pending_approval"}` at submit. No spec or unit check runs at submit.
- `backend/app/api/v1/endpoints/ecosystem_proposals.py` decide (l.140-215): on approve, it calls
  `ecosystem_bom.create_draft`. That function raises `HTTPException(422, {"code": "packaging_spec_not_approved" | "unit_mismatch", "message"})`
  to the approving staff member's request, before `cmd.decision`/`cmd.result` are written ("or the approval
  fails"). The stored command_result stays `pending_approval`. PackLab's replay of the idempotency
  key can therefore only ever see `pending_approval`, `applied` (+ `entity: bom`, `record_id`), or `rejected` with
  code `forbidden` (a reviewer rejection) / `version_conflict` (stale).
- `packaging_spec_not_approved` is not in the contract `error.code` enum (0 occurrences in the 1.7.0
  schema), so ERP could not put it in a `command_result` without failing its own `validate("command_result")`.
- `ecosystem_bom._packaging_spec_link` (l.24-44): it only runs when `bom_kind == "packaging"` and the material is
  PACKAGING. With `source_ref`, the matching `PackagingSpec.source_revision_id` (=
  `packaging_spec_release.source.revision_id`, `packaging_import.py` l.54, String(200)) must be APPROVED.
  Without it, ERP uses the latest APPROVED spec. An item with specs but none approved is refused. An item with
  no PackLab spec stays unlinked. For material lines, ERP does not refuse `source_ref`; it is only copied into
  the line notes (l.93).
- `frontend/src/lib/artifact_view.ts` `glbCheck` (M60 INT-127) is the GLB viewer gate. It runs in the browser on
  view, not on upload; the file is still stored and downloadable (`docs/PACKLAB_ARTIFACT_UPLOAD.md` l.33-36).

## Findings

### F1 (Medium, docs/test accuracy): `packaging_spec_not_approved` / `unit_mismatch` never reach PackLab for a BOM proposal
- `core/src/packlab_core/erp_client.py:396-399` (`propose_bom` docstring: "refused then with
  `packaging_spec_not_approved` ... `unit_mismatch`").
- `core/src/packlab_core/erp_contract.py:424` ("otherwise the approval is refused with ...").
- `docs/ecosystem/PL-0507_ERP_CONTRACT_V1_PIN_AND_CONFLICTS.md:20-25` ("a refusal keeps its code
  (`ErpCommandRejected` / `ErpRequestError`)"; "`unit_mismatch` ... reaches the caller by code").
- `TASKS.md:1100` ("`packaging_spec_not_approved` / `unit_mismatch` refusals keep their code").
- `tests/core/test_erp_contract_1_7.py:105-121` (`test_refusals_keep_their_code`).

Failure scenario: a future PackLab caller (Studio/Server) proposes a packaging BOM naming a spec revision
that ERP has imported but not yet approved. ERP answers `pending_approval`. At decision time the approver
gets a 422 in the ERP UI, and the proposal stays `pending_approval` indefinitely. A replay returns
`pending_approval` again; it does not return `packaging_spec_not_approved`. Code written to the docstring waits for a refusal that never
arrives. The test feeds a fake 200 `rejected` result with that code. ERP cannot emit that shape (the code is not in the
contract enum). It also feeds a 422 `{"detail": {"code": ...}}` body, which is the decide endpoint's FastAPI shape, not the
`/sync/commands` envelope (`{"error","code","detail","retryable","correlation_id"}` at top level). The test
only proves that the generic `command_refusal`/`_error` parsing preserves any code string. That is tautological
for the claimed 1.7.0 behaviour.
Required fix: reword the docstrings, pin doc and TASKS note. ERP checks the spec and unit only when a person
approves; a failure is shown to the approver and the proposal stays `pending_approval` (PackLab sees it as
not decided). The only refusals PackLab can receive are `forbidden` (reviewer rejection) or `version_conflict`. Rename or retarget
the test: keep generic code preservation if wanted, but add an assertion that a `pending_approval` replay is
returned unchanged, and do not label it as an ERP 1.7.0 refusal path. Optionally record it as an ERP gap
for the ERP lead: PackLab has no way to learn why an approval failed.

### F2 (Low): `glb_view_problems` diverges from ERP `glbCheck` in four places
`core/src/packlab_core/erp_client.py:646-672` vs ERP `frontend/src/lib/artifact_view.ts:22-33`. Each was reproduced
with synthetic GLBs:
1. data: URIs. ERP allows `uri` starting with `data:`; PackLab flags any `uri` key (l.669). A self-contained GLB
   with a base64 data-URI buffer is refused by PackLab (`external_buffer`) although ERP would show it
   (false positive).
2. Total length. ERP requires header length == file size (`getUint32(8) !== byteLength` -> not_glb); PackLab
   never checks it. A GLB with trailing bytes or a wrong length passes PackLab, and ERP then refuses to show it (false
   negative).
3. JSON chunk cap. ERP refuses a JSON chunk > 4,000,000 bytes; PackLab allows up to 64 MiB (l.655), which is a false negative.
4. A UTF-8 BOM in the JSON chunk. Python `decode("utf-8")` keeps the BOM and `json.loads` fails, so PackLab reports `not_a_glb`.
   The browser's `TextDecoder` strips the BOM, so ERP shows the file (false positive; edge case).
The comment at l.635 says "(contract 1.7.0 note)". The 1.7.0 contract has no GLB note; the source is ERP
INT-127 (`artifact_view.ts`, `docs/PACKLAB_ARTIFACT_UPLOAD.md`). Cite that instead.
Fix: mirror `glbCheck` exactly (allow `data:` URIs, check total length, 4,000,000-byte cap, `utf-8-sig`).
Add one test per case.

### F3 (Low): a malformed GLB JSON crashes `glb_view_problems` with TypeError, which escapes the publisher's error handling
`erp_client.py:665` `set(document.get("extensionsUsed") or ())` raises TypeError for `[{}]` or `5`. `l.668`
`for item in document.get(kind) or ()` raises TypeError for `"buffers": 5`. All three were reproduced. `server/src/packlab_server/erp_publisher.py:101`
catches only `ErpContractError, StoreError, OSError`, so the TypeError aborts the rest of `run_once`. The
loop logs it, the entry keeps its lease and is retried after every lease expiry, and each retry aborts that
pass again. It is never marked `failed`. PackLab's own writers cannot produce this, so the severity is low.
Fix: type-check `extensionsUsed`/`extensionsRequired`/`buffers`/`images` as lists of str/dict and return
`not_a_glb` otherwise.

### F4 (Low, design note): a not-viewable GLB now fails the whole packaging release delivery
`erp_client.py:283-286` raises `ErpContractError("glb_not_viewable_in_erp")`. Through the publisher, this marks the
release `failed` (`erp_publisher.py:101-102`), although ERP 4ce46fc7 would accept, store and offer the
file for download. Only its viewer declines. This is stricter than ERP and changes previous behaviour (such a
release used to be delivered). It is acceptable because all PackLab writers are plain:
`cad_mesh_export._encode_glb` (no extensions, no uri, correct total length), `closure_thread_export` (same
encoder), and `blender_glb_export` (`export_draco_mesh_compression_enable=False`; `validate_glb_bytes` already
refuses any `uri` and checks the total length). Record it as a deliberate policy in the pin doc. Add a publisher-level
test with a GLB artifact; none exists (`tests/server/test_department_profiles.py` uses SVG only).
`test_packlab_glb_exports_are_plain` covers only `export_design_model_obj_glb`, not the closure thread or
Blender outputs.

### F5 (Low, docs): stale "current pin 1.6.0" statements
- `docs/implementation/PL-0518_GS1_PLACEMENT.md:9` ("now pinned at 1.6.0, `contracts/erp/povu-ecosystem-1.6.0/`").
- `docs/implementation/PL-0520_0521_ERP_QC_AND_REVISION_EVIDENCE.md:10-11` ("The current pin is 1.6.0").
The 1.6.0 pin updated both of these docs; this pin did not. The path in PL-0518 no longer exists at HEAD.

### F6 (Info): `source_ref` value format is not tied to the publisher
`erp_contract.packaging_bom_proposal` accepts any 1..200-char string. ERP matches it against
`source.revision_id`, which PackLab's publisher writes as `f"{item_id}:{revision}"`
(`erp_publisher.py:123`). The test uses `packaging-asset:<sha>`, which is valid as SYNTHETIC data. When a real caller is
built, derive `source_ref` from the same function as the publisher, so that a mismatch does not cause a
`packaging_spec_not_approved` at approval. Refusing `source_ref` on material lines
(`erp_contract.py:437-438`) is stricter than ERP, which ignores it for linking and copies it to notes. This is
correct intent, because ERP never links a material to a spec.

### F7 (Info): test edits in `test_erp_resumable_upload.py`
Switching `.glb`/`model/gltf-binary` to `.stl`/`model/stl` is a legitimate fix: the fixture bytes are not a GLB,
and the new pre-upload gate would refuse them. Resumable-path behaviour is unchanged. No test now sends a real
GLB through the resumable path; the gate runs before the size branch, so this is not a gap.

## Correct as claimed
- Pin values, `CONTRACT_SOURCE` and RELEASE.json `previous` (1.6.0 2ce2e06b 45ffcb34... asserted in
  `tests/core/test_gs1_placement.py:425-431`).
- `packaging_bom_proposal`: 5-tuple handling, `source_ref` emitted only on packaging lines, 200-char cap
  equal to `external_id` and the ERP column String(200), and payload validated against `bom_propose_draft_payload`.
- The `propose_bom` command-type guard (`_typed`).
- The GLB extension list equals ERP's `COMPRESSED` list exactly; `extensionsUsed` + `extensionsRequired`
  is the same union.
- No 1.7.0 change requires a PackLab wire change. PackLab sends no stock commands (the new raw-material approval rules
  do not apply). `cursor_expired` after a restore (ERP feed epoch, `ecosystem_feed.py:15-18, 184-185`) is handled by
  the existing snapshot path.
- PL-0507 correctly stays open (authentication gate E3).

## Limits
Fixtures, fake transports and ERP source reading only. No live ERP was run and the ERP frontend was not executed. The
ERP-side behaviour above comes from reading 4ce46fc7 source.
