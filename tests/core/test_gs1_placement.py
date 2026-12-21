"""PL-0518 GS1 placement on synthetic ERP projections and dielines (no real GTINs or SKUs)."""

from __future__ import annotations

import json
import math
from pathlib import Path

import pytest
from tests.core.test_print_fit import BACK, _dieline

from packlab_core import erp_contract as ec
from packlab_core.erp_contract import FeedProjection
from packlab_core.erp_sync import records_of, save_projection
from packlab_core.gs1_placement import (
    ERP_BARCODE_TYPES,
    ERP_UNSUPPORTED_BARCODE_TYPES,
    Gs1Error,
    Gtin,
    gs1_check_digit,
    gs1_symbol,
    gtin_from_projection,
    main,
    place_gs1_symbol,
    validate_gtin,
)
from packlab_core.label_metric_surface_binding import LabelDielineRevision
from packlab_core.print_fit import PrintElement, load_print_fit_rules

COMPANY = "0b5c2f4e-7a1d-4e6b-9c3a-2f8e1d4c6a01"
EAN13 = "4006381333931"  # widely published EAN-13 example
REPO = Path(__file__).resolve().parents[2]
RULES = load_print_fit_rules()  # the owner-confirmed standard defaults (PL-0519)


# Synthetic fixture only: picks a matching ERP barcode_type for a test GTIN.
TYPE_BY_LENGTH = {13: "EAN13", 12: "UPC_A", 14: "ITF14"}


def _projection(
    *products: tuple[str, dict[str, object], bool],
    barcodes: tuple[tuple[str, dict[str, object], bool], ...] = (),
) -> FeedProjection:
    projection = FeedProjection(COMPANY)
    for record_id, data, active in products:
        projection.records[("product", record_id)] = {"version": 3, "active": active, "data": data}
    for record_id, data, active in barcodes:
        projection.records[("product_barcode", record_id)] = {
            "version": 5,
            "active": active,
            "data": data,
        }
    return projection


def _barcode(gtin: object = EAN13, **changes: object) -> dict[str, object]:
    """A contract 1.4.0 product_barcode data payload for product p-1."""
    default = TYPE_BY_LENGTH.get(len(gtin) if isinstance(gtin, str) else 13, "EAN13")
    data: dict[str, object] = {
        "product_id": "p-1",
        "gtin": gtin,
        "barcode_type": default,
        "packaging_level": "UNIT",
        "carton_gtin": None,
        "pallet_gtin": None,
        "is_active": True,
    }
    return {**data, **changes}


def _with_barcode(*barcodes: dict[str, object]) -> FeedProjection:
    product = ("p-1", {"sku": "SKU-1", "barcode": EAN13}, True)
    return _projection(product, barcodes=tuple((f"b-{i}", b, True) for i, b in enumerate(barcodes)))


def _gtin(value: object = EAN13, *, level: str | None = None, **changes: object) -> Gtin:
    value = changes.pop("gtin", value)
    projection = _with_barcode(_barcode(value, **changes))
    return gtin_from_projection(projection, "SKU-1", level=level)


def _results(placement: object) -> dict[str, tuple[bool, str | None]]:
    checks = placement.gs1_checks  # type: ignore[attr-defined]
    return {c.rule: (c.passed, c.reason) for c in checks}


@pytest.mark.parametrize("valid", [EAN13, "036000291452", "96385074", "15400141288763"])
def test_check_digit_valid(valid: str) -> None:
    assert gs1_check_digit(valid[:-1]) == int(valid[-1])
    assert validate_gtin(valid) == valid


@pytest.mark.parametrize(
    ("value", "code"),
    [
        ("4006381333932", "gtin_check_digit_invalid"),
        ("036000291453", "gtin_check_digit_invalid"),
        ("4006381333", "gtin_length_invalid"),
        ("40063813339310", "gtin_check_digit_invalid"),
        ("400638133393 ", "gtin_characters_invalid"),
        ("٤006381333931", "gtin_characters_invalid"),  # non-ASCII digit
        (4006381333931, "gtin_characters_invalid"),  # an int has lost any leading zero
        (None, "gtin_missing_in_erp_projection"),
        ("", "gtin_missing_in_erp_projection"),
        ("0000000000000", "gtin_reserved"),
        ("00000000", "gtin_reserved"),
    ],
)
def test_refusals(value: object, code: str) -> None:
    with pytest.raises(Gs1Error, match=f"^{code}$"):
        _gtin(value)  # type: ignore[arg-type]


