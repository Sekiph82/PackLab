"""PL-0536: capture formats and the digiCamControl supported-camera list."""

from __future__ import annotations

import dataclasses

import pytest

from packlab_core.station_formats import (
    CAMERA_FORMAT,
    CAMERA_LIST_SOURCE,
    IPHONE_FORMAT,
    SUPPORTED_CAMERAS,
    CaptureFormatError,
    capture_format,
    find_cameras,
)


def test_formats_are_complete_for_both_device_kinds() -> None:
    assert capture_format("iphone") is IPHONE_FORMAT and capture_format("camera") is CAMERA_FORMAT
    phone = IPHONE_FORMAT.as_settings()
    assert phone["lens"] == "main_1x" and phone["focus"] == "locked_after_first_shot"
    camera = CAMERA_FORMAT.as_settings()
    for key in ("iso", "exposure_s", "aperture_f", "white_balance_k", "shutter_hold_s"):
        assert key in camera
    assert camera["exposure"] == "manual" and camera["focus"] == "manual_set_once"
    with pytest.raises(CaptureFormatError, match="device_kind_invalid"):
        capture_format("android")


def test_camera_format_values_are_checked() -> None:
    with pytest.raises(CaptureFormatError, match="iso_invalid"):
        dataclasses.replace(CAMERA_FORMAT, iso=None)
    with pytest.raises(CaptureFormatError, match="settle_time_invalid"):
        dataclasses.replace(IPHONE_FORMAT, settle_s=float("nan"))


def test_supported_list_has_no_duplicates_and_every_entry_a_connection() -> None:
    names = [camera.name for camera in SUPPORTED_CAMERAS]
    assert len(names) == len(set(names)) == 132
    assert CAMERA_LIST_SOURCE.startswith("https://digicamcontrol.com/")
    assert {c.connection for c in SUPPORTED_CAMERAS} == {"usb", "wifi", "check"}
    assert sum(c.connection == "check" for c in SUPPORTED_CAMERAS) == 5
    assert all(c.connection == "wifi" for c in SUPPORTED_CAMERAS if c.make == "Sony")
    assert all(c.control for c in SUPPORTED_CAMERAS)
    assert all(name.isascii() for name in names)


def test_search_finds_models_by_words() -> None:
    assert [c.name for c in find_cameras("eos r6")] == ["Canon EOS R6"]
    assert {c.make for c in find_cameras("z6")} == {"Nikon"}
    assert len(find_cameras("")) == len(SUPPORTED_CAMERAS)
