"""PL-0528: camera backends for the capture station (iPhone, tethered camera, hot folder, fake).

``CameraBackend``: ``prepare(session)``, ``shoot(shot_id, timeout_s) -> CapturedPhoto``,
``finish()``. A refusal raises ``CameraRefusal`` with a code; the run stops on it (PL-0532),
it never loops on retries by itself.

* ``FakeCamera``: deterministic synthetic PNG per shot for CI; labelled SYNTHETIC.
* ``HotFolderCamera``: vendor-neutral. A trigger fires the camera (edelkrone ``fire_shutter``
  through its shutter cable, a tether tool, or the operator) and the camera saves into a
  watched folder (tether software, Wi-Fi/FTP, card reader). Exactly one new image per shot is
  required; a RAW file with the same name is kept beside it; a missing or an extra image is a
  refusal. Files are copied into the run folder, never moved or deleted.
* ``digicamcontrol_trigger``: a ``HotFolderCamera`` trigger that runs digiCamControl's
  command-line remote (``CameraControlRemoteCmd.exe /c capture``). The command names come from
  the digiCamControl documentation and are NOT yet checked on a real camera (owner camera not
  bought); the tethered path stays unaccepted until it is.
* ``PhoneRemoteCamera``: the PL-0429 remote control. Studio queues ``capture`` and waits for
  the phone's result for that command. The photo itself arrives with the phone's package, so
  the result has no file. With station fields set (PL-0535: shot id, ring, stop, platter
  angle, top-down) the command carries them, the phone stores them with the photo and echoes
  the shot id (and its photo id); a phone that does not echo them is refused.

Only Fake and HotFolder are accepted without hardware.
"""

from __future__ import annotations

import hashlib
import math
import re
import shutil
import struct
import subprocess
import time
import zlib
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Protocol

CAMERA_BACKEND_CONTRACT = "packlab.station-camera-backend.v1"
IMAGE_EXTENSIONS = (".jpg", ".jpeg", ".heic", ".png")
RAW_EXTENSIONS = (".cr2", ".cr3", ".nef", ".arw", ".dng", ".raf", ".orf", ".rw2")


class CameraRefusal(RuntimeError):
    """The shot was not taken or cannot be paired; ``code`` names why."""

    def __init__(self, code: str, detail: str = "") -> None:
        super().__init__(f"{code}: {detail}" if detail else code)
        self.code = code
        self.detail = detail


@dataclass(frozen=True, slots=True)
class CameraSession:
    run_dir: Path
    settings: Mapping[str, object] = field(default_factory=dict)  # capture format (PL-0536)


@dataclass(frozen=True, slots=True)
class CapturedPhoto:
    shot_id: str
    backend: str
    path: Path | None  # None when the file arrives later (phone package)
    sha256: str | None
    size_bytes: int | None
    captured_at: float
    raw_path: Path | None = None
    synthetic: bool = False
    detail: Mapping[str, object] = field(default_factory=dict)

    def as_dict(self) -> dict[str, object]:
        return {
            "shot_id": self.shot_id,
            "backend": self.backend,
            "file": self.path.name if self.path else None,
            "sha256": self.sha256,
            "size_bytes": self.size_bytes,
            "captured_at": self.captured_at,
            "raw_file": self.raw_path.name if self.raw_path else None,
            "synthetic": self.synthetic,
            **({"detail": dict(self.detail)} if self.detail else {}),
        }


#: PL-0535 wire bounds for the station fields of a phone ``capture`` command (the phone
#: checks the same bounds and refuses a command outside them).
STATION_SHOT_ID = re.compile(r"^[a-z0-9][a-z0-9_.:-]{0,95}$")
STATION_MAX_RING_INDEX = 64
STATION_MAX_STOP_INDEX = 1023