def test_projection_refusals_and_provenance() -> None:
    gtin = _gtin()
    assert (gtin.value, gtin.product_record_id, gtin.product_version) == (EAN13, "p-1", 3)
    assert (gtin.barcode_record_id, gtin.barcode_record_version) == ("b-0", 5)
    assert (gtin.barcode_type, gtin.symbology.name, gtin.packaging_level) == (
        "EAN13",
        "EAN-13",
        "UNIT",
    )
    assert gtin.source == "erp_projection:product_barcode.data.gtin"
    assert gtin.barcode_type_source == "erp_projection:product_barcode.data.barcode_type"
    no_record = _projection(("p-1", {"sku": "SKU-1", "barcode": EAN13}, True))
    inactive = _projection(("p-1", {"sku": "SKU-1", "barcode": EAN13}, False))
    for projection, sku in ((inactive, "SKU-1"), (no_record, "SKU-2")):
        with pytest.raises(Gs1Error, match="^erp_product_missing_in_projection$"):
            gtin_from_projection(projection, sku)
    twice = _projection(
        ("p-1", {"sku": "SKU-1", "barcode": EAN13}, True),
        ("p-2", {"sku": "SKU-1", "barcode": "96385074"}, True),
    )
    with pytest.raises(Gs1Error, match="^erp_product_ambiguous_in_projection$"):
        gtin_from_projection(twice, "SKU-1")
    # a typed-in string is not an ERP GTIN: placement refuses it
    with pytest.raises(Gs1Error, match="^gtin_missing_in_erp_projection$"):
        place_gs1_symbol(EAN13, _dieline("PLANAR_RECTANGULAR", BACK), x_mm=20, y_mm=10)  # type: ignore[arg-type]


def test_contract_1_3_product_without_barcode_record_is_refused() -> None:
    """A 1.3.x product carries only data.barcode: no symbology is inferred from it."""
    product = ("p-1", {"sku": "SKU-1", "barcode": EAN13}, True)
    cases = (
        _projection(product),
        _projection(product, barcodes=(("b-0", _barcode(), False),)),  # tombstoned record
        _projection(product, barcodes=(("b-0", _barcode(is_active=False), True),)),
        _projection(product, barcodes=(("b-0", _barcode(product_id="p-9"), True),)),
    )
    for projection in cases:
        with pytest.raises(Gs1Error, match="^erp_barcode_record_missing$"):
            gtin_from_projection(projection, "SKU-1")
    with pytest.raises(Gs1Error, match="^erp_barcode_record_ambiguous$"):
        gtin_from_projection(_with_barcode(_barcode(), _barcode()), "SKU-1")


@pytest.mark.parametrize("kind", ["GS1_128", "GS1_DATAMATRIX", "CODE128", "QR_CODE"])
def test_unsupported_erp_barcode_types_are_refused(kind: str) -> None:
    with pytest.raises(Gs1Error, match=f"^symbology_not_supported:{kind}$"):
        _gtin(barcode_type=kind)


@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"gtin": None}, "gtin_missing_in_erp_projection"),
        ({"barcode_type": None}, "barcode_type_invalid"),
        ({"barcode_type": "EAN8"}, "barcode_type_invalid"),
        ({"packaging_level": None}, "packaging_level_invalid"),
        ({"packaging_level": "CASE"}, "packaging_level_invalid"),
        # the recorded type decides; a GTIN of another length is refused, not re-typed
        ({"barcode_type": "UPC_A"}, "gtin_does_not_match_barcode_type"),
        ({"barcode_type": "ITF14"}, "gtin_does_not_match_barcode_type"),
        ({"gtin": "036000291452", "barcode_type": "EAN13"}, "gtin_does_not_match_barcode_type"),
        ({"gtin": "96385074", "barcode_type": "EAN13"}, "gtin_does_not_match_barcode_type"),
        # carton/pallet GTINs are never a fallback for a null gtin (default level)
        (
            {"gtin": None, "packaging_level": "CARTON", "carton_gtin": "15400141288763"},
            "gtin_missing_in_erp_projection",
        ),
        (
            {"gtin": None, "packaging_level": "PALLET", "pallet_gtin": "09590000000007"},
            "gtin_missing_in_erp_projection",
        ),
    ],
)
def test_barcode_record_refusals(changes: dict[str, object], code: str) -> None:
    with pytest.raises(Gs1Error, match=f"^{code}$"):
        _gtin(**changes)


@pytest.mark.parametrize(
    ("changes", "value", "symbology", "level"),
    [
        ({}, EAN13, "EAN-13", "UNIT"),
        ({"gtin": "036000291452"}, "036000291452", "UPC-A", "UNIT"),
        ({"gtin": "15400141288763"}, "15400141288763", "ITF-14", "UNIT"),
        ({"packaging_level": "INNER_PACK"}, EAN13, "EAN-13", "INNER_PACK"),
        # data.gtin is the record's own item at its level; the carton column is never read
        (
            {"gtin": "15400141288763", "packaging_level": "CARTON", "carton_gtin": "1234567890128"},
            "15400141288763",
            "ITF-14",
            "CARTON",
        ),
        (
            {
                "gtin": "09590000000007",
                "packaging_level": "PALLET",
                "pallet_gtin": "15400141288763",
            },
            "09590000000007",
            "ITF-14",
            "PALLET",
        ),
    ],
)
def test_symbol_is_data_gtin_with_its_barcode_type(
    changes: dict[str, object], value: str, symbology: str, level: str
) -> None:
    gtin = _gtin(**changes)
    assert (gtin.value, gtin.symbology.name, gtin.packaging_level) == (value, symbology, level)
    assert gtin.source == "erp_projection:product_barcode.data.gtin"
    assert gs1_symbol(gtin).symbology.name == symbology
    assert _gtin(level=level, **changes).value == value  # asking for the recorded level is fine


