"""PL-0535: station fields on PL-0429 remote capture (hub, receiver and a station run)."""

from __future__ import annotations

import json
import threading
from pathlib import Path

import pytest
from tests.transfer.test_remote_control import _call, _status, running  # noqa: F401

from packlab_core.camera_backend import CameraSession, PhoneRemoteCamera, StationShotFields
from packlab_core.rig_kinematics import ProductEnvelope, plan_station_run
from packlab_core.station_recipe import StationRecipe
from packlab_core.station_run import SIMULATED_GEOMETRY, RunState, StationRunner, simulated_rig
from packlab_studio.remote_control import RemoteControlError, RemoteControlHub, parse_status

SHOT = "station-shot:" + "c" * 64
FIELDS = StationShotFields(SHOT, 1, 7, 157.5, False)


def _hub() -> RemoteControlHub:
    hub = RemoteControlHub(is_active=lambda _: True)
    hub.next_command("d", timeout=0)  # the phone polled: it counts as connected
    return hub


def _result(command_id: str, **extra) -> dict[str, object]:
    value: dict[str, object] = {
        "command_id": command_id,
        "action": "capture",
        "outcome": "captured",
        "reasons": [],
        "message": "photo accepted",
    }
    value.update(extra)
    return value


def test_plain_command_wire_is_unchanged() -> None:
    hub = _hub()
    hub.issue("d", "capture")
    wire = hub.next_command("d", timeout=0)
    assert wire is not None
    assert set(wire) == {"message", "command_id", "action", "expires_in_ms"}


def test_station_command_wire_and_echo() -> None:
    hub = _hub()
    command = hub.issue("d", "capture", station=FIELDS.wire())
    assert command.station == FIELDS
    wire = hub.next_command("d", timeout=0)
    assert wire is not None and wire["station"] == FIELDS.wire()
    status = hub.report(
        "d", _status(last_result=_result(command.command_id, shot_id=SHOT, photo_id="5F2C-AB"))
    )
    assert status.last_result is not None
    assert (status.last_result.shot_id, status.last_result.photo_id) == (SHOT, "5F2C-AB")
    events = [entry for entry in hub.log if entry["event"] in {"issued", "result"}]
    assert events[0]["shot_id"] == SHOT and events[1]["photo_id"] == "5F2C-AB"


def test_result_without_echo_is_still_accepted_by_the_hub() -> None:
    # An older phone ignores the station fields; the camera (not the hub) refuses that photo.
    hub = _hub()
    command = hub.issue("d", "capture", station=FIELDS)
    hub.next_command("d", timeout=0)
    status = hub.report("d", _status(last_result=_result(command.command_id)))
    assert status.last_result is not None and status.last_result.shot_id is None


def test_echo_of_another_shot_is_refused() -> None:
    hub = _hub()
    command = hub.issue("d", "capture", station=FIELDS)
    hub.next_command("d", timeout=0)
    other = "station-shot:" + "d" * 64
    with pytest.raises(RemoteControlError, match="shot does not match"):
        hub.report("d", _status(last_result=_result(command.command_id, shot_id=other)))
    assert hub.log[-1]["event"] == "rejected_result" and hub.log[-1]["reason"] == "shot_mismatch"
    plain = _hub()
    issued = plain.issue("d", "capture")
    plain.next_command("d", timeout=0)
    with pytest.raises(RemoteControlError, match="shot does not match"):
        plain.report("d", _status(last_result=_result(issued.command_id, shot_id=SHOT)))


@pytest.mark.parametrize(
    "station",
    [
        {"shot_id": SHOT},  # keys missing
        {**FIELDS.wire(), "extra": 1},
        {**FIELDS.wire(), "ring_index": 65},
        {**FIELDS.wire(), "stop_index": -1},
        {**FIELDS.wire(), "platter_deg": 360.0},
        {**FIELDS.wire(), "top_down": "no"},
        {**FIELDS.wire(), "shot_id": "../etc"},
        [1, 2],
    ],
)
def test_bad_station_fields_are_refused_before_queueing(station) -> None:
    hub = _hub()
    with pytest.raises(RemoteControlError, match="station"):
        hub.issue("d", "capture", station=station)
    assert hub.next_command("d", timeout=0) is None  # nothing was queued


