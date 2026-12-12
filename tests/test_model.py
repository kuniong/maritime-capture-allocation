"""Analytical controls for allocation, material reuse, and thermal residence."""

import pytest

from maritime_capture.model import solve
from maritime_capture.validation import check_schedule


def allocation_case() -> dict:
    """Two sequential voyages with opportunities 2 and 1 tCO2."""
    return {
        "id": "two_voyages", "n_vessels": 1, "T": 8, "dt_hours": 1.0,
        "q": 1.0, "delay_steps": 1, "campaign_clean": False,
        "call": [[True, True, False, False, True, True, False, False]],
        "capture_max": [[0, 0, 2.0, 0, 0, 0, 1.0, 0]],
        "vessel_lean_cap": [2.0], "vessel_rich_cap": [4.0],
        "vessel_mass_cap": [4.0], "stock": 1.0,
        "shore_lean_cap": 2.0, "shore_rich_cap": 4.0,
        "regen_cap": 2.0, "exchange_cap": 6.0,
        "regen_open": [1, 1, 0, 0, 1, 1, 0, 0],
        "heat_gj_per_tco2": 4.0,
        "heat_gj_available": [8, 8, 0, 0, 8, 8, 0, 0],
        "loss_fraction": 0.0, "capture_total_upper": 2.0,
        "costs": {"holding": 1.0},
        "metadata": {"vessels": ["A"], "trips": [
            {"vessel": "A", "slots": [2], "proxy_capture_tco2": 2.0},
            {"vessel": "A", "slots": [6], "proxy_capture_tco2": 1.0},
        ]},
    }


@pytest.mark.parametrize("mode", ["shared", "dedicated"])
@pytest.mark.parametrize(
    ("policy", "expected"),
    [("per_vessel_constant", 4 / 3), ("per_trip_constant", 1.0), ("flex", 1.0)],
)
def test_capture_policy_stock_bounds(mode: str, policy: str, expected: float) -> None:
    case = allocation_case()
    case["capture_policy"] = policy
    result = solve(case, 2.0, mode=mode)
    assert result["status"] == "OPTIMAL"
    assert result["objective"] == pytest.approx(expected)
    assert check_schedule(case, result)["ok"]
    assert sum(map(sum, result["flows"]["makeup"])) == pytest.approx(0.0, abs=1e-9)
    if policy == "per_vessel_constant":
        assert result["capture_fractions"] == pytest.approx([2 / 3])
    elif policy == "per_trip_constant":
        assert result["trip_fractions"] == pytest.approx([0.5, 1.0])


def test_voyage_minimum_is_enforced_during_optimization() -> None:
    case = allocation_case()
    case["trip_minimum_tco2"] = [1.5, 0.5]
    case["capture_policy"] = "per_trip_constant"
    result = solve(case, 2.0)
    assert result["objective"] == pytest.approx(1.5)
    assert check_schedule(case, result)["ok"]
    # A common fraction meeting the first minimum would capture at least 2.25.
    case["capture_policy"] = "per_vessel_constant"
    assert solve(case, 2.0)["status"] == "INFEASIBLE"


@pytest.mark.parametrize(
    ("policy", "maximum"), [("per_vessel_constant", 1.5), ("per_trip_constant", 2.0)],
)
def test_maximum_capture_precedes_holding_cost(policy: str, maximum: float) -> None:
    case = allocation_case()
    case.pop("capture_total_upper")
    case["capture_policy"] = policy
    case["costs"]["holding"] = 1000.0
    result = solve(case, 0.0, objective="max_capture", size_resources=())
    assert result["objective"] == pytest.approx(maximum)
    assert result["lexicographic_cost_status"] == 0
    assert result["cost_breakdown"]["holding"] > maximum
    assert check_schedule(case, result)["ok"]


def thermal_case() -> dict:
    case = allocation_case()
    case.update(
        id="two_slot_processing", campaign_clean=True, delay_steps=2,
        call=[[True, True, False, False, True, True, True, True]],
        capture_max=[[0, 0, 1.0, 0, 0, 0, 0, 0]],
        capture_policy="per_trip_constant", capture_total_upper=1.0,
        regen_open=[0, 0, 0, 0, 1, 0, 0, 0],
        heat_gj_available=[0, 0, 0, 0, 2, 2, 0, 0],
        metadata={"vessels": ["A"], "trips": [
            {"vessel": "A", "slots": [2], "proxy_capture_tco2": 1.0},
        ]},
    )
    return case