@dataclass(frozen=True, slots=True)
class StationShotFields:
    """PL-0535: what Studio tells the phone about one station shot (stored with the photo).

    ``platter_deg`` is clockwise from the platter reference, in [0, 360): the angle the rig
    reported after its move when it reported one, else the planned angle.
    """

    shot_id: str
    ring_index: int
    stop_index: int
    platter_deg: float
    top_down: bool

    def __post_init__(self) -> None:
        if not isinstance(self.shot_id, str) or not STATION_SHOT_ID.fullmatch(self.shot_id):
            raise CameraRefusal("station_fields_invalid", "shot_id")
        for name, top in (
            ("ring_index", STATION_MAX_RING_INDEX),
            ("stop_index", STATION_MAX_STOP_INDEX),
        ):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= top:
                raise CameraRefusal("station_fields_invalid", name)
        angle = self.platter_deg
        if (
            isinstance(angle, bool)
            or not isinstance(angle, (int, float))
            or not math.isfinite(angle)
            or not 0.0 <= angle < 360.0
        ):
            raise CameraRefusal("station_fields_invalid", "platter_deg")
        if not isinstance(self.top_down, bool):
            raise CameraRefusal("station_fields_invalid", "top_down")

    @classmethod
    def from_shot(cls, shot: Any, platter_reported: float | None = None) -> StationShotFields:
        """From a ``station_recipe.StationShot``; a reported angle is wrapped into [0, 360)."""
        angle = shot.platter_deg
        if platter_reported is not None and not shot.top_down and math.isfinite(platter_reported):
            angle = round(float(platter_reported) % 360.0, 6) % 360.0
        return cls(shot.shot_id, shot.ring_index, shot.stop_index, float(angle), shot.top_down)

    def wire(self) -> dict[str, object]:
        return {
            "shot_id": self.shot_id,
            "ring_index": self.ring_index,
            "stop_index": self.stop_index,
            "platter_deg": float(self.platter_deg),
            "top_down": self.top_down,
        }


class CameraBackend(Protocol):
    name: str

    def prepare(self, session: CameraSession) -> None: ...
    def shoot(self, shot_id: str, timeout_s: float) -> CapturedPhoto: ...
    def finish(self) -> None: ...


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _timeout(value: float) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise CameraRefusal("timeout_invalid")
    if not math.isfinite(value) or not 0.0 < value <= 600.0:
        raise CameraRefusal("timeout_invalid")
    return float(value)


def _prepare_run_dir(run_dir: Path) -> None:
    """A run folder starts empty of photos: a second prepare must never overwrite a run."""
    run_dir.mkdir(parents=True, exist_ok=True)
    if any(
        entry.suffix.lower() in IMAGE_EXTENSIONS + RAW_EXTENSIONS for entry in run_dir.iterdir()
    ):
        raise CameraRefusal("run_folder_not_empty", run_dir.name)


def _image_complete(path: Path) -> bool:
    """Cheap completeness check: a non-empty file whose format markers are both present."""
    size = path.stat().st_size
    if size == 0:
        return False
    suffix = path.suffix.lower()
    with path.open("rb") as handle:
        head = handle.read(8)
        handle.seek(max(0, size - 12))
        tail = handle.read()
    if suffix in (".jpg", ".jpeg"):
        if head[:2] != b"\xff\xd8" or tail.rstrip(b"\x00")[-2:] != b"\xff\xd9":
            return False
        # A file cut right after its embedded thumbnail also ends in FFD9: the main image
        # must have its own scan data after the thumbnail's end.
        data = path.read_bytes()
        first_end, last_scan = data.find(b"\xff\xd9"), data.rfind(b"\xff\xda")
        if data.count(b"\xff\xd8") > 1:  # embedded thumbnail: a scan must follow its end
            return last_scan > first_end
        return last_scan != -1
    if suffix == ".png":
        return head == b"\x89PNG\r\n\x1a\n" and tail[-8:-4] == b"IEND"
    return size >= 64  # HEIC: no cheap end marker; size and the stable polls must do


def _safe_stem(shot_id: str) -> str:
    keep = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in shot_id)
    return keep[:80] or "shot"