@pytest.mark.parametrize("asked", ["CARTON", "PALLET", "INNER_PACK"])
def test_symbol_of_another_level_is_refused(asked: str) -> None:
    """A 1.4.x UNIT record (no carton/pallet_barcode_type keys) with carton/pallet GTINs."""
    changes = {"carton_gtin": "15400141288763", "pallet_gtin": "09590000000007"}
    with pytest.raises(Gs1Error, match=f"^symbology_not_recorded_for_level:{asked}$"):
        _gtin(level=asked, **changes)
    assert _gtin(level="UNIT", **changes).value == EAN13
    # 1.5.0 types set for both carton and pallet do not open INNER_PACK
    typed = {**changes, "carton_barcode_type": "ITF14", "pallet_barcode_type": "ITF14"}
    with pytest.raises(Gs1Error, match="^symbology_not_recorded_for_level:INNER_PACK$"):
        _gtin(level="INNER_PACK", **typed)


CARTON = "15400141288763"  # published ITF-14 example
PALLET = "09590000000007"


@pytest.mark.parametrize(
    ("level", "value", "gtin_field", "type_field"),
    [
        ("CARTON", CARTON, "carton_gtin", "carton_barcode_type"),
        ("PALLET", PALLET, "pallet_gtin", "pallet_barcode_type"),
    ],
)
def test_contract_1_5_carton_pallet_symbol(
    level: str, value: str, gtin_field: str, type_field: str
) -> None:
    """1.5.0: the level's own GTIN-14 with its own recorded symbology."""
    changes = {
        "carton_gtin": CARTON,
        "pallet_gtin": PALLET,
        "carton_barcode_type": "ITF14",
        "pallet_barcode_type": "ITF14",
    }
    gtin = _gtin(level=level, **changes)
    assert (gtin.value, gtin.symbology.name, gtin.barcode_type) == (value, "ITF-14", "ITF14")
    assert gtin.packaging_level == level
    assert gtin.source == f"erp_projection:product_barcode.data.{gtin_field}"
    assert gtin.barcode_type_source == f"erp_projection:product_barcode.data.{type_field}"
    assert gs1_symbol(gtin).symbology.name == "ITF-14"
    # the default (no level) and the record's own level still read data.gtin + barcode_type
    for asked in (None, "UNIT"):
        unit = _gtin(level=asked, **changes)
        assert (unit.value, unit.barcode_type, unit.source) == (
            EAN13,
            "EAN13",
            "erp_projection:product_barcode.data.gtin",
        )
    # an unsupported unit barcode_type does not block a recorded carton/pallet symbol
    assert _gtin(level=level, barcode_type="QR_CODE", **changes).value == value


@pytest.mark.parametrize("level", ["CARTON", "PALLET"])
@pytest.mark.parametrize(
    ("changes", "code"),
    [
        ({"barcode_type_": None}, "symbology_not_recorded_for_level:{level}"),  # null type
        ({}, "symbology_not_recorded_for_level:{level}"),  # absent key (1.4.x record)
        ({"gtin_": None}, "gtin_missing_in_erp_projection"),
        ({"gtin_": "15400141288764"}, "gtin_check_digit_invalid"),
        ({"gtin_": EAN13}, "gtin_length_invalid"),  # 13 digits: not a GTIN-14
        ({"gtin_": EAN13, "barcode_type_": "EAN13"}, "gtin_length_invalid"),
        ({"barcode_type_": "GS1_128"}, "symbology_not_supported:GS1_128"),
        ({"barcode_type_": "EAN8"}, "barcode_type_invalid"),
        ({"barcode_type_": "EAN13"}, "gtin_does_not_match_barcode_type"),
        ({"barcode_type_": "UPC_A"}, "gtin_does_not_match_barcode_type"),
    ],
)
def test_contract_1_5_carton_pallet_refusals(
    level: str, changes: dict[str, object], code: str
) -> None:
    prefix = level.lower()
    data: dict[str, object] = {f"{prefix}_gtin": CARTON}
    if changes:  # "{}" is the 1.4.x record without the type key
        data[f"{prefix}_barcode_type"] = "ITF14"
    for key, val in changes.items():
        data[f"{prefix}_{key.rstrip('_')}"] = val
    with pytest.raises(Gs1Error, match=f"^{code.format(level=level)}$"):
        _gtin(level=level, **data)


@pytest.mark.parametrize("level", ["CARTON", "PALLET"])
def test_contract_1_5_own_level_conflict_is_refused(level: str) -> None:
    """Review V03 MEDIUM-1: a CARTON/PALLET record whose data.gtin + barcode_type differ from
    its level's GTIN + type is refused, never resolved by picking one."""
    prefix = level.lower()
    own = {"gtin": PALLET, "packaging_level": level, f"{prefix}_gtin": CARTON}
    # without the level type: its own data.gtin (as in 1.4.0)
    assert _gtin(level=level, **own).source == "erp_projection:product_barcode.data.gtin"
    code = f"^erp_level_gtin_conflict:{level}$"
    with pytest.raises(Gs1Error, match=code):  # GTINs differ, types agree
        _gtin(level=level, **{**own, f"{prefix}_barcode_type": "ITF14"})
    same_gtin = {**own, "gtin": CARTON, "barcode_type": "GS1_128"}
    with pytest.raises(Gs1Error, match=code):  # GTINs agree, types differ
        _gtin(level=level, **{**same_gtin, f"{prefix}_barcode_type": "ITF14"})


