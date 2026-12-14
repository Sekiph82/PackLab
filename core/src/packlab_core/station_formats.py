"""PL-0536: automatic capture formats per device kind and the supported-camera list.

A capture format is what the run sets once and then keeps for all shots, so every photo of a
run looks alike: one lens, locked focus/exposure/white balance, a settle time after each move.
Values are starting defaults for a first test shot, not measured settings; the operator may
change them per run and the package records the values used (``as_settings``).

The supported-camera list is digiCamControl's own list (USB tethering for Canon and Nikon,
Wi-Fi only for Sony), with its source and retrieval date. Listed means listed by
digiCamControl, not tested by PackLab.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Final

CAPTURE_FORMAT_CONTRACT: Final = "packlab.station-capture-format.v1"
CAMERA_LIST_SOURCE: Final = "https://digicamcontrol.com/cameras"
CAMERA_LIST_RETRIEVED: Final = "2026-12-14"
CAMERA_LIST_NOTE: Final = (
    "Listed by digiCamControl, not tested by PackLab. The source page lists Canon EOS M50 twice;"
    " it appears once here. Model names are as the source writes them (Sony alpha spelled out)."
    " Not copied: Canon EOS M50 Mark II (missed when the list was taken; check the source) and"
    " the source's non-Canon/Nikon/Sony cameras (GoPro, Xiaomi Yi, Panono, Ricoh Theta). The"
    " source's 'Others' table is headed 'Only Wifi connection is supported*', so its models"
    " are marked 'check' rather than USB."
)


class CaptureFormatError(ValueError):
    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True, slots=True)
class CaptureFormat:
    device_kind: str  # "iphone" or "camera"
    lens: str
    focus: str
    exposure: str
    white_balance: str
    file_format: str
    settle_s: float
    iso: int | None = None
    shutter_s: float | None = None
    aperture_f: float | None = None
    white_balance_k: int | None = None
    shutter_hold_s: float | None = None  # edelkrone fire_shutter() fallback signal

    def __post_init__(self) -> None:
        if self.device_kind not in {"iphone", "camera"}:
            raise CaptureFormatError("device_kind_invalid")
        if not math.isfinite(self.settle_s) or not 0.2 <= self.settle_s <= 10.0:
            raise CaptureFormatError("settle_time_invalid")
        if self.device_kind == "camera":
            if self.iso is None or not 50 <= self.iso <= 25600:
                raise CaptureFormatError("iso_invalid")
            if self.shutter_s is None or not 1 / 8000 <= self.shutter_s <= 30.0:
                raise CaptureFormatError("shutter_invalid")
            if self.aperture_f is None or not 1.0 <= self.aperture_f <= 32.0:
                raise CaptureFormatError("aperture_invalid")
            if self.white_balance_k is None or not 2500 <= self.white_balance_k <= 10000:
                raise CaptureFormatError("white_balance_invalid")
            if self.shutter_hold_s is None or not 0.05 <= self.shutter_hold_s <= 2.0:
                raise CaptureFormatError("shutter_hold_invalid")

    def as_settings(self) -> dict[str, object]:
        """Settings for the run record; keys match ``station_package`` photo metadata."""
        settings: dict[str, object] = {
            "contract": CAPTURE_FORMAT_CONTRACT,
            "device_kind": self.device_kind,
            "lens": self.lens,
            "focus": self.focus,
            "exposure": self.exposure,
            "white_balance": self.white_balance,
            "file_format": self.file_format,
            "settle_s": self.settle_s,
            "values_are": "commanded_defaults_not_read_from_exif",
        }
        for key, value in (
            ("iso", self.iso),
            ("exposure_s", self.shutter_s),
            ("aperture_f", self.aperture_f),
            ("white_balance_k", self.white_balance_k),
            ("shutter_hold_s", self.shutter_hold_s),
        ):
            if value is not None:
                settings[key] = value
        return settings


IPHONE_FORMAT: Final = CaptureFormat(
    device_kind="iphone",
    lens="main_1x",
    focus="locked_after_first_shot",
    exposure="locked_after_first_shot",
    white_balance="locked_after_first_shot",
    file_format="jpeg",
    settle_s=1.0,
)
CAMERA_FORMAT: Final = CaptureFormat(
    device_kind="camera",
    lens="fixed_prime_or_fixed_zoom_position",
    focus="manual_set_once",
    exposure="manual",
    white_balance="fixed_kelvin",
    file_format="jpeg_plus_raw",
    settle_s=1.5,
    iso=100,
    shutter_s=1 / 125,
    aperture_f=8.0,
    white_balance_k=5500,
    shutter_hold_s=0.3,
)


def capture_format(device_kind: str) -> CaptureFormat:
    if device_kind == "iphone":
        return IPHONE_FORMAT
    if device_kind == "camera":
        return CAMERA_FORMAT
    raise CaptureFormatError("device_kind_invalid")


@dataclass(frozen=True, slots=True)
class SupportedCamera:
    make: str
    model: str
    control: bool
    live_view: bool
    bulb: bool
    record_video: bool

    @property
    def connection(self) -> str:
        if self.make == "Sony":
            return "wifi"
        return "check" if self.name in _OTHERS_TABLE else "usb"

    @property
    def name(self) -> str:
        return f"{self.make} {self.model}"


_OTHERS_TABLE: Final = frozenset(
    {
        "Canon G6",
        "Nikon Coolpix L830",
        "Nikon COOLPIX 5400",
        "Nikon Coolpix S5300",
        "Canon PowerShot G9",
    }
)

# (make, model, flags) with flags = Control, Live view, Bulb, Record video (Y/N), as listed.
_LISTED: Final = (
    ("Nikon", "D33", "YYNN"),
    ("Nikon", "D3s", "YYNN"),
    ("Nikon", "D3x", "YYNN"),
    ("Nikon", "D300", "YYNN"),
    ("Nikon", "D300S", "YYNN"),
    ("Nikon", "D3500", "YYNY"),
    ("Nikon", "D3400", "YYNY"),
    ("Nikon", "D3300", "YYNY"),
    ("Nikon", "D3200", "YYNN"),
    ("Nikon", "D3100", "YNNN"),
    ("Nikon", "D3000", "YNNN"),
    ("Nikon", "D4", "YYYY"),
    ("Nikon", "D40", "YNNN"),
    ("Nikon", "D5", "YYYY"),
    ("Nikon", "D500", "YYYY"),
    ("Nikon", "D5600", "YYYY"),
    ("Nikon", "D5500", "YYYY"),
    ("Nikon", "D5300", "YYYY"),
    ("Nikon", "D5200", "YYYY"),
    ("Nikon", "D5100", "YYNY"),
    ("Nikon", "D5000", "YYNN"),
    ("Nikon", "D60", "YNNN"),
    ("Nikon", "D600", "YYYY"),
    ("Nikon", "D610", "YYYY"),
    ("Nikon", "D700", "YYNN"),
    ("Nikon", "D750", "YYYY"),
    ("Nikon", "D7500", "YYYY"),
    ("Nikon", "D7200", "YYYY"),
    ("Nikon", "D7100", "YYYY"),
    ("Nikon", "D7000", "YYNN"),
    ("Nikon", "D80", "YNNN"),
    ("Nikon", "D810", "YYYY"),
    ("Nikon", "D810A", "YYYY"),
    ("Nikon", "D800", "YYYY"),
    ("Nikon", "D800E", "YYYY"),
    ("Nikon", "D850", "YYYY"),
    ("Nikon", "D90", "YYNN"),
    ("Nikon", "FC", "YYYY"),
    ("Nikon", "Df", "YYYY"),
    ("Nikon", "Z30", "YYYY"),
    ("Nikon", "Z50", "YYYY"),
    ("Nikon", "Z6", "YYYY"),
    ("Nikon", "Z6 II", "YYYN"),
    ("Nikon", "Z7", "YYYN"),
    ("Nikon", "Z9", "YYYN"),
    ("Canon", "EOS-1D Mark III", "YYYY"),
    ("Canon", "EOS-1D Mark IV", "YYYY"),
    ("Canon", "EOS-1D X Mark II", "YYYY"),
    ("Canon", "EOS-1D X Mark III", "YYYY"),
    ("Canon", "EOS 100D", "YYYY"),
    ("Canon", "EOS 1000D", "YYNN"),
    ("Canon", "EOS 1100D", "YYYY"),
    ("Canon", "EOS 1200D", "YYYY"),
    ("Canon", "EOS 1300D", "YYYY"),
    ("Canon", "EOS 200D", "YYYY"),
    ("Canon", "EOS 200D II", "YYYY"),
    ("Canon", "EOS 250D", "YYYY"),
    ("Canon", "EOS 2000D", "YYYY"),
    ("Canon", "EOS 40D", "YNNN"),
    ("Canon", "EOS 450D", "YNYN"),
    ("Canon", "EOS 4000D", "YYYY"),
    ("Canon", "EOS 5D Mark III", "YYYY"),
    ("Canon", "EOS 5D Mark IV", "YYYY"),
    ("Canon", "EOS 50D", "YYYY"),
    ("Canon", "EOS 500D", "YYYY"),
    ("Canon", "EOS 550D", "YYYY"),
    ("Canon", "EOS 6D", "YYYY"),
    ("Canon", "EOS 6D Mark II", "YYYY"),
    ("Canon", "EOS 60D", "YYYY"),
    ("Canon", "EOS 600D", "YYYY"),
    ("Canon", "EOS 7D", "YYYY"),
    ("Canon", "EOS 70D", "YYYY"),
    ("Canon", "EOS 77D", "YYYY"),
    ("Canon", "EOS 700D", "YYYY"),
    ("Canon", "EOS 760D", "YYYY"),
    ("Canon", "EOS 80D", "YYYY"),
    ("Canon", "EOS 800D", "YYYY"),
    ("Canon", "EOS 850D", "YYYY"),
    ("Canon", "EOS 90D", "YYYY"),
    ("Canon", "EOS M", "YNNN"),
    ("Canon", "EOS M50", "YNNN"),
    ("Canon", "EOS M6", "YNNN"),
    ("Canon", "EOS M6 Mark II", "YNNN"),
    ("Canon", "EOS M100", "YNNN"),
    ("Canon", "EOS M200", "YNNN"),
    ("Canon", "Rebel T3", "YYYY"),
    ("Canon", "Rebel T5", "YYYY"),
    ("Canon", "Rebel T6", "YYYY"),
    ("Canon", "EOS R", "YYYY"),
    ("Canon", "EOS R3", "YYYY"),
    ("Canon", "EOS R5", "YYYY"),
    ("Canon", "EOS R6", "YYYY"),
    ("Canon", "EOS R7", "YYYY"),
    ("Canon", "EOS R10", "YYYY"),
    ("Canon", "EOS Ra", "YYYY"),
    ("Canon", "EOS RP", "YYYY"),
    ("Canon", "PowerShot SX70 HS", "YYYY"),
    ("Canon", "PowerShot G5 X Mark II", "YYYY"),
    ("Canon", "PowerShot G7 X Mark III", "YYYY"),
    ("Sony", "Alpha 7", "YYNN"),
    ("Sony", "Alpha 7 II", "YYNN"),
    ("Sony", "Alpha 7R", "YYNN"),
    ("Sony", "Alpha 7R II", "YYNN"),
    ("Sony", "Alpha 7S", "YYNN"),
    ("Sony", "Alpha 5000", "YYNN"),
    ("Sony", "Alpha 5100", "YYNN"),
    ("Sony", "Alpha v6000", "YYNN"),
    ("Sony", "Alpha 6300", "YYNN"),
    ("Sony", "Alpha 6500", "YYNN"),
    ("Sony", "NEX-5R", "YYNN"),
    ("Sony", "NEX-5T", "YYNN"),
    ("Sony", "NEX-6", "YYNN"),
    ("Sony", "HX60", "YYNN"),
    ("Sony", "HX80", "YYNN"),
    ("Sony", "HX90", "YYNN"),
    ("Sony", "HX400", "YYNN"),
    ("Sony", "WX500", "YYNN"),
    ("Sony", "RX10 II", "YYNN"),
    ("Sony", "RX100 III", "YYNN"),
    ("Sony", "RX100 IV", "YYNN"),
    ("Sony", "RX100 V", "YYNN"),
    ("Sony", "FDR-X3000R", "YYNN"),
    ("Sony", "FDR-X1000V", "YYNN"),
    ("Sony", "HDR-AS50", "YYNN"),
    ("Sony", "HDR-AS300R", "YYNN"),
    ("Sony", "DSC-QX30", "YYNN"),
    ("Sony", "DSC-QX100", "YYNN"),
    ("Canon", "G6", "YNNN"),
    ("Nikon", "Coolpix L830", "YNNN"),
    ("Nikon", "COOLPIX 5400", "YNNN"),
    ("Nikon", "Coolpix S5300", "YNNN"),
    ("Canon", "PowerShot G9", "YNNN"),
)

SUPPORTED_CAMERAS: Final = tuple(
    SupportedCamera(make, model, *(flag == "Y" for flag in flags)) for make, model, flags in _LISTED
)


def find_cameras(query: str = "") -> tuple[SupportedCamera, ...]:
    """Cameras whose name contains every word of ``query`` (case-insensitive)."""
    words = query.casefold().split()
    return tuple(c for c in SUPPORTED_CAMERAS if all(w in c.name.casefold() for w in words))


__all__ = [
    "CAMERA_FORMAT",
    "CAMERA_LIST_NOTE",
    "CAMERA_LIST_RETRIEVED",
    "CAMERA_LIST_SOURCE",
    "CAPTURE_FORMAT_CONTRACT",
    "IPHONE_FORMAT",
    "SUPPORTED_CAMERAS",
    "CaptureFormat",
    "CaptureFormatError",
    "SupportedCamera",
    "capture_format",
    "find_cameras",
]
