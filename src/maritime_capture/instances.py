"""Public numerical inputs and deterministic maritime service instances."""
from __future__ import annotations

import copy
import json
import math
from importlib.resources import files


def _load(name: str) -> dict:
    return json.loads(files("maritime_capture").joinpath("data", name).read_text(encoding="utf-8"))


def load_emissions() -> dict:
    """Return annual source records, worksheet locators and proxy derivations."""
    return _load("emissions.json")


def load_process_points() -> dict:
    """Return coupled MEA loading, temperature, duty and mass-basis inputs."""
    return _load("process_points.json")


def load_timetable() -> dict:
    """Return the published-call fragments and repeated-service assumptions."""
    return _load("timetable.json")


_TARGETS = _load("finite_campaigns.json")
ABSOLUTE_TARGET = _TARGETS["absolute_target_tco2"]
LOW = ABSOLUTE_TARGET / _TARGETS["expanded_opportunity_for_share_tco2"]
WEEK = 168.0
CORNERS = {
    "DC": ("dedicated", "per_vessel_constant"),
    "DV": ("dedicated", "per_trip_constant"),
    "SC": ("shared", "per_vessel_constant"),
    "SV": ("shared", "per_trip_constant"),
    "DF": ("dedicated", "flex"),
    "SF": ("shared", "flex"),
}


def _process_point(label: str) -> dict:
    points = load_process_points()["capacity_conversion"]["points"]
    try:
        return next(point for point in points if point["label"] == label)
    except StopIteration as exc:
        raise ValueError(f"Unknown process point: {label}") from exc


def _source_metadata() -> dict:
    timetable = load_timetable()
    conversion = load_process_points()["capacity_conversion"]
    emissions = load_emissions()
    names = [vessel["name"] for vessel in timetable["vessels"]]
    imos = [vessel["imo"] for vessel in timetable["vessels"]]
    records = [next(r for r in emissions["records"] if r["year"] == 2024 and r["imo"] == imo) for imo in imos]
    return {
        "hub": "Rotterdam RST south side",
        "vessels": names,
        "imos": imos,
        "emissions_records": records,
        "capture_proxy_source_year": 2024,
        "capture_proxy_tco2_per_hour": [r["capture_proxy_tco2_per_hour"] for r in records],
        "process_basis": {key: conversion[key] for key in (
            "w_co2_free_aqueous_mea", "M_CO2_g_per_mol", "M_MEA_g_per_mol", "gamma")},
        "schedule_source": timetable["source"],
        "input_classification": {
            "annual_emissions_and_planned_calls": "published numerical inputs",
            "capture_opportunities_and_working_capacity": "derived planning quantities",
            "repetition_clocks_and_capacities": "prospective service assumptions",
        },
        "secondary_objective_units": "carrier-tonne-hours; no monetary coefficients",
    }


def _on_grid(value: float, dt: float) -> bool:
    return abs(value / dt - round(value / dt)) < 1e-8


def _contains(hour: float, start: float, end: float) -> bool:
    return (hour - start) % WEEK < end - start - 1e-9


def _costs() -> dict:
    result = {key: 0.0 for key in (
        "stock", "regen_capacity", "shore_lean_capacity", "shore_rich_capacity",
        "exchange_capacity", "capture", "regen", "loading", "unloading", "holding", "makeup", "disposal")}
    result["holding"] = 1.0
    return result


def _check_trip_coverage(case: dict) -> None:
    coverage = [[0] * case["T"] for _ in range(case["n_vessels"])]
    for trip in case["metadata"]["trips"]:
        vessel = case["metadata"]["vessels"].index(trip["vessel"])
        for slot in trip["slots"]:
            coverage[vessel][slot] += 1
    for vessel in range(case["n_vessels"]):
        if any(coverage[vessel][t] != int(case["capture_max"][vessel][t] > 0) for t in range(case["T"])):
            raise ValueError("Complete voyages must partition every positive capture-opportunity slot")