@pytest.mark.parametrize("level", ["CARTON", "PALLET"])
def test_contract_1_5_own_level_agreeing_values_succeed(level: str) -> None:
    prefix = level.lower()
    data = {
        "gtin": CARTON,
        "barcode_type": "ITF14",
        "packaging_level": level,
        f"{prefix}_gtin": CARTON,
        f"{prefix}_barcode_type": "ITF14",
    }
    gtin = _gtin(level=level, **data)
    assert (gtin.value, gtin.symbology.name, gtin.packaging_level) == (CARTON, "ITF-14", level)
    assert gtin.source == f"erp_projection:product_barcode.data.{prefix}_gtin"


@pytest.mark.parametrize("level", ["CARTON", "PALLET"])
def test_contract_1_5_default_call_checks_own_level(level: str) -> None:
    """Review V03-R1 LOW-2: without ``level`` a CARTON/PALLET record gets the same conflict
    check as when its own level is asked for."""
    prefix = level.lower()
    data = {"gtin": PALLET, "packaging_level": level, f"{prefix}_gtin": CARTON}
    with pytest.raises(Gs1Error, match=f"^erp_level_gtin_conflict:{level}$"):
        _gtin(**{**data, f"{prefix}_barcode_type": "ITF14"})
    gtin = _gtin(**{**data, "gtin": CARTON, f"{prefix}_barcode_type": "ITF14"})
    assert (gtin.value, gtin.packaging_level) == (CARTON, level)


@pytest.mark.parametrize("level", ["CARTON", "PALLET"])
def test_contract_1_5_null_own_gtin_uses_level_fields(level: str) -> None:
    """Review V03-R1 LOW-1: a CARTON/PALLET record with null data.gtin reads the level fields."""
    prefix = level.lower()
    data = {
        "gtin": None,
        "barcode_type": None,
        "packaging_level": level,
        f"{prefix}_gtin": CARTON,
        f"{prefix}_barcode_type": "ITF14",
    }
    for asked in (level, None):
        gtin = _gtin(level=asked, **data)
        assert (gtin.value, gtin.symbology.name, gtin.packaging_level) == (CARTON, "ITF-14", level)
        assert gtin.source == f"erp_projection:product_barcode.data.{prefix}_gtin"


