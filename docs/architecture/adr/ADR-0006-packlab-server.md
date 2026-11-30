# ADR-0006: PackLab Server (company-hosted packaging library service)

Status: ACCEPTED for implementation (PL-0502..PL-0506), 2026-11-30, under the owner mandate
`docs/ecosystem/POVU_CLAUDE_EXECUTION_HANDOFF.md`.

## Context

PackLab must gain a centrally hosted packaging project/library store with real multi-user and
multi-workstation collaboration that keeps working when every desktop is off. ERP is the
enterprise hub and owns identity, commercial master data and approvals; PackLab owns packaging
engineering geometry and its revisions. Production must install, run, update and recover with
GitHub blocked, on a factory LAN server with one write authority.

## Decision

- New Qt-free package `packlab_server` (`server/src`). Engineering operations (for example
  carton design) call the existing `packlab_core` engines as they are exposed; the first slice
  stores and serves revisions only. It is never part of the Studio capture receiver and never exposes it.
- Python standard library only: `http.server.ThreadingHTTPServer` JSON API behind the company
  reverse proxy that terminates TLS; `sqlite3` in WAL mode for metadata; a content-addressed
  file object store (`objects/aa/bb/<sha256>`). No new dependency, nothing to download at run
  time, no licence review needed. Upgrade paths: PostgreSQL behind the same store interface
  and an S3-compatible object adapter (PL-0503) when the deployment needs them.
- The server process is the single writer. Every write is a command with an `Idempotency-Key`;
  edits carry `expected_version` and are refused with 409 on mismatch. Released revisions are
  immutable. Every committed change appends to an ordered change feed in the same transaction;
  clients read it by cursor (the desktop sync agent, PL-0505, and later ERP).
- Bearer tokens with server-side role checks. Department roles: design, production, qc,
  warehouse, admin. Token secrets are stored only as SHA-256 hashes. PL-0506 replaces the
  static token file with OIDC validation against the corporate identity provider; the
  permission checks stay the same.
- A release records the geometry's metric status. Release is an engineering revision, not an
  approved specification: approval stays with ERP (PL-0510), and estimated or unverified
  geometry never becomes an approved specification.

## Consequences

- Runs anywhere Python 3.12 runs, including an air-gapped LAN server or a container.
- SQLite limits write concurrency to one writer; acceptable for a packaging department,
  revisit with PostgreSQL if measured load requires it.
- TLS, backups of the data directory and OS service setup are deployment concerns (PL-0516).
