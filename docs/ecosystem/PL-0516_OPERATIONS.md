# PL-0516: Operations — backup/restore, update/rollback, GitHub-blocked operation, SBOM, private registry

Status: local, testable parts implemented 2026-12-03. **Public builds stay blocked by the licence
gate** (`tools/packaging/windows_component_license_registry.json`,
`docs/architecture/DEPENDENCY_LICENSE_REGISTER.md`: OpenMVS AGPL-3.0, OCP/OCCT native notices,
OpenCV/FFmpeg). Real installer signing, a signed Windows installer, the company artifact
registry and factory-LAN deployment are **external gates**: none is claimed here. Nothing below
was run against real company infrastructure; all evidence is local temp-directory tests.

| Part | Code | Tests |
|---|---|---|
| Server backup/verify/restore | `server/src/packlab_server/backup.py` | `tests/server/test_backup.py` |
| Studio side-by-side update/rollback | `tools/release/install_update.py` | `tests/tools/test_install_update.py` |
| CycloneDX SBOM from `uv.lock` | `tools/release/sbom.py` | `tests/tools/test_sbom.py` |

All three are stdlib-only (no new dependency) and exit 0 PASS, 1 verification failed,
2 refused precondition.

## 1. PackLab Server backup / restore runbook

A backup is a directory with `library.sqlite3`, the content-addressed `objects/aa/bb/<sha256>`
files and `manifest.json` (SHA-256 + size of every file).

- The database is copied with the **SQLite online backup API** (`sqlite3.Connection.backup`),
  not a file copy, so it is a consistent snapshot while the server keeps serving. It is
  taken *before* the objects; objects are immutable and never deleted by the store, so every
  object the snapshot references exists when the object copy runs. `verify` re-checks this
  (every `revisions.assets` hash must be in the backup).
- In-progress resumable uploads (`uploads/`) are not backed up; clients resume or restart them.
- **Server configuration is not in the backup.** The `--tokens` file, the `--oidc` config and
  any `jwks_file` it names live outside `--data` and hold credentials/trust anchors. Back them
  up separately into protected (access-controlled, encrypted) storage, never next to the data
  backup on shared media and never in Git; a restore needs them to start the server.
- A symlink or junction anywhere in a backup (the root, any directory or file) is refused.
- Object files are checked against their content address while copying.

```
python -m packlab_server.backup create  D:\packlab-data  E:\backups\2026-12-03
#  -> BACKUP_CREATED manifest_sha256=<hex>   record this hex off-band (work record / ticket)
python -m packlab_server.backup verify  E:\backups\2026-12-03 --expect-manifest-sha256 <hex>
python -m packlab_server.backup restore E:\backups\2026-12-03 D:\packlab-data-restored --expect-manifest-sha256 <hex>
```

(`PYTHONPATH=server/src` when running from a source checkout.)

Restore rules: the backup is verified, copied into a sibling temp directory, the copy is verified
again, then renamed into place. The target must not exist or must be an empty directory, so a
live data directory is never overwritten. To put a restored copy into service: stop the server,
rename the old data directory aside (keep it until the restore is accepted), rename the restored
directory to the configured `--data` path, start the server. Clients see the feed
`high_watermark` below their cursor and resync (existing PL-0503 behaviour).

The manifest self-check catches corruption. A deliberate rewrite of a file *and* the manifest is
caught only by `--expect-manifest-sha256`, so keep that value outside the backup medium.
Encryption at rest, off-site/cloud copy and retention schedule belong to the deployment
(POVU handoff: LAN primary + encrypted cloud DR); they are not implemented here.

