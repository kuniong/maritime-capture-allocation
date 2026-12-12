"""Scientific input regression, source arithmetic and cyclic schedule checks."""
import hashlib
import json
import math
from collections import Counter

import pytest

from maritime_capture.instances import (
    ABSOLUTE_TARGET, LOW, build_jobs, design, heat_case, load_emissions,
    load_process_points, make_campaign, make_weekly, rotate_all,
)


@pytest.fixture(scope="module")
def jobs():
    return build_jobs()


def test_complete_coefficient_catalog(jobs):
    """Lock the complete scientific coefficient catalog, excluding descriptions."""
    assert len(jobs) == len({job["run_id"] for job in jobs}) == 242
    assert Counter(job["experiment"] for job in jobs) == {
        "A_campaign": 16, "A_flex_control": 8, "B_continuing": 12,
        "B_horizon": 16, "B_origin": 16, "B_flex_control": 6,
        "C_minimum": 64, "D_design": 72, "D_heat_phase": 32,
    }
    coefficients = [
        {**{key: value for key, value in job.items() if key != "case"},
         "case": {key: value for key, value in job["case"].items() if key not in ("id", "metadata")}}
        for job in jobs
    ]
    encoded = json.dumps(coefficients, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()
    assert hashlib.sha256(encoded).hexdigest() == "faf0411da9af25c0d8b2dcaf9a8aa21becf5a872e978240a9e7e28f96739a3c7"


def test_emissions_proxy_arithmetic():
    data = load_emissions()
    assert data["capture_factor"] == .30
    assert {(r["year"], r["imo"]) for r in data["records"]} == {
        (year, imo) for year in (2024, 2025) for imo in ("9436214", "9436290")
    }
    for record in data["records"]:
        raw = record["raw"]
        annual = (raw["total_co2_t"] - raw["co2_in_ms_ports_t"]) / raw["time_at_sea_h"]
        assert annual == record["annual_reported_voyage_co2_per_sea_hour"]
        assert data["capture_factor"] * annual == record["capture_proxy_tco2_per_hour"]
        assert record["columns"]["total_co2_t"]["one_based"] == 29
        assert record["columns"]["time_at_sea_h"]["one_based"] == 71


def test_coupled_process_capacity():
    basis = load_process_points()["capacity_conversion"]
    gamma = basis["w_co2_free_aqueous_mea"] * basis["M_CO2_g_per_mol"] / basis["M_MEA_g_per_mol"]
    assert gamma == basis["gamma"]
    for point in basis["points"]:
        q = gamma * (point["alpha_rich"] - point["alpha_lean"]) / (1 + gamma * point["alpha_lean"])
        assert q == point["derived_q_t_additionalco2_per_t_referencelean"]
        case = design(point=point["label"])
        assert case["q"] == q
        assert case["heat_gj_per_tco2"] == point["specific_heat_GJ_per_tco2"]
        assert case["heat_gj_available"][0] == q * point["specific_heat_GJ_per_tco2"] * 70. * .25
        assert case["metadata"]["process_point"]["temperature_C"] == point["temperature_C"]


def assert_complete_trip_partition(case):
    counts = [[0] * case["T"] for _ in range(case["n_vessels"])]
    for trip in case["metadata"]["trips"]:
        v = case["metadata"]["vessels"].index(trip["vessel"])
        assert len(trip["slots"]) * case["dt_hours"] == trip["planned_exposure_h"]
        for t in trip["slots"]:
            counts[v][t] += 1
    for v in range(case["n_vessels"]):
        assert counts[v] == [int(x > 0) for x in case["capture_max"][v]]
        assert not any(call and opportunity > 0 for call, opportunity in zip(case["call"][v], case["capture_max"][v]))


@pytest.mark.parametrize("periods", [1, 2, 4])
def test_exact_repetition_and_boundary_coverage(periods):
    one = make_weekly()
    case = make_weekly(periods=periods)
    assert case["T"] == 672 * periods
    assert len(case["metadata"]["trips"]) == 4 * periods
    for field in ("call", "capture_max"):
        for v in range(2):
            assert case[field][v] == one[field][v] * periods
    assert_complete_trip_partition(case)
    assert case["capture_max"][0][0] > 0
    assert case["call"][1][0] is True
    assert [tr["planned_exposure_h"] for tr in one["metadata"]["trips"]] == [34.25, 28.5, 25.5, 91.]


@pytest.mark.parametrize("hours", [24., 72.])
def test_common_rotation_and_current_wrap_flags(hours):
    base = design()
    case = rotate_all(base, hours)
    k = round(hours / case["dt_hours"])
    for field in ("call", "capture_max"):
        assert case[field] == [row[k:] + row[:k] for row in base[field]]
    assert_complete_trip_partition(case)
    H = case["T"] * case["dt_hours"]
    for trip in case["metadata"]["trips"]:
        expected = math.floor(trip["unwrapped_departure_h"] / H) != math.floor((trip["unwrapped_arrival_h"] - 1e-9) / H)
        assert trip["wraps_horizon"] is expected
    assert case["metadata"]["trips"][2]["wraps_horizon"] is False
    assert case["metadata"]["trips"][3]["wraps_horizon"] is (hours == 72.)


def test_finite_clocks_and_participation():
    four, five = make_campaign("four_trip"), make_campaign("five_trip")
    assert four["T"] * four["dt_hours"] == 240.
    assert five["T"] * five["dt_hours"] == 385.
    assert len(four["metadata"]["trips"]) == 4
    assert len(five["metadata"]["trips"]) == 5
    assert "Common unzoned" in four["metadata"]["clock"]
    assert "DST included" in five["metadata"]["clock"]
    assert five["metadata"]["utc_start"] == "2025-03-19T23:00:00+00:00"
    assert five["metadata"]["trips"][-1]["planned_exposure_h"] == 89.
    for case in (four, five):
        assert case["campaign_clean"] is True
        assert_complete_trip_partition(case)


def test_targets_and_obligation_arrays(jobs):
    assert LOW == 85.84024517536932 / 263.3894854630393
    assert ABSOLUTE_TARGET == 85.84024517536932
    for job in jobs:
        case = job["case"]
        if job["objective"] == "stock":
            assert case["capture_total_upper"] == job["target"]
        else:
            assert job["target"] == 0.
            assert "capture_total_upper" not in case
        if job["floor_kind"] == "voyage":
            expected = [job["beta"] * sum(case["capture_max"][case["metadata"]["vessels"].index(tr["vessel"])][t] for t in tr["slots"])
                        for tr in case["metadata"]["trips"]]
            assert case["trip_minimum_tco2"] == expected
        if job["floor_kind"] == "vessel":
            assert case["vessel_minimum_tco2"] == [job["beta"] * sum(row) for row in case["capture_max"]]


def test_all_three_onboard_bounds_change(jobs):
    for mass, setting in ((95., "mass95"), (475., "baseline"), (950., "mass950")):
        selected = [j for j in jobs if j["experiment"] == "D_design" and j["setting"] == setting]
        assert len(selected) == 8
        for job in selected:
            for field in ("vessel_lean_cap", "vessel_rich_cap", "vessel_mass_cap"):
                assert job["case"][field] == [mass, mass]
    case = design()
    opportunity = case["metadata"]["trips"][3]["proxy_capture_tco2"]
    mass_bound = case["q"] * case["vessel_mass_cap"][1] / (1 + case["q"])
    assert .25 * opportunity > mass_bound


def test_heat_phases_preserve_resources_and_ship_calls():
    baseline = heat_case(0.)
    for phase in (0., 6., 12., 18.):
        case = heat_case(phase)
        assert case["call"] == baseline["call"]
        assert case["capture_max"] == baseline["capture_max"]
        assert sorted(case["regen_open"]) == sorted(baseline["regen_open"])
        assert sorted(case["heat_gj_available"]) == sorted(baseline["heat_gj_available"])
        assert sum(case["regen_open"]) * case["dt_hours"] == 80.
        assert case["vessel_mass_cap"] == [950., 950.]
        assert all(heat == 0. for heat, opened in zip(case["heat_gj_available"], case["regen_open"]) if not opened)


def test_mutable_inputs_are_isolated():
    first, second = build_jobs()[:2]
    original = second["case"]["capture_max"][0][0]
    first["case"]["capture_max"][0][0] = 12345.
    assert second["case"]["capture_max"][0][0] == original
    records = load_emissions()
    records["records"][0]["raw"]["total_co2_t"] = -1.
    assert load_emissions()["records"][0]["raw"]["total_co2_t"] > 0


def test_packaged_resources_do_not_depend_on_working_directory(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    assert len(load_emissions()["records"]) == 4
    assert design()["metadata"]["capture_proxy_source_year"] == 2024


@pytest.mark.parametrize("kwargs", [{"periods": 0}, {"periods": True}, {"periods": 1.5}, {"dt": .5}, {"dt": -.25}, {"phase_hours": .1}])
def test_invalid_schedule_grids_are_rejected(kwargs):
    with pytest.raises(ValueError):
        make_weekly(**kwargs)