def make_weekly(periods: int = 1, phase_hours: float = 0.0, dt: float = 0.25) -> dict:
    """Construct cyclic service; phase_hours shifts Endeavour alone.

    A common change of origin is implemented separately by ``rotate_all``.
    Coarser grids that cannot represent the source quarter hour are rejected.
    """
    if isinstance(periods, bool) or int(periods) != periods or periods < 1:
        raise ValueError("periods must be a positive integer")
    if not math.isfinite(dt) or dt <= 0 or not _on_grid(WEEK, dt):
        raise ValueError("dt must divide the168-hour cycle exactly")
    if not math.isfinite(phase_hours) or not _on_grid(phase_hours, dt):
        raise ValueError("phase_hours must lie on the time grid")
    timetable = load_timetable()
    hub = timetable["hub_windows_h"]
    remote = timetable["remote_windows_h"]
    windows = timetable["voyage_windows_h"]
    boundaries = [x for vessel in hub for interval in vessel for x in interval]
    boundaries += [x for vessel in remote for a, b, _ in vessel for x in (a, b)]
    if not all(_on_grid(value, dt) for value in boundaries) or not _on_grid(6.0, dt):
        raise ValueError("dt cannot preserve the published quarter-hour boundaries")
    count = int(periods)
    phase = phase_hours % WEEK
    T = round(count * WEEK / dt)
    metadata = _source_metadata()
    names, imos = metadata["vessels"], metadata["imos"]
    rates = metadata["capture_proxy_tco2_per_hour"]
    calls, capture = [], []
    for vessel in range(len(names)):
        shift = phase if vessel == 1 else 0.0
        call_row, capture_row = [], []
        for t in range(T):
            hour = (t * dt - shift) % WEEK
            at_hub = any(_contains(hour, begin, end) for begin, end in hub[vessel])
            at_remote = any(_contains(hour, begin, end) for begin, end, _ in remote[vessel])
            if at_hub and at_remote:
                raise ValueError("Hub and remote-port windows overlap")
            call_row.append(at_hub)
            capture_row.append(0.0 if at_hub or at_remote else rates[vessel] * dt)
        calls.append(call_row)
        capture.append(capture_row)
    trips = []
    horizon = count * WEEK
    for vessel, name in enumerate(names):
        shift = phase if vessel == 1 else 0.0
        for week in range(count):
            for trip_no, (departure, arrival) in enumerate(windows[vessel]):
                start = (departure + shift) % WEEK + week * WEEK
                end = start + (arrival - departure)
                indices = [i % T for i in range(round(start / dt), round(end / dt)) if capture[vessel][i % T] > 0]
                exposure = len(indices) * dt
                if abs(exposure - timetable["exposure_h"][vessel][trip_no]) > 1e-8:
                    raise ValueError("Voyage exposure differs from the declared template")
                trips.append({
                    "vessel": name, "imo": imos[vessel], "week": week, "trip_in_week": trip_no,
                    "relative_departure_h": start % horizon, "relative_arrival_h": end % horizon,
                    "unwrapped_departure_h": start, "unwrapped_arrival_h": end,
                    "wraps_horizon": math.floor(start / horizon) != math.floor((end - 1e-9) / horizon),
                    "slots": indices, "planned_exposure_h": exposure, "proxy_capture_tco2": exposure * rates[vessel],
                })
    point = _process_point("Jiangyou nominal")
    total = sum(map(sum, capture))
    metadata.update(
        case_type="prospective_repeated_service", period_hours=WEEK, periods=count, horizon_hours=horizon,
        anchor="Friday00:00, fixed Rotterdam CET", clock=timetable["clock"],
        common_origin_shift_h=0.0, relative_endeavour_phase_h=phase,
        terminal_rule="Cyclic vessel, shore and processing inventories",
        process_point=point, trips=trips, complete_proxy_capture_tco2=total,
        weekly_proxy_capture_tco2=total / count,
        full_capture_available_hours_per_week=[sum(value > 0 for value in row) * dt / count for row in capture],
        source_hub_windows_hours_from_friday=hub,
        source_remote_windows_hours_from_friday=remote,
        source_assumptions=timetable["assumptions"],
    )
    case = {
        "id": f"continuing_{count}w_phase{phase:g}", "n_vessels": len(names), "T": T, "dt_hours": dt,
        "q": point["derived_q_t_additionalco2_per_t_referencelean"], "delay_steps": round(6.0 / dt),
        "call": calls, "capture_max": capture,
        "vessel_lean_cap": [475.0] * 2, "vessel_rich_cap": [475.0] * 2, "vessel_mass_cap": [475.0] * 2,
        "stock": 1e6, "regen_cap": 1e6 * dt, "exchange_cap": 1e6 * dt,
        "shore_lean_cap": 1e6, "shore_rich_cap": 1e6, "loss_fraction": 0.0,
        "campaign_clean": False, "heat_gj_per_tco2": point["specific_heat_GJ_per_tco2"],
        "costs": _costs(), "metadata": metadata,
    }
    _check_trip_coverage(case)
    return case


