"""Derive circulation, service and resource tables from numerical LP records."""
from __future__ import annotations

import csv
import json
import math
from collections import defaultdict
from pathlib import Path
from typing import Any


CORNERS = ("DC", "DV", "SC", "SV")
GROUP_FIELDS = ("experiment", "setting", "quota", "floor_kind", "beta", "objective_kind")


def write_csv(path: Path, rows: list[dict], fields: list[str] | None = None) -> None:
    """Write lossless numeric values; absent values remain empty CSV cells."""
    path.parent.mkdir(parents=True, exist_ok=True)
    names = fields or list(dict.fromkeys(k for row in rows for k in row))
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=names)
        writer.writeheader()
        for row in rows:
            writer.writerow({k: json.dumps(v, ensure_ascii=False, separators=(",", ":"))
                             if isinstance(v, (list, dict)) else v for k, v in row.items()})


def comparison_effects(values: dict[str, float | None], objective: str) -> dict:
    """Return benefit-signed effects only for four finite optimal values."""
    if any(values.get(c) is None or not math.isfinite(values[c]) for c in CORNERS):
        return {k: None for k in ("pooling_C", "pooling_V", "allocation_D",
                                  "allocation_S", "interaction", "joint_gain")}
    dc, dv, sc, sv = (values[c] for c in CORNERS)
    sign = -1 if objective == "max_capture" else 1
    return dict(pooling_C=sign*(dc-sc), pooling_V=sign*(dv-sv),
                allocation_D=sign*(dc-dv), allocation_S=sign*(sc-sv),
                interaction=sign*(sc+dv-dc-sv), joint_gain=sign*(dc-sv))


def _case_map(jobs: list[dict]) -> dict[str, dict]:
    answer = {}
    for job in jobs:
        case = job["case"]
        key = job.get("run_id", case["id"])
        if key in answer:
            raise ValueError(f"Duplicate case: {key}")
        answer[key] = case
    return answer


def _trip_id(case: dict, j: int) -> str:
    trip = case["metadata"]["trips"][j]
    v = case["metadata"]["vessels"].index(trip["vessel"])
    number = trip.get("trip_in_week", sum(t["vessel"] == trip["vessel"]
                                         for t in case["metadata"]["trips"][:j]))
    return ("I" if v == 0 else "E" if v == 1 else f"V{v+1}-") + str(number+1)


def _intervals(values) -> list[list[int]]:
    starts, begin = [], None
    for t in range(len(values)+1):
        active = t < len(values) and bool(values[t])
        if active and begin is None:
            begin = t
        elif not active and begin is not None:
            starts.append([begin, t])
            begin = None
    return starts


def _same(record, **settings):
    return all(record.get(k) == v for k, v in settings.items())


def _low(record):
    return record.get("quota") is not None and record["quota"] < .4


