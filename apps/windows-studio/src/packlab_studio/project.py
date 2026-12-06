"""PackLab project identity and lifecycle authority."""

from __future__ import annotations

import errno
import hashlib
import json
import math
import os
import re
import shutil
import sys
import tempfile
import uuid
import weakref
from collections.abc import Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Any, cast

from .history import HistoryError, HistoryManager, Operation
from .jobs import JobManager
from .project_layout import ProjectLayout, ProjectLayoutError
from .recovery import RecoveryItem, RecoveryManager

if TYPE_CHECKING:
    from packlab_core.calibration.scale_provenance import ScaleProvenance
    from packlab_core.front_direction import FrontDirectionRecord
    from packlab_core.scan_master_export import ScanMasterTextureAsset

PROJECT_SCHEMA_VERSION = "1.0"
AUTHORITY_SCHEMA_VERSION = 1
DESIGN_MODEL_DOCUMENT_CONTRACT = "packlab.studio-design-model-revision.v1"
# Selection pointers whose changes are recorded in history and can be undone/redone.
# Artifact records stay append-only; undo only moves the pointer and logs an event.
_SELECTION_EVENTS = {
    "active_scan_master_revision_id": "scan_master_selection_events",
    "active_design_model_revision_id": "design_model_selection_events",
    # PL-0482: {package_sha256: part_role} owner assignments; the whole map is the value.
    "scan_part_roles": "scan_part_role_events",
    # PL-0485: Scene panel view {"part": closure|body|assembled|None, "hidden": [parts]}.
    "selected_part": "part_selection_events",
    # Which successful build feeds parts, {package_sha256: reconstruction revision}; unset = latest.
    "scan_builds": "scan_build_events",
    # PL-0491: Scan Masters whose source scan was deleted; their files stay, undo un-archives.
    "archived_scan_master_revision_ids": "scan_master_archive_events",
}
PROJECT_PARTS = ("closure", "body", "assembled")
LABEL_PARTS = ("closure", "body")  # parts with their own Design Model + labels (PL-0487)
# Label documents: one per part, plus "assembled" for the labels placed on the project's own
# Design Model when the package was scanned as one assembled part.
LABEL_DOCUMENT_PARTS = (*LABEL_PARTS, "assembled")
_LABEL_ARTWORK = re.compile(r"derived/labels/[0-9a-f]{64}\.(png|svg)")
_STEP_FILE = re.compile(r"derived/step_references/[0-9a-f]{64}\.step")
_PACKAGE_DIGEST = re.compile(r"[0-9a-f]{64}")
_BUILD_REVISION = re.compile(r"r-[0-9a-f]{32}")
# Part clouds a Combine/placement/interior step writes; only these are ever deleted (PL-0491).
_PART_FILE = re.compile(r"derived/parts/[a-z]+(-[a-z]+)?-[0-9a-f]{16}\.ply")
_PART_ROLE_EVENT_LIMIT = 200


def _valid_part_roles(value: object) -> tuple[dict[str, str], int]:
    """Well-formed {digest: role} entries and the number of ignored malformed ones."""
    from packlab_core.packscan.part_roles import is_part_role

    if value is None:
        return {}, 0
    if not isinstance(value, dict):
        return {}, 1
    valid = {
        digest: str(role)
        for digest, role in value.items()
        if isinstance(digest, str) and _PACKAGE_DIGEST.fullmatch(digest) and is_part_role(role)
    }
    return valid, len(value) - len(valid)


class ProjectError(RuntimeError):
    pass


class ProjectBusyError(ProjectError):
    pass


class ProjectLockedError(ProjectError):
    pass


WRITER_LOCK_NAME = ".packlab-writer.lock"


class _HeldLock:
    """The open, locked file of one project folder in this process. Closing the handle drops
    the OS lock; that happens when the last ``_ProjectWriterLock`` using it lets go, including
    a ProjectManager that is dropped without ``close()``."""

    def __init__(self, handle: Any) -> None:
        self.handle = handle
        weakref.finalize(self, handle.close)


_HELD_WRITER_LOCKS: weakref.WeakValueDictionary[Path, _HeldLock] = weakref.WeakValueDictionary()