def design(*, periods: int = 1, point: str = "Jiangyou nominal", mass: float = 475.0,
           delay: float = 6.0, regen: float = 70.0, pump: float = 100.0) -> dict:
    """Apply finite prospective capacities to a repeating service."""
    case = make_weekly(periods=periods)
    pt = _process_point(point)
    q, dt = pt["derived_q_t_additionalco2_per_t_referencelean"], case["dt_hours"]
    if not all(math.isfinite(x) and x > 0 for x in (mass, delay, regen, pump)) or not _on_grid(delay, dt):
        raise ValueError("Positive capacities and grid-aligned positive residence are required")
    duty = pt["specific_heat_GJ_per_tco2"]
    case.update(
        q=q, heat_gj_per_tco2=duty, delay_steps=round(delay / dt),
        vessel_lean_cap=[mass] * 2, vessel_rich_cap=[mass] * 2, vessel_mass_cap=[mass] * 2,
        stock=1500.0, shore_lean_cap=1500.0, shore_rich_cap=1500.0,
        regen_cap=regen * dt, exchange_cap=pump * dt,
        heat_gj_available=[q * duty * regen * dt] * case["T"],
    )
    case["metadata"].update(process_point=pt, design={
        "lean_cap_t_reference": mass, "rich_cap_t_gross": mass, "combined_cap_t_gross": mass,
        "processing_residence_h": delay, "regen_base_t_per_h": regen,
        "handling_gross_t_per_h": pump, "shore_lean_base_t": 1500.0, "shore_rich_gross_t": 1500.0,
        "max_capture_stock_t_reference": 1500.0, "thermal_peak_MW": q * duty * regen / 3.6,
        "classification": "Prospective service capacities, not measured installed equipment",
    })
    return case


def make_campaign(setting: str) -> dict:
    """Restore one complete finite campaign from compact interval inputs."""
    data = _load("finite_campaigns.json")
    if setting not in data["campaigns"]:
        raise ValueError(f"Unknown finite campaign: {setting}")
    seed = data["campaigns"][setting]
    case = copy.deepcopy(seed["parameters"])
    T, dt = case["T"], case["dt_hours"]
    metadata = _source_metadata()
    rates = metadata["capture_proxy_tco2_per_hour"]
    case["call"] = [[False] * T for _ in rates]
    case["capture_max"] = [[0.0] * T for _ in rates]
    for vessel, intervals in enumerate(seed["exchange_slot_runs"]):
        for a, b in intervals:
            case["call"][vessel][a:b] = [True] * (b - a)
    for vessel, intervals in enumerate(seed["capture_slot_runs"]):
        for a, b in intervals:
            case["capture_max"][vessel][a:b] = [rates[vessel] * dt] * (b - a)
    trips = []
    for row in seed["trips"]:
        trip = {key: copy.deepcopy(value) for key, value in row.items() if key != "capture_slot_runs"}
        trip["slots"] = [t for a, b in row["capture_slot_runs"] for t in range(a, b)]
        trip["wraps_horizon"] = False
        trips.append(trip)
    metadata.update(
        case_type="finite_capture_campaign", clock=seed["clock"], horizon_hours=T * dt,
        source_clock_start=seed["source_clock_start"], source_clock_end=seed["source_clock_end"],
        utc_start=seed["utc_start"], utc_end=seed["utc_end"],
        terminal_rule="All carrier lean ashore at both endpoints",
        process_point=_process_point("Jiangyou nominal"), trips=trips,
        complete_proxy_capture_tco2=sum(map(sum, case["capture_max"])),
        participation="Only specified complete voyages participate in this bounded campaign",
    )
    case["id"] = f"campaign_{setting}"
    case["metadata"] = metadata
    _check_trip_coverage(case)
    return case


def _roll_left(values: list, shift: int) -> list:
    shift %= len(values)
    return values[shift:] + values[:shift]


def rotate_all(case: dict, hours: float) -> dict:
    """Move the common origin, preserving all time-indexed relationships."""
    if not math.isfinite(hours) or not _on_grid(hours, case["dt_hours"]):
        raise ValueError("Origin shift must lie on the time grid")
    result = copy.deepcopy(case)
    k, T = round(hours / result["dt_hours"]), result["T"]
    horizon = T * result["dt_hours"]
    for field in ("call", "capture_max"):
        result[field] = [_roll_left(row, k) for row in result[field]]
    for field in ("regen_open", "heat_gj_available"):
        if field in result:
            result[field] = _roll_left(result[field], k)
    for trip in result["metadata"]["trips"]:
        trip["slots"] = [(t - k) % T for t in trip["slots"]]
        for key in ("relative_departure_h", "relative_arrival_h"):
            if key in trip:
                trip[key] = (trip[key] - hours) % horizon
        for key in ("unwrapped_departure_h", "unwrapped_arrival_h"):
            if key in trip:
                trip[key] -= hours
        departure, arrival = trip["unwrapped_departure_h"], trip["unwrapped_arrival_h"]
        trip["wraps_horizon"] = math.floor(departure / horizon) != math.floor((arrival - 1e-9) / horizon)
    result["metadata"]["common_origin_shift_h"] = hours
    _check_trip_coverage(result)
    return result