def _outcome(result: dict, case: dict) -> dict:
    dt = case["dt_hours"]
    heat = case.get("heat_gj_available")
    return {**{k: result.get(k) for k in
               ("run_id", "case_id", *GROUP_FIELDS, "corner", "mode", "status",
                "objective", "bound", "target", "captured_tco2", "regenerated_tco2",
                "lexicographic_cost_status")},
            "capture_policy": case.get("capture_policy", "flex"),
            "objective_unit": "tCO2" if result["objective_kind"] == "max_capture" else "t_reference_lean",
            "stock_t_reference": result.get("resource", {}).get("stock"),
            "input_stock_t_reference": case.get("stock"),
            "stock_is_sized": "stock" in result.get("size_resources", []),
            "dt_hours": dt, "horizon_hours": dt*case["T"],
            "boundary": "finite_clean" if case.get("campaign_clean") else "cyclic",
            "q": case["q"], "specific_heat_GJ_per_tco2": case.get("heat_gj_per_tco2"),
            "process_point": case.get("metadata", {}).get("process_point", {}).get("label"),
            "lean_limits_t_reference": case["vessel_lean_cap"],
            "rich_limits_gross_t": case["vessel_rich_cap"],
            "combined_limits_gross_t": case["vessel_mass_cap"],
            "residence_hours": case["delay_steps"]*dt,
            "regeneration_start_t_reference_per_h": case["regen_cap"]/dt,
            "handling_gross_t_per_h": case["exchange_cap"]/dt,
            "shore_lean_cap_t_reference": case["shore_lean_cap"],
            "shore_rich_cap_gross_t": case["shore_rich_cap"],
            "opportunity_tco2": sum(map(sum, case["capture_max"])),
            "heat_constraint_present": heat is not None,
            "available_heat_GJ": sum(heat) if heat is not None else None,
            "peak_heat_MW": max(heat)/(3.6*dt) if heat else None,
            "open_hours": sum(case.get("regen_open", [1]*case["T"]))*dt,
            "vessel_minima_tco2": case.get("vessel_minimum_tco2", []),
            "voyage_minima_tco2": case.get("trip_minimum_tco2", []),
            "checker_ok": result.get("checker", {}).get("ok")}


def _allocations(result: dict, case: dict) -> list[dict]:
    if "flows" not in result:
        return []
    answer = []
    trips = case.get("metadata", {}).get("trips", [])
    names = case.get("metadata", {}).get("vessels", [])
    for j, trip in enumerate(trips):
        v = names.index(trip["vessel"])
        opportunity = sum(case["capture_max"][v][t] for t in trip["slots"])
        capture = case["q"]*sum(result["flows"]["capture"][v][t] for t in trip["slots"])
        fraction = result.get("capture_fractions", [None]*len(names))[v]
        if case.get("capture_policy") == "per_trip_constant":
            fraction = result.get("trip_fractions", [None]*len(trips))[j]
        answer.append({"run_id": result["run_id"], **{k: result.get(k) for k in
                       ("experiment", "setting", "quota", "floor_kind", "beta", "corner")},
                       "voyage_id": _trip_id(case, j), "trip_index": j,
                       "vessel": trip["vessel"], "week": trip.get("week"),
                       "departure_hour": trip.get("unwrapped_departure_h"),
                       "return_hour": trip.get("unwrapped_arrival_h"),
                       "wraps_horizon": trip.get("wraps_horizon"),
                       "opportunity_tco2": opportunity, "capture_tco2": capture,
                       "fraction_of_proxy": capture/opportunity if opportunity else None,
                       "optimized_fraction": fraction,
                       "minimum_tco2": case.get("trip_minimum_tco2", [0.]*len(trips))[j]})
    if trips and abs(sum(x["capture_tco2"] for x in answer)-result["captured_tco2"]) > 1e-5:
        raise ValueError(f"Voyage coverage does not reconcile: {result['run_id']}")
    return answer


