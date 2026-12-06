"""PL-0488 (b): neck finish matching on synthetic profiles and a made-up owner catalogue.

Profiles and finishes are invented numbers (no thread standard data); passing proves the
envelope and the ranking, not that a real bottle carries a given finish."""

from __future__ import annotations

import pytest

from packlab_core.neck_finish_match import (
    CatalogueFinish,
    NeckFinishMatchError,
    match_neck_finish,
    neck_envelope,
)

# body Ø70 up to 155 mm, steep shoulder, neck Ø28 crest from 156 to 175 mm
BOTTLE = [(0, 35), (155, 35), (156, 14), (170, 14), (175, 13)]
CROSSING = 155 + (35 - 0.75 * 35) / (35 - 14)  # where the shoulder passes 0.75 x body


def _finish(name: str, t: float, h: float) -> CatalogueFinish:
    return CatalogueFinish(name, t, h, source="synthetic datasheet")


def test_the_envelope_is_the_narrow_top_run() -> None:
    envelope = neck_envelope(BOTTLE)
    assert envelope.t_diameter_mm == pytest.approx(28.0)
    assert envelope.h_height_mm == pytest.approx(175 - CROSSING)
    assert envelope.body_diameter_mm == pytest.approx(70.0)
    assert neck_envelope(list(reversed(BOTTLE))) == envelope  # order does not matter


def test_one_close_finish_matches_and_the_record_claims_no_standard() -> None:
    envelope = neck_envelope(BOTTLE)
    catalogue = [_finish("Finish A", 28.2, 19.0), _finish("Finish B", 38.0, 19.0)]
    result = match_neck_finish(envelope, catalogue)
    assert result.status == "matched" and result.ranked[0][0].name == "Finish A"
    record = result.as_dict(design_model_revision_id="dm-1")
    assert record["standard_table_embedded"] is False
    assert record["catalogue_source"] == "OWNER_ENTERED"
    assert record["scale_state"] == "METRIC_UNVERIFIED"
    assert record["candidates"][0]["delta_t_mm"] == pytest.approx(-0.2)
    assert len(record["record_sha256"]) == 64 and record["design_model_revision_id"] == "dm-1"


def test_two_close_finishes_are_ambiguous_and_a_far_one_no_match() -> None:
    envelope = neck_envelope(BOTTLE)
    close = [_finish("Finish A", 28.2, 19.0), _finish("Finish C", 27.8, 19.6)]
    assert match_neck_finish(envelope, close).status == "ambiguous"
    far = [_finish("Finish B", 38.0, 19.0), _finish("Finish D", 28.0, 12.0)]
    result = match_neck_finish(envelope, far)
    assert result.status == "no_match" and result.ranked[0][3] > 1


def test_scale_uncertainty_widens_the_tolerance() -> None:
    envelope = neck_envelope(BOTTLE)
    catalogue = [_finish("Finish E", 29.2, 19.0)]  # 1.2 mm off on T
    assert match_neck_finish(envelope, catalogue).status == "no_match"
    assert match_neck_finish(envelope, catalogue, scale_uncertainty=0.03).status == "matched"


@pytest.mark.parametrize(
    ("points", "catalogue", "code"),
    [
        ([(0, 30), (100, 30)], [_finish("Finish A", 28, 19)], "no_narrow_neck"),  # wide jar
        ([(0, 10), (100, 10)], [_finish("Finish A", 28, 19)], "no_narrow_neck"),
        ([(0, 10)], [_finish("Finish A", 28, 19)], "profile_invalid"),
        (BOTTLE, [], "catalogue_empty"),
    ],
)
def test_refusals_are_typed(points, catalogue, code) -> None:
    with pytest.raises(NeckFinishMatchError) as refused:
        match_neck_finish(neck_envelope(points), catalogue)
    assert refused.value.code == code


@pytest.mark.parametrize(("t", "h"), [(0, 19), (28, float("nan")), (True, 19), ("28", 19)])
def test_a_bad_catalogue_entry_is_refused(t, h) -> None:
    with pytest.raises(NeckFinishMatchError, match="catalogue_entry_invalid"):
        CatalogueFinish("Bad", t, h)
