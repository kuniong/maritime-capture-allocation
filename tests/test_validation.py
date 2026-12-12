"""Replay an independently written cyclic witness and reject physical errors."""

import pytest

from maritime_capture.validation import check_schedule


def witness() -> tuple[dict, dict]:
    """One carrier tonne completes at zero and starts processing again at three."""
    case = {
        "id": "carried_processing", "n_vessels": 1, "T": 4,
        "dt_hours": 1.0, "q": 1.0, "delay_steps": 1,
        "call": [[True, True, False, True]], "capture_max": [[0, 0, 1, 0]],
        "vessel_lean_cap": [1.0], "vessel_rich_cap": [2.0],
        "vessel_mass_cap": [2.0], "stock": 2.0, "regen_cap": 1.0,
        "shore_lean_cap": 1.0, "shore_rich_cap": 2.0, "exchange_cap": 3.0,
        "loss_fraction": 0.0, "regen_open": [0, 0, 0, 1],
        "heat_gj_per_tco2": 4.0, "heat_gj_available": [0, 0, 0, 4],
        "capture_total_upper": 1.0, "capture_policy": "per_trip_constant",
        "costs": {"holding": 1.0},
        "metadata": {"vessels": ["A"], "trips": [
            {"vessel": "A", "slots": [2], "proxy_capture_tco2": 1.0},
        ]},
    }
    components = {key: 0.0 for key in (
        "stock", "regen_capacity", "shore_lean_capacity", "shore_rich_capacity",
        "exchange_capacity", "capture", "regen", "loading", "unloading",
        "holding", "makeup", "disposal",
    )}
    components.update(holding=4.0, total=4.0)
    result = {
        "status": "OPTIMAL", "mode": "shared", "policy": "flex",
        "target": 1.0, "objective_kind": "stock", "objective": 1.0,
        "size_resources": ["stock"], "trip_fractions": [1.0],
        "resource": {"stock": 1.0, "regen_cap": 1.0, "shore_lean_cap": 1.0,
                     "shore_rich_cap": 2.0, "exchange_cap": 3.0},
        "states": {"vessel_lean": [[0, 1, 1, 0, 0]],
                   "vessel_rich": [[0, 0, 0, 1, 0]],
                   "shore_lean": [[0, 0, 0, 0, 0]],
                   "shore_rich": [[0, 0, 0, 0, 0]],
                   "pipeline": [[[1, 0, 0, 0, 1]]]},
        "flows": {"capture": [[0, 0, 1, 0]], "load": [[1, 0, 0, 0]],
                  "unload": [[0, 0, 0, 1]], "regen": [[0, 0, 0, 1]],
                  "makeup": [[0, 0, 0, 0]]},
        "cost_breakdown": components,
    }
    return case, result


def test_manual_witness_conserves_carrier_co2_and_heat() -> None:
    case, result = witness()
    report = check_schedule(case, result)
    assert report["ok"], report["violations"]
    assert report["metrics"]["initial_base_stock"] == 1.0
    assert report["metrics"]["initial_added_co2"] == 1.0
    assert report["metrics"]["captured_co2"] == 1.0
    assert report["metrics"]["regenerated_co2"] == 1.0
    assert report["metrics"]["total_processing_heat_gj"] == 4.0
    assert report["independent_of_optimizer"]


@pytest.mark.parametrize(
    ("change", "expected_check"),
    [
        (lambda c, r: r["states"]["pipeline"][0][0].__setitem__(-1, 0), "matched_boundary:pipeline"),
        (lambda c, r: r["states"]["pipeline"][0][0].__setitem__(0, 0), "load_available_lean"),
        (lambda c, r: c["vessel_rich_cap"].__setitem__(0, 1), "vessel_rich_cap"),
        (lambda c, r: c["heat_gj_available"].__setitem__(3, 0), "distributed_process_heat"),
        (lambda c, r: r["trip_fractions"].__setitem__(0, 0.5), "constant_trip_fraction"),
        (lambda c, r: c.update(trip_minimum_tco2=[1.1]), "trip_capture_minimum"),
        (lambda c, r: c.update(capture_total_upper=0.9), "fleet_capture_upper"),
        (lambda c, r: r["cost_breakdown"].update(holding=0), "cost:holding"),
        (lambda c, r: c.update(campaign_clean=True), "clean_campaign_initial:pipeline"),
    ],
)
def test_corrupted_witness_is_rejected(change, expected_check: str) -> None:
    case, result = witness()
    change(case, result)
    report = check_schedule(case, result)
    assert not report["ok"]
    assert any(expected_check in x["check"] for x in report["violations"])


def test_receiving_peak_is_checked_even_when_net_shore_stock_is_zero() -> None:
    case, result = witness()
    case["shore_lean_cap"] = result["resource"]["shore_lean_cap"] = 0.5
    report = check_schedule(case, result)
    assert not report["ok"]
    assert any(x["check"] == "shore_lean_peak:0" for x in report["violations"])


def test_invalid_shape_or_nonfinite_quantity_returns_a_report() -> None:
    case, result = witness()
    result["states"]["pipeline"] = []
    assert not check_schedule(case, result)["ok"]
    case, result = witness()
    result["flows"]["capture"][0][2] = float("nan")
    report = check_schedule(case, result)
    assert not report["ok"]
    assert report["violations"][0]["check"] == "schema_or_input"