def _schedule(result, case, label):
    """Export boundary states and slot amounts without adding a terminal slot."""
    s, f, res = result["states"], result["flows"], result["resource"]
    q, dt, T, d = case["q"], case["dt_hours"], case["T"], case["delay_steps"]
    n, colors = len(s["vessel_lean"]), len(s["shore_lean"])
    gross, loss = case.get("gross_mass_factor", 1+q), case.get("loss_fraction", 0.)
    for t in range(T+1):
        slot = t < T
        pipeline = [sum(s["pipeline"][o][k][t] for o in range(colors)) for k in range(d)]
        lean = sum(s["shore_lean"][o][t] for o in range(colors))
        rich = sum(s["shore_rich"][o][t] for o in range(colors))
        start = sum(f["regen"][o][t] for o in range(colors)) if slot else None
        makeup = sum(f["makeup"][o][t] for o in range(colors)) if slot else None
        heat = q*case.get("heat_gj_per_tco2", 0)*(start+sum(pipeline[1:]))/d if slot else None
        row = dict(scenario=label, run_id=result["run_id"], boundary=t, hour=t*dt,
                   terminal_boundary=not slot, dt_hours=dt,
                   shore_lean=lean, shore_rich=rich, shore_rich_gross=gross*rich,
                   pipeline_WIP=sum(pipeline), pipeline_P0_due=pipeline[0],
                   pipeline_P1plus_active=sum(pipeline[1:]), pipeline_stages=pipeline,
                   regeneration_start=start, completion=pipeline[0] if slot else None,
                   qualified_lean=(1-loss)*pipeline[0] if slot else None, makeup=makeup,
                   heat_GJ=heat, available_heat_GJ=case.get("heat_gj_available", [None]*T)[t] if slot else None,
                   heat_MW=heat/(3.6*dt) if slot else None,
                   regeneration_open=case.get("regen_open", [1]*T)[t] if slot else None,
                   stock_limit=res["stock"], shore_lean_limit=res["shore_lean_cap"],
                   shore_rich_gross_limit=res["shore_rich_cap"],
                   regeneration_capacity_per_slot=res["regen_cap"],
                   handling_capacity_per_slot=res["exchange_cap"])
        aboard = loads = unloads = 0.
        for v in range(n):
            L, R = s["vessel_lean"][v][t], s["vessel_rich"][v][t]
            aboard += L+R
            row.update({f"v{v}_lean": L, f"v{v}_rich": R, f"v{v}_rich_gross": gross*R,
                        f"v{v}_mass_gross": L+gross*R,
                        f"v{v}_call": case["call"][v][t] if slot else None,
                        f"v{v}_departure": bool(case["call"][v][(t-1)%T] and not case["call"][v][t]) if slot else None,
                        f"v{v}_return": bool(not case["call"][v][(t-1)%T] and case["call"][v][t]) if slot else None,
                        f"v{v}_opportunity": case["capture_max"][v][t] if slot else None,
                        f"v{v}_capture_tco2": q*f["capture"][v][t] if slot else None,
                        f"v{v}_load": f["load"][v][t] if slot else None,
                        f"v{v}_unload": f["unload"][v][t] if slot else None})
            if slot:
                loads += f["load"][v][t]
                unloads += f["unload"][v][t]
        row.update(onboard=aboard, stock_at_boundary=aboard+lean+rich+sum(pipeline),
                   handling_gross=loads+gross*unloads if slot else None,
                   shore_lean_peak=lean+(1-loss)*pipeline[0]+makeup if slot else None,
                   shore_rich_peak=gross*(rich+unloads) if slot else None)
        yield row