def test_station_fields_go_with_capture_only() -> None:
    with pytest.raises(RemoteControlError, match="capture only"):
        _hub().issue("d", "finish", station=FIELDS)


@pytest.mark.parametrize(
    "extra",
    [{"shot_id": "Bad Shot"}, {"photo_id": "../x"}, {"photo_id": 7}, {"station": "x"}],
)
def test_malformed_optional_result_keys_are_refused(extra) -> None:
    with pytest.raises(RemoteControlError, match="last_result"):
        parse_status(_status(last_result=_result("0" * 32, **extra)), received_at=0.0)


def test_station_round_trip_over_the_receiver(running) -> None:  # noqa: F811
    receiver, identity, token, device_id = running
    assert _call(receiver, identity, "/v1/control/next", token=token) == (204, None)
    command = receiver.control.issue(device_id, "capture", station=FIELDS.wire())
    code, value = _call(receiver, identity, "/v1/control/next", token=token)
    assert code == 200 and value["station"] == FIELDS.wire()
    result = _result(command.command_id, shot_id=SHOT, photo_id="9C1E-77")
    code, _ = _call(
        receiver, identity, "/v1/control/status", token=token, body=_status(last_result=result)
    )
    assert code == 200
    log = [json.loads(line) for line in (receiver.root / "remote-control-log.jsonl").open()]
    assert [entry["event"] for entry in log] == ["issued", "delivered", "result"]
    assert log[0]["shot_id"] == SHOT and log[2]["photo_id"] == "9C1E-77"


def test_station_run_through_the_hub_with_a_simulated_phone(tmp_path: Path) -> None:
    """A whole SYNTHETIC station run: StationRunner -> PhoneRemoteCamera -> hub -> phone."""
    hub = RemoteControlHub(is_active=lambda _: True)
    seen: list[dict[str, object]] = []
    stop = threading.Event()

    def phone() -> None:  # polls like the app and echoes the station shot it was given
        hub.report("p", _status())
        while not stop.is_set():
            wire = hub.next_command("p", timeout=0.2)
            if wire is None:
                continue
            seen.append(wire)
            station = wire["station"]
            assert isinstance(station, dict)
            extra = {"shot_id": station["shot_id"], "photo_id": f"PHOTO-{len(seen)}"}
            hub.report("p", _status(last_result=_result(str(wire["command_id"]), **extra)))

    worker = threading.Thread(target=phone, daemon=True)
    worker.start()
    try:
        recipe = StationRecipe.create((20.0,), 3)  # 1 ring x 3 stops + top-down
        plan = plan_station_run(recipe, SIMULATED_GEOMETRY, ProductEnvelope(80.0, 400.0))
        camera = PhoneRemoteCamera(hub, "p", poll_s=0.01)
        while not hub.connected("p") or hub.status("p") is None:
            threading.Event().wait(0.01)
        camera.prepare(CameraSession(tmp_path / "run"))
        runner = StationRunner(simulated_rig(), camera, plan, tmp_path / "run")
        runner.home()
        assert runner.run() is RunState.COMPLETE
    finally:
        stop.set()
        worker.join(5)
    shots = [progress.shot for progress in runner.shots]
    assert [w["station"]["shot_id"] for w in seen] == [s.shot_id for s in shots]
    assert seen[-1]["station"]["top_down"] is True
    for progress, number in zip(runner.shots, range(1, len(shots) + 1), strict=True):
        assert progress.record is not None
        assert progress.record.photo.detail["photo_id"] == f"PHOTO-{number}"