class _ProjectWriterLock:
    """One writer per project folder (PL-0505): an operating-system lock on one byte of
    ``.packlab-writer.lock`` in the project root, held while the project is open. The OS drops
    it when the process ends, so a crash never leaves the project locked; the empty file left
    behind means nothing. It also covers a project on a shared folder opened from another
    computer or Windows account, which the per-user single-instance mutex cannot see.
    Within one process the lock is shared: the writer is the process."""

    def __init__(self, root: Path) -> None:
        # Keyed by the resolved folder (a junction is the same project) but opened at the
        # given path: under MSIX/OneDrive redirection resolve() may name a different place.
        key = Path(os.path.normcase(Path(root).resolve()))
        held = _HELD_WRITER_LOCKS.get(key)
        if held is None:
            handle = open(Path(root) / WRITER_LOCK_NAME, "a+b")  # noqa: SIM115 - see _HeldLock
            try:
                handle.seek(0)
                if sys.platform == "win32":
                    import msvcrt

                    msvcrt.locking(handle.fileno(), msvcrt.LK_NBLCK, 1)
                else:
                    import fcntl

                    fcntl.flock(handle.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                handle.close()
                raise ProjectLockedError(
                    "project is already open in another PackLab window, Windows account or "
                    "computer; close it there first"
                ) from None
            held = _HELD_WRITER_LOCKS[key] = _HeldLock(handle)
        self._held: _HeldLock | None = held

    def release(self) -> None:
        self._held = None  # the last user closes the handle (see _HeldLock)


class RevisionConflict(ProjectError):
    pass


def _now() -> str:
    return datetime.now(UTC).replace(microsecond=0).isoformat().replace("+00:00", "Z")


@dataclass(frozen=True, slots=True)
class ProjectMetadata:
    project_id: str
    name: str
    created_at: str
    updated_at: str
    schema_version: str = PROJECT_SCHEMA_VERSION
    revision: int = 0

    def to_dict(self) -> dict[str, object]:
        return {
            "project_id": self.project_id,
            "name": self.name,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "schema_version": self.schema_version,
            "revision": self.revision,
        }

    @classmethod
    def from_dict(cls, value: object) -> ProjectMetadata:
        if not isinstance(value, dict):
            raise ProjectError("project metadata must be an object")
        project_id = value.get("project_id")
        name = value.get("name")
        created_at = value.get("created_at")
        updated_at = value.get("updated_at")
        revision = value.get("revision")
        if (
            value.get("schema_version") != PROJECT_SCHEMA_VERSION
            or not isinstance(project_id, str)
            or not isinstance(name, str)
            or not isinstance(created_at, str)
            or not isinstance(updated_at, str)
            or not isinstance(revision, int)
            or revision < 0
        ):
            raise ProjectError("project metadata is malformed or unsupported")
        try:
            uuid.UUID(project_id)
        except (ValueError, AttributeError):
            raise ProjectError("project identity is invalid") from None
        return cls(project_id, name, created_at, updated_at, PROJECT_SCHEMA_VERSION, revision)


class ProjectManager:
    _PROJECT_WRITE_RESERVE_BYTES = 64 * 1024

    def __init__(
        self,
        *,
        job_manager: JobManager | None = None,
        free_space_reader: Callable[[Path], int] | None = None,
    ) -> None:
        self.job_manager = job_manager
        self._free_space_reader = free_space_reader or (lambda path: shutil.disk_usage(path).free)
        self.layout: ProjectLayout | None = None
        self.metadata: ProjectMetadata | None = None
        self.recovery: RecoveryManager | None = None
        self.recovery_items: tuple[RecoveryItem, ...] = ()
        self.history: HistoryManager | None = None
        self._writer_lock: _ProjectWriterLock | None = None
        self.scan_part_roles_ignored = 0  # malformed role entries skipped on last read
        self._listeners: list[Callable[[ProjectMetadata | None], None]] = []
        # The last Scan Master revisions loaded and verified, by what was verified: the
        # project, the revision, the digests of both files' bytes and the record's geometry
        # digest. Every load still reads both files and checks their digests against the
        # record; only parsing and re-validating identical bytes is skipped (one promotion
        # made three listeners reload the same 47k-triangle mesh, about a second).
        self._verified_scan_masters: dict[tuple[str, ...], Any] = {}

    @property
    def current(self) -> ProjectMetadata | None:
        return self.metadata

    def add_listener(self, listener: Callable[[ProjectMetadata | None], None]) -> None:
        self._listeners.append(listener)

    def project_summary(self) -> dict[str, Any]:
        if self.metadata is None:
            return {"open": False}
        return {"open": True, **self.metadata.to_dict()}

    def portability_report(self):
        """Return the read-only M06 portability report for the open project."""

        if self.layout is None:
            raise ProjectError("no project is open")
        from .portability import PortabilityReport, scan_project_portability

        report = scan_project_portability(self.layout.root)
        if not isinstance(report, PortabilityReport):
            raise ProjectError("portability scanner returned an invalid report")
        return report

    def create_reconstruction_workspace(
        self,
        source_asset_id: str,
        source_digest: str,
        *,
        revision_id: str | None = None,
    ):
        """Create an isolated reconstruction revision through the project authority."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        from .reconstruction_workspace import ReconstructionWorkspaceManager

        manager = ReconstructionWorkspaceManager(self.layout)
        return manager.create(
            project_id=self.metadata.project_id,
            project_revision=self.metadata.revision,
            source_asset_id=source_asset_id,
            source_digest=source_digest,
            revision_id=revision_id,
        )

    def materialize_reconstruction_working_set(self, workspace):
        """Prepare backend inputs through the project-owned workspace authority."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        from .reconstruction_workspace import ReconstructionWorkspaceManager

        if workspace.project_id != self.metadata.project_id:
            raise ProjectError("workspace belongs to another project")
        if workspace.path.parent != self.layout.path("working", "reconstruction"):
            raise ProjectError("workspace is outside the project reconstruction area")
        return ReconstructionWorkspaceManager(self.layout).materialize_working_set(workspace)

    def persist_front_direction(
        self,
        record: FrontDirectionRecord,
        *,
        current_parent_ids: dict[str, str],
        expected_revision: int,
    ) -> ProjectMetadata:
        """Append front-direction provenance to project authority state."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        from packlab_core.front_direction import (
            FrontDirectionError,
            append_front_direction_revision,
        )

        disk_metadata, state = self._read_authority(self.layout)
        if (
            disk_metadata.project_id != self.metadata.project_id
            or disk_metadata.revision != self.metadata.revision
        ):
            raise RevisionConflict("project metadata changed on disk")
        if expected_revision != self.metadata.revision:
            raise RevisionConflict("editable state revision is stale")
        measurement = state.get("measurement_provenance", {})
        if not isinstance(measurement, dict):
            raise ProjectError("measurement provenance is malformed")
        try:
            history = append_front_direction_revision(
                measurement.get("front_direction_revisions", []),
                record,
                current_parent_ids=current_parent_ids,
            )
        except FrontDirectionError as error:
            raise ProjectError(str(error)) from error
        next_state = dict(state)
        next_measurement = dict(measurement)
        next_measurement["front_direction_revisions"] = history
        next_measurement["active_front_direction_revision"] = record.revision_id
        next_state["measurement_provenance"] = next_measurement
        return self.commit_edit(next_state, expected_revision=expected_revision)

    def persist_scale_provenance(
        self,
        provenance: ScaleProvenance,
        *,
        current_reconstruction_revision: str,
        expected_revision: int,
    ) -> ProjectMetadata:
        """Append immutable scale provenance to project authority state."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        from packlab_core.calibration.scale_provenance import (
            ScaleProvenanceError,
            append_scale_provenance_revision,
        )

        disk_metadata, state = self._read_authority(self.layout)
        if (
            disk_metadata.project_id != self.metadata.project_id
            or disk_metadata.revision != self.metadata.revision
        ):
            raise RevisionConflict("project metadata changed on disk")
        if expected_revision != self.metadata.revision:
            raise RevisionConflict("editable state revision is stale")
        measurement = state.get("measurement_provenance", {})
        if not isinstance(measurement, dict):
            raise ProjectError("measurement provenance is malformed")
        try:
            history = append_scale_provenance_revision(
                measurement.get("scale_provenance_revisions", []),
                provenance,
                current_reconstruction_revision=current_reconstruction_revision,
            )
        except ScaleProvenanceError as error:
            raise ProjectError(str(error)) from error
        next_state = dict(state)
        next_measurement = dict(measurement)
        next_measurement["scale_provenance_revisions"] = history
        next_measurement["active_scale_provenance_id"] = provenance.provenance_id
        next_measurement["scale_state"] = provenance.scale_state.value
        next_state["measurement_provenance"] = next_measurement
        return self.commit_edit(next_state, expected_revision=expected_revision)

    def persist_scan_master_revision(
        self,
        revision: object,
        *,
        expected_revision: int,
        source_frame: dict[str, Any] | None = None,
    ) -> ProjectMetadata:
        """Persist a core-created immutable Scan Master and select it in project state.

        ``source_frame`` (PL-0487): the 4x4 map from the promoted cloud's frame to the Scan
        Master frame and that cloud's digest, so other frames can be composed with it.
        """
        if source_frame is not None:
            matrix = source_frame.get("source_to_scan_master")
            if (
                not isinstance(matrix, list)
                or len(matrix) != 16
                or not all(isinstance(v, float) and math.isfinite(v) for v in matrix)
                or not isinstance(source_frame.get("source_cloud_sha256"), str)
            ):
                raise ProjectError("scan master source frame is invalid")

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        from packlab_core.scan_master import ScanMasterRevision, mesh_sha256

        from .scan_master_promotion import (
            ScanMasterPromotionError,
            _mesh_payload,
            _validate_revision_payload,
        )

        if not isinstance(revision, ScanMasterRevision):
            raise ProjectError("core scan master revision required")
        if revision.project_id != self.metadata.project_id:
            raise ProjectError("scan master belongs to another project")
        try:
            manifest = json.loads(revision.manifest_bytes())
            _validate_revision_payload(revision, manifest, revision.mesh)
        except (TypeError, ValueError, ScanMasterPromotionError) as error:
            raise ProjectError("scan master manifest is invalid") from error
        digest_match = re.fullmatch(r"scan-master:([0-9a-f]{64})", revision.revision_id)
        if digest_match is None:
            raise ProjectError("scan master revision id is invalid")
        artifact_id = digest_match.group(1)
        mesh_bytes = _mesh_payload(revision.mesh) + b"\n"
        manifest_bytes = revision.manifest_bytes() + b"\n"
        mesh_file_digest = hashlib.sha256(mesh_bytes).hexdigest()
        manifest_file_digest = hashlib.sha256(manifest_bytes).hexdigest()
        relative_dir = f"scan_master/{artifact_id}"
        artifact_dir = self.layout.path("derived", relative_dir)

        disk_metadata, state = self._read_authority(self.layout)
        if (
            disk_metadata.project_id != self.metadata.project_id
            or disk_metadata.revision != self.metadata.revision
        ):
            raise RevisionConflict("project metadata changed on disk")
        if expected_revision != self.metadata.revision:
            raise RevisionConflict("editable state revision is stale")
        records = state.get("scan_master_revisions", [])
        if not isinstance(records, list) or any(not isinstance(item, dict) for item in records):
            raise ProjectError("scan master history is malformed")
        if any(item.get("revision_id") == revision.revision_id for item in records):
            raise ProjectError("scan master revision is append-only")
        events = state.get("scan_master_selection_events", [])
        if not isinstance(events, list) or any(not isinstance(item, dict) for item in events):
            raise ProjectError("scan master selection history is malformed")

        artifact_dir.mkdir(parents=True, exist_ok=False)
        self._write_new_bytes(artifact_dir / "mesh.json", mesh_bytes)
        self._write_new_bytes(artifact_dir / "manifest.json", manifest_bytes)
        record = {
            "revision_id": revision.revision_id,
            "artifact_directory": relative_dir,
            "mesh_sha256": mesh_sha256(revision.mesh),
            "mesh_file_sha256": mesh_file_digest,
            "manifest_file_sha256": manifest_file_digest,
            "parent_revision_id": manifest.get("hole_report", {}).get("parent_revision_id"),
            "scale_state": manifest.get("scale_state"),
            "scale_provenance_id": manifest.get("scale_provenance_id"),
            "physical_accuracy_validation_status": "DEFERRED_OWNER_VALIDATION",
            "mold_use_authorized": False,
            "promotion_actor": manifest.get("promotion_actor"),
            "promotion_reason": manifest.get("promotion_reason"),
            "source_frame": source_frame,
        }
        next_state = dict(state)
        next_state["scan_master_revisions"] = [*records, record]
        next_state["active_scan_master_revision_id"] = revision.revision_id
        next_state["scan_master_selection_events"] = [
            *events,
            {
                "project_revision": expected_revision + 1,
                "previous_revision_id": state.get("active_scan_master_revision_id"),
                "selected_revision_id": revision.revision_id,
                "actor_id": manifest.get("promotion_actor"),
                "reason": manifest.get("promotion_reason"),
            },
        ]
        # Validated above and written byte for byte just now: the listeners of this commit
        # need not parse it back from disk (their load still checks the files' digests).
        while len(self._verified_scan_masters) >= 2:
            self._verified_scan_masters.pop(next(iter(self._verified_scan_masters)))
        self._verified_scan_masters[
            (
                self.metadata.project_id,
                revision.revision_id,
                mesh_file_digest,
                manifest_file_digest,
                str(record["mesh_sha256"]),
            )
        ] = revision
        committed = self.commit_edit(next_state, expected_revision=expected_revision)
        self._record_selection(
            "active_scan_master_revision_id",
            state.get("active_scan_master_revision_id"),
            revision.revision_id,
        )
        return committed

    def load_scan_master_revision(self, revision_id: str):
        """Load and verify an immutable Scan Master record persisted in this project."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        from packlab_core.geometry_adapter import TriangleMeshData
        from packlab_core.scan_master import ScanMasterRevision, mesh_sha256

        _, state = self._read_authority(self.layout)
        records = state.get("scan_master_revisions", [])
        if not isinstance(records, list):
            raise ProjectError("scan master history is malformed")
        matching = [
            item
            for item in records
            if isinstance(item, dict) and item.get("revision_id") == revision_id
        ]
        if len(matching) != 1:
            raise ProjectError("scan master revision missing or duplicated")
        record = matching[0]
        digest_match = re.fullmatch(r"scan-master:([0-9a-f]{64})", revision_id)
        if (
            digest_match is None
            or record.get("artifact_directory") != f"scan_master/{digest_match.group(1)}"
        ):
            raise ProjectError("scan master artifact path is invalid")
        artifact_dir = self.layout.path("derived", record["artifact_directory"])
        try:
            mesh_bytes = (artifact_dir / "mesh.json").read_bytes()
            manifest_bytes = (artifact_dir / "manifest.json").read_bytes()
            if hashlib.sha256(mesh_bytes).hexdigest() != record.get("mesh_file_sha256"):
                raise ProjectError("scan master mesh file digest mismatch")
            if hashlib.sha256(manifest_bytes).hexdigest() != record.get("manifest_file_sha256"):
                raise ProjectError("scan master manifest file digest mismatch")
            manifest = json.loads(manifest_bytes)
            verified = (
                self.metadata.project_id,
                revision_id,
                hashlib.sha256(mesh_bytes).hexdigest(),
                hashlib.sha256(manifest_bytes).hexdigest(),
                str(record.get("mesh_sha256")),
            )
            known = self._verified_scan_masters.get(verified)
            if known is not None:
                self._scan_master_authority(record, manifest)
                return known
            mesh_value = json.loads(mesh_bytes)
            if mesh_value.get("contract") != "packlab.scan-master-mesh.v1":
                raise ProjectError("scan master mesh contract invalid")
            mesh = TriangleMeshData(
                tuple(tuple(point) for point in mesh_value["vertices"]),
                tuple(tuple(face) for face in mesh_value["triangles"]),
                None
                if mesh_value["vertex_colors"] is None
                else tuple(tuple(color) for color in mesh_value["vertex_colors"]),
                None
                if mesh_value["vertex_normals"] is None
                else tuple(tuple(normal) for normal in mesh_value["vertex_normals"]),
            )
            revision = ScanMasterRevision(revision_id, self.metadata.project_id, mesh, manifest)
            from .scan_master_promotion import _validate_revision_payload

            _validate_revision_payload(revision, manifest, mesh)
            if mesh_sha256(mesh) != record.get("mesh_sha256"):
                raise ProjectError("scan master geometry digest mismatch")
            self._scan_master_authority(record, manifest)
            while len(self._verified_scan_masters) >= 2:  # the selected one and its predecessor
                self._verified_scan_masters.pop(next(iter(self._verified_scan_masters)))
            self._verified_scan_masters[verified] = revision
            return revision
        except (OSError, KeyError, TypeError, ValueError) as error:
            if isinstance(error, ProjectError):
                raise
            raise ProjectError("scan master artifact is corrupt") from error

    @staticmethod
    def _scan_master_authority(record: dict[str, Any], manifest: dict[str, Any]) -> None:
        if (
            record.get("physical_accuracy_validation_status") != "DEFERRED_OWNER_VALIDATION"
            or record.get("mold_use_authorized") is not False
            or record.get("scale_state") != manifest.get("scale_state")
            or record.get("scale_provenance_id") != manifest.get("scale_provenance_id")
        ):
            raise ProjectError("scan master persisted authority state mismatch")

    def selected_scan_master_revision_id(self) -> str | None:
        """Cheap identity of the selected Scan Master (no mesh load or digest check)."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        value = self._read_authority(self.layout)[1].get("active_scan_master_revision_id")
        return value if isinstance(value, str) else None

    def selected_scan_master_revision(self):
        """Return the exact persisted Scan Master selected by current project authority."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        _, state = self._read_authority(self.layout)
        revision_id = state.get("active_scan_master_revision_id")
        if revision_id is None:
            return None
        if not isinstance(revision_id, str) or not revision_id:
            raise ProjectError("selected Scan Master revision identity is malformed")
        return self.load_scan_master_revision(revision_id)

    def export_selected_scan_master(
        self,
        revision_id: str,
        *,
        destination_relative_dir: str,
        formats: tuple[str, ...],
        texture_assets: tuple[ScanMasterTextureAsset, ...] = (),
    ):
        """Export only the project's currently selected, persisted Scan Master revision."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        from packlab_core.scan_master_export import (
            ScanMasterExportRequest,
            ScanMasterTextureAsset,
            export_scan_master,
        )

        _, state = self._read_authority(self.layout)
        if state.get("active_scan_master_revision_id") != revision_id:
            raise ProjectError("scan master export requires the selected project revision")
        if not isinstance(texture_assets, tuple) or any(
            not isinstance(item, ScanMasterTextureAsset) for item in texture_assets
        ):
            raise ProjectError("eligible original reconstruction texture assets required")
        eligible_textures = cast(tuple[ScanMasterTextureAsset, ...], texture_assets)
        project_root = self.layout.root.resolve()
        for item in eligible_textures:
            parts = item.source_asset_id.split("/")
            if parts[0] not in {"working", "derived"}:
                raise ProjectError("texture source must be a project-derived reconstruction asset")
            source = project_root.joinpath(*parts)
            current = project_root
            for part in parts:
                current = current / part
                if current.is_symlink():
                    raise ProjectError("texture source path contains a symlink")
            try:
                resolved = source.resolve(strict=True)
                if os.path.commonpath((str(project_root), str(resolved))) != str(project_root):
                    raise ProjectError("texture source path escapes the project")
                if not resolved.is_file() or resolved.read_bytes() != item.data:
                    raise ProjectError("texture source bytes do not match the project asset")
            except (OSError, ValueError) as error:
                raise ProjectError("texture source is missing or inaccessible") from error
        revision = self.load_scan_master_revision(revision_id)
        request = ScanMasterExportRequest(
            revision,
            revision_id,
            project_root,
            destination_relative_dir,
            formats,
            eligible_textures,
        )
        return export_scan_master(request)

    def persist_design_model_revision(
        self, document: dict[str, Any], *, expected_revision: int, part: str | None = None
    ) -> dict[str, Any]:
        """Write a create-only Design Model document and select it in project authority.

        ``part`` (closure/body, PL-0487): the revision was fitted to that project part's
        cloud and also becomes the part's Design Model (``part_design_models``).

        The file stays at ``derived/design_model/<id>.json`` (studio contract v1); the
        authority record adds its digest and the lineage to a persisted Scan Master, or, for
        model-only package families (ADR-0005), to the STANDALONE_DESIGN_GEOMETRY root of the
        core design document embedded in the revision.
        """

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        revision_id = document.get("design_model_revision_id")
        model = document.get("model")
        parent = model.get("parent") if isinstance(model, dict) else None
        standalone_root = (
            self._standalone_root_id(document)
            if isinstance(model, dict) and parent is None
            else None
        )
        if standalone_root is not None:
            parent = {"scan_master_revision_id": None, "scan_master_geometry_sha256": None}
        if (
            document.get("contract") != DESIGN_MODEL_DOCUMENT_CONTRACT
            or not isinstance(revision_id, str)
            or not re.fullmatch(r"[A-Za-z0-9_.:-]+", revision_id)
            or not isinstance(model, dict)
            or model.get("revision_id") != revision_id
            or model.get("project_id") != self.metadata.project_id
            or not isinstance(parent, dict)
            or document.get("scan_master_replaced") is not False
            or document.get("mold_use_authorized") is not False
            or document.get("physical_accuracy_validation_status") != "DEFERRED_OWNER_VALIDATION"
        ):
            raise ProjectError("design model document is invalid for this project")
        if part not in (None, *LABEL_PARTS):
            raise ProjectError("project part is unknown")
        disk_metadata, state = self._read_authority(self.layout)
        if (
            disk_metadata.project_id != self.metadata.project_id
            or disk_metadata.revision != self.metadata.revision
        ):
            raise RevisionConflict("project metadata changed on disk")
        if expected_revision != self.metadata.revision:
            raise RevisionConflict("editable state revision is stale")
        scan_masters = state.get("scan_master_revisions", [])
        scan_master_id = parent.get("scan_master_revision_id")
        lineage = (
            [
                item
                for item in scan_masters
                if isinstance(item, dict) and item.get("revision_id") == scan_master_id
            ]
            if isinstance(scan_masters, list)
            else []
        )
        if standalone_root is None and (
            len(lineage) != 1
            or lineage[0].get("mesh_sha256") != parent.get("scan_master_geometry_sha256")
        ):
            raise ProjectError(
                "design model must be fitted to a Scan Master persisted in this project"
            )
        records = state.get("design_model_revisions", [])
        events = state.get("design_model_selection_events", [])
        if not isinstance(records, list) or not isinstance(events, list):
            raise ProjectError("design model history is malformed")
        if any(
            isinstance(item, dict) and item.get("revision_id") == revision_id for item in records
        ):
            raise ProjectError("design model revision is append-only")
        relative = f"design_model/{revision_id.split(':')[-1][:32]}.json"
        payload = json.dumps(document, sort_keys=True, indent=1, default=str).encode("utf-8")
        target = self.layout.path("derived", relative)
        target.parent.mkdir(parents=True, exist_ok=True)
        self._write_new_bytes(target, payload)
        previous = state.get("active_design_model_revision_id")
        record = {
            "revision_id": revision_id,
            "artifact_path": f"derived/{relative}",
            "file_sha256": hashlib.sha256(payload).hexdigest(),
            "scan_master_revision_id": scan_master_id,
            "scan_master_geometry_sha256": parent.get("scan_master_geometry_sha256"),
            "parent_kind": (
                "STANDALONE_DESIGN_GEOMETRY"
                if standalone_root is not None
                else "CAPTURED_SCAN_MASTER"
            ),
            "standalone_root_revision_id": standalone_root,
            "package_family": model.get("package_family"),
            "previous_design_model_revision_id": model.get("previous_revision_id"),
            "overall_dimensions_mm_unverified": document.get("overall_dimensions_mm_unverified"),
            "physical_accuracy_validation_status": "DEFERRED_OWNER_VALIDATION",
            "mold_use_authorized": False,
            "actor_id": model.get("actor_id"),
            "project_revision": expected_revision + 1,
            "part": part,
        }
        next_state = dict(state)
        if part is not None:
            linked = state.get("part_design_models")
            linked = linked if isinstance(linked, dict) else {}
            next_state["part_design_models"] = {**linked, part: revision_id}
        next_state["design_model_revisions"] = [*records, record]
        next_state["active_design_model_revision_id"] = revision_id
        next_state["design_model_selection_events"] = [
            *events,
            {
                "project_revision": expected_revision + 1,
                "previous_revision_id": previous,
                "selected_revision_id": revision_id,
                "actor_id": model.get("actor_id"),
                "reason": "saved",
            },
        ]
        try:
            self.commit_edit(next_state, expected_revision=expected_revision)
        except BaseException:
            # If the authority does not reference the file, remove it so a retry is not
            # blocked and readers never see an unregistered revision.
            try:
                _, after = self._read_authority(self.layout)
                published = any(
                    isinstance(item, dict) and item.get("revision_id") == revision_id
                    for item in after.get("design_model_revisions", [])
                )
            except Exception:
                published = True  # unknown: keep the file rather than risk a dangling record
            if not published:
                target.unlink(missing_ok=True)
            raise
        self._record_selection("active_design_model_revision_id", previous, revision_id)
        return record

    def has_design_model_authority(self) -> bool:
        """True once any Design Model revision was persisted through project authority."""

        if self.layout is None or self.metadata is None:
            return False
        _, state = self._read_authority(self.layout)
        return bool(state.get("design_model_revisions"))

    def _standalone_root_id(self, document: dict[str, Any]) -> str | None:
        """Verified ADR-0005 root id of a model-only revision, else ``None``.

        The embedded core design document is parsed strictly (digest, units, authority) and
        must carry exactly the recorded model; its root must belong to this project.
        """

        from packlab_core.design_serialization import deserialize_design_model

        assert self.metadata is not None
        model = document.get("model")
        if not isinstance(model, dict) or model.get("contract") != "packlab.design-model.v2":
            return None
        try:
            core = deserialize_design_model(str(document.get("design_document", "")))
        except ValueError as error:
            raise ProjectError(f"standalone design document is invalid: {error}") from error
        root = core.model.standalone_root
        if (
            root is None
            or core.model.as_dict() != model
            or root.project_id != self.metadata.project_id
            or root.mold_use_authorized is not False
            or root.captured_ancestry_exists is not False
        ):
            raise ProjectError("standalone design document does not match this project")
        return root.revision_id

    def selected_design_model(self) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """Return (authority record, verified document) of the project's current Design Model."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        _, state = self._read_authority(self.layout)
        revision_id = state.get("active_design_model_revision_id")
        return None if revision_id is None else self._design_model(state, revision_id)

    def part_design_model(self, part: str) -> tuple[dict[str, Any], dict[str, Any]] | None:
        """(record, verified document) of the Design Model saved for closure/body (PL-0487)."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        if part not in LABEL_PARTS:
            raise ProjectError("project part is unknown")
        _, state = self._read_authority(self.layout)
        linked = state.get("part_design_models")
        revision_id = linked.get(part) if isinstance(linked, dict) else None
        return None if revision_id is None else self._design_model(state, revision_id)

    def _design_model(
        self, state: dict[str, Any], revision_id: object
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        assert self.layout is not None
        records = state.get("design_model_revisions", [])
        matching = [
            item
            for item in (records if isinstance(records, list) else [])
            if isinstance(item, dict) and item.get("revision_id") == revision_id
        ]
        if len(matching) != 1:
            raise ProjectError("selected design model revision missing or duplicated")
        record = matching[0]
        artifact = str(record.get("artifact_path", ""))
        if not artifact.startswith("derived/design_model/"):
            raise ProjectError("design model artifact path is invalid")
        try:
            payload = self.layout.path("derived", artifact.removeprefix("derived/")).read_bytes()
        except OSError as error:
            raise ProjectError("design model artifact is missing") from error
        if hashlib.sha256(payload).hexdigest() != record.get("file_sha256"):
            raise ProjectError("design model file digest mismatch")
        document = json.loads(payload)
        if document.get("design_model_revision_id") != revision_id:
            raise ProjectError("design model document does not match its record")
        return record, document

    def part_design_frame(self, part: str) -> dict[str, Any] | None:
        """Source frame of the Scan Master that ``part``'s Design Model was fitted to.

        The Design Model shares its Scan Master's frame; ``source_to_scan_master`` maps the
        promoted cloud (e.g. the combined part in its mat frame, mm) into it. None for
        standalone models or Scan Masters promoted before frames were recorded.
        """
        found = self.part_design_model(part)
        if found is None or self.layout is None:
            return None
        scan_master_id = found[0].get("scan_master_revision_id")
        _, state = self._read_authority(self.layout)
        for item in state.get("scan_master_revisions", []):
            if isinstance(item, dict) and item.get("revision_id") == scan_master_id:
                frame = item.get("source_frame")
                return frame if isinstance(frame, dict) else None
        return None

    # ------------------------------------------------------------ part labels (PL-0487)

    def part_labels(self, part: str) -> dict[str, Any] | None:
        """Latest label document of closure/body/assembled (zones + artwork refs), or None."""
        if self.layout is None or part not in LABEL_DOCUMENT_PARTS:
            return None
        _, state = self._read_authority(self.layout)
        value = state.get("part_labels")
        document = value.get(part) if isinstance(value, dict) else None
        return document if isinstance(document, dict) else None

    def record_part_labels(self, part: str, document: dict[str, Any]) -> ProjectMetadata:
        """Store a part's label document; an artifact record, not an undoable selection."""
        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        labels = document.get("labels")
        if (
            part not in LABEL_DOCUMENT_PARTS
            or document.get("part") != part
            or not isinstance(document.get("design_model_revision_id"), str)
            or not isinstance(labels, list)
            or not all(isinstance(item, dict) for item in labels)
            or any(
                item.get("artwork") is not None
                and not _LABEL_ARTWORK.fullmatch(str(item["artwork"].get("path")))
                for item in labels
            )
        ):
            raise ProjectError("part label document is invalid")
        _, state = self._read_authority(self.layout)
        value = state.get("part_labels")
        next_state = dict(state)
        next_state["part_labels"] = {**(value if isinstance(value, dict) else {}), part: document}
        return self.commit_edit(next_state, expected_revision=self.metadata.revision)

    def store_label_artwork(self, content: bytes, media_type: str) -> str:
        """Content-addressed, create-only artwork file; returns its project-relative path."""
        if self.layout is None:
            raise ProjectError("no project is open")
        suffix = {"image/png": "png", "image/svg+xml": "svg"}.get(media_type)
        if suffix is None:
            raise ProjectError("label artwork must be PNG or SVG")
        name = f"{hashlib.sha256(content).hexdigest()}.{suffix}"
        target = self.layout.path("derived", f"labels/{name}")
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            self._write_new_bytes(target, content)
        return f"derived/labels/{name}"

    def read_label_artwork(self, relative: str, sha256: str) -> bytes:
        """Artwork bytes, verified against the digest the label document recorded."""
        if self.layout is None:
            raise ProjectError("no project is open")
        if not _LABEL_ARTWORK.fullmatch(relative):
            raise ProjectError("label artwork path is invalid")
        try:
            content = self.layout.path("derived", relative.removeprefix("derived/")).read_bytes()
        except OSError as error:
            raise ProjectError(f"label artwork {relative} is missing") from error
        if hashlib.sha256(content).hexdigest() != sha256:
            raise ProjectError(f"label artwork {relative} changed on disk")
        return content

    # ------------------------------------------------------------ STEP references (PL-0498)

    def store_step_file(self, source: Path, sha256: str) -> str:
        """Content-addressed, create-only copy of an external STEP file (any thread)."""
        layout = self.layout  # once: the project may be closed meanwhile
        if layout is None:
            raise ProjectError("no project is open")
        try:
            content = Path(source).read_bytes()
        except OSError as error:
            raise ProjectError("STEP file cannot be read") from error
        if hashlib.sha256(content).hexdigest() != sha256:
            raise ProjectError("STEP file changed while it was being read; try again")
        relative = f"derived/step_references/{sha256}.step"
        target = layout.path("derived", relative.removeprefix("derived/"))
        if target.is_file() and target.stat().st_size != len(content):
            target.unlink()  # a damaged copy (a crash mid-write): the bytes were just checked
        if not target.is_file():
            target.parent.mkdir(parents=True, exist_ok=True)
            try:
                self._write_new_bytes(target, content)
            except ProjectError:
                if not target.is_file():  # only a parallel copy of the same bytes is fine
                    raise
        return relative

    def step_references(self) -> list[dict[str, Any]]:
        """External STEP reference records, newest last."""
        if self.layout is None:
            return []
        _, state = self._read_authority(self.layout)
        value = state.get("step_references")
        return [item for item in value if isinstance(item, dict)] if isinstance(value, list) else []

    def record_step_reference(self, record: dict[str, Any]) -> ProjectMetadata:
        """Link an imported STEP file to the current Design Model as reference geometry.

        Its sizes are what the file declares: never measured, never mould or manufacturing
        authority. Recording the same file for the same Design Model again replaces the record.
        """
        from packlab_core.cad_step_import import STEP_IMPORT_CONTRACT

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        sha = record.get("file_sha256")
        size = record.get("size_mm")
        if (
            not isinstance(record.get("file_name"), str)
            or type(record.get("byte_size")) is not int
            or not isinstance(size, list)
            or len(size) != 3
            or not all(
                type(value) in (int, float) and math.isfinite(value) and value >= 0
                for value in size
            )
            or record.get("contract") != STEP_IMPORT_CONTRACT
            or record.get("authority_class") != "EXTERNAL_CAD_REFERENCE"
            or record.get("scale_state") != "DECLARED_BY_EXTERNAL_CAD"
            or record.get("measured_by_packlab") is not False
            or record.get("mold_use_authorized") is not False
            or record.get("manufacturing_authorized") is not False
            or not isinstance(sha, str)
            or record.get("artifact_path") != f"derived/step_references/{sha}.step"
            or not _STEP_FILE.fullmatch(str(record.get("artifact_path")))
        ):
            raise ProjectError("STEP reference record is invalid")
        copy = self.layout.path("derived", f"step_references/{sha}.step")
        # ponytail: size only, not a re-hash (up to 200 MB on the UI thread); the copy was
        # hashed when it was written
        if not copy.is_file() or copy.stat().st_size != record["byte_size"]:
            raise ProjectError("STEP reference file is missing from the project or damaged")
        _, state = self._read_authority(self.layout)
        active = state.get("active_design_model_revision_id")
        if active is None:
            raise ProjectError(
                "save a Design Model revision first; a STEP reference belongs to one"
            )
        if record.get("design_model_revision_id") != active:
            raise ProjectError("the current Design Model changed; attach the STEP file again")
        kept = [
            item
            for item in self.step_references()
            if (item.get("file_sha256"), item.get("design_model_revision_id")) != (sha, active)
        ]
        next_state = dict(state)
        next_state["step_references"] = [*kept, record]
        return self.commit_edit(next_state, expected_revision=self.metadata.revision)

    # ------------------------------------------------------------ scan part roles (PL-0482)

    def scan_part_roles(self) -> dict[str, str]:
        """Owner role assignments {package_sha256: role}; unassigned scans use the manifest.

        Malformed entries (tampered project file) are ignored and counted in
        ``scan_part_roles_ignored`` so the UI can say so; they never raise.
        """
        self.scan_part_roles_ignored = 0
        if self.layout is None:
            return {}
        _, state = self._read_authority(self.layout)
        valid, self.scan_part_roles_ignored = _valid_part_roles(state.get("scan_part_roles"))
        return valid

    def set_scan_part_role(self, package_sha256: str, role: str) -> ProjectMetadata:
        """Record which part a scan shows in this project (undoable selection)."""
        from packlab_core.packscan.part_roles import is_part_role

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        if not isinstance(package_sha256, str) or not _PACKAGE_DIGEST.fullmatch(package_sha256):
            raise ProjectError("package digest is invalid")
        if not is_part_role(role):
            raise ProjectError("scan part role is unknown")
        _, state = self._read_authority(self.layout)
        before = state.get("scan_part_roles")
        valid, _ignored = _valid_part_roles(before)
        if valid.get(package_sha256) == role and before == valid:
            return self.metadata  # same role again: no revision, no undo step
        after = {**valid, package_sha256: role}  # malformed tampered entries are dropped
        events = state.get("scan_part_role_events", [])
        next_state = dict(state)
        next_state["scan_part_roles"] = after
        # Compact events (scan, old, new), bounded; full maps live only in undo history.
        next_state["scan_part_role_events"] = [
            *(events if isinstance(events, list) else []),
            {
                "project_revision": self.metadata.revision + 1,
                "package_sha256": package_sha256,
                "previous_role": valid.get(package_sha256),
                "role": role,
                "actor_id": "studio-owner",
                "reason": "role_changed",
            },
        ][-_PART_ROLE_EVENT_LIMIT:]
        committed = self.commit_edit(next_state, expected_revision=self.metadata.revision)
        self._record_selection("scan_part_roles", before, after)
        return committed

    # ------------------------------------------------------------ build per scan

    def scan_builds(self) -> dict[str, str]:
        """Owner build choices {package_sha256: reconstruction revision}; malformed ignored."""
        if self.layout is None:
            return {}
        _, state = self._read_authority(self.layout)
        value = state.get("scan_builds")
        if not isinstance(value, dict):
            return {}
        return {
            digest: revision
            for digest, revision in value.items()
            if isinstance(digest, str)
            and _PACKAGE_DIGEST.fullmatch(digest)
            and isinstance(revision, str)
            and _BUILD_REVISION.fullmatch(revision)
        }

    def set_scan_build(self, package_sha256: str, revision: str | None) -> None:
        """Choose the build that feeds parts for a scan; None = the latest (undoable)."""
        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        if not isinstance(package_sha256, str) or not _PACKAGE_DIGEST.fullmatch(package_sha256):
            raise ProjectError("package digest is invalid")
        if revision is not None and not _BUILD_REVISION.fullmatch(str(revision)):
            raise ProjectError("build revision is invalid")
        _, state = self._read_authority(self.layout)
        before = state.get("scan_builds")
        after = {k: v for k, v in self.scan_builds().items() if k != package_sha256}
        if revision is not None:
            after[package_sha256] = revision
        if before == after or (before is None and not after):
            return
        next_state = dict(state)
        next_state["scan_builds"] = after
        self.commit_edit(next_state, expected_revision=self.metadata.revision)
        self._record_selection("scan_builds", before, after)

    def archived_scan_master_revision_ids(self) -> list[str]:
        """Scan Masters archived because their source scan was deleted (PL-0491)."""
        if self.layout is None:
            return []
        _, state = self._read_authority(self.layout)
        value = state.get("archived_scan_master_revision_ids")
        return [item for item in value if isinstance(item, str)] if isinstance(value, list) else []

    def forget_scan(
        self, package_sha256: str, cloud_digests: set[str], *, dry_run: bool = False
    ) -> dict[str, Any]:
        """Drop every project record that comes from one scan before its files are deleted.

        Removes its part role and build choice, the Combine/placement/interior results built
        from it, and archives (undoable) the Scan Masters promoted from a cloud in
        ``cloud_digests``. Returns {"files": project-relative artifact paths no record uses
        any more, "archived": Scan Master ids}. Design Models keep their own Scan Master copy.
        ``dry_run``: only say which files would go (nothing is committed).
        """
        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        if not isinstance(package_sha256, str) or not _PACKAGE_DIGEST.fullmatch(package_sha256):
            raise ProjectError("package digest is invalid")
        _, state = self._read_authority(self.layout)
        next_state = dict(state)
        files: list[str] = []
        for key in ("scan_part_roles", "scan_builds"):
            value = state.get(key)
            if isinstance(value, dict) and package_sha256 in value:
                next_state[key] = {k: v for k, v in value.items() if k != package_sha256}
        merges = state.get("part_merges")
        merges = merges if isinstance(merges, dict) else {}
        kept: dict[str, Any] = {}
        for part, record in merges.items():
            sources = record.get("sources") if isinstance(record, dict) else None
            if isinstance(sources, list) and any(
                isinstance(source, dict) and source.get("package_sha256") == package_sha256
                for source in sources
            ):
                files += [
                    str(record[name])
                    for name in ("artifact_path", "mesh_artifact_path", "photo_artifact_path")
                    if isinstance(record.get(name), str)
                ]
            else:
                kept[part] = record
        if len(kept) != len(merges):
            next_state["part_merges"] = kept
        placement = state.get("part_placement")
        if isinstance(placement, dict) and len(kept) != len(merges):
            # a placement is built from the Combine results: one of them is gone
            artifacts = placement.get("artifacts")
            files += [str(v) for v in (artifacts or {}).values() if isinstance(v, str)]
            next_state.pop("part_placement")
        interior = state.get("interior_merge")
        interior_sources = interior.get("sources") if isinstance(interior, dict) else None
        body_removed = "body" in merges and "body" not in kept
        if isinstance(interior, dict) and (
            body_removed or package_sha256 in json.dumps(interior_sources, sort_keys=True)
        ):
            if isinstance(interior.get("artifact_path"), str):
                files.append(str(interior["artifact_path"]))
            next_state.pop("interior_merge")
        # a tampered project file must never steer a deletion outside derived/parts
        files = [item for item in files if _PART_FILE.fullmatch(item)]
        before = state.get("archived_scan_master_revision_ids")
        archived_before = self.archived_scan_master_revision_ids()
        archived = [
            str(record["revision_id"])
            for record in state.get("scan_master_revisions", [])
            if isinstance(record, dict)
            and isinstance(record.get("source_frame"), dict)
            and record["source_frame"].get("source_cloud_sha256") in cloud_digests
            and record.get("revision_id") not in archived_before
        ]
        after = [*archived_before, *archived]
        if archived:
            next_state["archived_scan_master_revision_ids"] = after
        if next_state != state and not dry_run:
            next_state["scan_deletion_events"] = [
                *(state.get("scan_deletion_events") or []),
                {
                    "project_revision": self.metadata.revision + 1,
                    "package_sha256": package_sha256,
                    "removed_artifacts": sorted(files),
                    "archived_scan_master_revision_ids": archived,
                    "actor_id": "studio-owner",
                    "reason": "scan_deleted",
                },
            ]
            self.commit_edit(next_state, expected_revision=self.metadata.revision)
            if archived:
                self._record_selection("archived_scan_master_revision_ids", before, after)
        return {"files": sorted(set(files)), "archived": archived}

    # ------------------------------------------------------------ project parts (PL-0485)

    def part_view(self) -> dict[str, Any]:
        """Selected part and parts hidden on Assembled; malformed state reads as none."""
        empty: dict[str, Any] = {"part": None, "hidden": []}
        if self.layout is None:
            return empty
        _, state = self._read_authority(self.layout)
        value = state.get("selected_part")
        if not isinstance(value, dict) or value.get("part") not in (None, *PROJECT_PARTS):
            return empty
        hidden = value.get("hidden")
        hidden = hidden if isinstance(hidden, list) else []
        return {"part": value.get("part"), "hidden": sorted(set(hidden) & set(PROJECT_PARTS))}

    def set_part_view(self, part: str | None, hidden: list[str] | tuple[str, ...] = ()) -> None:
        """Select a part / toggle visibility (undoable selection; unchanged = no revision)."""
        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        if part not in (None, *PROJECT_PARTS) or not set(hidden) <= set(PROJECT_PARTS):
            raise ProjectError("project part is unknown")
        after = {"part": part, "hidden": sorted(set(hidden))}
        _, state = self._read_authority(self.layout)
        before = state.get("selected_part")
        if before == after:
            return
        next_state = dict(state)
        next_state["selected_part"] = after
        self.commit_edit(next_state, expected_revision=self.metadata.revision)
        self._record_selection("selected_part", before, after)

    def part_merges(self) -> dict[str, dict[str, Any]]:
        """Latest Combine-part record per part (combined or refused)."""
        if self.layout is None:
            return {}
        _, state = self._read_authority(self.layout)
        value = state.get("part_merges")
        if not isinstance(value, dict):
            return {}
        return {
            part: record
            for part, record in value.items()
            if part in PROJECT_PARTS and isinstance(record, dict)
        }

    def record_part_merge(self, part: str, record: dict[str, Any]) -> ProjectMetadata:
        """Store a Combine-part result; an artifact record, not an undoable selection."""
        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        if part not in PROJECT_PARTS or record.get("part") != part:
            raise ProjectError("project part is unknown")
        for key in ("artifact_path", "mesh_artifact_path", "photo_artifact_path"):
            artifact = record.get(key)
            if artifact is not None and not (
                isinstance(artifact, str)
                and re.fullmatch(r"derived/parts/[a-z]+(-mesh|-photo)?-[0-9a-f]{16}\.ply", artifact)
            ):
                raise ProjectError("part cloud path is invalid")
        _, state = self._read_authority(self.layout)
        merges = state.get("part_merges")
        next_state = dict(state)
        next_state["part_merges"] = {**(merges if isinstance(merges, dict) else {}), part: record}
        return self.commit_edit(next_state, expected_revision=self.metadata.revision)

    def part_placement(self) -> dict[str, Any] | None:
        """Latest closure-on-body placement record (PL-0484), placed or refused."""
        if self.layout is None:
            return None
        _, state = self._read_authority(self.layout)
        value = state.get("part_placement")
        return value if isinstance(value, dict) else None

    def record_part_placement(self, record: dict[str, Any]) -> ProjectMetadata:
        """Store a placement result; an artifact record, not an undoable selection."""
        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        artifacts = record.get("artifacts")
        if record.get("status") not in ("placed", "refused") or not isinstance(artifacts, dict):
            raise ProjectError("part placement record is invalid")
        for part, artifact in artifacts.items():
            if part not in ("body", "closure") or not (
                isinstance(artifact, str)
                and re.fullmatch(rf"derived/parts/{part}-placed-[0-9a-f]{{16}}\.ply", artifact)
            ):
                raise ProjectError("placed part cloud path is invalid")
        _, state = self._read_authority(self.layout)
        next_state = dict(state)
        next_state["part_placement"] = record
        return self.commit_edit(next_state, expected_revision=self.metadata.revision)

    def interior_merge(self) -> dict[str, Any] | None:
        """Latest body-interior merge record (PL-0489), merged or refused."""
        if self.layout is None:
            return None
        _, state = self._read_authority(self.layout)
        value = state.get("interior_merge")
        return value if isinstance(value, dict) else None

    def record_interior_merge(self, record: dict[str, Any]) -> ProjectMetadata:
        """Store an interior merge result; an artifact record, not an undoable selection."""
        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        artifact = record.get("artifact_path")
        if record.get("status") not in ("merged", "refused") or not (
            artifact is None
            or (
                isinstance(artifact, str)
                and re.fullmatch(r"derived/parts/body-interior-[0-9a-f]{16}\.ply", artifact)
            )
        ):
            raise ProjectError("interior merge record is invalid")
        _, state = self._read_authority(self.layout)
        next_state = dict(state)
        next_state["interior_merge"] = record
        return self.commit_edit(next_state, expected_revision=self.metadata.revision)

    def interior_weighing(self) -> dict[str, Any] | None:
        """Latest interior-from-weighing record (PL-0488); DERIVED, never measured."""
        if self.layout is None:
            return None
        _, state = self._read_authority(self.layout)
        value = state.get("interior_weighing")
        return value if isinstance(value, dict) else None

    def record_interior_weighing(self, record: dict[str, Any]) -> ProjectMetadata:
        """Store the interior derived from the owner's two weighings for a Design Model."""
        from packlab_core.interior_from_weighing import METHOD

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        _, state = self._read_authority(self.layout)
        revisions = state.get("design_model_revisions")
        numbers = (
            "inner_volume_ml",
            "material_volume_cm3",
            "mean_wall_thickness_mm",
            "cavity_from_outer_ml",
            "mismatch",
        )
        unsealed = {key: value for key, value in record.items() if key != "record_sha256"}
        if (
            record.get("method") != METHOD
            or record.get("provenance") != "DERIVED_FROM_OWNER_WEIGHING"
            or not any(
                isinstance(item, dict)
                and item.get("revision_id") == record.get("design_model_revision_id")
                for item in (revisions if isinstance(revisions, list) else [])
            )
            or not all(
                type(record.get(key)) in (int, float) and math.isfinite(record[key])
                for key in numbers
            )
            or not isinstance(record.get("inputs"), dict)
            or not isinstance(record.get("warnings"), list)
            or record.get("record_sha256")
            != hashlib.sha256(json.dumps(unsealed, sort_keys=True).encode()).hexdigest()
        ):
            raise ProjectError("interior weighing record is invalid")
        next_state = dict(state)
        next_state["interior_weighing"] = record
        return self.commit_edit(next_state, expected_revision=self.metadata.revision)

    def neck_finish(self) -> dict[str, Any] | None:
        """Latest neck finish match (PL-0488 b); DERIVED from the fitted Design Model."""
        if self.layout is None:
            return None
        _, state = self._read_authority(self.layout)
        value = state.get("neck_finish_match")
        return value if isinstance(value, dict) else None

    def record_neck_finish(self, record: dict[str, Any]) -> ProjectMetadata:
        """Store a sealed neck finish match against the owner's own finish catalogue."""
        from packlab_core.neck_finish_match import METHOD

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        _, state = self._read_authority(self.layout)
        revisions = state.get("design_model_revisions")
        numbers = ("neck_t_diameter_mm", "neck_h_height_mm", "tolerance_t_mm", "tolerance_h_mm")
        unsealed = {key: value for key, value in record.items() if key != "record_sha256"}
        if (
            record.get("method") != METHOD
            or record.get("provenance") != "DERIVED_FROM_FITTED_DESIGN_MODEL"
            or record.get("status") not in ("matched", "ambiguous", "no_match")
            or not any(
                isinstance(item, dict)
                and item.get("revision_id") == record.get("design_model_revision_id")
                for item in (revisions if isinstance(revisions, list) else [])
            )
            or not all(
                type(record.get(key)) in (int, float) and math.isfinite(record[key])
                for key in numbers
            )
            or not isinstance(record.get("candidates"), list)
            or not record["candidates"]
            or record.get("record_sha256")
            != hashlib.sha256(json.dumps(unsealed, sort_keys=True).encode()).hexdigest()
        ):
            raise ProjectError("neck finish record is invalid")
        next_state = dict(state)
        next_state["neck_finish_match"] = record
        return self.commit_edit(next_state, expected_revision=self.metadata.revision)

    # ------------------------------------------------------------ undo / redo (PL-0456)

    def _open_history(self) -> None:
        assert self.layout is not None and self.metadata is not None
        try:
            self.history = HistoryManager(self.layout, current_revision=self.metadata.revision)
        except HistoryError:
            # ponytail: a corrupt history only disables undo; authority state is untouched.
            self.history = None

    def _record_selection(self, pointer: str, before: object, after: object) -> None:
        if self.history is None or self.metadata is None or before == after:
            return
        try:
            # HistoryManager numbers its own operations 1..n (continuity contract); the
            # committed project revision is kept in the parameters.
            self.history.append(
                "select",
                {
                    "pointer": pointer,
                    "before": before,
                    "after": after,
                    "committed_project_revision": self.metadata.revision,
                    # Entries at or after this cursor were undone and are now superseded.
                    "cursor_at_append": self.history.cursor,
                },
                project_revision=len(self.history.entries) + 1,
                reversible=True,
            )
        except (HistoryError, OSError):
            self.history = None  # the commit stands; only undo for it is lost
        self._notify()  # undo/redo availability changed after the commit's notification

    def can_undo(self) -> bool:
        return self._plan(undo=True) is not None

    def can_redo(self) -> bool:
        return self._plan(undo=False) is not None

    def undo(self) -> Operation | None:
        return self._step(undo=True)

    def redo(self) -> Operation | None:
        return self._step(undo=False)

    def _plan(self, *, undo: bool) -> tuple[int, Operation, dict[str, Any]] | None:
        """Next applicable (steps, operation, state) without moving the cursor, else None."""

        history = self.history
        if history is None or self.layout is None or self.metadata is None:
            return None
        try:
            _, state = self._read_authority(self.layout)
        except (OSError, ValueError, ProjectError):
            return None
        steps = 0
        while True:
            index = history.cursor - 1 - steps if undo else history.cursor + steps
            if not 0 <= index < len(history.entries):
                return None
            operation = history.entries[index]
            if not operation.reversible or operation.operation_type != "select":
                return None
            steps += 1
            superseded = any(
                later.parameters.get("cursor_at_append", position) <= index
                for position, later in enumerate(history.entries[index + 1 :], index + 1)
            )
            if superseded:  # undone, then replaced by a newer selection: skip it
                continue
            parameters = operation.parameters
            if parameters.get("pointer") not in _SELECTION_EVENTS:
                return None
            current = parameters.get("after" if undo else "before")
            if state.get(parameters["pointer"]) != current:
                return None  # selection changed outside history; never clobber it
            return steps, operation, state

    def _step(self, *, undo: bool) -> Operation | None:
        plan = self._plan(undo=undo)
        history = self.history
        if plan is None or history is None or self.metadata is None:
            return None
        steps, operation, state = plan
        pointer = operation.parameters["pointer"]
        current = operation.parameters.get("after" if undo else "before")
        target = operation.parameters.get("before" if undo else "after")
        events = state.get(_SELECTION_EVENTS[pointer], [])
        next_state = dict(state)
        next_state[pointer] = target
        next_state[_SELECTION_EVENTS[pointer]] = [
            *(events if isinstance(events, list) else []),
            {
                "project_revision": self.metadata.revision + 1,
                "previous_revision_id": current,
                "selected_revision_id": target,
                "actor_id": "studio-history",
                "reason": "undo" if undo else "redo",
            },
        ]
        self.commit_edit(next_state, expected_revision=self.metadata.revision)
        for _ in range(steps):
            history.undo() if undo else history.redo()
        self._notify()
        return operation

    @staticmethod
    def _write_new_bytes(target: Path, payload: bytes) -> None:
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}-", suffix=".tmp", dir=target.parent
        )
        try:
            with os.fdopen(fd, "wb") as handle:
                handle.write(payload)
                handle.flush()
                os.fsync(handle.fileno())
            os.link(temporary_name, target)
        except FileExistsError as error:
            raise ProjectError("immutable project artifact already exists") from error
        finally:
            Path(temporary_name).unlink(missing_ok=True)

    def import_reconstruction_camera_priors(
        self,
        workspace,
        *,
        use="initialization-only",
        per_image_use=None,
    ):
        """Consume PackScan camera priors through the project-owned workspace authority."""

        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        from packlab_core.reconstruction import CameraPriorUse

        from .reconstruction_workspace import ReconstructionWorkspaceManager

        if workspace.project_id != self.metadata.project_id:
            raise ProjectError("workspace belongs to another project")
        if workspace.path.parent != self.layout.path("working", "reconstruction"):
            raise ProjectError("workspace is outside the project reconstruction area")
        try:
            prior_use = CameraPriorUse(use)
        except ValueError as error:
            raise ProjectError("camera prior use mode is invalid") from error
        return ReconstructionWorkspaceManager(self.layout).import_camera_priors(
            workspace,
            use=prior_use,
            per_image_use=per_image_use,
        )

    def new_project(self, root: str | Path, name: str) -> ProjectMetadata:
        self._ensure_close_allowed()
        target = Path(root)
        if target.exists():
            raise ProjectError("project destination already exists")
        staging = target.parent / f".{target.name}.creating-{uuid.uuid4().hex}"
        try:
            layout = ProjectLayout.create(staging)
            now = _now()
            metadata = ProjectMetadata(
                str(uuid.uuid4()), name.strip() or "Untitled Project", now, now
            )
            self._write_metadata(layout, metadata)
            self._atomic_json(layout.path("working", "state.json"), {})
            self._write_authority(layout, metadata, {})
            os.replace(staging, target)
        except (OSError, ProjectLayoutError, ProjectError) as error:
            self._remove_staging(staging)
            raise ProjectError("project creation failed") from error
        lock = self._acquire_writer_lock(target)  # refused before closing the current one
        if self.metadata is not None:
            try:
                self.close(allow_active_jobs=True)
            except BaseException:
                lock.release()
                raise
        self._writer_lock = lock
        self.layout = ProjectLayout.open(target)
        self.metadata, _ = self._read_authority(self.layout)
        self._open_history()
        self.recovery = RecoveryManager(self.layout)
        self.recovery_items = self.recovery.inspect()
        self.recovery.mark_start()
        self._notify()
        return self.metadata

    def open_project(self, root: str | Path) -> ProjectMetadata:
        target = Path(root)
        try:
            layout = ProjectLayout.open(target)
            metadata, _ = self._read_authority(layout)
        except ProjectError:
            raise
        except (OSError, ValueError, ProjectLayoutError) as error:
            raise ProjectError(f"project cannot be opened: {error}") from error
        lock = self._acquire_writer_lock(layout.root)  # refused before closing anything
        try:
            self.close()
        except BaseException:
            lock.release()
            raise
        self._writer_lock = lock
        self.layout = layout
        self.metadata = metadata
        self._open_history()
        self.recovery = RecoveryManager(layout)
        self.recovery_items = self.recovery.inspect()
        self.recovery.mark_start()
        self._notify()
        return metadata

    def close(self, *, allow_active_jobs: bool = False) -> None:
        if (
            self.job_manager is not None
            and self.job_manager.active_jobs()
            and not allow_active_jobs
        ):
            raise ProjectBusyError("active jobs must finish or cancel before project close")
        if self.recovery is not None:
            self.recovery.mark_clean_close()
        if self._writer_lock is not None:
            self._writer_lock.release()
            self._writer_lock = None
        self.layout = None
        self.metadata = None
        self.history = None
        self.recovery = None
        self.recovery_items = ()
        self._notify()

    def accept_recovery(self, item_id: str) -> RecoveryItem | None:
        if self.recovery is None:
            return None
        item = self.recovery.accept(item_id)
        self.recovery_items = self.recovery.inspect()
        return item

    def discard_recovery(self, item_id: str) -> RecoveryItem | None:
        if self.recovery is None:
            return None
        item = self.recovery.discard(item_id)
        self.recovery_items = self.recovery.inspect()
        return item

    def commit_edit(
        self, state: dict[str, object], *, expected_revision: int | None = None
    ) -> ProjectMetadata:
        if self.layout is None or self.metadata is None:
            raise ProjectError("no project is open")
        disk_metadata, _ = self._read_authority(self.layout)
        if (
            disk_metadata.project_id != self.metadata.project_id
            or disk_metadata.revision != self.metadata.revision
        ):
            raise RevisionConflict("project metadata changed on disk")
        if expected_revision is not None and expected_revision != self.metadata.revision:
            raise RevisionConflict("editable state revision is stale")
        next_metadata = ProjectMetadata(
            self.metadata.project_id,
            self.metadata.name,
            self.metadata.created_at,
            _now(),
            self.metadata.schema_version,
            self.metadata.revision + 1,
        )
        authority_value = {
            "schema_version": AUTHORITY_SCHEMA_VERSION,
            "metadata": next_metadata.to_dict(),
            "state": state,
        }
        payload_size = len(
            (json.dumps(authority_value, sort_keys=True, separators=(",", ":")) + "\n").encode(
                "utf-8"
            )
        )
        try:
            free_bytes = self._free_space_reader(self.layout.root)
        except Exception as error:
            raise ProjectError("cannot verify free disk space before saving project") from error
        if type(free_bytes) is not int or free_bytes < 0:
            raise ProjectError("free disk space provider returned an invalid result")
        required_bytes = payload_size + self._PROJECT_WRITE_RESERVE_BYTES
        if free_bytes < required_bytes:
            raise ProjectError(
                f"insufficient disk space to save project; need at least {required_bytes} bytes free"
            )
        try:
            self._write_authority(self.layout, next_metadata, state)
        except OSError as error:
            if error.errno == errno.ENOSPC:
                raise ProjectError(
                    "insufficient disk space while saving project; previous revision is preserved"
                ) from error
            raise
        self._after_authority_publish(next_metadata, state)
        self._atomic_json(self.layout.path("working", "state.json"), state)
        self._write_metadata(self.layout, next_metadata)
        self.metadata = next_metadata
        self._notify()
        return next_metadata

    @classmethod
    def _read_authority(cls, layout: ProjectLayout) -> tuple[ProjectMetadata, dict[str, Any]]:
        authority = layout.path("working", "authority.json")
        if authority.exists():
            value = json.loads(authority.read_text(encoding="utf-8"))
            if (
                not isinstance(value, dict)
                or value.get("schema_version") != AUTHORITY_SCHEMA_VERSION
            ):
                raise ProjectError("project authority is malformed or unsupported")
            metadata = ProjectMetadata.from_dict(value.get("metadata"))
            state = value.get("state")
            if not isinstance(state, dict):
                raise ProjectError("project editable state is malformed")
            mirror_metadata = ProjectMetadata.from_dict(
                json.loads(layout.path("working", "project.json").read_text(encoding="utf-8"))
            )
            if (
                mirror_metadata.project_id != metadata.project_id
                or mirror_metadata.name != metadata.name
                or mirror_metadata.created_at != metadata.created_at
                or mirror_metadata.schema_version != metadata.schema_version
            ):
                raise ProjectError("project metadata identity does not match authority")
            mirror_state = json.loads(
                layout.path("working", "state.json").read_text(encoding="utf-8")
            )
            if not isinstance(mirror_state, dict):
                raise ProjectError("project editable state is malformed")
            if mirror_metadata.revision != metadata.revision or mirror_state != state:
                cls._atomic_json(layout.path("working", "state.json"), state)
                cls._write_metadata(layout, metadata)
            return metadata, state
        metadata = ProjectMetadata.from_dict(
            json.loads(layout.path("working", "project.json").read_text(encoding="utf-8"))
        )
        state_path = layout.path("working", "state.json")
        state = json.loads(state_path.read_text(encoding="utf-8")) if state_path.exists() else {}
        if not isinstance(state, dict):
            raise ProjectError("project editable state is malformed")
        return metadata, state

    @staticmethod
    def _acquire_writer_lock(root: Path) -> _ProjectWriterLock:
        try:
            return _ProjectWriterLock(root)
        except ProjectLockedError:
            raise
        except OSError as error:  # read-only folder and the like: say why, do not crash
            raise ProjectError(f"project cannot be opened for writing: {error}") from error

    def _ensure_close_allowed(self) -> None:
        if self.job_manager is not None and self.job_manager.active_jobs():
            raise ProjectBusyError("active jobs must finish or cancel before replacing the project")

    def _notify(self) -> None:
        for listener in tuple(self._listeners):
            listener(self.metadata)

    def _after_authority_publish(
        self, _metadata: ProjectMetadata, _state: dict[str, object]
    ) -> None:
        """Failure-injection seam; the authority file is already recoverable here."""

    @staticmethod
    def _write_metadata(layout: ProjectLayout, metadata: ProjectMetadata) -> None:
        target = layout.path("working", "project.json")
        fd, temporary_name = tempfile.mkstemp(prefix=".project-", suffix=".tmp", dir=target.parent)
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(metadata.to_dict(), handle, sort_keys=True, separators=(",", ":"))
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, target)
        finally:
            Path(temporary_name).unlink(missing_ok=True)

    @staticmethod
    def _write_authority(
        layout: ProjectLayout, metadata: ProjectMetadata, state: dict[str, object]
    ) -> None:
        ProjectManager._atomic_json(
            layout.path("working", "authority.json"),
            {
                "schema_version": AUTHORITY_SCHEMA_VERSION,
                "metadata": metadata.to_dict(),
                "state": state,
            },
        )

    @staticmethod
    def _atomic_json(target: Path, value: object) -> None:
        fd, temporary_name = tempfile.mkstemp(
            prefix=f".{target.name}-", suffix=".tmp", dir=target.parent
        )
        try:
            with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(value, handle, sort_keys=True, separators=(",", ":"))
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_name, target)
        finally:
            Path(temporary_name).unlink(missing_ok=True)

    @staticmethod
    def _remove_staging(path: Path) -> None:
        if not path.exists():
            return
        for child in sorted(path.rglob("*"), reverse=True):
            if child.is_file() or child.is_symlink():
                child.unlink(missing_ok=True)
            elif child.is_dir():
                child.rmdir()
        path.rmdir()