def test_processing_completes_after_exact_delay_without_heat_at_completion() -> None:
    case = thermal_case()
    result = solve(case, 1.0)
    assert result["status"] == "OPTIMAL"
    assert result["objective"] == pytest.approx(1.0)
    assert result["flows"]["regen"][0][4] == pytest.approx(1.0)
    assert result["states"]["pipeline"][0][1][5] == pytest.approx(1.0)
    assert result["states"]["pipeline"][0][0][6] == pytest.approx(1.0)
    report = check_schedule(case, result)
    assert report["ok"]
    assert report["metrics"]["processing_heat_gj_by_slot"] == pytest.approx([0, 0, 0, 0, 2, 2, 0, 0])


def test_equal_total_heat_cannot_pause_an_active_stage() -> None:
    case = thermal_case()
    case["heat_gj_available"] = [0, 0, 0, 0, 2, 0, 2, 0]
    assert sum(case["heat_gj_available"]) == 4.0
    assert solve(case, 1.0)["status"] == "INFEASIBLE"


def test_cyclic_pipeline_is_paid_and_cannot_be_deleted_at_campaign_end() -> None:
    case = allocation_case()
    case.update(
        id="boundary_processing", T=4, capture_total_upper=1.0,
        call=[[True, True, False, True]], capture_max=[[0, 0, 1.0, 0]],
        regen_open=[0, 0, 0, 1], heat_gj_available=[0, 0, 0, 4],
        capture_policy="per_trip_constant",
        metadata={"vessels": ["A"], "trips": [
            {"vessel": "A", "slots": [2], "proxy_capture_tco2": 1.0},
        ]},
    )
    result = solve(case, 1.0)
    assert result["objective"] == pytest.approx(1.0)
    assert result["states"]["pipeline"][0][0][0] == pytest.approx(1.0)
    assert result["states"]["pipeline"][0][0][-1] == pytest.approx(1.0)
    assert check_schedule(case, result)["ok"]
    case["campaign_clean"] = True
    assert solve(case, 1.0)["status"] == "INFEASIBLE"


def test_alternating_owners_can_reuse_one_shared_carrier() -> None:
    case = allocation_case()
    case.update(
        id="alternating_vessels", n_vessels=2, capture_policy="flex",
        call=case["call"] * 2,
        capture_max=[[0, 0, 1, 0, 0, 0, 0, 0], [0, 0, 0, 0, 0, 0, 1, 0]],
        vessel_lean_cap=[1, 1], vessel_rich_cap=[2, 2], vessel_mass_cap=[2, 2],
        metadata={"vessels": ["A", "B"], "trips": [
            {"vessel": "A", "slots": [2], "proxy_capture_tco2": 1.0},
            {"vessel": "B", "slots": [6], "proxy_capture_tco2": 1.0},
        ]},
    )
    for mode, stock in (("shared", 1.0), ("dedicated", 2.0)):
        result = solve(case, 2.0, mode=mode)
        assert result["objective"] == pytest.approx(stock)
        assert check_schedule(case, result)["ok"]


def test_resource_purchase_floor_does_not_force_unused_stock_into_tanks() -> None:
    case = allocation_case()
    case["capture_policy"] = "per_trip_constant"
    result = solve(case, 2.0, resource_lower_bounds={"stock": 3.0})
    assert result["objective"] == pytest.approx(3.0)
    report = check_schedule(case, result)
    assert report["ok"]
    assert report["metrics"]["maximum_base_stock"] == pytest.approx(1.0)


def test_carrier_loss_requires_matching_makeup() -> None:
    case = thermal_case()
    case["loss_fraction"] = 0.1
    result = solve(case, 1.0)
    report = check_schedule(case, result)
    assert result["status"] == "OPTIMAL"
    assert report["ok"]
    assert report["metrics"]["base_makeup"] == pytest.approx(0.1)
    assert report["metrics"]["base_loss"] == pytest.approx(0.1)