def export_results(rows: list[dict], jobs: list[dict], output_dir: Path,
                   *, source_data: dict | None = None) -> dict:
    """Compute tables from solver records and cases; never run optimization.

    ``jobs`` contains ``run_id`` and ``case``. A partial collection is supported;
    unavailable design/figure selections are reported rather than fabricated.
    """
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    cases = _case_map(jobs)
    records = []
    seen = set()
    for row in sorted(rows, key=lambda r: r.get("run_id", r["case_id"])):
        r = dict(row)
        r.setdefault("run_id", r["case_id"])
        if r["run_id"] in seen:
            raise ValueError(f"Duplicate result: {r['run_id']}")
        seen.add(r["run_id"])
        if r["run_id"] not in cases:
            raise ValueError(f"No input for result: {r['run_id']}")
        records.append((r, cases[r["run_id"]]))
    outcomes = [_outcome(r, c) for r, c in records]
    allocations = [a for r, c in records for a in _allocations(r, c)]
    groups = defaultdict(list)
    for r, c in records:
        groups[tuple(r.get(k) for k in GROUP_FIELDS)].append(r)
    comparisons = []
    for key, members in groups.items():
        corner = {r["corner"]: r for r in members}
        values = {k: r.get("objective") if r["status"] == "OPTIMAL" else None
                  for k, r in corner.items()}
        line = dict(zip(GROUP_FIELDS, key))
        for k in (*CORNERS, "DF", "SF"):
            line[k+"_status"] = corner.get(k, {}).get("status", "NOT_REQUESTED")
            line[k+"_value"] = values.get(k)
        line.update(comparison_effects(values, line["objective_kind"]))
        comparisons.append(line)

    tables: dict[str, list[dict]] = {"outcomes": outcomes, "comparisons": comparisons,
                                   "allocations": allocations}
    lower = lambda r: _same(r, experiment="B_continuing", setting="1week", objective_kind="stock", floor_kind="none") and _low(r)
    base = next(((r, c) for r, c in records if lower(r) and r["corner"] == "SC"), None)
    floors = [dict(o, minimum_percent=100*(o["beta"] or 0.)) for o in outcomes
              if o["objective_kind"] == "stock" and _low(o) and
              (lower(o) or _same(o, experiment="C_minimum", floor_kind="voyage"))]
    tables["floors"] = floors
    tables["design"] = [o for o in outcomes if o["experiment"] == "D_design"]
    tables["heat"] = [dict(o, phase_hours=int(o["setting"].removeprefix("shift").removesuffix("h")))
                      for o in outcomes if o["experiment"] == "D_heat_phase"]
    tables["finite_campaign"] = [o for o in outcomes if o["experiment"] == "A_campaign"]
    tables["vessel_floors"] = [o for o in outcomes if _same(o, experiment="C_minimum", floor_kind="vessel")]
    tables["table05_stock"] = [o for o in outcomes if _same(o, experiment="B_continuing", objective_kind="stock")]
    tables["table06_allocations"] = [a for a in allocations if lower(dict(a, objective_kind="stock")) and a["corner"] in ("SC", "SV")]
    tables["figure3_allocations"] = [a for a in allocations if a["corner"] in ("SC", "SV") and _low(a) and
                                   (a["experiment"] == "B_continuing" and a["floor_kind"] == "none" or
                                    a["experiment"] == "C_minimum" and a["floor_kind"] == "voyage" and a["beta"] == .2)]
    # Allocations contain both objectives; retain only fixed-target source runs.
    stock_ids = {r["run_id"] for r, _ in records if r["objective_kind"] == "stock"}
    for key in ("table06_allocations", "figure3_allocations"):
        tables[key] = [a for a in tables[key] if a["run_id"] in stock_ids]
    timeline, bars, events, timetable, design_reference = [], [], [], [], []
    if base:
        r, c = base
        dt, T = c["dt_hours"], c["T"]
        names = c["metadata"]["vessels"]
        for v, name in enumerate(names):
            for t in range(T):
                timeline.append(dict(vessel=name, vessel_index=v, slot=t, hour=t*dt, end_hour=(t+1)*dt,
                                     eligible=c["call"][v][t], opportunity=c["capture_max"][v][t]))
            for series, values in (("exchange", c["call"][v]), ("opportunity", c["capture_max"][v])):
                bars.extend(dict(vessel=name, vessel_index=v, series=series, start=a*dt, end=b*dt)
                            for a, b in _intervals(values))
            trips = [(j, tr) for j, tr in enumerate(c["metadata"]["trips"]) if tr["vessel"] == name]
            timetable.append(dict(vessel=name, hub_windows=[[a*dt, b*dt] for a, b in _intervals(c["call"][v])],
                                  voyages=[[tr.get("unwrapped_departure_h"), tr.get("unwrapped_arrival_h")] for _, tr in trips],
                                  opportunity_hours=[sum(c["capture_max"][v][t]>0 for t in tr["slots"])*dt for _, tr in trips]))
            for j, tr in trips:
                for label, field in (("departure", "unwrapped_departure_h"), ("return", "unwrapped_arrival_h")):
                    if field in tr:
                        events.append(dict(vessel=name, vessel_index=v, voyage=_trip_id(c, j), event=label,
                                           unwrapped_hour=tr[field], hour=tr[field]%(T*dt)))
        for name, value, unit, category in (
                ("q", c["q"], "tCO2/t_reference", "measured_point_translation"),
                ("specific_heat", c.get("heat_gj_per_tco2"), "GJ/tCO2", "measured_point_translation"),
                ("lean_limits", c["vessel_lean_cap"], "t_reference", "prospective_design"),
                ("rich_limits", c["vessel_rich_cap"], "gross_t", "prospective_design"),
                ("combined_limits", c["vessel_mass_cap"], "gross_t", "prospective_design"),
                ("shore_lean", c["shore_lean_cap"], "t_reference", "prospective_design"),
                ("shore_rich", c["shore_rich_cap"], "gross_t", "prospective_design"),
                ("starts", c["regen_cap"]/dt, "t_reference/h", "prospective_design"),
                ("handling", c["exchange_cap"]/dt, "gross_t/h", "prospective_design"),
                ("maximum_capture_stock_budget", c.get("stock"), "t_reference", "prospective_design"),
                ("thermal_peak", max(c["heat_gj_available"])/(3.6*dt) if c.get("heat_gj_available") else None,
                 "MW", "prospective_design_derived_from_process_point"),
                ("residence", c["delay_steps"]*dt, "h", "prospective_design"),
                ("loss_fraction", c.get("loss_fraction", 0.), "fraction", "model_assumption")):
            design_reference.append(dict(parameter=name, value=value, unit=unit, category=category))
        if c["metadata"].get("schedule_source"):
            design_reference.append(dict(parameter="planned_call_source", value=c["metadata"]["schedule_source"],
                                         unit=None, category="published_planned_calls"))
    tables.update(figure2_slots=timeline, timeline_intervals=bars, hub_events=events,
                  table02_timetable=timetable, table04_reference_design=design_reference)
    heat_calendar = []
    for r, c in records:
        if _same(r, experiment="D_heat_phase", corner="SV", objective_kind="stock"):
            phase = int(r["setting"].removeprefix("shift").removesuffix("h"))
            heat_calendar.extend(dict(phase_hours=phase, slot=t, hour=t*c["dt_hours"],
                                      end_hour=(t+1)*c["dt_hours"], opened=c["regen_open"][t],
                                      available_GJ=c["heat_gj_available"][t],
                                      available_MW=c["heat_gj_available"][t]/(3.6*c["dt_hours"]))
                                 for t in range(c["T"]))
    tables["heat_calendar"] = heat_calendar
    selected = []
    for r, c in records:
        if r["status"] != "OPTIMAL" or "states" not in r:
            continue
        label = None
        if _same(r, experiment="B_continuing", setting="1week", objective_kind="stock"):
            if _low(r) and r["corner"] in ("SC", "SV"):
                label = "continuing_low_"+r["corner"]
            elif r.get("quota") == .5 and r["corner"] == "SV":
                label = "continuing_half_SV"
        elif _same(r, experiment="C_minimum", setting="1week", floor_kind="voyage", beta=.2, objective_kind="stock") and _low(r) and r["corner"] in ("SC", "SV"):
            label = "voyage_floor20_"+r["corner"]
        elif _same(r, experiment="D_heat_phase", corner="SV") and r["setting"] in ("shift0h", "shift6h"):
            label = r["setting"]+"_"+r["objective_kind"]+"_SV"
        if label:
            selected.append((label, r, c))
    tables["schedules"] = [x for label, r, c in selected for x in _schedule(r, c, label)]
    tables["schedule_index"] = [dict(scenario=label, run_id=r["run_id"], objective_kind=r["objective_kind"],
                                     target=r["target"], objective=r["objective"], stock=r["resource"]["stock"],
                                     captured_tco2=r["captured_tco2"], vessels=c["metadata"]["vessels"])
                                for label, r, c in selected]
    analytical = []
    if base:
        r, c = base
        names, trips, q = c["metadata"]["vessels"], c["metadata"]["trips"], c["q"]
        by_vessel = [[sum(c["capture_max"][v][t] for t in tr["slots"])
                      for tr in trips if tr["vessel"] == name] for v, name in enumerate(names)]
        if len(by_vessel) == 2 and len(by_vessel[0]) == 3 and len(by_vessel[1]) == 1:
            p_i, p_e, target = by_vessel[0], by_vessel[1][0], r["target"]
            ratio = max(p_i)/sum(p_i)
            for beta in sorted({o["beta"] for o in floors if o["status"] == "OPTIMAL"}):
                for policy, bound in (("C", (beta*p_e+ratio*(target-beta*p_e))/q),
                                      ("V", (beta*p_e+(target-beta*p_e)/3)/q)):
                    match = next((o for o in floors if o["corner"] == "S"+policy and o["beta"] == beta), None)
                    analytical.append(dict(calculation="lower_target_stock_bound", beta=beta, policy=policy,
                                           value=bound, unit="t_reference", run_id=match["run_id"] if match else None,
                                           attained_value=match["objective"] if match else None))
            voyage_limits, constant_bound = [], 0.
            for v, opportunities in enumerate(by_vessel):
                cap = min(q*c["vessel_lean_cap"][v], q*c["vessel_rich_cap"][v]/(1+q),
                          q*c["vessel_mass_cap"][v]/(1+q))
                bounds = [min(p, cap) for p in opportunities]
                voyage_limits.extend(bounds)
                constant_bound += sum(opportunities)*min([1.]+[u/p for p, u in zip(opportunities, bounds) if p>0])
            for name, value, unit in (("constant_capture_upper_bound", constant_bound, "tCO2/week"),
                                       ("voyage_capture_upper_bound", sum(voyage_limits), "tCO2/week"),
                                       ("long_voyage_minimum_share_ceiling", voyage_limits[-1]/p_e, "fraction"),
                                       ("quarter_share_gross_capacity_requirement", (1+q)*.25*p_e/q, "gross_t")):
                analytical.append(dict(calculation=name, beta=None, policy=None, value=value, unit=unit,
                                       run_id=r["run_id"], attained_value=None))
            high = next((rr["target"] for rr, _ in records if _same(rr, experiment="B_continuing", objective_kind="stock", quota=.5)), None)
            if high is not None:
                for name, value, unit in (("high_target_carrier_throughput", high/q, "t_reference"),
                                           ("high_target_heat", high*c["heat_gj_per_tco2"], "GJ"),
                                           ("high_target_gross_handling", (2+q)*high/q, "gross_t")):
                    analytical.append(dict(calculation=name, beta=None, policy=None, value=value, unit=unit,
                                           run_id=None, attained_value=None))
    tables["analytical_checks"] = analytical
    nested, invariant = [], []
    lookup = {(r["experiment"], r["setting"], r.get("quota"), r["objective_kind"], r["corner"]): r for r, _ in records}
    for r, c in records:
        if r["experiment"] in ("A_flex_control", "B_flex_control"):
            parent = "A_campaign" if r["experiment"] == "A_flex_control" else "B_continuing"
            other = lookup.get((parent, r["setting"], r.get("quota"), r["objective_kind"], r["corner"][0]+"V"))
            if other:
                nested.append(dict(run_id=r["run_id"], reference=other["run_id"], status=r["status"],
                                   difference=r["objective"]-other["objective"] if r["status"] == other["status"] == "OPTIMAL" else None))
        if r["experiment"] in ("B_horizon", "B_origin"):
            other = lookup.get(("B_continuing", "1week", r.get("quota"), r["objective_kind"], r["corner"]))
            if other:
                factor = c["metadata"].get("periods", 1) if r["objective_kind"] == "max_capture" else 1
                value = r.get("objective")
                invariant.append(dict(run_id=r["run_id"], reference=other["run_id"], status=r["status"],
                                      normalized_value=value/factor if value is not None else None,
                                      difference=value/factor-other["objective"] if r["status"] == other["status"] == "OPTIMAL" else None))
    tables.update(nested_controls=nested, horizon_origin=invariant)
    emissions, points = {}, {}
    for _, c in records:
        meta = c.get("metadata", {})
        for value in meta.get("emissions_records", []):
            emissions[str(value.get("imo")), value.get("year")] = value
        point = meta.get("process_point")
        if point:
            points[point["label"]] = dict(point, **meta.get("process_basis", {}))
    if source_data:
        for value in source_data.get("emissions", {}).get("records", []):
            emissions[str(value.get("imo")), value.get("year")] = value
    emission_rows = []
    for record in emissions.values():
        raw = record.get("raw", {})
        total, port, hours = (raw.get(k) for k in ("total_co2_t", "co2_in_ms_ports_t", "time_at_sea_h"))
        annual = (total-port)/hours if None not in (total, port, hours) else None
        opportunity = record.get("capture_proxy_tco2_per_hour")
        emission_rows.append(dict(vessel=record.get("name"), imo=record.get("imo"), year=record.get("year"),
                                  source_row=record.get("row"), total_co2_t=total, ms_port_co2_t=port,
                                  sea_hours=hours, annual_voyage_co2_per_hour=annual,
                                  opportunity_tco2_per_hour=opportunity,
                                  capture_factor=opportunity/annual if annual and opportunity is not None else None))
    tables["table03_emissions"] = [x for x in emission_rows if x["year"] == 2024]
    vectors = {}
    for row in tables["design"]:
        vectors.setdefault(row["setting"], {k: row[k] for k in
                           ("setting", "q", "specific_heat_GJ_per_tco2", "lean_limits_t_reference",
                            "rich_limits_gross_t", "combined_limits_gross_t", "residence_hours",
                            "regeneration_start_t_reference_per_h", "handling_gross_t_per_h",
                            "shore_lean_cap_t_reference", "shore_rich_cap_gross_t", "peak_heat_MW",
                            "input_stock_t_reference")})
    tables.update(supplement_s01_emissions=emission_rows,
                  supplement_s02_process_points=list(points.values()),
                  supplement_s03_timetable=timetable,
                  supplement_s04_service=[o for o in outcomes if o["experiment"] in ("B_continuing", "C_minimum")],
                  supplement_s05_heat_campaign=[o for o in outcomes if o["experiment"] in ("D_heat_phase", "A_campaign")],
                  supplement_s06_design=tables["design"],
                  supplement_s07_capacity_vectors=list(vectors.values()))
    for name, data in tables.items():
        write_csv(output_dir/(name+".csv"), data)
    summary = dict(results=len(records), status_counts={status: sum(r["status"] == status for r, _ in records)
                                                       for status in sorted({r["status"] for r, _ in records})},
                   tables={name: len(data) for name, data in tables.items()},
                   representative_schedules=len(selected),
                   unavailable_tables=[name for name, data in tables.items() if not data],
                   interpretation="Conditional deterministic circulation and service quantities; no process or business certification")
    (output_dir/"summary.json").write_text(json.dumps(summary, indent=2, ensure_ascii=False)+"\n", encoding="utf-8")
    return summary


def summarize(run_path: Path, cases: dict[str, dict], output_dir: Path, **kwargs) -> dict:
    """Read raw JSONL and derive the same tables as :func:`export_results`."""
    rows = [json.loads(line) for line in Path(run_path).read_text(encoding="utf-8").splitlines() if line.strip()]
    return export_results(rows, [dict(run_id=k, case=v) for k, v in cases.items()], output_dir, **kwargs)
