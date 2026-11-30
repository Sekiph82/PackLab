# PackLab and POVU Brand Vault audit

Audit date: 2026-11-30. PackLab at `f8cf9ae1`, `POVU-Brand-Vault` at `2e910f6e`. Audit only.

## Finding

PackLab does not use the Brand Vault yet. The intent is written down and three tasks are open, but there is no code.

| Check | Result | Evidence |
|---|---|---|
| Vault consumer code in PackLab | None | No occurrence of "brand vault" or the vault repository name in `core/src` or `apps/windows-studio/src` |
| POVU logo or character files inside PackLab | None found by name search | No tracked file name contains a POVU or character name except the capability list; `assets/calibration` holds the calibration mats and `apps/windows-studio/assets/branding` holds PackLab's own branding |
| Owner directive | Present | `AGENTS.md:1-3` |
| Open tasks | `PL-POVU-VAULT-001`, `-002`, `-003`, and `IMG-V3-01` | `TASKS.md:972,980-982` |
| PackLab's own branding untouched | Yes | The directive forbids replacing `PackLab.ico` and the app logo; this audit changed nothing |

So every item the brief asks to verify inside PackLab (approved logo references, character sheets, versioning, integrity check, artwork provenance, correct use, mockup and label use) has the same answer: **not implemented**.

## State of the vault itself

The vault is ready to be consumed.

- `manifests/approved-release-local.json` has status `APPROVED_RELEASE` and lists 27 assets.
- This audit recomputed SHA-256 and byte size for all 27 files in the clone: **27 match, 0 differ, 0 missing**, and no file under `brand/` is outside the manifest.
- Content: nine character reference sheets (two heroes, seven villains), one Bactro Gang group sheet, one logo (`brand/logos/POVU Logo.png`), one icon archive and 15 extracted icon files.
- `manifests/canonical_assets.json` gives the same hashes for the characters with `verified: true`.
- `docs/CONSUMER_CONTRACT.md` tells consumers to load the release manifest, verify SHA-256 before use, and fail closed when a file is missing or changed. For PackLab it says: place the approved brand on packaging and mockups, keep PackLab's own identity and icon.
- Versioning is by Git commit only. There is no release tag and no version number in the manifest beyond `schema_version`.

The ERP has already consumed the vault: `fmcg-erp-system` `coordination/brand-vault/VAULT_ROLLOUT_2026-11-26.md` records byte-identical copies of the logo and icons with matching hashes. PackLab is the consumer that has not done so.

## Inconsistencies in the vault repository

These do not block PackLab but should be corrected by the vault's owner session.

1. `README.md` says "There are no binary brand files in this repo yet" and "BLOCKED_LOCAL_SOURCE". The binaries are present and verified.
2. `TASKS.md` leaves BV-003 to BV-032 unchecked, including BV-010 (import) and BV-011 (upload), although both manifests say `APPROVED_RELEASE`.
3. `README.md`, `AGENTS.md` and `manifests/canonical_assets.json` publish the owner's local Windows folder path. It is personal information in a public repository, not a credential.

Because of points 1 and 2, this audit does not assume that the set in the vault is the final owner-approved set beyond what the manifest itself declares. The hashes prove the files match the manifest; they do not prove who approved them.

## What PackLab needs (maps to the open tasks)

| Need | Task | Size |
|---|---|---|
| Pin a vault commit; download or accept a local copy of the manifest and files; verify SHA-256; refuse on mismatch; store read-only in the project | PL-POVU-VAULT-001 | Medium |
| Use the verified logo and character cutouts as label artwork and in mockups, recording the vault asset id and hash in the artwork revision | PL-POVU-VAULT-002 | Medium |
| Approval and rollback record; export check; screenshots in the real window | PL-POVU-VAULT-003 | Medium |

PackLab already has the right place to attach this: imported artwork becomes a digest-bound revision (`core/src/packlab_core/label_artwork.py:34`), and a SKU refers to artwork by SHA-256 (`packaging_sku_library.py:35`). Provenance from the vault is one more field on that revision.

Limits that stay in force: character sheets are reference sheets, not print-ready cutouts; print readiness needs real dielines, verified text and barcodes, colour management and a print vendor review, as the consumer contract itself says.

## Not assessed

Image content of the assets (only hashes and sizes were checked), alpha channels, and whether the owner's local folder matches the vault.
