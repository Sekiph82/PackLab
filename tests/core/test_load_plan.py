"""PL-0513: requests for ERP's shared load optimizer and checks on its answers (no solver here)."""

from __future__ import annotations

import math

import pytest

from packlab_core.carton_case import CartonCaseSpec, design_carton_case
from packlab_core.load_plan import (
    LoadItem,
    LoadPlanError,
    LoadSpace,
    case_load_item,
    load_plan_request,
    parse_load_plan,
)

PALLET = LoadSpace("EUR-1", 1200, 800, 1500, 1000, copies=2)


def test_a_case_design_becomes_an_upright_item_with_its_outside_size() -> None:
    design = design_carton_case(CartonCaseSpec(70, 70, 220, 4, 3))
    item = case_load_item(design, gross_weight_kg=9.2, copies=40)
    request = load_plan_request([PALLET], [item], time_limit_s=5)
    sent = request["items"][0]
    assert (sent["length_mm"], sent["width_mm"], sent["height_mm"]) == tuple(
        math.ceil(v) for v in design.outside_mm
    )
    assert sent["rotate"] == "upright" and sent["id"] == design.revision_id
    assert "max_weight_above_kg" not in sent  # never derived from the BCT estimate
    assert request["objective"] == "bin_packing" and request["bins"][0]["copies"] == 2


@pytest.mark.parametrize(
    ("spaces", "items", "kwargs", "code"),
    [
        ([PALLET], [LoadItem("a", 0, 1, 1, 1)], {}, "sizes_and_weights_must_be_positive"),
        ([PALLET], [LoadItem("a", 1, 1, 1, True)], {}, "sizes_and_weights_must_be_positive"),
        ([PALLET], [LoadItem("a", 1, 1, 1, 1, copies=0)], {}, "copies_must_be"),
        ([PALLET], [LoadItem("a", 1, 6000, 1, 1)], {}, "size_outside"),
        ([PALLET], [LoadItem("a" * 81, 1, 1, 1, 1)], {}, "id_required"),
        (
            [PALLET],
            [LoadItem("a", 1, 1, 1, 1, copies=3000), LoadItem("b", 1, 1, 1, 1, copies=3000)],
            {},
            "too_many_item_copies",
        ),
        ([PALLET], [LoadItem("a", 1, 1, 1, 1, rotate="side")], {}, "rotate_must_be"),
        ([PALLET], [LoadItem("a", 1, 1, 1, 1)], {"time_limit_s": 61}, "time_limit"),
        ([PALLET], [LoadItem("a", 1, 1, 1, 1)], {"objective": "fastest"}, "objective"),
        ([PALLET], [LoadItem("a", 1, 1, 1, 1)] * 2, {}, "ids_must_be_unique"),
        ([], [LoadItem("a", 1, 1, 1, 1)], {}, "spaces_and_items_required"),
    ],
)
def test_requests_erp_would_refuse_are_not_sent(spaces, items, kwargs, code) -> None:  # noqa: ANN001
    with pytest.raises(LoadPlanError, match=code):
        load_plan_request(spaces, items, **kwargs)


def _answer(**changes: object) -> dict[str, object]:
    answer: dict[str, object] = {
        "solver": "PackingSolver",
        "feasible": True,
        "optimal": True,
        "bins_used": 1,
        "unplaced": {},
        "bins": [
            {
                "bin_id": "EUR-1",
                "copies": 2,
                "weight_kg": 17.0,
                "items": [{"item_id": "a", "x_mm": 0, "y_mm": 0, "z_mm": 0, "rotation": "XYZ"}],
            }
        ],
    }
    answer.update(changes)
    return answer


def test_an_answer_is_read_against_the_request_it_answers() -> None:
    request = load_plan_request([PALLET], [LoadItem("a", 400, 300, 250, 8.5, copies=2)])
    plan = parse_load_plan(_answer(), request)
    assert plan.placed_copies() == {"a": 2} and plan.optimal
    unknown_item = _answer(bins=[{**_answer()["bins"][0], "items": [{"item_id": "zz"}]}])  # type: ignore[index]
    for bad, code in (
        ([], "not_an_object"),
        (_answer(bins=[{**_answer()["bins"][0], "bin_id": "EUR-9"}]), "unknown_bin"),  # type: ignore[index]
        (unknown_item, "unknown_item"),
        (_answer(unplaced={"a": 0}), "bad_counts"),
        (_answer(unplaced={"zz": 2}), "bad_counts"),
        ({"solver": "x"}, "malformed"),
    ):
        with pytest.raises(LoadPlanError, match=code):
            parse_load_plan(bad, request)


def test_millimetres_are_rounded_to_the_safe_side() -> None:
    request = load_plan_request(
        [LoadSpace("P", 1200.9, 800.9, 1500.9, 1000)], [LoadItem("c", 400.1, 300.1, 250.1, 8)]
    )
    assert [request["bins"][0][k] for k in ("length_mm", "width_mm", "height_mm")] == [
        1200,
        800,
        1500,
    ]
    assert [request["items"][0][k] for k in ("length_mm", "width_mm", "height_mm")] == [
        401,
        301,
        251,
    ]


def test_odd_answers_are_refused_not_crashed_on() -> None:
    import json

    request = load_plan_request([PALLET], [LoadItem("a", 400, 300, 250, 8.5, copies=2)])
    first = _answer()["bins"][0]  # type: ignore[index]
    infinite = json.loads('{"x": Infinity}')["x"]
    for bad in (
        _answer(bins_used=infinite),
        _answer(bins=[{**first, "copies": infinite}]),
        _answer(unplaced={"a": infinite}),
        _answer(bins=[{**first, "copies": 2.7}]),
        _answer(bins_used=True),
        _answer(feasible="false"),
        _answer(unplaced={"a": 3}),  # more than requested
    ):
        with pytest.raises(LoadPlanError):
            parse_load_plan(bad, request)
    with pytest.raises(LoadPlanError, match="request_not_built"):
        parse_load_plan(_answer(), {"objective": "bin_packing"})
    no_copies = {**request, "items": [{"id": "a"}]}
    with pytest.raises(LoadPlanError, match="request_not_built"):
        parse_load_plan(_answer(), no_copies)


@pytest.mark.parametrize("limit", ["abc", True, -1.0, float("nan"), 60001.0])
def test_a_stacking_limit_must_be_a_real_weight(limit) -> None:  # noqa: ANN001
    with pytest.raises(LoadPlanError, match="max_weight_above"):
        LoadItem("a", 1, 1, 1, 1, max_weight_above_kg=limit).as_request()
    assert (
        LoadItem("a", 1, 1, 1, 1, max_weight_above_kg=120).as_request()["max_weight_above_kg"]
        == 120.0
    )


@pytest.mark.parametrize("size", [float("nan"), float("inf"), 5000.0001])
def test_sizes_outside_the_optimizer_range_are_refused(size: float) -> None:
    with pytest.raises(LoadPlanError):
        load_plan_request([PALLET], [LoadItem("a", 100, size, 100, 1)])
