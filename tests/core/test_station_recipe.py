"""PL-0525: owner's 81-shot station recipe (elevation-angle contract v2)."""

from __future__ import annotations

import json

import pytest

from packlab_core import multi_ring_capture_recipe
from packlab_core.station_recipe import (
    STATION_RECIPE_CONTRACT,
    StationRecipe,
    StationRecipeError,
    owner_recipe,
)

PINNED_OWNER_DIGEST = "af64b943b91e5515a0ecb5f2bb7c30fc4e4aa761807abefb3be017aca8b8780f"


def test_owner_recipe_is_81_shots_five_rings_of_sixteen_plus_top_down() -> None:
    recipe = owner_recipe()
    shots = recipe.shots()
    assert recipe.shot_count == len(shots) == 81
    assert recipe.platter_step_deg == 22.5
    rings = [s for s in shots if not s.top_down]
    assert sorted({s.elevation_deg for s in rings}) == [10.0, 20.0, 30.0, 40.0, 50.0]
    for elevation in (10.0, 20.0, 30.0, 40.0, 50.0):
        ring = [s.platter_deg for s in rings if s.elevation_deg == elevation]
        assert ring == [22.5 * i for i in range(16)]
    assert shots[-1].top_down and shots[-1].elevation_deg == 90.0
    assert sum(s.top_down for s in shots) == 1


def test_order_is_ring_by_ring_low_to_high_platter_clockwise_top_last() -> None:
    shots = owner_recipe().shots()
    assert [s.ordinal for s in shots] == list(range(81))
    keys = [(s.ring_index, s.stop_index) for s in shots]
    assert keys == sorted(keys)
    elevations = [s.elevation_deg for s in shots]
    assert elevations == sorted(elevations)
    assert shots[0].label == "e10-s01" and shots[15].label == "e10-s16"
    assert shots[16].label == "e20-s01" and shots[-1].label == "top"


def test_identity_is_stable_and_shot_ids_unique() -> None:
    a, b = owner_recipe(), StationRecipe.create((10, 20, 30, 40, 50), 16)
    assert a.recipe_id == b.recipe_id
    assert a.as_dict() == b.as_dict()
    ids = [s.shot_id for s in a.shots()]
    assert len(set(ids)) == 81
    other = StationRecipe.create((10.0, 20.0, 30.0, 40.0, 50.0), 16, start_platter_deg=11.25)
    assert other.recipe_id != a.recipe_id
    assert other.shots()[0].platter_deg == 11.25


def test_as_dict_is_planned_only_and_json_serializable() -> None:
    body = owner_recipe().as_dict()
    json.dumps(body)
    assert body["contract"] == STATION_RECIPE_CONTRACT
    assert body["angle_convention"] == "clockwise_from_reference"
    assert body["shot_count"] == 81 and len(body["shots"]) == 81
    assert body["hardware_control_performed"] is False
    assert body["physical_angles_observed"] is False
    assert {s["angle_status"] for s in body["shots"]} == {"PLANNED_NOT_OBSERVED"}


def test_v1_height_fraction_contract_is_unchanged() -> None:
    assert (
        multi_ring_capture_recipe.MULTI_RING_CAPTURE_RECIPE_CONTRACT
        == "packlab.multi-ring-capture-recipe.v1"
    )
    assert STATION_RECIPE_CONTRACT.endswith(".v2")


@pytest.mark.parametrize(
    ("elevations", "stops", "code"),
    [
        ((), 16, "ring_count_out_of_bounds"),
        ((10.0, 10.0), 16, "ring_elevations_not_strictly_increasing"),
        ((30.0, 20.0), 16, "ring_elevations_not_strictly_increasing"),
        ((0.0,), 16, "ring_elevation_invalid"),
        ((85.0,), 16, "ring_elevation_invalid"),
        ((float("nan"),), 16, "ring_elevation_invalid"),
        ((True,), 16, "ring_elevation_invalid"),
        ((10.0,), 2, "stops_per_ring_out_of_bounds"),
        ((10.0,), 129, "stops_per_ring_out_of_bounds"),
        ((10.0,), 16.0, "stops_per_ring_out_of_bounds"),
        ((10.0,), True, "stops_per_ring_out_of_bounds"),
        (tuple(float(v) for v in range(5, 70, 5)), 16, "ring_count_out_of_bounds"),
    ],
)
def test_bad_recipes_are_refused(elevations, stops, code) -> None:
    with pytest.raises(StationRecipeError, match=code):
        StationRecipe.create(elevations, stops)


def test_bad_start_angle_and_tampered_identity_are_refused() -> None:
    with pytest.raises(StationRecipeError, match="start_platter_angle_invalid"):
        StationRecipe.create(start_platter_deg=float("inf"))
    recipe = owner_recipe()
    with pytest.raises(StationRecipeError, match="recipe_identity_mismatch"):
        StationRecipe(recipe.recipe_id, (10.0, 20.0), 16)


def test_recipe_digest_is_pinned() -> None:
    # Changing this value changes every station recipe and shot id; bump the contract instead.
    assert owner_recipe().recipe_id == "station-recipe:" + PINNED_OWNER_DIGEST


def test_start_angles_wrap_into_zero_to_360() -> None:
    tiny = StationRecipe.create(start_platter_deg=-1e-20)
    assert tiny.start_platter_deg == 0.0
    near = StationRecipe.create(start_platter_deg=359.9999999999)
    assert all(0.0 <= s.platter_deg < 360.0 for s in near.shots())
    back = StationRecipe.create(start_platter_deg=-22.5)
    assert back.shots()[0].platter_deg == 337.5 and back.shots()[1].platter_deg == 0.0


def test_recipe_without_top_down_has_eighty_shots() -> None:
    recipe = StationRecipe.create(top_down=False)
    assert recipe.shot_count == len(recipe.shots()) == 80
    assert not any(s.top_down for s in recipe.shots())
    assert recipe.recipe_id != owner_recipe().recipe_id


@pytest.mark.parametrize(
    "changed",
    [
        {"stops_per_ring": 8},
        {"top_down": False},
        {"start_platter_deg": 45.0},
    ],
)
def test_tampering_any_field_is_refused(changed) -> None:
    recipe = owner_recipe()
    fields = {
        "elevations_deg": recipe.elevations_deg,
        "stops_per_ring": recipe.stops_per_ring,
        "top_down": recipe.top_down,
        "start_platter_deg": recipe.start_platter_deg,
    }
    fields.update(changed)
    with pytest.raises(StationRecipeError, match="recipe_identity_mismatch"):
        StationRecipe(recipe.recipe_id, **fields)


def test_list_and_non_bool_inputs_get_their_own_codes() -> None:
    with pytest.raises(StationRecipeError, match="ring_elevations_not_a_tuple"):
        StationRecipe.create([10.0, 20.0], 16)  # type: ignore[arg-type]
    with pytest.raises(StationRecipeError, match="top_down_invalid"):
        StationRecipe.create(top_down=1)  # type: ignore[arg-type]
