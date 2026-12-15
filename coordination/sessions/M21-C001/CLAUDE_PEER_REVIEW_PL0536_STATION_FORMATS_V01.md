# CLAUDE_PEER_REVIEW PL-0536 station capture formats and supported cameras V01

- Reviewer: Claude Code independent peer reviewer (subagent). It did not write the implementation and did not change source or TASKS.md.
- Subject: commit `3e3a50eb`, which adds `core/src/packlab_core/station_formats.py` and `tests/core/test_station_formats.py` and changes the plan doc (PL-0536 As built). Compared with the TASKS.md line 1041 and the plan section.
- Verdict: **PASS_WITH_FOLLOWUPS**

## Evidence run by this reviewer
- `pytest -q tests/core/test_station_package.py tests/core/test_station_formats.py tests/packscan`: 110 passed, exit 0. `ruff check` and `ruff format --check`: clean.
- **Source cross-check:** I fetched https://digicamcontrol.com/cameras once (home network, not the phone hotspot), parsed it in a scratch dir and then deleted it. I compared all 132 `_LISTED` entries with the source table (by name, with the alpha sign written out):
  - every entry exists in the source;
  - all four Control/Live view/Bulb/Record video flags match for every entry;
  - the duplicate "Canon EOS M50" is present in the source as the note says;
  - unusual names come straight from the source and are not PackLab typos ("Nikon D33", "Nikon FC", "Sony α v6000", "Canon EOS 200D II").
- **as_settings into station_package:** `write_station_package(..., settings=CAMERA_FORMAT.as_settings())` produces a schema-valid photos.json with exposure 0.008 s, ISO 100 and 5500 K, all `available/operator`, and focal length `not_recorded`. `IPHONE_FORMAT.as_settings()` has no numeric keys, so every value is `not_recorded`. The keys `exposure_s`, `iso` and `white_balance_k` match `station_package._measurement`. The extra string keys (contract, focus, ...) are ignored by photos.json and kept in station.json `capture_settings`.

## Findings

### P2-1 (follow-up for the task that wires formats into a run: PL-0530/PL-0537) Defaults would be recorded as per-photo measured values
`station_formats.py` `as_settings()` (lines 66-88) marks the values `values_are: commanded_defaults_not_read_from_exif`, but `station_package._measurement` writes them into photos.json as `status: available, source: operator`. No PackLab code applies these values to the camera; the operator sets them on the body or in digiCamControl. If the camera is left in auto, the package would claim ISO 100, 1/125 s and 5500 K for every photo.

This is not a defect in PL-0536 itself, which only defines the defaults and is labelled honestly. The caller that passes `as_settings()` to `write_station_package` must first require operator confirmation that the values were applied, or pass only confirmed values. The alternative is a source that exists in the photo-metadata schema, such as `unknown`, until EXIF reading exists.

### P3-1 Undisclosed omissions from the source list
The source table has 143 distinct names, and these 11 are not included:
- Canon "EOS M50 Mark II" (Canon section, written without "Canon")
- GoPro Hero 5–11 (7 models; the source says Wi-Fi, USB for 9–11)
- Xiaomi Yi Action Camera*, Panono* and Ricoh Theta* ("Others", Wi-Fi)

Excluding non-Canon/Nikon/Sony action and 360 cameras fits the plan ("Canon and Nikon over USB, Sony over Wi-Fi"). However, `CAMERA_LIST_NOTE` only mentions the M50 duplicate, and the EOS M50 Mark II is a Canon camera that was dropped. Add the M50 Mark II, or state in the note which entries were excluded and why.

### P3-2 Connection rule for the "Others" section
`SupportedCamera.connection` (lines 133-135) returns `usb` for every non-Sony make. In the source, Canon G6, Nikon Coolpix L830, COOLPIX 5400, Coolpix S5300 and Canon PowerShot G9 sit in an "Others" table headed "Only Wifi connection is supported*". The asterisk most likely refers only to the starred entries (Xiaomi, Panono, Theta), and the G9 and COOLPIX 5400 predate Wi-Fi, so USB is plausible. Still, the list states this as fact where the source is ambiguous. Mark these five as `unconfirmed` or explain in the note.

### P3-3 Validation and test gaps
- `CaptureFormat.__post_init__` checks numeric ranges but not types:
  - an ISO like 100.5 passes the format but fails later in `station_package` with `capture_setting_invalid`;
  - a non-numeric `settle_s` raises `TypeError`;
  - `bool` passes as an int.
- No test checks the `as_settings()` key contract against `station_package`. The docstring claims it, but a key rename would not be caught. Add a test that writes a small package with `CAMERA_FORMAT.as_settings()` and checks the photos.json values.
- `test_camera_format_values_are_checked` covers only `iso_invalid` and `settle_time_invalid`. These codes have no test: shutter, aperture, white balance, shutter hold, `device_kind_invalid` in `__post_init__`.
- The test pins the count at 132 and checks the source URL prefix, but no test checks the retrieval date. That is acceptable for static data.

## Honesty, licence and public-repo checks (OK)
- The module docstring, `CAMERA_LIST_NOTE` and the plan say "Listed by digiCamControl, not tested by PackLab". The format values are "starting defaults for a first test shot, not measured". No camera, tether or exposure claim is made.
- The list is a factual table of model names and capability flags, with source URL and retrieval date. No digiCamControl code or assets are copied. There are no personal paths, suppliers or secrets in the diff.
- The plan As-built text matches the code (values, 132 cameras, one duplicate dropped, Sony Wi-Fi).

## Disposition
PASS_WITH_FOLLOWUPS. PL-0536 can be accepted as a guide/data task. P2-1 must be closed by whichever task first passes `as_settings()` into a real run package. P3-1–P3-3 are small data and test clean-ups.
