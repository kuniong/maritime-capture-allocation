"""Constructive ownership, common-clock, and period invariants."""

import pytest

from maritime_capture.invariants import (
    aggregate_ownership,
    average_periods,
    repeat_case,
    repeat_schedule,
    rotate_case,
    rotate_schedule,
)
from maritime_capture.model import solve
from maritime_capture.validation import check_schedule


def two_owner_case() -> dict:
    return {
        "id": "two_owners", "n_vessels": 2, "T": 4, "dt_hours": 1.0,
        "q": 1.0, "delay_steps": 1, "campaign_clean": False,
        "call": [[True, True, False, True]] * 2,
        "capture_max": [[0, 0, 2, 0], [0, 0, 1, 0]],
        "fixed_capture": [[0, 0, 0.5, 0], [0, 0, 1, 0]],
        "vessel_lean_cap": [1, 1], "vessel_rich_cap": [2, 2],
        "vessel_mass_cap": [2, 2], "stock": 2.0,
        "regen_cap": 2.0, "exchange_cap": 6.0,
        "shore_lean_cap": 2.0, "shore_rich_cap": 4.0,
        "regen_open": [0, 0, 0, 1], "heat_gj_per_tco2": 4.0,
        "heat_gj_available": [0, 0, 0, 8], "loss_fraction": 0.0,
        "capture_policy": "per_trip_constant", "capture_total_upper": 1.5,
        "trip_minimum_tco2": [0.2, 0.4], "vessel_minimum_tco2": [0.2, 0.4],
        "costs": {"holding": 1.0, "stock": 2.0},
        "metadata": {"vessels": ["A", "B"], "trips": [
            {"vessel": "A", "slots": [2], "proxy_capture_tco2": 2.0},
            {"vessel": "B", "slots": [2], "proxy_capture_tco2": 1.0},
        ]},
    }


def test_ownership_aggregation_keeps_material_and_common_costs() -> None:
    case = two_owner_case()
    result = solve(case, 1.5, mode="dedicated")
    assert result["objective"] == pytest.approx(1.5)
    result["checker"] = check_schedule(case, result)
    constructed = aggregate_ownership(result)
    assert constructed["status"] == "CONSTRUCTED"
    assert constructed["mode"] == "shared"
    assert "checker" not in constructed
    assert len(constructed["states"]["pipeline"]) == 1
    assert constructed["cost_breakdown"] == result["cost_breakdown"]
    assert check_schedule(case, constructed)["ok"]
    assert result["mode"] == "dedicated"


@pytest.mark.parametrize("shift", [1, -1, 5])
def test_common_clock_rotation_moves_active_heat_and_open_calendar(shift: int) -> None:
    case = two_owner_case()
    result = solve(case, 1.5)
    shifted_case = rotate_case(case, shift)
    shifted = rotate_schedule(result, shift)
    assert check_schedule(shifted_case, shifted)["ok"]
    shifted_case["heat_gj_available"] = case["heat_gj_available"]
    assert not check_schedule(shifted_case, shifted)["ok"]


def test_period_averaging_uses_actual_voyages_not_contiguous_fraction_blocks() -> None:
    case = two_owner_case()
    result = solve(case, 1.5)
    repeated_case = repeat_case(case, 2)
    # Reorder the same physical trips to vessel-major order.
    order = [0, 2, 1, 3]
    repeated_case["metadata"]["trips"] = [repeated_case["metadata"]["trips"][j] for j in order]
    repeated_case["trip_minimum_tco2"] = [repeated_case["trip_minimum_tco2"][j] for j in order]
    repeated = repeat_schedule(result, 2, case=repeated_case)
    assert repeated["trip_fractions"] == pytest.approx([0.25, 0.25, 1.0, 1.0])
    assert check_schedule(repeated_case, repeated)["ok"]
    folded = average_periods(repeated, 2, case=case)
    assert folded["trip_fractions"] == pytest.approx([0.25, 1.0])
    assert folded["objective"] == pytest.approx(result["objective"])
    assert folded["cost_breakdown"] == pytest.approx(result["cost_breakdown"])
    assert check_schedule(case, folded)["ok"]


def test_wrapping_voyage_connects_adjacent_repetitions() -> None:
    case = two_owner_case()
    case.update(
        id="wrapping_voyage", n_vessels=1,
        call=[[False, True, True, False]],
        capture_max=[[0.5, 0, 0, 0.5]], fixed_capture=[[0.5, 0, 0, 0.5]],
        vessel_lean_cap=[1], vessel_rich_cap=[2], vessel_mass_cap=[2],
        regen_open=[0, 1, 0, 0], heat_gj_available=[0, 4, 0, 0],
        capture_total_upper=1.0, trip_minimum_tco2=[1.0], vessel_minimum_tco2=[1.0],
        metadata={"vessels": ["A"], "trips": [
            {"vessel": "A", "slots": [3, 0], "proxy_capture_tco2": 1.0},
        ]},
    )
    result = solve(case, 1.0)
    repeated_case = repeat_case(case, 2)
    assert [trip["slots"] for trip in repeated_case["metadata"]["trips"]] == [[3, 4], [7, 0]]
    repeated = repeat_schedule(result, 2, case=repeated_case)
    assert check_schedule(repeated_case, repeated)["ok"]
    folded = average_periods(repeated, 2, case=case)
    assert check_schedule(case, folded)["ok"]


def test_maximum_capture_and_time_costs_scale_but_resources_do_not() -> None:
    case = two_owner_case()
    case.pop("capture_total_upper")
    result = solve(case, 0.0, objective="max_capture", size_resources=())
    repeated_case = repeat_case(case, 3)
    repeated = repeat_schedule(result, 3, case=repeated_case)
    assert repeated["objective"] == pytest.approx(3 * result["objective"])
    assert repeated["resource"] == result["resource"]
    assert repeated["cost_breakdown"]["stock"] == result["cost_breakdown"]["stock"]
    assert repeated["cost_breakdown"]["holding"] == pytest.approx(3 * result["cost_breakdown"]["holding"])
    assert check_schedule(repeated_case, repeated)["ok"]
    folded = average_periods(repeated, 3, case=case)
    assert folded["objective"] == pytest.approx(result["objective"])
    assert check_schedule(case, folded)["ok"]


def test_clean_campaign_is_not_a_change_of_origin() -> None:
    case = two_owner_case()
    case["campaign_clean"] = True
    with pytest.raises(ValueError, match="cyclic"):
        rotate_case(case, 1)
    with pytest.raises(ValueError, match="cyclic"):
        repeat_case(case, 2)
