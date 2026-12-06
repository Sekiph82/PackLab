"""PL-0488 (b): neck finish matching on synthetic profiles and a made-up owner catalogue.

Profiles and finishes are invented numbers (no thread standard data); passing proves the
envelope and the ranking, not that a real bottle carries a given finish."""

from __future__ import annotations

import hashlib
import json
import math

import numpy as np
import pytest

from packlab_core.neck_finish_match import (
    CatalogueFinish,
    NeckEnvelope,
    NeckFinishMatchError,
    match_neck_finish,
    neck_envelope,
)
from packlab_core.reconstruction import ScaleState

# body Ø70 up to 155 mm, steep shoulder, neck Ø28 crest from 156 to 175 mm
BOTTLE = [(0, 35), (155, 35), (156, 14), (170, 14), (175, 13)]
CROSSING = 156 - 0.25 / 21  # shoulder passes the neck median (14) + 0.25 x the 1 mm step


def _dense(radius_at, top: float = 175.0, step: float = 0.5) -> list[tuple[float, float]]:
    return [(i * step, radius_at(i * step)) for i in range(int(top / step) + 1)]


def _ringed(z: float) -> float:  # Ø70 body, 20 mm cone shoulder, Ø40 base, Ø33 ring, Ø28 neck
    if z < 130:
        return 35.0
    if z < 150:
        return 35 - (z - 130) * 15 / 20
    if z < 155:
        return 20.0
    if z < 157:
        return 16.5  # support ring Ø33
    return 14.0  # neck Ø28 up to 175 (H = 18 above the ring)


def _cone(z: float) -> float:  # Ø70 body, conical shoulder straight into a Ø28 neck at 157
    if z < 120:
        return 35.0
    if z < 157:
        return 35 - (z - 120) * 21 / 37
    return 14.0


def _finish(name: str, t: float, h: float) -> CatalogueFinish:
    return CatalogueFinish(name, t, h, source="synthetic datasheet")


def test_the_envelope_is_the_narrow_top_run() -> None:
    envelope = neck_envelope(BOTTLE, scale_state=ScaleState.METRIC_UNVERIFIED)
    assert envelope.t_diameter_mm == pytest.approx(28.0)
    assert envelope.h_height_mm == pytest.approx(175 - CROSSING)
    assert envelope.body_diameter_mm == pytest.approx(70.0)
    assert (
        neck_envelope(list(reversed(BOTTLE)), scale_state=ScaleState.METRIC_UNVERIFIED) == envelope
    )  # order does not matter


def test_one_close_finish_matches_and_the_record_claims_no_standard() -> None:
    envelope = neck_envelope(BOTTLE, scale_state=ScaleState.METRIC_UNVERIFIED)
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
    envelope = neck_envelope(BOTTLE, scale_state=ScaleState.METRIC_UNVERIFIED)
    close = [_finish("Finish A", 28.2, 19.0), _finish("Finish C", 27.8, 19.6)]
    assert match_neck_finish(envelope, close).status == "ambiguous"
    far = [_finish("Finish B", 38.0, 19.0), _finish("Finish D", 28.0, 12.0)]
    result = match_neck_finish(envelope, far)
    assert result.status == "no_match" and result.ranked[0][3] > 1


def test_scale_uncertainty_widens_the_tolerance() -> None:
    envelope = neck_envelope(BOTTLE, scale_state=ScaleState.METRIC_UNVERIFIED)
    catalogue = [_finish("Finish E", 29.2, 19.0)]  # 1.2 mm off on T
    assert match_neck_finish(envelope, catalogue).status == "no_match"
    assert match_neck_finish(envelope, catalogue, scale_uncertainty=0.03).status == "matched"


def test_a_support_ring_ends_the_neck_and_is_not_taken_as_the_crest() -> None:
    envelope = neck_envelope(_dense(_ringed), scale_state=ScaleState.METRIC_UNVERIFIED)
    assert envelope.t_diameter_mm == pytest.approx(28.0)
    assert envelope.h_height_mm == pytest.approx(18.0, abs=0.2)
    # a catalogue entry at the ring diameter must not win
    catalogue = [_finish("Finish A", 28.0, 18.0), _finish("Ring sized", 33.0, 20.0)]
    result = match_neck_finish(envelope, catalogue)
    assert result.status == "matched" and result.ranked[0][0].name == "Finish A"


def test_a_conical_shoulder_ends_the_neck_where_it_starts_widening() -> None:
    envelope = neck_envelope(_dense(_cone), scale_state=ScaleState.METRIC_UNVERIFIED)
    assert envelope.t_diameter_mm == pytest.approx(28.0)
    assert envelope.h_height_mm == pytest.approx(18.0, abs=0.6)
    result = match_neck_finish(envelope, [_finish("Finish A", 28.0, 18.0)])
    assert result.status == "matched"


def test_the_seal_recomputes_and_bad_context_is_refused() -> None:
    record = match_neck_finish(
        neck_envelope(BOTTLE, scale_state=ScaleState.METRIC_UNVERIFIED),
        [_finish("Finish A", 28, 19)],
    ).as_dict(design_model_revision_id="dm-1")
    body = {k: v for k, v in record.items() if k != "record_sha256"}
    digest = hashlib.sha256(json.dumps(body, sort_keys=True).encode()).hexdigest()
    assert record["record_sha256"] == digest
    with pytest.raises(NeckFinishMatchError, match="record_invalid"):
        match_neck_finish(
            neck_envelope(BOTTLE, scale_state=ScaleState.METRIC_UNVERIFIED),
            [_finish("Finish A", 28, 19)],
        ).as_dict(note=math.nan)