def heat_case(phase: float) -> dict:
    """Shift the joint open/thermal profile while keeping vessel calls fixed."""
    case = design(mass=950.0)
    dt, T = case["dt_hours"], case["T"]
    if not math.isfinite(phase) or not _on_grid(phase, dt):
        raise ValueError("Thermal phase must lie on the time grid")
    opened = [int((4 + int(t * dt // 24)) % 7 < 5 and 6 <= t * dt % 24 < 22) for t in range(T)]
    opened = _roll_left(opened, -round(phase / dt))
    peak = case["q"] * case["heat_gj_per_tco2"] * 70.0 * dt
    case["regen_open"] = opened
    case["heat_gj_available"] = [peak * value for value in opened]
    case["metadata"]["heat_design"] = {
        "template": "Prospective Monday-Friday06:00-22:00 service",
        "shift_h": phase, "open_h_per_week": sum(opened) * dt,
        "heat_gj_per_week": sum(case["heat_gj_available"]), "peak_MW": peak / (3.6 * dt),
        "phase_control": "Only heat availability and regeneration-open arrays move; ship calls stay fixed",
    }
    return case


def build_jobs() -> list[dict]:
    """Return all242 deterministic ownership/allocation/design queries."""
    jobs = []

    def add(experiment, setting, base, quota, objectives=("stock", "max_capture"),
            corners=("DC", "DV", "SC", "SV"), floor_kind="none", beta=0.0):
        for objective in objectives:
            for corner in corners:
                case = copy.deepcopy(base)
                mode, policy = CORNERS[corner]
                case["capture_policy"] = policy
                opportunity = sum(map(sum, case["capture_max"]))
                quantity = float(quota * opportunity) if quota is not None else ABSOLUTE_TARGET
                if floor_kind == "vessel":
                    case["vessel_minimum_tco2"] = [beta * sum(row) for row in case["capture_max"]]
                if floor_kind == "voyage":
                    case["trip_minimum_tco2"] = [
                        beta * sum(case["capture_max"][case["metadata"]["vessels"].index(trip["vessel"])][t] for t in trip["slots"])
                        for trip in case["metadata"]["trips"]
                    ]
                target = quantity if objective == "stock" else 0.0
                if objective == "stock":
                    case["capture_total_upper"] = quantity
                run_id = f'{experiment}/{setting}/q{quota if quota is not None else "fixed"}/{floor_kind}{beta:g}/{objective}/{corner}'
                case["id"] = run_id
                jobs.append(dict(run_id=run_id, experiment=experiment, setting=setting, quota=quota,
                                 floor_kind=floor_kind, beta=beta, corner=corner, objective=objective,
                                 mode=mode, target=target, case=case))

    for setting in ("four_trip", "five_trip"):
        campaign = make_campaign(setting)
        add("A_campaign", setting, campaign, None)
        add("A_flex_control", setting, campaign, None, corners=("DF", "SF"))
    base = design()
    for quota in (LOW, 0.5):
        add("B_continuing", "1week", base, quota, objectives=("stock",))
    add("B_continuing", "1week", base, LOW, objectives=("max_capture",))
    for periods in (2, 4):
        add("B_horizon", f"{periods}week", design(periods=periods), LOW)
    for hours in (24.0, 72.0):
        add("B_origin", f"origin{hours:g}h", rotate_all(base, hours), LOW)
    for quota in (LOW, 0.5):
        add("B_flex_control", "1week", base, quota, objectives=("stock",), corners=("DF", "SF"))
    add("B_flex_control", "1week", base, LOW, objectives=("max_capture",), corners=("DF", "SF"))
    for quota in (LOW, 0.5):
        for kind in ("vessel", "voyage"):
            for beta in (0.05, 0.10, 0.20, 0.25):
                add("C_minimum", "1week", base, quota, objectives=("stock",), floor_kind=kind, beta=beta)
    settings = {
        "TCM_low": dict(point="TCM3A4"), "TCM_high": dict(point="TCM baseline"),
        "mass95": dict(mass=95.0), "mass950": dict(mass=950.0),
        "delay24": dict(delay=24.0), "delay025": dict(delay=0.25),
        "regen35": dict(regen=35.0), "handling50": dict(pump=50.0),
    }
    add("D_design", "baseline", base, 0.5)
    for setting, kwargs in settings.items():
        add("D_design", setting, design(**kwargs), 0.5)
    for phase in (0.0, 6.0, 12.0, 18.0):
        add("D_heat_phase", f"shift{phase:g}h", heat_case(phase), 0.5)
    if len(jobs) != 242 or len({job["run_id"] for job in jobs}) != 242:
        raise RuntimeError("The experiment catalog must contain242 unique queries")
    return jobs
