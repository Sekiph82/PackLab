# CLAUDE_PEER_REVIEW PL-0503 multipart upload V01

- Reviewer: Claude Code independent reviewer subagent (read-only; did not write the code)
- Subject: commit e88e5bd9 on feat/pl-0503-s3-multipart (`git show e88e5bd9`)
- Verdict: **CHANGES_REQUIRED** (one MEDIUM; the rest LOW)

## Evidence run
- `pytest tests/server -q` (PYTHONPATH core/src;server/src;...; basetemp .claude/scratch/rv503): **114 passed**.
- Mutation checks on a scratch copy of object_store.py, run against tests/server/test_object_store.py
  (with pytest `-o pythonpath` aimed at the copy; a sanity mutant confirmed the copy was the one loaded):
  - removing the abort DELETE: 2 failed (caught)
  - removing the `<Error>`-in-200 check: 1 failed (caught)
  - removing the second `handle.seek(offset)`: 1 failed (caught)
  - swapping the query order to `uploadId=..&partNumber=..`: 1 failed, but only because of the request-prefix assertion, not the signature check
  - not encoding uploadId: **survives**
  - not XML-escaping the ETag: survives (harmless; ETags carry no `&<>`)
  - removing the `size > max_object_bytes` 413 guard in `put_file`: **survives**
- Probe: file whose bytes do not hash to `sha`, `put_file(SHA, file)`: single PUT refused (bucket 400);
  multipart (single_put_limit=1000, part_size=2048) **stored the wrong bytes under OBJECT_KEY**.
- Scratch folder deleted afterwards; worktree left clean. No network used.

## Findings

### MEDIUM M1: multipart drops the whole-object digest check at upload
`server/src/packlab_server/object_store.py:229-284`. The single PUT signs the payload with `sha`,
so the bucket refuses bytes that do not match (module docstring promise, line 8). Multipart only
signs each part with its own hash, so nothing checks that the local file still hashes to `sha`
before CompleteMultipartUpload. A bit-rotted/truncated local object (or a concurrent rewrite) is
committed under its content address; afterwards `exists()` (line 214) short-circuits every
re-upload, so the bad copy is permanent and only discovered at `fetch_to` when the local copy is
already lost (exactly the disaster-recovery case the mirror exists for). Reproduced above.
Fix (cheap): feed every block of the existing hashing pass (line 241-243) into a whole-file
`hashlib.sha256()` as well, and raise (which aborts) before the completion POST if it is not `sha`.
Add a test for it.

### LOW L1: mock bucket verifies signatures over the query exactly as sent
`tests/server/test_object_store.py:108-109` uses the raw received query as the canonical query,
so a non-sorted or non-encoded query still verifies; the uploadId-encoding mutant survives
although the mock id `up+0/x=` was chosen to need encoding. Canonicalise in the mock (parse,
URI-encode per AWS, sort, `k=` for empty values) so the signature check is independent.
The client code itself is correct: `partNumber` < `uploadId` sorts right, `uploads=` matches AWS's
canonical form, and `quote(.., safe="-_.~")` is AWS URI encoding.

### LOW L2: put_file's own 413 guard is untested
`object_store.py:220`; only the LibraryStore cap (store.py:230) is tested.

### LOW L3: part size not validated; comment inaccurate
`object_store.py:39,147`: 10 000 x 512 MiB = 5000 GiB (about 4.88 TiB), not 5 TiB (no practical
effect: MAX_UPLOAD_BYTES is 8 GiB). `part_size` is not checked against S3's 5 MiB minimum
(all but last part) / 5 GiB maximum; a misconfiguration fails only at completion (EntityTooSmall).
Acceptable as test-only knobs, but a range check or note would be safer.

### LOW L4: no abort when the initiate answer is unusable
`object_store.py:230-235`: if the start succeeds but the XML lacks UploadId, nothing is aborted
(no id). The ops doc's lifecycle rule covers it; informational.

## Checked and fine
- Content-Length signed and sent for POST (0 for `?uploads=`, body length for completion);
  payload hash of the completion body is its SHA-256; DELETE/GET/HEAD unchanged.
- ETags taken verbatim (quotes kept) and escaped; parts numbered 1..N in order.
- 200-with-`<Error>` completion caught; non-200 parts and missing ETag raise.
- Abort on `BaseException` (incl. KeyboardInterrupt), abort errors swallowed, original re-raised.
- Two-pass hashing re-seeks to the part offset before sending (mutant caught).
- No secret/credential in any error message.
- Single-PUT path: unchanged apart from the new size guard; regression test confirms a file at
  the limit still goes up as one PUT without a query.

## R1 (commit 57183e91): **PASS**

### Evidence run
- `pytest tests/server -q`: first full run 1 failed / 115 passed. The failure was
  `tests/server/test_server_sync.py:49` (sync agent's warehouse-403 report), which does not touch
  object_store. It passed in 3 isolated reruns and in a second full run: **116 passed**. Recorded as
  a flaky test unrelated to this change. (A run with basetemp in a missing subfolder gave setup
  errors from the environment only.)
- Mutation checks on a scratch copy (a sanity mutant confirmed the copy was the one loaded):
  - no uploadId encoding: 4 failed (now caught; was surviving in V01)
  - query order swapped: 2 failed
  - whole-file digest check disabled: 1 failed
  - put_file 413 guard disabled: 1 failed (was surviving in V01)
- Scratch deleted afterwards; no network.

### Disposition
- M1 fixed: object_store.py now hashes the whole file in the same pass as the part hashes and
  raises 400 before CompleteMultipartUpload, so the abort runs. Every part sent is checked by the
  bucket against its first-pass hash, so the whole-file hash covers exactly the bytes uploaded.
  New test checks the 400, that nothing is stored or left open, and that an abort was sent.
- L1 fixed: the mock rebuilds the canonical query itself (decode, strict re-encode, sort;
  `uploads=` stays `uploads=`).
- L2 fixed: test checks the 413 comes before any non-HEAD request.
- L3 handled in the docs: the comment and docs now say about 4.9 TiB and give the 5 MiB to 5 GiB part range, but
  part size is still not enforced (acceptable: the defaults are within range and part_size is a test knob).
- L4 accepted: left to the bucket lifecycle rule, which the ops doc already requires.
- No new findings.
