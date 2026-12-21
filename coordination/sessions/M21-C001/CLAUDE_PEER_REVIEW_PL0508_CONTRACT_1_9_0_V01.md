# CLAUDE_PEER_REVIEW PL-0508 ERP contract 1.9.0 pin (snapshot complete + ack with cursor), V01

Reviewer: independent Claude Code source reviewer (did not write this change). Date 2026-12-21.
Scope: branch `pl-0508-contract-1-9-0`, HEAD c0651729 on main eb64c160 (one commit),
`git diff main..pl-0508-contract-1-9-0` (pure fixture renames under `contracts/erp` skipped).
ERP read only: `fmcg-erp-system` at 239b4985 (no checkout, edit, commit
or DB run).

## Verdict: PASS_WITH_FINDINGS

No blocking defect. The ack never claims a sequence that is not durably saved, the cursor sent
always encodes the sequence sent, the request bodies match ERP's models, and the best-effort
handling is right for ERP's real behaviour. One wording/test-fidelity error about how an ERP
before 1.9.0 answers (F1). The other findings are test depth and Info.

## What was verified (own checks)

1. Vendored tree: `git archive 239b4985 contracts/RELEASE.json contracts/v1` extracted into the
   session scratchpad, `diff -r` against `contracts/erp/povu-ecosystem-1.9.0/`: IDENTICAL
   (scratch removed). Only `povu-ecosystem-1.9.0` is left under `contracts/erp/`.
   `git diff ecb447ad 239b4985 -- contracts` is only RELEASE.json (+6, the 1.8.0 `previous`
   entry), as the docs say. The `previous` 1.8.0 entry (846fba0c, b730ae4c...) matches the old pin.
   `test_pinned_contract_is_1_9_0_with_product_barcode` recomputes the hash (passes).