@pytest.mark.parametrize(
    ("points", "catalogue", "code", "options"),
    [
        ([(0, 30), (100, 30)], [_finish("Finish A", 28, 19)], "no_narrow_neck", {}),  # wide jar
        ([(0, 10)], [_finish("Finish A", 28, 19)], "profile_invalid", {}),
        ([(0, 35), (100, -14)], [_finish("Finish A", 28, 19)], "profile_invalid", {}),
        ([(0, 35), (100, 14, 1)], [_finish("Finish A", 28, 19)], "profile_invalid", {}),
        ([(0, 35), ("x", 14)], [_finish("Finish A", 28, 19)], "profile_invalid", {}),
        (
            BOTTLE,
            [_finish("Finish A", 28, 19)],
            "scale_not_metric",
            {"scale_state": ScaleState.RELATIVE},
        ),
        (BOTTLE, [], "catalogue_empty", {}),
    ],
)
def test_refusals_are_typed(points, catalogue, code, options) -> None:
    with pytest.raises(NeckFinishMatchError) as refused:
        match_neck_finish(
            neck_envelope(points, **{"scale_state": ScaleState.METRIC_UNVERIFIED, **options}),
            catalogue,
        )
    assert refused.value.code == code


@pytest.mark.parametrize("uncertainty", [-0.01, 0.5, math.nan])
def test_a_bad_uncertainty_is_refused(uncertainty) -> None:
    with pytest.raises(NeckFinishMatchError, match="uncertainty_invalid"):
        match_neck_finish(
            neck_envelope(BOTTLE, scale_state=ScaleState.METRIC_UNVERIFIED),
            [_finish("A", 28, 19)],
            scale_uncertainty=uncertainty,
        )


def test_only_metric_unverified_is_accepted_and_the_envelope_is_checked() -> None:
    with pytest.raises(NeckFinishMatchError, match="scale_not_metric"):
        neck_envelope(BOTTLE, scale_state=ScaleState.METRIC_VERIFIED)  # a fit never is
    with pytest.raises(NeckFinishMatchError, match="profile_invalid"):
        NeckEnvelope(math.nan, 19, 70)


@pytest.mark.parametrize(("t", "h"), [(0, 19), (28, float("nan")), (True, 19), ("28", 19)])
def test_a_bad_catalogue_entry_is_refused(t, h) -> None:
    with pytest.raises(NeckFinishMatchError, match="catalogue_entry_invalid"):
        CatalogueFinish("Bad", t, h)


@pytest.mark.parametrize("seed", range(40))
def test_radius_noise_does_not_break_the_ring_neck(seed) -> None:
    rng = np.random.default_rng(seed)
    noisy = [(a, r + rng.normal(0, 0.1)) for a, r in _dense(_ringed)]
    envelope = neck_envelope(noisy, scale_state=ScaleState.METRIC_UNVERIFIED)
    assert envelope.t_diameter_mm == pytest.approx(28.0, abs=0.2)
    assert envelope.h_height_mm == pytest.approx(18.0, abs=0.6)


def test_a_rounded_lip_does_not_end_the_neck_at_the_top() -> None:
    lipped = [(a, r - 1.5 if a >= 174.5 else r) for a, r in _dense(_ringed)]
    envelope = neck_envelope(lipped, scale_state=ScaleState.METRIC_UNVERIFIED)
    assert envelope.t_diameter_mm == pytest.approx(28.0)
    assert envelope.h_height_mm == pytest.approx(18.0, abs=0.2)


def test_a_narrow_closure_left_on_does_not_match_the_neck_finish() -> None:
    # a Ø30 closure over the Ø28 neck reads as a 30 mm neck: no false 28 mm match
    capped = [(a, 15.0 if a >= 157 else r) for a, r in _dense(_ringed, top=177)]
    result = match_neck_finish(
        neck_envelope(capped, scale_state=ScaleState.METRIC_UNVERIFIED),
        [_finish("Finish A", 28.0, 18.0)],
    )
    assert result.status == "no_match"


@pytest.mark.parametrize(("drop_mm", "count"), [(0.5, 2), (1.0, 3)])
def test_a_top_bead_wider_than_the_neck_keeps_the_full_finish_height(drop_mm, count) -> None:
    profile = _dense(_ringed)
    beaded = [
        (a, r + drop_mm) if i >= len(profile) - count else (a, r)
        for i, (a, r) in enumerate(profile)
    ]
    envelope = neck_envelope(beaded, scale_state=ScaleState.METRIC_UNVERIFIED)
    assert envelope.h_height_mm == pytest.approx(18.0, abs=0.2)
    assert envelope.t_diameter_mm == pytest.approx(28.0, abs=0.6)


@pytest.mark.parametrize("seed", range(100))
def test_noise_never_cuts_the_finish_short(seed) -> None:
    import random

    rng = random.Random(seed)
    noisy = [(a, r + rng.gauss(0, 0.15)) for a, r in _dense(_ringed)]
    envelope = neck_envelope(noisy, scale_state=ScaleState.METRIC_UNVERIFIED)
    assert envelope.h_height_mm == pytest.approx(18.0, abs=0.8)