# -- fake ------------------------------------------------------------------------------
def _png(width: int, height: int, pixels: bytes, comment: str = "") -> bytes:
    def chunk(kind: bytes, data: bytes) -> bytes:
        return (
            struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
        )

    rows = b"".join(b"\x00" + pixels[y * width : (y + 1) * width] for y in range(height))
    header = struct.pack(">IIBBBBB", width, height, 8, 0, 0, 0, 0)  # 8-bit greyscale
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"tEXt", b"Comment\x00" + comment.encode("ascii", "replace"))
        + chunk(b"IDAT", zlib.compress(rows))
        + chunk(b"IEND", b"")
    )


class FakeCamera:
    """Synthetic camera for CI: a shaded upright cylinder with one mark that turns per shot."""

    name = "fake"

    def __init__(self, *, seed: int = 0, size: tuple[int, int] = (96, 72)) -> None:
        self._seed, self._size = seed, size
        self._session: CameraSession | None = None
        self._count = 0
        self.fail_on_shot: int | None = None  # 1-based, for fault tests

    def prepare(self, session: CameraSession) -> None:
        _prepare_run_dir(session.run_dir)
        self._session, self._count = session, 0

    def shoot(self, shot_id: str, timeout_s: float) -> CapturedPhoto:
        if self._session is None:
            raise CameraRefusal("camera_not_prepared")
        _timeout(timeout_s)
        self._count += 1
        if self.fail_on_shot == self._count:
            raise CameraRefusal("camera_refused", "injected")
        width, height = self._size
        phase = int(hashlib.sha256(f"{self._seed}:{shot_id}".encode()).hexdigest(), 16) % 360
        pixels = bytearray(width * height)
        for y in range(height):
            for x in range(width):
                u = (x - width / 2) / (width * 0.25)
                if abs(u) <= 1.0 and height * 0.15 <= y <= height * 0.9:
                    angle = math.degrees(math.asin(u)) + phase
                    mark = 60 if abs(((angle + 180) % 360) - 180) < 12 else 0
                    pixels[y * width + x] = max(0, int(200 * math.sqrt(1 - u * u)) - mark)
                else:
                    pixels[y * width + x] = 235
        path = self._session.run_dir / f"{self._count:03d}_{_safe_stem(shot_id)}.png"
        comment = f"SYNTHETIC PackLab FakeCamera seed={self._seed} shot={shot_id}"
        path.write_bytes(_png(width, height, bytes(pixels), comment))
        return CapturedPhoto(
            shot_id,
            self.name,
            path,
            _sha256(path),
            path.stat().st_size,
            time.time(),
            synthetic=True,
        )

    def finish(self) -> None:
        self._session = None


