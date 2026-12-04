# PL-0514 Department profiles and the server ERP publisher (local part)

Status: local server/core part implemented, tested against the MOCK ERP from
`tests/core/test_erp_client.py` only. Real ERP and real IdP stay external gates (E3/E4).

## Department records (server-enforced)

Design keeps `edit` and `release`. Production and QC each append records to the item's
**current released revision**; nothing is ever edited or deleted.

| Route | Permission (role) | Body |
|---|---|---|
| `POST /v1/items/{id}/production` | `record_production` (production) | `{"revision": N, "record": {"kind", "status", "quantity_pcs"?, "line"?, "note"?}}` |
| `POST /v1/items/{id}/qc` | `record_qc` (qc) | `{"revision": N, "record": {"result", "measurements"?, "sample_size"?, "note"}}` |

- `kind`: production_run, line_setup, note. `status`: planned, running, completed, stopped.
  `quantity_pcs` and `sample_size`: whole numbers 0..1e9. `line` up to 100 characters.
- `result`: pass, fail, hold; a fail or hold needs a `note` (up to 2000 characters).
- `measurements`: up to 50 of `{"name": a-z0-9_, "value": finite number, "unit": ERP contract unit}`.
- Unknown fields are refused (400). Wrong role 403. An item with no release 404. A revision that
  is not the current released one (a draft, a superseded release) 409
  `revision_not_the_released_one`. Every write needs `Idempotency-Key`.
- Each record emits `department_record.added` on the change feed (`id`, `revision`,
  `department`, and `kind`/`status`/`result`); it is a public event, visible to every reader.
  `GET /v1/items/{id}` returns `department_records`.

## ERP publisher (approved data in ERP with Studio closed)

`server/src/packlab_server/erp_publisher.py`. A draft payload may carry `erp_spec`: the
contract `spec_content` (`packlab_core.erp_contract`). On release the server:

1. refuses an `erp_spec` without contract dimensions (422 `erp_spec_invalid`) or one claiming
   `metric_verified` geometry while the revision is not METRIC_VERIFIED (409
   `erp_spec_claims_metric_verified`; METRIC_VERIFIED itself waits for PL-0510 evidence);
2. queues the release in `erp_outbox` in the same transaction, with a fixed `release_id`.

The publisher (in the server process when `PACKLAB_ERP_BASE_URL` is set, or
`python -m packlab_server.erp_publisher --data DIR [--retry-failed]` for one pass) sends due
entries oldest first with the service account (client credentials): it sets `source` to the
server item and revision (`<item_id>:<revision>`) and `supersedes_release_id` to the item's
last delivered release, uploads the revision's artifacts from the server object store, binds
the approval to the content digest and posts `packaging_spec_release`.

- Order per item: a revision is not sent while an earlier revision of the same item is still
  pending (also while it backs off). A `failed` earlier revision does not block; once a later
  revision is delivered, every earlier pending or failed one becomes `superseded` and is never
  sent, also not by `--retry-failed`.
- Retried with backoff (30 s doubling, max 1 h), and the pass stops: network down, any failure
  of the token request (RFC 6749 allows `invalid_client`/`invalid_scope` as 400), ERP's 401
  after a fresh token, and whatever ERP marks retryable (5xx, 429, 408, its `retryable` flag).
- Any other ERP refusal (e.g. 403 or 422 with `retryable: false`) belongs to that release and
  is kept as `failed` with the code; `--retry-failed` queues failed ones again.
- Each entry is claimed with a 600 s lease in one UPDATE before sending, so the server thread
  and the command line never send the same entry at once; a publisher that dies mid-send only
  loses the lease. On shutdown the server waits for the pass in flight before closing the store.
  A send with many slow artifacts can outlast the lease; another publisher may then send the
  same entry once more. ERP is idempotent on `release_id` and on artifact digest, so the only
  cost is a duplicate send.
- An outcome is recorded only on a still-pending entry: one superseded meanwhile stays
  superseded. `--retry-failed` leaves a failed revision failed when a later revision of the item
  is pending (perhaps in flight) or delivered.
- Missing PACKLAB_ERP_TOKEN_URL/CLIENT_ID/CLIENT_SECRET (names only in the error) or an interval
  under 5 s stop the start.
- ERP is idempotent on `release_id`: a retry after a lost answer creates no second release.
- The approver is the person who released, by IdP subject (`idp:<uuid>`), with the optional
  `approver_name` of the release request as display name. A static-token user has no IdP
  identity: refused (`approver_has_no_idp_subject`, gate E3), never invented.
- Settings from the environment only: `PACKLAB_ERP_BASE_URL`, `PACKLAB_ERP_TOKEN_URL`,
  `PACKLAB_ERP_CLIENT_ID`, `PACKLAB_ERP_CLIENT_SECRET`, optional `PACKLAB_ERP_AUDIENCE`
  (empty omits it), `PACKLAB_ERP_UPLOAD_ORIGINS`, `PACKLAB_ERP_INTERVAL_S`. The secret never
  appears in logs, errors or the outbox.

## Not done here (stays open)

- QC results: contract 1.3.0 adds `packaging_spec.qc_result` (PL-0520, see
  `docs/implementation/PL-0520_0521_ERP_QC_AND_REVISION_EVIDENCE.md`); not wired into this publisher.
- Real ERP, real IdP and service-account registration (E3/E4); physical accuracy evidence.
- The Studio pages for production and QC (UI is outside this change).