2. Question 1, ack vs durable save (`core/src/packlab_core/erp_sync.py:118-181`):
   - `ack_feed` runs only after `if unsaved: save_projection(...)` (l.165-166) and inside
     `_single_writer`. When `unsaved == 0` the last mutation was already followed by a save (the
     snapshot save l.141 or the every-20-pages save l.160-162). Any exception before the end
     (snapshot budget, unexpected HTTP error, save failure) skips the ack.
   - The two paths that change the projection without a save (`FeedGap` after a partial apply,
     l.155-157; 410/422 on `feed_page`, l.146-150) set `projection.cursor = None`. If the loop
     then ends on `MAX_PAGES_PER_SYNC`, the guard `if projection.cursor` (l.168) skips the ack.
   - Pairing: `FeedProjection.apply_page` (`erp_contract.py:743-759`) sets `last_sequence` to the
     last applied event and `cursor = next_cursor`. ERP `feed_page`
     (`backend/app/services/ecosystem_feed.py:302-318`) encodes `next_cursor` with the last row's
     sequence (or `after` for an empty page). `load_snapshot` sets `last_sequence = as_of_sequence`
     and `cursor = resume_cursor`, which ERP encodes at `as_of_sequence` (l.344). In every
     reachable state the cursor's sequence equals `last_sequence`. So ERP `ack`'s checks
     (l.123-131: same epoch, `sequence <= cursor sequence`, `<= head`, `<= handed`) pass. The
     cursor is ERP's own string, `v2:<company>:<12-hex epoch>:<seq>` base64, about 96 chars,
     under `maxLength 200`.
   - Handed: every pass reads at least one feed page before it acks (a snapshot is always
     followed by `feed_page`). ERP's `/feed` route sets `last_feed_sequence =
     greatest(..., cursor of next_cursor)` (`endpoints/ecosystem_sync.py:70-72`), so the
     `sequence > handed` refusal cannot hit even if `complete_snapshot` failed.
3. Question 2, 410 handling:
   - `complete_snapshot` 410 because an epoch bump closed the snapshot (`bump_epoch` sets
     `expires_at = now()`, l.107): the saved `resume_cursor` belongs to the old epoch, so the
     same pass's `feed_page` gets 410, clears the cursor and takes the second snapshot (budget 2).
     If the pass dies in between, the next pass does the same. It recovers by itself.
   - `complete_snapshot` 410 from TTL expiry only (same epoch): every snapshot page was served
     before expiry (`snapshot_page` refuses after it), so the projection is complete and
     consistent at `as_of`. The following feed read hands `as_of` (item 2), and the ack succeeds.
     ERP does not keep reporting PackLab as never handed. Forcing a new snapshot here would only
     waste a full reload. Best effort is correct.
   - `ack_feed` 410 (epoch bumped between read and ack): recorded. The next pass's feed read
     410s and re-snapshots. Correct.
   - 404 unknown snapshot: recorded. That cannot happen for an id ERP just issued.
4. Question 3, swallowing: `_confirm` catches `ErpContractError`, which covers
   `ErpRequestError` (every non-2xx after the one 401 retry, `unreachable` for
   URLError/Timeout/OSError), `TokenRequestError`, and client-side config refusals
   (`erp_url_host_not_trusted`). It does not catch `TypeError`/`KeyError`/`AttributeError`, so
   programming errors still surface. An auth or scope failure is not hidden in practice:
   `/feed/ack` and `/complete` need the same `feed.read` scope and token as the feed read that
   ran earlier in the same pass, and that read would already have raised. It is still recorded in
   `confirm_errors`.
5. Question 4, bodies: ERP `AckIn` (`endpoints/ecosystem_sync.py:77-79`) is `sequence: int ge 0`
   and `cursor: Optional[str] max_length 200`. Pydantic's default ignores extra fields, but
   PackLab sends exactly `{"sequence", "cursor"}`, which matches `$defs/feed_ack_request`
   (`additionalProperties: false`). The `/complete` route has no body parameter. PackLab sends
   `{}` as JSON, which FastAPI ignores. The contract says "empty body", and both are accepted.
   `snapshot_id` is URL-quoted. ERP parses it as a UUID path parameter.
6. Question 5, protocol and fakes: the new methods are optional and found with `getattr`.
   `FeedSource` is unchanged. `tests/core/test_erp_sync.py` `FakeErp` has neither method, so
   `_confirm` returns 0 and the earlier behaviour is kept. mypy on `erp_sync.py` and
   `erp_client.py`: no issues. `ruff check` on the touched files: clean.
   `ruff format --check` flags only `erp_contract.py`, and only because the working copy has CRLF
   (`git ls-files --eol`: `i/lf w/crlf`). The committed bytes are LF, so this is not a defect.
   mypy on the test files reports one `unused-ignore` at `tests/core/test_erp_client.py:541`. That
   line is unchanged from main (it only moved), so it is not part of this change.
7. Tests (own run): `pytest -q -p no:cacheprovider tests/core/test_erp_client.py
   tests/core/test_erp_sync.py tests/core/test_gs1_placement.py`: **111 passed** in 13.99 s.

## Findings

- **F1 Low (accuracy and test fidelity): "an ERP before 1.9.0 answers 404" is wrong for both
  calls.**
  At ERP 846fba0c (1.8.0), `POST /api/v1/sync/feed/ack` already exists (since 1.7.0, M60
  INT-023) with `AckIn{sequence}` only. Pydantic ignores the extra `cursor`, so a 1.7/1.8 ERP
  answers **200** and records a sequence-only ack, without epoch protection. `POST
  /sync/snapshots/{id}/complete` on 1.8.0 path-matches the GET route
  `/snapshots/{snapshot_id}/{entity}`, so Starlette most likely answers **405**, not 404. Either
  way it is recorded with code `http_error`. The behaviour is fine (best effort holds), but the
  claim and the mock are not ERP's real wire. Against a 1.8 ERP, `report.acked` is set and
  `confirm_errors` has 1 entry, not 2 as the test asserts.
  Locations: `core/src/packlab_core/erp_sync.py:11` ("an older ERP lacks them") and `:185-186`;
  `docs/ecosystem/PL-0507_ERP_CONTRACT_V1_PIN_AND_CONFLICTS.md:22-25`; `TASKS.md:1102`
  ("an ERP before 1.9.0 answers 404"); mock `tests/core/test_erp_client.py:181-200` and the
  assertion at `:477-483`.
  Suggest: "an ERP before 1.9.0 accepts the ack without checking the cursor and refuses
  `/complete` (405/404); both are recorded, not raised". Make the mock's pre-1.9 mode accept the
  ack (200) and answer 405 on complete.
- **F2 Low (test depth).** The mock ack (`test_erp_client.py:192-200`) accepts anything. It does
  not enforce ERP's rules: 422 without a cursor once the account is strict, 422 for
  `sequence > cursor sequence` or `> handed`, 410 for another epoch. Its cursors (`c.N`) are not
  ERP's base64 `v1/v2` format. So the tests show that a cursor is sent, but not that ERP would
  accept the pair. I checked that by reading the source (item 2). Not covered:
  `complete_snapshot` 410 or `ack_feed` 410/422; "no ack when the pass raises before the final
  save"; "no ack when the pass ends with the cursor cleared (FeedGap at MAX_PAGES)". Suggest a
  fake in `tests/core/test_erp_sync.py` with `complete_snapshot`/`ack_feed` that records call
  order relative to `save_projection`, enforces `sequence == decoded cursor`, and covers the
  410 cases.
- **F3 Info.** `SyncReport.acked` (`erp_sync.py:55`, `:169-170`) is the sequence PackLab *sent*.
  ERP answers `acked_sequence = greatest(previous, sent)` (`ecosystem_feed.py:134-139`). These
  differ only if PackLab's projection file was restored from an older backup. The comment "the
  sequence ERP accepted as applied" is slightly off. Either use the answer's `acked_sequence`
  or reword the comment.
- **F4 Info (ERP-side note, not a PackLab defect).** For a strict account, ERP's "the manifest
  alone hands nothing" holds only until the client's first feed read. Reading `/feed` from
  `resume_cursor` sets `last_feed_sequence` to `as_of` (`endpoints/ecosystem_sync.py:70-72`)
  whether or not `/complete` was called. For PackLab this makes best effort safe (item 3). For
  the ERP owner: `/complete` is in practice mostly the strictness switch. A client that never
  reads the feed after a half-loaded snapshot is still never handed, which is the INT-N010 aim.
  Optional PackLab tweak: on a `complete_snapshot` 410, clear `projection.cursor` at once. That
  saves the one `feed_page` round trip that would 410 anyway after an epoch bump. It is not
  needed for correctness.
- **F5 Info.** `confirm_errors` is not shown anywhere yet: `sync()` has no production caller
  (`PL-0517_CAPABILITY_RECONCILIATION.csv` row 2: "not run by server"). When the server starts
  running `sync`, surface `confirm_errors` (and `acked`). A persistent 401/403/422 on the ack
  would otherwise show only as lag on ERP's sync-health side.
- **F6 Info.** The `complete_snapshot`/`ack_feed` answers are only checked to be dicts. They are
  not checked against `$defs/snapshot_complete_result`, and the returned `snapshot_id` is not
  compared with the one sent. This matches the existing `feed_page`/`create_snapshot` style and
  nothing reads the answers, so it is harmless.

## Docs/TASKS vs code

Accurate apart from the "404" wording (F1). The pin table (version, sha, 239b4985 vs ecb447ad),
the description of when `complete_snapshot` and `ack_feed` run, "best effort", "Before 1.9.0
PackLab never acknowledged" (true: main has no `ack_feed`), the strictness description, and
"tests against the in-process HTTP mock and fixtures only" all match the code and ERP 239b4985.
PL-0518 and PL-0520/0521 now name 1.9.0 / 239b4985.

## Limits

No live ERP (gate E3). ERP behaviour is taken from source at 239b4985 and 846fba0c, and ERP's DB
tests were not run. The 405 for `/complete` on a 1.8 ERP is inferred from Starlette's route
matching, not observed. No CI run was inspected for this branch.