# -- hot folder ---------------------------------------------------------------------------
class HotFolderCamera:
    """Trigger the camera, then pair exactly one new image in the watched folder to the shot."""

    name = "hot-folder"

    def __init__(
        self,
        watch_dir: Path,
        *,
        trigger: Callable[[], None] | None = None,
        poll_s: float = 0.2,
        stable_polls: int = 2,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self.watch_dir = Path(watch_dir)
        self._trigger, self._poll, self._stable = trigger, poll_s, stable_polls
        self._clock, self._sleep = clock, sleeper
        self._seen: set[str] = set()
        self._session: CameraSession | None = None
        self._count = 0

    def _listing(self) -> dict[str, int]:
        if not self.watch_dir.is_dir():
            raise CameraRefusal("watch_folder_missing", str(self.watch_dir.name))
        return {
            entry.name: entry.stat().st_size
            for entry in self.watch_dir.iterdir()
            if entry.is_file()
            and entry.suffix.lower() in IMAGE_EXTENSIONS + RAW_EXTENSIONS
            and not entry.name.startswith("._")  # macOS resource-fork companions
        }

    def prepare(self, session: CameraSession) -> None:
        if session.run_dir.resolve() == self.watch_dir.resolve():
            raise CameraRefusal("run_folder_is_watch_folder")
        _prepare_run_dir(session.run_dir)
        self._seen = set(self._listing())  # files already there are never paired
        self._session, self._count = session, 0

    def shoot(self, shot_id: str, timeout_s: float) -> CapturedPhoto:
        if self._session is None:
            raise CameraRefusal("camera_not_prepared")
        timeout_s = _timeout(timeout_s)
        unseen = sorted(set(self._listing()) - self._seen)  # also: the folder must exist
        if unseen:  # a late or stray file would be paired to this shot: stop instead
            raise CameraRefusal("unexpected_photo_before_trigger", ",".join(unseen))
        if self._trigger is not None:
            try:
                self._trigger()
            except CameraRefusal:
                raise
            except Exception as error:  # noqa: BLE001 - a trigger failure is a refusal
                raise CameraRefusal("trigger_failed", type(error).__name__) from error
        deadline = self._clock() + timeout_s
        last: dict[str, int] | None = None
        steady = 0
        while True:
            listing = {k: v for k, v in self._listing().items() if k not in self._seen}
            images = [n for n in listing if Path(n).suffix.lower() in IMAGE_EXTENSIONS]
            if len(images) > 1:
                raise CameraRefusal("extra_photo", ",".join(sorted(images)))
            if images and listing == last:
                steady += 1
            else:
                steady = 0
            last = listing
            if images and steady >= self._stable and _image_complete(self.watch_dir / images[0]):
                break
            if self._clock() >= deadline:
                raise CameraRefusal("photo_missing")
            self._sleep(self._poll)
        self._count += 1
        image = images[0]
        stem = Path(image).stem
        raws = [n for n in listing if Path(n).stem == stem and n != image]
        if len(raws) > 1:
            raise CameraRefusal("extra_photo", ",".join(sorted(raws)))
        stray = set(listing) - {image, *raws}
        if stray:
            raise CameraRefusal("extra_photo", ",".join(sorted(stray)))
        self._seen.update(listing)
        target_stem = f"{self._count:03d}_{_safe_stem(shot_id)}"
        target = self._session.run_dir / (target_stem + Path(image).suffix.lower())
        source_sha = _sha256(self.watch_dir / image)
        shutil.copy2(self.watch_dir / image, target)
        if _sha256(target) != source_sha:
            raise CameraRefusal("copy_mismatch", image)
        raw_target = None
        if raws:
            raw = raws[0]
            raw_target = self._session.run_dir / (target_stem + Path(raw).suffix.lower())
            shutil.copy2(self.watch_dir / raw, raw_target)
        return CapturedPhoto(
            shot_id,
            self.name,
            target,
            _sha256(target),
            target.stat().st_size,
            time.time(),
            raw_path=raw_target,
            # captured_at above is when PackLab paired the file, not the camera's own time.
            detail={"source_file": image, "captured_at_is": "pairing_time"},
        )

    def finish(self) -> None:
        self._session = None


def digicamcontrol_trigger(
    remote_cmd_exe: Path,
    *,
    runner: Callable[..., Any] = subprocess.run,
    timeout_s: float = 20.0,
) -> Callable[[], None]:
    """Trigger for ``HotFolderCamera``: digiCamControl's remote ``/c capture`` (unverified)."""
    exe = Path(remote_cmd_exe)
    if not exe.is_absolute():
        raise CameraRefusal("digicamcontrol_path_not_absolute")

    def fire() -> None:
        try:
            done = runner(
                [str(exe), "/c", "capture"],
                capture_output=True,
                text=True,
                timeout=timeout_s,
                check=False,
            )
        except FileNotFoundError as error:
            raise CameraRefusal("digicamcontrol_not_found") from error
        except subprocess.TimeoutExpired as error:
            raise CameraRefusal("digicamcontrol_timeout") from error
        if getattr(done, "returncode", 1) != 0:
            raise CameraRefusal("digicamcontrol_failed", str(getattr(done, "returncode", "")))

    return fire


def edelkrone_shutter_trigger(device: Any) -> Callable[[], None]:
    """Trigger for ``HotFolderCamera``: the head's shutter-cable signal (``fire_shutter``).

    The SDK does not report the shot (only that the signal was sent), so pairing still relies
    on the new file in the watched folder.
    """

    def fire() -> None:
        device.settings.fire_shutter()

    return fire


# -- phone ---------------------------------------------------------------------------------
class PhoneRemoteCamera:
    """PL-0429 remote control: ``capture`` per shot, result read from the phone's status."""

    name = "phone-remote"

    def __init__(
        self,
        hub: Any,
        device_id: str,
        *,
        poll_s: float = 0.2,
        clock: Callable[[], float] = time.monotonic,
        sleeper: Callable[[float], None] = time.sleep,
    ) -> None:
        self._hub, self._device = hub, device_id
        self._poll, self._clock, self._sleep = poll_s, clock, sleeper
        self._session: CameraSession | None = None
        self._station: StationShotFields | None = None

    def prepare(self, session: CameraSession) -> None:
        status = self._hub.status(self._device)
        if not self._hub.connected(self._device):
            raise CameraRefusal("phone_not_connected")
        if status is None or not status.scan_active or not status.control_enabled:
            raise CameraRefusal("phone_control_not_enabled")
        self._session = session

    def set_station_shot(self, fields: StationShotFields | None) -> None:
        """PL-0535: station fields for the next ``shoot`` (used once, for that shot only)."""
        self._station = fields

    def shoot(self, shot_id: str, timeout_s: float) -> CapturedPhoto:
        station, self._station = self._station, None  # one shot only, even on a refusal
        if self._session is None:
            raise CameraRefusal("camera_not_prepared")
        timeout_s = _timeout(timeout_s)  # checked before the phone takes a photo
        if station is not None and station.shot_id != shot_id:
            raise CameraRefusal("station_shot_mismatch", shot_id)
        try:
            if station is None:  # exactly the PL-0429 command, no station fields
                command = self._hub.issue(self._device, "capture")
            else:
                command = self._hub.issue(self._device, "capture", station=station.wire())
        except Exception as error:  # noqa: BLE001 - RemoteControlError and kin
            raise CameraRefusal(str(getattr(error, "code", "phone_issue_failed"))) from error
        deadline = self._clock() + timeout_s
        while True:
            status = self._hub.status(self._device)
            result = None if status is None else status.last_result
            if result is not None and result.command_id == command.command_id:
                if result.outcome != "captured":
                    raise CameraRefusal("phone_" + result.outcome, ",".join(result.reasons))
                echoed = getattr(result, "shot_id", None)
                if station is not None and echoed != station.shot_id:
                    # An app without station mode took a photo without the station fields.
                    raise CameraRefusal("phone_station_mode_unsupported", shot_id)
                detail: dict[str, object] = {
                    "command_id": command.command_id,
                    "coverage_captured": status.coverage_captured,
                    "file": "arrives_with_phone_package",
                }
                if station is not None:
                    detail["station"] = station.wire()
                    photo_id = getattr(result, "photo_id", None)
                    if photo_id:
                        detail["photo_id"] = photo_id
                return CapturedPhoto(
                    shot_id, self.name, None, None, None, time.time(), detail=detail
                )
            if self._clock() >= deadline:
                raise CameraRefusal("phone_result_timeout")
            self._sleep(self._poll)

    def finish(self) -> None:
        self._session = None


def run_folder_manifest(photos: Sequence[CapturedPhoto]) -> dict[str, object]:
    """JSON-ready record of a run's photos, in capture order."""
    return {
        "contract": CAMERA_BACKEND_CONTRACT,
        "photo_count": len(photos),
        "synthetic": any(photo.synthetic for photo in photos),
        "photos": [photo.as_dict() for photo in photos],
    }


__all__ = [
    "CAMERA_BACKEND_CONTRACT",
    "IMAGE_EXTENSIONS",
    "RAW_EXTENSIONS",
    "CameraBackend",
    "CameraRefusal",
    "CameraSession",
    "CapturedPhoto",
    "FakeCamera",
    "HotFolderCamera",
    "PhoneRemoteCamera",
    "StationShotFields",
    "digicamcontrol_trigger",
    "edelkrone_shutter_trigger",
    "run_folder_manifest",
]