**Private object bucket (PL-0503).** With `PACKLAB_S3_ENDPOINT` (https), `PACKLAB_S3_BUCKET`,
`PACKLAB_S3_REGION`, `PACKLAB_S3_ACCESS_KEY_ID` and `PACKLAB_S3_SECRET_ACCESS_KEY` set (optional
`PACKLAB_S3_PREFIX`, default `objects/`), every object is also written to that S3-compatible
bucket (AWS S3, MinIO, Ceph RGW; path-style, SigV4) before the server answers; an unreachable
bucket answers `503 object_store_unavailable` and the client retries. An object missing locally
(e.g. after restoring an older backup) is fetched back from the bucket and checked against its
SHA-256. The bucket must be private (no public read); the credentials need GetObject, PutObject
and ListBucket on it (without ListBucket a missing key answers 403 and is simply written). With a
bucket set, objects above 5 GiB go up as a multipart upload in 512 MiB parts (up to about 4.9 TiB), each part signed
with its own SHA-256; a failed upload is aborted (also add a bucket lifecycle rule that expires
incomplete multipart uploads, e.g. after 1 day), and multipart also needs AbortMultipartUpload
on the bucket. Versioning is fine; object
lock with default retention is not supported yet (it needs a checksum header PackLab does not
send). The secret comes from the environment only. Only a mock bucket is tested.

## 2. Studio update / rollback runbook