def test_cli_reports_carton_sources(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "projection.json"
    barcode = _barcode(carton_gtin=CARTON, carton_barcode_type="ITF14")
    save_projection(_with_barcode(barcode), path)
    args = ["--projection", str(path), "--company", COMPANY, "--sku", "SKU-1"]
    assert main([*args, "--level", "CARTON"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["gtin"], out["symbology"], out["packaging_level"]) == (CARTON, "ITF-14", "CARTON")
    assert out["gtin_source"] == "erp_projection:product_barcode.data.carton_gtin"
    assert out["barcode_type_source"] == "erp_projection:product_barcode.data.carton_barcode_type"
    assert main([*args, "--level", "PALLET"]) == 2
    assert "symbology_not_recorded_for_level:PALLET" in capsys.readouterr().err


def test_erp_data_keys_do_not_overwrite_record_ids() -> None:
    """Review LOW-5: record id and version come from the projection key, not from data."""
    spoof = {"feed_record_id": "spoof", "feed_version": 99, "record_id": "x", "version": 7}
    projection = _projection(
        ("p-1", {"sku": "SKU-1", **spoof}, True),
        barcodes=(("b-0", {**_barcode(), **spoof}, True),),
    )
    gtin = gtin_from_projection(projection, "SKU-1")
    assert (gtin.product_record_id, gtin.product_version) == ("p-1", 3)
    assert (gtin.barcode_record_id, gtin.barcode_record_version) == ("b-0", 5)
    for sku in ("spoof", "x"):
        with pytest.raises(Gs1Error, match="^erp_product_missing_in_projection$"):
            gtin_from_projection(projection, sku)


def test_records_of_keeps_a_payload_version() -> None:
    """Review V02 LOW-1: a payload field named version (supplier_price) is not hidden."""
    projection = FeedProjection(COMPANY)
    projection.records[("supplier_price", "sp-1")] = {
        "version": 4,
        "active": True,
        "data": {"version": 2, "record_id": "own"},
    }
    (row,) = records_of(projection, "supplier_price")
    assert (row["version"], row["record_id"]) == (2, "own")
    assert (row["feed_version"], row["feed_record_id"]) == (4, "sp-1")


def test_raw_gtin_needs_an_explicit_symbology() -> None:
    with pytest.raises(Gs1Error, match="^symbology_missing$"):
        gs1_symbol(EAN13)
    with pytest.raises(Gs1Error, match="^gtin_does_not_match_barcode_type$"):
        gs1_symbol(EAN13, symbology="UPC-A")
    with pytest.raises(Gs1Error, match="^symbology_invalid$"):
        gs1_symbol(EAN13, symbology="EAN13")


def test_pinned_contract_is_1_9_0_with_product_barcode() -> None:
    root = ec.contract_root(REPO)
    ec.verify_vendored_contract(REPO)  # PackLab's own recomputation of the release hash
    assert (ec.CONTRACT_VERSION, root.name) == ("1.9.0", "povu-ecosystem-1.9.0")
    assert ec.CONTRACT_CONTENT_SHA256 == (
        "fd73d513f68b925dd533623c065f9acdcfac1b20d10278b1b204f69a4ed1871e"
    )
    assert "239b4985" in ec.CONTRACT_SOURCE
    release = json.loads((root / "RELEASE.json").read_text("utf-8"))
    assert {"version": "1.8.0", "released_at": "2026-12-16", "erp_commit": "846fba0c",
            "content_sha256": "b730ae4c286458564ce699a0a0c54e675483cdec0f3dc3784a6bcf10efe452a2",
            } in release["previous"]  # fmt: skip
    assert {"version": "1.7.0", "released_at": "2026-12-16", "erp_commit": "a0a8d0b8",
            "content_sha256": "0f1767cf537d54a2148a60c2fda57f32c2aa3f19127c914cfffeb6ce91fedfef",
            } in release["previous"]  # fmt: skip
    assert {"version": "1.6.0", "released_at": "2026-12-09", "erp_commit": "2ce2e06b",
            "content_sha256": "45ffcb341de84586280cf4bc29d632424fe4276df158f8b2d9a85f4e88a17bd4",
            } in release["previous"]  # fmt: skip
    assert {"version": "1.5.0", "released_at": "2026-12-04", "erp_commit": "56b9aba2",
            "content_sha256": "d2995bc87a01092ae4203f42147627faf3407edc8686353c25e01c25361d2a11",
            } in release["previous"]  # fmt: skip
    assert {"version": "1.4.0", "released_at": "2026-12-04", "erp_commit": "937b5925",
            "content_sha256": "867fd5833a9ec1d95014134ac3567fe19e3086394fcbd98617c55c0d3daf90b6",
            } in release["previous"]  # fmt: skip
    assert ec.release_hash(root / "v1") == ec.CONTRACT_CONTENT_SHA256
    schema = json.loads((root / "v1" / "povu-contract.schema.json").read_text("utf-8"))
    entity = schema["$defs"]["entity"]
    assert "product_barcode" in entity["enum"]
    for kind in (*ERP_BARCODE_TYPES, *ERP_UNSUPPORTED_BARCODE_TYPES):
        assert kind in entity["description"]  # every ERP barcode_type is handled or refused
    for field in ("carton_barcode_type", "pallet_barcode_type", "carton_gtin and data.pallet_gtin"):
        assert f"data.{field}" in entity["description"]
    assert "(GTIN-14, may be null)" in entity["description"]
    assert "(same values as barcode_type; null or absent = not set" in entity["description"]
    for level in ("UNIT", "INNER_PACK", "CARTON", "PALLET"):
        assert level in entity["description"]


def test_ean13_module_pattern_reference() -> None:
    # Hand-built from the EAN-13 tables: first digit 4 -> parity LGLLGG.
    left = ["0001101", "0100111", "0101111", "0111101", "0001001", "0110011"]  # 0L 0G 6L 3L 8G 1G
    right = ["1000010"] * 3 + ["1110100", "1000010", "1100110"]  # R: 3 3 3 9 3 1
    expected = "101" + "".join(left) + "01010" + "".join(right) + "101"
    symbol = gs1_symbol(EAN13, symbology="EAN-13")
    assert symbol.pattern == expected and len(expected) == 95
    assert symbol.pattern.count("01") + symbol.pattern.startswith("1") == 30  # 30 bars


# Independent reference tables typed from the GS1 General Specifications (not derived from
# the module): EAN/UPC number sets A (L), B (G), C (R), the EAN-13 parity rows for the leading
# digit, and the interleaved 2 of 5 narrow/wide patterns.
REF_L = ("0001101", "0011001", "0010011", "0111101", "0100011",
         "0110001", "0101111", "0111011", "0110111", "0001011")  # fmt: skip
REF_G = ("0100111", "0110011", "0011011", "0100001", "0011101",
         "0111001", "0000101", "0010001", "0001001", "0010111")  # fmt: skip
REF_R = ("1110010", "1100110", "1101100", "1000010", "1011100",
         "1001110", "1010000", "1000100", "1001000", "1110100")  # fmt: skip
REF_PARITY = ("LLLLLL", "LLGLGG", "LLGGLG", "LLGGGL", "LGLLGG",
              "LGGLLG", "LGGGLL", "LGLGLG", "LGLGGL", "LGGLGL")  # fmt: skip
# Valid GTIN-13s with leading digits 0-9; together they use every digit in L, G and R.
EAN13_ALL_TABLES = (
    "0123456789012", "1234567890128", "2345678901234", "3456789012340", "4567890123456",
    "5678901234562", "6789012345678", "7890123456784", "8901234567890", "9012345678906",
    "1987654321097", "2098765432103", "3109876543219",
)  # fmt: skip


def test_ean13_every_table_entry_against_reference() -> None:
    used: set[tuple[str, str]] = set()
    for gtin in EAN13_ALL_TABLES:
        parity = REF_PARITY[int(gtin[0])]
        left = "".join(
            (REF_L if p == "L" else REF_G)[int(d)] for d, p in zip(gtin[1:7], parity, strict=True)
        )
        right = "".join(REF_R[int(d)] for d in gtin[7:])
        assert (
            gs1_symbol(gtin, symbology="EAN-13").pattern == "101" + left + "01010" + right + "101"
        ), gtin
        used |= {(p, d) for d, p in zip(gtin[1:7], parity, strict=True)}
        used |= {("R", d) for d in gtin[7:]}
    assert {gtin[0] for gtin in EAN13_ALL_TABLES} == set("0123456789")  # all parity rows
    assert used == {(s, d) for s in "LGR" for d in "0123456789"}  # every L, G, R code


def test_upca_ean8_itf14_reference_patterns() -> None:
    # UPC-A 036000291452: left 0 3 6 0 0 0 in set A, right 2 9 1 4 5 2 in set C
    upc = ("101" "0001101" "0111101" "0101111" "0001101" "0001101" "0001101" "01010"
           "1101100" "1110100" "1100110" "1011100" "1001110" "1101100" "101")  # fmt: skip
    assert gs1_symbol("036000291452", symbology="UPC-A").pattern == upc
    # EAN-8 96385074: left 9 6 3 8 in set A, right 5 0 7 4 in set C
    ean8 = ("101" "0001011" "0101111" "0111101" "0110111" "01010"
            "1001110" "1110010" "1000100" "1011100" "101")  # fmt: skip
    assert gs1_symbol("96385074", symbology="EAN-8").pattern == ean8
    # ITF-14 15400141288763: start nnnn, pairs (1,5) (4,0) (0,1) (4,1) (2,8) (8,7) (6,3) with
    # bars from the first and spaces from the second digit interleaved, stop wnn
    itf = ("nnnn" "wwnnnwnnwn" "nnnnwwnwwn" "nwnnwnwnnw" "nwnnwnnnww" "nwwnnnnwwn"
           "wnnnnnwwnw" "nwwwwnnnnn" "wnn")  # fmt: skip
    expected = tuple(2.5 if c == "w" else 1.0 for c in itf)
    assert gs1_symbol("15400141288763", symbology="ITF-14").elements == expected
    # ITF-14 09590000000007 adds digit 9: pairs (0,9) (5,9) (0,0) x4 (0,7)
    itf9 = "nnnnnnnwwnwwnnwnnwwnnwnn" + "nnnnwwwwnn" * 4 + "nnnnwnwwnwwnn"
    expected9 = tuple(2.5 if c == "w" else 1.0 for c in itf9)
    assert gs1_symbol("09590000000007", symbology="ITF-14").elements == expected9


@pytest.mark.parametrize(
    ("mag", "x_dim", "width_qz", "height"),
    [(0.8, 0.264, 29.832, 18.28), (1.0, 0.33, 37.29, 22.85), (2.0, 0.66, 74.58, 45.7)],
)
def test_ean13_dimensions(mag: float, x_dim: float, width_qz: float, height: float) -> None:
    symbol = gs1_symbol(EAN13, mag, symbology="EAN-13")
    assert symbol.x_dim_mm == pytest.approx(x_dim)
    assert symbol.modules == 95
    assert (symbol.quiet_left_mm, symbol.quiet_right_mm) == pytest.approx((11 * x_dim, 7 * x_dim))
    assert symbol.overall_mm == pytest.approx((width_qz, height))


def test_other_symbologies_at_100_percent() -> None:
    upc, ean8, itf = (
        gs1_symbol("036000291452", symbology="UPC-A"),
        gs1_symbol("96385074", symbology="EAN-8"),
        gs1_symbol("15400141288763", symbology="ITF-14"),
    )
    assert (upc.symbology.name, upc.modules, upc.overall_mm) == (
        "UPC-A",
        95,
        pytest.approx((37.29, 22.85)),
    )
    assert (
        upc.pattern == gs1_symbol("0036000291452", symbology="EAN-13").pattern
    )  # UPC-A = EAN-13 with a 0
    assert (ean8.symbology.name, ean8.modules) == ("EAN-8", 67)
    assert ean8.overall_mm == pytest.approx((26.73, 18.23))
    assert (itf.symbology.name, itf.modules) == ("ITF-14", 120.5)  # 48 + 29 * 2.5
    assert itf.overall_mm == pytest.approx((152.408, 41.41))
    with pytest.raises(Gs1Error, match="gs1_pattern_not_modular"):
        _ = itf.pattern
    for bad in (0.0, -1.0, math.nan, True):
        with pytest.raises(Gs1Error, match="gs1_magnification_invalid"):
            gs1_symbol(EAN13, bad, symbology="EAN-13")  # type: ignore[arg-type]


def test_flat_placement_passes_and_emits_vector_geometry() -> None:
    placement = place_gs1_symbol(
        _gtin(), _dieline("PLANAR_RECTANGULAR", BACK), x_mm=20, y_mm=10, rules=RULES
    )
    assert placement.passed, placement.as_dict()
    assert placement.element.x_dim_mm == 0.33 and placement.element.width_mm == pytest.approx(31.35)
    assert {c.rule for c in placement.print_fit.checks} >= {
        "barcode_quiet_zone",
        "min_barcode_x_dim",
    }
    assert len(placement.bar_rects_mm) == 30
    assert placement.bar_rects_mm[0][:2] == (-80.0, 10.0)  # dieline coordinates (origin -100)
    svg = placement.svg_fragment()
    assert svg.count("<rect ") == 30 and 'data-gtin="4006381333931"' in svg
    record = placement.as_dict()
    assert record["result"] == "PASS" and record["gs1_verified"] is False
    assert record["erp_product_record_id"] == "p-1"
    assert (record["erp_barcode_record_id"], record["erp_barcode_record_version"]) == ("b-0", 5)
    assert (record["erp_barcode_type"], record["packaging_level"]) == ("EAN13", "UNIT")
    assert record["barcode_type_source"] == "erp_projection:product_barcode.data.barcode_type"


def test_quiet_zone_and_min_x_failures() -> None:
    dieline = _dieline("PLANAR_RECTANGULAR", BACK)
    # text 2 mm right of the bars: below EAN-13's 7X right quiet zone (2.31 mm)
    near = PrintElement("t", "TEXT", 20 + 31.35 + 2.0, 12, 10, 5, x_height_mm=1.5)
    failing = place_gs1_symbol(
        _gtin(), dieline, x_mm=20, y_mm=10, rules=RULES, other_elements=[near]
    )
    assert _results(failing)["gs1_quiet_zone_right"] == (False, None)
    assert _results(failing)["gs1_quiet_zone_left"] == (True, None)
    assert not failing.passed
    # exactly 7X satisfies GS1 on the right but not PL-0519's conservative 11X on all sides
    seven_x = PrintElement("t", "TEXT", 20 + 31.35 + 2.31, 12, 10, 5, x_height_mm=1.5)
    edge = place_gs1_symbol(
        _gtin(), dieline, x_mm=20, y_mm=10, rules=RULES, other_elements=[seven_x]
    )
    assert _results(edge)["gs1_quiet_zone_right"][0] is True
    assert {c.rule for c in edge.print_fit.checks if not c.passed} == {"barcode_quiet_zone"}
    # 75 % magnification: X 0.2475 mm is under the 0.264 mm minimum
    small = place_gs1_symbol(_gtin(), dieline, x_mm=20, y_mm=10, magnification=0.75, rules=RULES)
    assert _results(small)["gs1_min_x_dim"][0] is False
    assert {c.rule for c in small.print_fit.checks if not c.passed} == {"min_barcode_x_dim"}
    big = place_gs1_symbol(_gtin(), dieline, x_mm=5, y_mm=5, magnification=2.1, rules=RULES)
    assert _results(big)["gs1_max_x_dim"][0] is False


def test_wrap_orientation() -> None:
    radius = 50.0
    circ = 2 * math.pi * radius
    wrap = _dieline(
        "CYLINDRICAL_WRAP",
        ((0.0, 0.0), (circ, 0.0), (circ, 60.0), (0.0, 60.0)),
        radius_mm_unverified=radius,
    )
    picket = place_gs1_symbol(_gtin(), wrap, x_mm=100, y_mm=20, rules=RULES)
    angle = math.degrees(37.29 / radius)  # symbol with quiet zones around the arc: 42.7 deg
    (arc,) = [c for c in picket.gs1_checks if c.rule == "gs1_symbol_wrap_arc"]
    assert (arc.passed, arc.reason, arc.measured) == (
        False,
        "use_ladder_orientation",
        pytest.approx(angle),
    )
    assert not picket.passed
    ladder = place_gs1_symbol(_gtin(), wrap, x_mm=100, y_mm=14, orientation="LADDER", rules=RULES)
    assert ladder.element.width_mm == 22.85 and ladder.element.height_mm == pytest.approx(31.35)
    assert _results(ladder)["gs1_symbol_wrap_arc"] == (True, None)  # 22.85 mm bars: 26.2 deg
    assert ladder.passed, ladder.as_dict()
    tight = _dieline(
        "CYLINDRICAL_WRAP",
        ((0.0, 0.0), (125.7, 0.0), (125.7, 60.0), (0.0, 60.0)),
        radius_mm_unverified=20.0,
    )
    narrow = place_gs1_symbol(_gtin(), tight, x_mm=50, y_mm=14, orientation="LADDER", rules=RULES)
    assert _results(narrow)["gs1_symbol_wrap_arc"] == (False, "bar_length_arc_exceeded")
    with pytest.raises(Gs1Error, match="gs1_orientation_invalid"):
        place_gs1_symbol(_gtin(), wrap, x_mm=1, y_mm=1, orientation="DIAGONAL", rules=RULES)  # type: ignore[arg-type]


def test_itf14_bearer_frame_and_quiet_zone() -> None:
    gtin = _gtin("15400141288763")
    panel = _dieline("PLANAR_RECTANGULAR", ((0.0, 0.0), (200.0, 0.0), (200.0, 80.0), (0.0, 80.0)))
    placement = place_gs1_symbol(gtin, panel, x_mm=20, y_mm=20, magnification=0.5, rules=RULES)
    sym = placement.symbol
    assert sym.x_dim_mm == 0.508 and sym.bar_height_mm == 31.75 and sym.bearer_mm == 2.415
    assert (sym.quiet_left_mm, sym.quiet_right_mm) == pytest.approx((5.08, 5.08))  # 10X
    assert placement.passed, placement.as_dict()
    bars = sum(1 for i in range(len(sym.elements)) if i % 2 == 0)
    assert len(placement.bar_rects_mm) == bars + 4  # plus the four bearer bars
    cramped = place_gs1_symbol(gtin, panel, x_mm=6, y_mm=20, magnification=0.5, rules=RULES)
    assert _results(cramped)["gs1_bearer_frame_safe_margin"][0] is False
    too_small = place_gs1_symbol(gtin, panel, x_mm=20, y_mm=20, magnification=0.4, rules=RULES)
    assert _results(too_small)["gs1_min_x_dim"][0] is False  # 0.406 mm < ITF-14's 0.495 mm


def test_cli_reads_saved_projection(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    path = tmp_path / "erp-projection.json"
    save_projection(_with_barcode(_barcode()), path)
    assert main(["--projection", str(path), "--company", COMPANY, "--sku", "SKU-1"]) == 0
    out = json.loads(capsys.readouterr().out)
    assert (out["gtin"], out["symbology"], out["overall_mm"]) == (EAN13, "EAN-13", [37.29, 22.85])
    assert (out["erp_barcode_record_id"], out["erp_barcode_type"]) == ("b-0", "EAN13")
    save_projection(_projection(("p-1", {"sku": "SKU-1", "barcode": EAN13}, True)), path)
    assert main(["--projection", str(path), "--company", COMPANY, "--sku", "SKU-1"]) == 2
    assert "erp_barcode_record_missing" in capsys.readouterr().err
    assert main(["--projection", str(path), "--company", COMPANY, "--sku", "NOPE"]) == 2
    assert "erp_product_missing_in_projection" in capsys.readouterr().err
    assert (
        main(["--projection", str(tmp_path / "none.json"), "--company", COMPANY, "--sku", "SKU-1"])
        == 2
    )
    assert "erp_projection_missing" in capsys.readouterr().err


def _wrap(radius: float, height: float = 60.0) -> LabelDielineRevision:
    circ = 2 * math.pi * radius
    return _dieline(
        "CYLINDRICAL_WRAP",
        ((0.0, 0.0), (circ, 0.0), (circ, height), (0.0, height)),
        radius_mm_unverified=radius,
    )


def test_picket_fence_quiet_zone_is_projected() -> None:
    # 2.4 mm lay-flat right gap clears EAN-13's 7X (2.31 mm) but not seen from the front on R 50
    near = PrintElement("t", "TEXT", 100 + 31.35 + 2.4, 22, 10, 5, x_height_mm=1.5)
    placement = place_gs1_symbol(
        _gtin(), _wrap(50.0), x_mm=100, y_mm=20, rules=RULES, other_elements=[near]
    )
    (right,) = [c for c in placement.gs1_checks if c.rule == "gs1_quiet_zone_right"]
    seen = 50.0 * (math.sin((15.675 + 2.4) / 50.0) - math.sin(15.675 / 50.0))  # 2.264 mm
    assert (right.passed, right.basis) == (False, "projected_front_mm")
    assert right.measured == pytest.approx(seen)


def test_ladder_quiet_zones_run_along_panel_y() -> None:
    dieline = _dieline("PLANAR_RECTANGULAR", BACK)
    # 2 mm below the symbol (left quiet zone needs 11X = 3.63 mm); plenty of room in x
    low = place_gs1_symbol(_gtin(), dieline, x_mm=20, y_mm=2, orientation="LADDER", rules=RULES)
    assert _results(low)["gs1_quiet_zone_left"] == (False, None)
    assert _results(low)["gs1_quiet_zone_right"] == (True, None)
    # text 2 mm above the bars overlapping across: the right quiet zone (7X = 2.31 mm) fails
    above = PrintElement("t", "TEXT", 22, 10 + 31.35 + 2.0, 10, 5, x_height_mm=1.5)
    high = place_gs1_symbol(
        _gtin(), dieline, x_mm=20, y_mm=10, orientation="LADDER", rules=RULES,
        other_elements=[above],
    )  # fmt: skip
    assert _results(high)["gs1_quiet_zone_right"] == (False, None)
    assert _results(high)["gs1_quiet_zone_left"] == (True, None)


def test_itf14_wrap_arc_includes_bearer_frame() -> None:
    placement = place_gs1_symbol(
        _gtin("15400141288763"), _wrap(400.0, 120.0), x_mm=100, y_mm=20, magnification=0.5,
        rules=RULES,
    )  # fmt: skip
    (arc,) = [c for c in placement.gs1_checks if c.rule == "gs1_symbol_wrap_arc"]
    width = placement.symbol.overall_mm[0]  # quiet zones plus both bearer bars: 76.204 mm
    assert width == pytest.approx(76.204)
    assert arc.measured == pytest.approx(math.degrees(width / 400.0))  # 10.9 deg, not 10.2


def test_pinned_contract_publishes_the_pl0508_entities() -> None:
    """1.6.0 added BOM, lot, stock and filling-target projections (still in 1.7.0)."""
    root = ec.contract_root(REPO)
    entity = json.loads((root / "v1" / "povu-contract.schema.json").read_text("utf-8"))["$defs"][
        "entity"
    ]
    assert {"bom", "bom_line", "lot", "stock_balance", "filling_target"} <= set(entity["enum"])
    text = entity["description"]
    for field in (
        "bom_type", "base_qty", "lifecycle", "data.bom_id", "component_type", "required_qty",
        "lot_number", "is_quarantine", "quantity_available", "is_blocked",
        "standard_fill_volume", "fill_tolerance_pct", "density_g_per_ml",
        "linked_packaging_bom_id",
    ):  # fmt: skip
        assert field in text, field
