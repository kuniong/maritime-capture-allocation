"""Continuous LP for solvent circulation, capture allocation, and shore service.

Carrier states use tonnes of reference lean solution. Rich states and processing
states retain q additional tonnes of CO2 per carrier tonne until completion.
Each slot begins with completion, then exchange and processing starts, followed
by capture and the pipeline update. All states have matched horizon endpoints.
"""

from __future__ import annotations

import math
import time
import warnings
from collections.abc import Iterable, Mapping
from typing import Any

import numpy as np
from scipy.optimize import OptimizeResult, linprog
from scipy.sparse import coo_matrix, vstack

from .linear import COST_KEYS, LinearProgram


RESOURCES = ("stock", "regen_cap", "shore_lean_cap", "shore_rich_cap", "exchange_cap")
CAPITAL = {
    "stock": "stock",
    "regen_cap": "regen_capacity",
    "shore_lean_cap": "shore_lean_capacity",
    "shore_rich_cap": "shore_rich_capacity",
    "exchange_cap": "exchange_capacity",
}


def solve(
    case: Mapping[str, Any],
    target: float,
    *,
    mode: str = "shared",
    objective: str = "stock",
    size_resources: Iterable[str] = ("stock",),
    resource_overrides: Mapping[str, float] | None = None,
    resource_lower_bounds: Mapping[str, float] | None = None,
    policy: str = "flex",
    time_limit: float = 60.0,
    lexicographic: bool = True,
) -> dict[str, Any]:
    """Solve a fixed-schedule circulation problem with SciPy/HiGHS.

    ``target`` is a lower fleet capture bound in tCO2. An exact target requires
    ``case['capture_total_upper'] == target``. ``max_capture`` maximizes capture
    and reports a positive objective. Resources listed in ``size_resources``
    are sized without an automatic upper bound; all others are fixed to their
    supplied capacities. Maximum-capture queries normally pass an empty list.

    After an optimal primary solve, a second LP fixes its achieved quantity and
    minimizes the cost vector. With only a holding coefficient this is a true
    lexicographic carrier-tonne-hour tie-break, rather than a weighted objective.
    Both stages share the requested time allowance, including model assembly.

    ``policy`` controls exchange restrictions; ``case['capture_policy']``
    independently selects vessel-constant, voyage-constant, or slot-flexible
    capture. A nonoptimal secondary solve leaves the primary primal unchanged.
    """
    started = time.perf_counter()
    n, horizon, delay = (case[key] for key in ("n_vessels", "T", "delay_steps"))
    for name, value in (("n_vessels", n), ("T", horizon), ("delay_steps", delay)):
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"{name} must be a positive integer")
    q = float(case["q"])
    loss = float(case.get("loss_fraction", 0.0))
    yield_fraction = 1.0 - loss
    dt = float(case["dt_hours"])
    gross = float(case.get("gross_mass_factor", 1.0 + q))
    opened = case.get("regen_open", [1.0] * horizon)
    heat = case.get("heat_gj_available")
    duty = case.get("heat_gj_per_tco2")
    if not math.isfinite(q) or q <= 0 or not 0 <= loss < 1 or not math.isfinite(dt) or dt <= 0:
        raise ValueError("Require q>0, dt_hours>0, and loss_fraction in [0,1)")
    if not math.isfinite(gross) or gross < 1 or len(opened) != horizon or any(not 0 <= x <= 1 for x in opened):
        raise ValueError("Invalid gross mass factor or processing-open calendar")
    if heat is not None and (
        len(heat) != horizon or any(not math.isfinite(x) or x < 0 for x in heat)
        or duty is None or not math.isfinite(duty) or duty <= 0
    ):
        raise ValueError("A heat calendar requires nonnegative energy and a positive duty")
    if mode not in ("shared", "dedicated"):
        raise ValueError("Unknown ownership mode")
    if policy not in ("flex", "full_rich", "no_lean_carryover", "full_rich_no_carry"):
        raise ValueError("Unknown exchange policy")
    if objective not in ("cost", "max_capture", *RESOURCES):
        raise ValueError("Unknown objective")
    sized = tuple(size_resources)
    if set(sized) - set(RESOURCES):
        raise ValueError("Unknown resource to size")
    overrides = dict(resource_overrides or {})
    lower_bounds = dict(resource_lower_bounds or {})
    if set(lower_bounds) - set(RESOURCES):
        raise ValueError("Unknown resource lower bound")
    if any(not math.isfinite(float(x)) or x < 0 for x in lower_bounds.values()):
        raise ValueError("Resource lower bounds must be finite and nonnegative")

    colors = 1 if mode == "shared" else n
    lp = LinearProgram()
    prices = case.get("costs", {})
    resources: dict[str, int] = {}
    for key in RESOURCES:
        default = case.get(key, case.get("metadata", {}).get("nominal_stock") if key == "stock" else None)
        fixed = overrides.get(key, default)
        if key in sized:
            lower, upper = float(lower_bounds.get(key, 0.0)), None
        else:
            if fixed is None:
                raise ValueError(f"Fixed {key} must be supplied")
            if float(lower_bounds.get(key, 0.0)) > float(fixed):
                raise ValueError(f"Purchase lower bound exceeds fixed {key}")
            lower = upper = float(fixed)
        resources[key] = lp.variable(key, lower, upper)
        lp.charge(CAPITAL[key], resources[key], prices.get(CAPITAL[key], 0.0))

    vessel_lean = [
        [lp.variable(f"VL:{v}:{t}", upper=case["vessel_lean_cap"][v]) for t in range(horizon + 1)]
        for v in range(n)
    ]
    vessel_rich = [
        [lp.variable(f"VR:{v}:{t}", upper=case["vessel_rich_cap"][v] / gross) for t in range(horizon + 1)]
        for v in range(n)
    ]
    shore_lean = [[lp.variable(f"HL:{c}:{t}") for t in range(horizon + 1)] for c in range(colors)]
    shore_rich = [[lp.variable(f"HR:{c}:{t}") for t in range(horizon + 1)] for c in range(colors)]
    pipeline = [
        [[lp.variable(f"P:{c}:{k}:{t}") for t in range(horizon + 1)] for k in range(delay)]
        for c in range(colors)
    ]
    capture = [
        [lp.variable(f"capture:{v}:{t}", upper=float(case["capture_max"][v][t]) / q) for t in range(horizon)]
        for v in range(n)
    ]
    load = [
        [lp.variable(f"load:{v}:{t}", upper=None if case["call"][v][t] else 0.0) for t in range(horizon)]
        for v in range(n)
    ]
    unload = [
        [lp.variable(f"unload:{v}:{t}", upper=None if case["call"][v][t] else 0.0) for t in range(horizon)]
        for v in range(n)
    ]
    regen = [[lp.variable(f"regen:{c}:{t}") for t in range(horizon)] for c in range(colors)]
    makeup = [[lp.variable(f"makeup:{c}:{t}") for t in range(horizon)] for c in range(colors)]

    if case.get("campaign_clean", False):
        initial = [vessel_lean[v][0] for v in range(n)] + [vessel_rich[v][0] for v in range(n)]
        initial += [shore_rich[c][0] for c in range(colors)]
        initial += [pipeline[c][k][0] for c in range(colors) for k in range(delay)]
        for index in initial:
            lp.add("eq", [(index, 1.0)], 0.0)

    capture_policy = case.get("capture_policy", "flex")
    if capture_policy not in ("flex", "per_vessel_constant", "per_trip_constant"):
        raise ValueError("Unknown capture allocation policy")
    fractions = [lp.variable(f"capture_fraction:{v}", upper=1.0) for v in range(n)] if capture_policy == "per_vessel_constant" else []
    trips = case.get("metadata", {}).get("trips", [])
    if capture_policy == "per_trip_constant" and not trips:
        raise ValueError("Per-trip capture requires complete trip membership")
    if "trip_minimum_tco2" in case and len(case["trip_minimum_tco2"]) != len(trips):
        raise ValueError("Trip minimum length mismatch")
    if "vessel_minimum_tco2" in case and len(case["vessel_minimum_tco2"]) != n:
        raise ValueError("Vessel minimum length mismatch")
    for field in ("trip_minimum_tco2", "vessel_minimum_tco2"):
        if any(not math.isfinite(float(x)) or x < 0 for x in case.get(field, [])):
            raise ValueError("Invalid capture minimum")
    trip_fractions = [lp.variable(f"trip_fraction:{j}", upper=1.0) for j in range(len(trips))] if capture_policy == "per_trip_constant" else []
    if trip_fractions or "trip_minimum_tco2" in case:
        covered: set[tuple[int, int]] = set()
        for j, trip in enumerate(trips):
            v = case["metadata"]["vessels"].index(trip["vessel"])
            for t in trip["slots"]:
                if (v, t) in covered:
                    raise ValueError("Trip membership overlap")
                covered.add((v, t))
                if trip_fractions:
                    lp.add("eq", [(capture[v][t], q), (trip_fractions[j], -float(case["capture_max"][v][t]))], 0.0)
            if "trip_minimum_tco2" in case:
                lp.add("ub", [(capture[v][t], -q) for t in trip["slots"]], -case["trip_minimum_tco2"][j])
        if any((v, t) not in covered for v in range(n) for t in range(horizon) if case["capture_max"][v][t] > 0):
            raise ValueError("Positive opportunity outside trip membership")
    if "vessel_minimum_tco2" in case:
        for v in range(n):
            lp.add("ub", [(capture[v][t], -q) for t in range(horizon)], -case["vessel_minimum_tco2"][v])

    # Unload pre-existing rich, load lean, then convert available lean to rich.
    for v in range(n):
        for t in range(horizon):
            if fractions:
                lp.add("eq", [(capture[v][t], 1.0), (fractions[v], -float(case["capture_max"][v][t]) / q)], 0.0)
            if "fixed_capture" in case:
                lp.add("eq", [(capture[v][t], q)], case["fixed_capture"][v][t])
            lp.add("eq", [(vessel_lean[v][t + 1], 1.0), (vessel_lean[v][t], -1.0), (load[v][t], -1.0), (capture[v][t], 1.0)], 0.0)
            lp.add("eq", [(vessel_rich[v][t + 1], 1.0), (vessel_rich[v][t], -1.0), (unload[v][t], 1.0), (capture[v][t], -1.0)], 0.0)
            lp.add("ub", [(unload[v][t], 1.0), (vessel_rich[v][t], -1.0)], 0.0)
            lp.add("ub", [(load[v][t], 1.0), (vessel_lean[v][t], 1.0)], case["vessel_lean_cap"][v])
            lp.charge("capture", capture[v][t], q * prices.get("capture", 0.0))
            lp.charge("loading", load[v][t], prices.get("loading", 0.0))
            lp.charge("unloading", unload[v][t], gross * prices.get("unloading", 0.0))
            end_call = case["call"][v][t] and not case["call"][v][(t + 1) % horizon]
            start_call = case["call"][v][t] and not case["call"][v][(t - 1) % horizon]
            if end_call and policy in ("full_rich", "full_rich_no_carry"):
                lp.add("eq", [(vessel_rich[v][t + 1], 1.0)], 0.0)
            if start_call and policy in ("no_lean_carryover", "full_rich_no_carry"):
                lp.add("eq", [(vessel_lean[v][t], 1.0)], 0.0)
        for array in (vessel_lean, vessel_rich):
            lp.add("eq", [(array[v][horizon], 1.0), (array[v][0], -1.0)], 0.0)
        for t in range(horizon + 1):
            lp.add("ub", [(vessel_lean[v][t], 1.0), (vessel_rich[v][t], gross)], case["vessel_mass_cap"][v])

    # Each owner keeps its material color; all equipment remains shared.
    for c in range(colors):
        vessels = list(range(n)) if mode == "shared" else [c]
        for t in range(horizon):
            lp.add("eq", [(shore_lean[c][t + 1], 1.0), (shore_lean[c][t], -1.0), (pipeline[c][0][t], -yield_fraction), (makeup[c][t], -1.0)] + [(load[v][t], 1.0) for v in vessels], 0.0)
            lp.add("eq", [(shore_rich[c][t + 1], 1.0), (shore_rich[c][t], -1.0), (regen[c][t], 1.0)] + [(unload[v][t], -1.0) for v in vessels], 0.0)
            lp.add("eq", [(pipeline[c][-1][t + 1], 1.0), (regen[c][t], -1.0)], 0.0)
            for k in range(delay - 1):
                lp.add("eq", [(pipeline[c][k][t + 1], 1.0), (pipeline[c][k + 1][t], -1.0)], 0.0)
            lp.charge("regen", pipeline[c][0][t], q * prices.get("regen", 0.0))
            lp.charge("disposal", pipeline[c][0][t], loss * prices.get("disposal", 0.0))
            lp.charge("makeup", makeup[c][t], prices.get("makeup", 0.0))
        for array in (shore_lean[c], shore_rich[c], *pipeline[c]):
            lp.add("eq", [(array[horizon], 1.0), (array[0], -1.0)], 0.0)

    # Stock and tank peaks include receiving material before its redistribution.
    for t in range(horizon + 1):
        all_base = [vessel_lean[v][t] for v in range(n)] + [vessel_rich[v][t] for v in range(n)]
        all_base += [shore_lean[c][t] for c in range(colors)] + [shore_rich[c][t] for c in range(colors)]
        all_base += [pipeline[c][k][t] for c in range(colors) for k in range(delay)]
        lp.add("ub", [(i, 1.0) for i in all_base] + [(resources["stock"], -1.0)], 0.0)
        lp.add("ub", [(shore_lean[c][t], 1.0) for c in range(colors)] + [(resources["shore_lean_cap"], -1.0)], 0.0)
        lp.add("ub", [(shore_rich[c][t], gross) for c in range(colors)] + [(resources["shore_rich_cap"], -1.0)], 0.0)
        lp.add("ub", [(pipeline[c][k][t], 1.0) for c in range(colors) for k in range(delay)] + [(resources["regen_cap"], -delay)], 0.0)
        if t == horizon:
            continue
        for index in all_base:
            lp.charge("holding", index, dt * prices.get("holding", 0.0))
        lp.add("ub", [(i, 1.0) for i in all_base] + [(pipeline[c][0][t], -loss) for c in range(colors)] + [(makeup[c][t], 1.0) for c in range(colors)] + [(resources["stock"], -1.0)], 0.0)
        lp.add("ub", [(shore_lean[c][t], 1.0) for c in range(colors)] + [(pipeline[c][0][t], yield_fraction) for c in range(colors)] + [(makeup[c][t], 1.0) for c in range(colors)] + [(resources["shore_lean_cap"], -1.0)], 0.0)
        lp.add("ub", [(shore_rich[c][t], gross) for c in range(colors)] + [(unload[v][t], gross) for v in range(n)] + [(resources["shore_rich_cap"], -1.0)], 0.0)
        lp.add("ub", [(regen[c][t], 1.0) for c in range(colors)] + [(resources["regen_cap"], -opened[t])], 0.0)
        lp.add("ub", [(load[v][t], 1.0) for v in range(n)] + [(unload[v][t], gross) for v in range(n)] + [(resources["exchange_cap"], -1.0)], 0.0)
        if heat is not None:
            active = [regen[c][t] for c in range(colors)]
            active += [pipeline[c][k][t] for c in range(colors) for k in range(1, delay)]
            lp.add("ub", [(i, q * duty / delay) for i in active], heat[t])

    lp.add("ub", [(capture[v][t], -q) for v in range(n) for t in range(horizon)], -target)
    if "capture_total_upper" in case:
        lp.add("ub", [(capture[v][t], q) for v in range(n) for t in range(horizon)], case["capture_total_upper"])
    equality_matrix, equality_rhs = lp.matrix(lp.equalities)
    inequality_matrix, inequality_rhs = lp.matrix(lp.inequalities)
    costs = lp.cost_vector()
    capture_vector = np.zeros(len(lp.names))
    for row in capture:
        for index in row:
            capture_vector[index] = q
    if objective == "cost":
        primary_vector = costs
    elif objective == "max_capture":
        primary_vector = -capture_vector
    else:
        primary_vector = np.zeros(len(lp.names))
        primary_vector[resources[objective]] = 1.0
    built = time.perf_counter()

    def optimize(vector: np.ndarray, matrix: Any = equality_matrix, rhs: Any = equality_rhs) -> OptimizeResult:
        remaining = max(0.001, time_limit - (time.perf_counter() - started))
        with warnings.catch_warnings():
            warnings.filterwarnings("ignore", message="Unrecognized options detected:.*")
            return linprog(
                vector, A_ub=inequality_matrix, b_ub=inequality_rhs,
                A_eq=matrix, b_eq=rhs, bounds=lp.bounds, method="highs",
                options={"time_limit": remaining, "presolve": True, "threads": 1},
            )

    result = optimize(primary_vector)
    primary = float(result.fun) * (-1.0 if objective == "max_capture" else 1.0) if result.fun is not None else None
    if result.status == 0:
        status = "OPTIMAL"
    elif result.status == 2:
        status = "INFEASIBLE"
    elif result.status == 3:
        status = "UNBOUNDED"
    else:
        status = "FEASIBLE" if result.x is not None else "UNKNOWN"
    secondary_status = None
    if result.status == 0 and objective != "cost" and lexicographic:
        if objective == "max_capture":
            row = coo_matrix(capture_vector.reshape(1, -1))
        else:
            row = coo_matrix(([1.0], ([0], [resources[objective]])), shape=(1, len(lp.names)))
        second = optimize(costs, vstack([equality_matrix, row], format="csc"), np.r_[equality_rhs, primary])
        secondary_status = int(second.status)
        if second.status == 0:
            result = second
    finished = time.perf_counter()
    answer: dict[str, Any] = {
        "case_id": case["id"], "status": status, "mode": mode, "policy": policy,
        "target": float(target), "objective_kind": objective, "objective": primary,
        "bound": primary if status == "OPTIMAL" else None,
        "size_resources": list(sized), "resource_overrides": overrides,
        "resource_lower_bounds": lower_bounds, "model_class": "LP",
        "variables": len(lp.names), "equalities": len(lp.equalities),
        "inequalities": len(lp.inequalities), "solver": "SciPy/HiGHS",
        "solver_message": result.message, "threads": 1,
        "lexicographic_cost_status": secondary_status,
        "timing": {"build_s": built - started, "solve_s": finished - built, "total_s": finished - started},
    }
    if result.x is None:
        return answer
    values = result.x

    def arrays(indices: list[list[int]]) -> list[list[float]]:
        return [[float(values[index]) for index in row] for row in indices]

    breakdown = {
        name: sum(coefficient * values[index] for index, coefficient in terms.items())
        for name, terms in lp.costs.items()
    }
    breakdown["total"] = sum(breakdown.values())
    answer.update(
        resource={name: float(values[index]) for name, index in resources.items()},
        states={
            "vessel_lean": arrays(vessel_lean), "vessel_rich": arrays(vessel_rich),
            "shore_lean": arrays(shore_lean), "shore_rich": arrays(shore_rich),
            "pipeline": [arrays(color) for color in pipeline],
        },
        flows={"capture": arrays(capture), "load": arrays(load), "unload": arrays(unload), "regen": arrays(regen), "makeup": arrays(makeup)},
        cost_breakdown={name: float(value) for name, value in breakdown.items()},
        captured_tco2=float(q * sum(values[index] for row in capture for index in row)),
        regenerated_tco2=float(q * sum(values[pipeline[c][0][t]] for c in range(colors) for t in range(horizon))),
        max_equality_residual=float(np.max(np.abs(equality_matrix @ values - equality_rhs))),
        max_inequality_violation=float(max(0.0, np.max(inequality_matrix @ values - inequality_rhs))),
    )
    if fractions:
        answer["capture_fractions"] = [float(values[index]) for index in fractions]
    if trip_fractions:
        answer["trip_fractions"] = [float(values[index]) for index in trip_fractions]
    return answer