Generalizes the OwnerDev `releases/` + `current`/`previous` pattern
(`tools/dev/update_owner_dev_runtime.ps1`, `update_owner_dev_current_runtime.ps1`; those scripts
and the owner's OwnerDev folder are unchanged and untouched by the tests).

Layout: `INSTALL_ROOT\releases\<version>\` (immutable, with `install-manifest.json`) and
`INSTALL_ROOT\state.json` = `{"current": "<v>", "previous": "<v>"}`. A launcher starts
`releases\<current>`. Switching is a single atomic `os.replace` of `state.json`.

```
# build side, on the payload that will ship
python -m tools.release.install_update manifest  build\PackLab-1.2.0 --version 1.2.0   # -> sha256
# target machine
python -m tools.release.install_update stage    C:\PackLab  \\share\PackLab-1.2.0 --expect-manifest-sha256 <hex>
python -m tools.release.install_update activate C:\PackLab  1.2.0
python -m tools.release.install_update rollback C:\PackLab          # one step back
python -m tools.release.install_update status   C:\PackLab
```

- `stage` verifies the payload, copies it side by side, verifies the copy, then renames it into
  `releases\<version>`; an existing version is refused, links/junctions are refused.
- `activate` / `rollback` re-verify the release they switch to, including that its manifest
  version equals its directory name; on failure `state.json` is unchanged. A corrupt
  `state.json` is refused (exit 2), not guessed at.
- After `activate` only `current` and `previous` are kept. A release staged but not yet
  activated is pruned by the next `activate` of a different version: stage and activate one
  version at a time. Files locked by a still-running old version are left and reported.
- Close Studio before `activate`/`rollback`; the tool does not stop processes.
- Data is never inside a release directory (projects and the sync cache live in user data), so
  rollback does not roll back data. A data format change must stay additive/readable by the
  previous version or ship with its own migration and backup step.
- The `--expect-manifest-sha256` value is the integrity anchor until real code signing exists;
  it must come from the release record, not from the same share as the payload.

## 3. GitHub-blocked operation

Production must run, install, update and recover with GitHub (and public PyPI) unreachable.

**At runtime nothing is downloaded.** The Studio, the server and the sync agent make no calls to
GitHub, raw URLs or package indexes; updates arrive as staged payloads (section 2).

**Offline wheelhouse from `uv.lock`** (on a connected build host, then carried in):

```
uv export --frozen --no-emit-project --format requirements-txt -o requirements.lock.txt
python -m pip download --require-hashes --only-binary=:all: --platform win_amd64 \
    --python-version 3.12 -r requirements.lock.txt -d wheelhouse
# on the isolated host
uv venv --python 3.12 .venv
uv pip sync --offline --no-index --find-links wheelhouse --require-hashes requirements.lock.txt
```

`uv export --frozen` was run locally for this task (hashes come from `uv.lock`); the download and
offline sync were **not** executed here (no network test was done). Hashes in the exported file
pin every wheel, so a tampered wheelhouse fails the install.

**Non-Python inputs the build pulls from GitHub today** (`.github/workflows/windows-studio-build.yml`)
must be mirrored into the private artifact store with their recorded SHA-256 before GitHub can be
dropped: OCP `OCP_src_stubs_Windows.zip` 7.9.3.1.1, OCCT source archive
`a016080bf6738d6aeae020badee4e888ad1540a5`, Inno Setup 6.7.3, plus the controlled OCP/COLMAP/OpenMVS
inputs pinned in `tools/packaging/*.json`.

**Verifying a CI-less build** (GitHub Actions unavailable):

1. Clean checkout of the exact commit; `uv sync --locked` from the wheelhouse/private index.
2. Run the same gates locally: `ruff format --check`, `ruff check core apps server tools tests`,
   `mypy --no-incremental core apps server tools`, `pytest`,
   `python -m tools.ci.ci_data_safety --repository . --check-signing-secrets` and
   `--tracked --check-workflows --check-environment`.
3. Build, then `install_update manifest` the payload and record commit SHA, `uv.lock` SHA-256,
   SBOM and manifest SHA-256 in the release record (`tools/release/offline_release_manifest.py`
   stays `NOT_RELEASE_AUTHORIZED` until the licence and signing gates clear).

## 4. SBOM

```
python -m tools.release.sbom --output packlab.cdx.json
```

CycloneDX 1.5 JSON with every `uv.lock` package: name, version, `pkg:pypi` purl, dependency graph,
scope `required` (runtime closure of the project dependencies) or `excluded` (dev/workflow
tools). A licence is stated only where the licence registry records one for the locked version
(registry `version`, or a version in `upstream_reference` `.../tree/<version>`, must equal the
lock; entries with neither, such as commit pins or tag refs, are not tied to a version and
count as unreviewed); all others carry
`packlab:licence_status=UNREVIEWED`. Output is byte-identical for the same lock and registry
(no timestamp; serial number derived from the `uv.lock` SHA-256). Scope: Python packages only —
native payloads (OCCT, Qt DLLs inside wheels, COLMAP/OpenMVS, MSVC runtime) are covered by the
PL-0350 native inventory, not this SBOM. The SBOM is evidence, not licence clearance.

## 5. Private registry migration plan

Target: company-hosted, S3-compatible-backed artifact service (e.g. a PyPI-compatible proxy such
as devpi/Nexus/Artifactory, chosen at commissioning; no provider is selected or purchased now).

1. **Mirror**: populate a private PyPI-compatible index from the wheelhouse above (all hashes from
   `uv.lock`), and a raw artifact area for the native/tool inputs listed in section 3.
2. **Point uv at it**: add an `[[tool.uv.index]]` (name `packlab-private`, `default = true`) in
   `pyproject.toml`, credentials only through environment/keyring (`UV_INDEX_PACKLAB_PRIVATE_USERNAME`
   / `_PASSWORD`), never in Git. Re-lock with `uv lock`; the **package hashes must be identical**
   to the current lock (only the `source.registry` URL changes) — diff the lock and refuse any
   hash change.
3. **Workflows**: replace `Invoke-WebRequest https://github.com/...` inputs with the private
   artifact URLs, keeping the same SHA-256 checks. Do not weaken the licence/public-build gates
   while doing so.
4. **Releases**: staged payloads + `install-manifest.json` + SBOM published to the private
   artifact store; clients update with `install_update stage/activate` from there.
5. **Source/history export**: `git bundle create packlab.bundle --all`, verified with
   `git bundle verify`, stored in the private store; repository visibility/deletion is an owner
   decision, not part of this task.
6. **Cutover check**: on a host with GitHub and pypi.org blocked at the firewall, run section 3
   step 1-3 end to end, a server backup/restore and an update + rollback. That real-infra run is
   the acceptance evidence still outstanding.

## Limits

- No signing, no installer build, no public build, no network service added.
- Backup encryption, retention, off-site copy and scheduling are deployment work.
- The update tool is not wired into the OwnerDev launcher or the Inno Setup installer yet.
- Offline wheelhouse and private-registry steps are documented, not executed on real infrastructure.
