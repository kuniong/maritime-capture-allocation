"""Independent material, CO2, capacity, and cost replay of saved schedules.

This module uses only the Python standard library. It does not import the
optimizer, its matrix builder, or generated constraints. All carrier inventories
use reference-lean tonnes; rich gross mass includes additional captured CO2.
Replay establishes consistency with the declared planning model, not optimality
or operational qualification of the chemical process.
"""

from __future__ import annotations

import math
from typing import Any


_CAPITAL = (
    "stock", "regen_capacity", "shore_lean_capacity",
    "shore_rich_capacity", "exchange_capacity",
)
_OPERATING = ("capture", "regen", "loading", "unloading", "holding", "makeup", "disposal")
_RESOURCE = {
    "regen_capacity": "regen_cap",
    "shore_lean_capacity": "shore_lean_cap",
    "shore_rich_capacity": "shore_rich_cap",
    "exchange_capacity": "exchange_cap",
}


class _Checks:
    def __init__(self, tolerance: float):
        self.tol = tolerance
        self.count = 0
        self.failed = 0
        self.violations: list[dict[str, Any]] = []
        self.max_scaled_violation = 0.0

    def failure(self, name: str, detail: str) -> None:
        self.count += 1
        self.failed += 1
        if len(self.violations) < 100:
            self.violations.append({"check": name, "detail": detail})

    def compare(self, name: str, lhs: float, rhs: float, relation: str = "eq") -> None:
        self.count += 1
        if not math.isfinite(lhs) or not math.isfinite(rhs):
            self.failed += 1
            if len(self.violations) < 100:
                self.violations.append({"check": name, "detail": "nonfinite arithmetic"})
            return
        error = abs(lhs - rhs) if relation == "eq" else max(0.0, lhs - rhs)
        scale = 1.0 + max(abs(lhs), abs(rhs))
        scaled = error / scale
        self.max_scaled_violation = max(self.max_scaled_violation, scaled)
        if error > self.tol * scale:
            self.failed += 1
            if len(self.violations) < 100:
                self.violations.append({"check": name, "lhs": lhs, "rhs": rhs,
                                        "relation": relation, "error": error})


def _number(value: Any, name: str) -> float:
    if isinstance(value, bool):
        raise ValueError(f"{name}: boolean where number required")
    answer = float(value)
    if not math.isfinite(answer):
        raise ValueError(f"{name}: nonfinite number")
    return answer


def _array(value: Any, shape: tuple[int, ...], name: str) -> Any:
    if not shape:
        return _number(value, name)
    if not isinstance(value, (list, tuple)) or len(value) != shape[0]:
        raise ValueError(f"{name}: expected shape {shape}")
    return [_array(item, shape[1:], f"{name}[{index}]") for index, item in enumerate(value)]


def _nonnegative(checks: _Checks, value: Any, name: str) -> None:
    if isinstance(value, list):
        for index, item in enumerate(value):
            _nonnegative(checks, item, f"{name}[{index}]")
    else:
        checks.compare(name + ":nonnegative", 0.0, value, "le")


def check_schedule(case: dict[str, Any], result: dict[str, Any],
                   tolerance: float = 1e-6) -> dict[str, Any]:
    """Replay every balance, physical bound, terminal obligation and cost.

    This checks a reported incumbent, not infeasibility or optimality. A failure
    returns a JSON-serializable record rather than raising a model exception.
    Numerical comparisons use tolerance * (1 + max(abs(lhs), abs(rhs))).
    """
    checks = _Checks(tolerance)
    metrics: dict[str, Any] = {}
    relaxations = []
    campaign = False
    try:
        if not math.isfinite(tolerance) or tolerance <= 0:
            raise ValueError("tolerance must be positive and finite")
        n, T, delay = (int(case[k]) for k in ("n_vessels", "T", "delay_steps"))
        if n < 1 or T < 1 or delay < 1:
            raise ValueError("positive vessel count, horizon, and processing delay required")
        q = _number(case["q"], "q")
        dt = _number(case["dt_hours"], "dt_hours")
        loss = _number(case.get("loss_fraction", 0.0), "loss_fraction")
        if q <= 0 or dt <= 0 or not 0 <= loss < 1:
            raise ValueError("require q>0, dt_hours>0, and loss_fraction in [0,1)")
        eta = 1.0 - loss
        gross = _number(case.get("gross_mass_factor", 1 + q), "gross_mass_factor")
        if gross < 1:
            raise ValueError("gross_mass_factor must be at least one")
        relaxations = case.get("metadata", {}).get("relaxations", [])
        if not isinstance(relaxations, list) or any(not isinstance(x, str) for x in relaxations):
            raise ValueError("metadata.relaxations must be a list of explicit strings")
        if abs(gross - (1 + q)) > tolerance and not relaxations:
            checks.failure("undeclared_mass_counterfactual", "Changed gross weight requires explicit ablation metadata")
        campaign = case.get("campaign_clean", False)
        if not isinstance(campaign, bool):
            raise ValueError("campaign_clean must be a boolean")
        opened_raw = case.get("regen_open", [1.0] * T)
        opened = _array([int(x) if isinstance(x, bool) else x for x in opened_raw], (T,), "regen_open")
        for t, value in enumerate(opened):
            checks.compare(f"regen_open:nonnegative:{t}", 0.0, value, "le")
            checks.compare(f"regen_open:at_most_one:{t}", value, 1.0, "le")
        heat = None if case.get("heat_gj_available") is None else _array(case["heat_gj_available"], (T,), "heat_gj_available")
        duty = None if case.get("heat_gj_per_tco2") is None else _number(case["heat_gj_per_tco2"], "heat_gj_per_tco2")
        if heat is not None:
            _nonnegative(checks, heat, "heat_gj_available")
            if duty is None or duty <= 0:
                raise ValueError("a positive specific duty is required with a heat profile")
        elif duty is not None and duty <= 0:
            raise ValueError("specific regeneration duty must be positive")
        mode = result["mode"]
        policy = result.get("policy", "flex")
        if mode not in ("shared", "dedicated") or policy not in (
            "flex", "full_rich", "no_lean_carryover", "full_rich_no_carry"
        ):
            raise ValueError("unknown mode or exchange policy")
        C = 1 if mode == "shared" else n
        calls_raw = case["call"]
        if len(calls_raw) != n or any(len(row) != T for row in calls_raw):
            raise ValueError("call: expected n_vessels x T flags")
        if any(not isinstance(x, bool) for row in calls_raw for x in row):
            raise ValueError("call: flags must be JSON booleans")
        calls = calls_raw
        emissions = _array(case["capture_max"], (n, T), "capture_max")
        lean_caps = _array(case["vessel_lean_cap"], (n,), "vessel_lean_cap")
        rich_caps = _array(case["vessel_rich_cap"], (n,), "vessel_rich_cap")
        mass_caps = _array(case["vessel_mass_cap"], (n,), "vessel_mass_cap")
        for name, array in (("capture_max", emissions), ("vessel_lean_cap", lean_caps),
                            ("vessel_rich_cap", rich_caps), ("vessel_mass_cap", mass_caps)):
            _nonnegative(checks, array, name)
        states, flows = result["states"], result["flows"]
        vl = _array(states["vessel_lean"], (n, T + 1), "vessel_lean")
        vr = _array(states["vessel_rich"], (n, T + 1), "vessel_rich")
        hl = _array(states["shore_lean"], (C, T + 1), "shore_lean")
        hr = _array(states["shore_rich"], (C, T + 1), "shore_rich")
        pipe = _array(states["pipeline"], (C, delay, T + 1), "pipeline")
        a = _array(flows["capture"], (n, T), "capture")
        load = _array(flows["load"], (n, T), "load")
        unload = _array(flows["unload"], (n, T), "unload")
        regen = _array(flows["regen"], (C, T), "regen")
        makeup = _array(flows["makeup"], (C, T), "makeup")
        capture_policy = case.get("capture_policy", "flex")
        if capture_policy not in ("flex", "per_vessel_constant", "per_trip_constant"):
            raise ValueError("unknown capture allocation policy")
        fractions = None
        if capture_policy == "per_vessel_constant":
            fractions = _array(result["capture_fractions"], (n,), "capture_fractions")
            _nonnegative(checks, fractions, "capture_fractions")
            for v in range(n):
                checks.compare(f"capture_fraction:at_most_one:{v}", fractions[v], 1.0, "le")
        fixed_capture = None if "fixed_capture" not in case else _array(case["fixed_capture"], (n, T), "fixed_capture")
        if fixed_capture is not None:
            _nonnegative(checks, fixed_capture, "fixed_capture")
        vessel_minimum = _array(case.get("vessel_minimum_tco2", [0.0] * n), (n,), "vessel_minimum_tco2")
        _nonnegative(checks, vessel_minimum, "vessel_minimum_tco2")
        trips = case.get("metadata", {}).get("trips", [])
        trip_minimum = _array(case.get("trip_minimum_tco2", [0.0] * len(trips)), (len(trips),), "trip_minimum_tco2")
        _nonnegative(checks, trip_minimum, "trip_minimum_tco2")
        trip_fractions = None
        if capture_policy == "per_trip_constant":
            if not trips:
                raise ValueError("per_trip_constant requires explicit trip membership")
            trip_fractions = _array(result["trip_fractions"], (len(trips),), "trip_fractions")
            _nonnegative(checks, trip_fractions, "trip_fractions")
            for j, fraction in enumerate(trip_fractions):
                checks.compare(f"trip_fraction:at_most_one:{j}", fraction, 1.0, "le")
        trip_membership = []
        if trips:
            names = case["metadata"]["vessels"]
            if len(names) != n or len(set(names)) != n:
                raise ValueError("metadata.vessels must identify each vessel uniquely")
            covered = set()
            for j, trip in enumerate(trips):
                v = names.index(trip["vessel"])
                slots = trip["slots"]
                for t in slots:
                    if isinstance(t, bool) or not isinstance(t, int) or not 0 <= t < T:
                        raise ValueError(f"trip {j}: slot outside the modeled horizon")
                    if (v, t) in covered:
                        raise ValueError(f"trip {j}: repeated or overlapping membership")
                    covered.add((v, t))
                if "proxy_capture_tco2" in trip:
                    checks.compare(f"trip_opportunity_total:{j}", sum(emissions[v][t] for t in slots),
                                   _number(trip["proxy_capture_tco2"], f"trip.{j}.proxy_capture_tco2"))
                trip_membership.append((v, slots))
            for v in range(n):
                for t in range(T):
                    if emissions[v][t] > 0.0 and (v, t) not in covered:
                        checks.failure(f"unassigned_positive_capture_opportunity:{v}:{t}", "Positive opportunity must belong to exactly one trip")
        total_upper = None if case.get("capture_total_upper") is None else _number(case["capture_total_upper"], "capture_total_upper")
        if total_upper is not None:
            checks.compare("capture_total_upper:nonnegative", 0.0, total_upper, "le")
        for name, values in (("vessel_lean", vl), ("vessel_rich", vr), ("shore_lean", hl),
                             ("shore_rich", hr), ("pipeline", pipe), ("capture", a),
                             ("load", load), ("unload", unload), ("regen", regen),
                             ("makeup", makeup)):
            _nonnegative(checks, values, name)
        resource = result["resource"]
        stock = _number(resource["stock"], "resource.stock")
        K = _number(resource["regen_cap"], "resource.regen_cap")
        Lcap = _number(resource["shore_lean_cap"], "resource.shore_lean_cap")
        Rcap = _number(resource["shore_rich_cap"], "resource.shore_rich_cap")
        Xcap = _number(resource["exchange_cap"], "resource.exchange_cap")
        for name, value in (("stock", stock), ("regen_cap", K), ("shore_lean_cap", Lcap),
                            ("shore_rich_cap", Rcap), ("exchange_cap", Xcap)):
            checks.compare("resource:" + name + ":nonnegative", 0.0, value, "le")
        sized = set(result.get("size_resources", []))
        overrides = result.get("resource_overrides", {})
        lower_bounds = result.get("resource_lower_bounds", {})
        unknown_lower_bounds = sorted(set(lower_bounds) - set(resource))
        if unknown_lower_bounds:
            raise ValueError("unknown purchased-resource lower bounds: " + ", ".join(unknown_lower_bounds))
        for key, value in lower_bounds.items():
            lower = _number(value, "resource_lower_bounds." + key)
            checks.compare("resource_lower_bound:nonnegative:" + key, 0.0, lower, "le")
            checks.compare("resource_lower_bound:retained_purchase:" + key, lower,
                           _number(resource[key], "resource." + key), "le")
        capacity_cost_key = {value: key for key, value in _RESOURCE.items()}
        for key in ("regen_cap", "shore_lean_cap", "shore_rich_cap", "exchange_cap"):
            if key not in sized and capacity_cost_key[key] not in sized:
                checks.compare("fixed_resource:" + key, resource[key], _number(overrides.get(key, case[key]), key))
        if "stock" not in sized:
            expected_stock = overrides.get("stock", case.get("stock", case.get("metadata", {}).get("nominal_stock")))
            if expected_stock is not None:
                checks.compare("fixed_resource:stock", stock, _number(expected_stock, "stock"))
        if case.get("stock_cap") is not None:
            checks.compare("fixed_stock_cap", stock, _number(case["stock_cap"], "stock_cap"), "le")

        owners = [[v for v in range(n) if C == 1 or v == c] for c in range(C)]
        base = [sum(vl[v][t] + vr[v][t] for v in range(n))
                + sum(hl[c][t] + hr[c][t] + sum(pipe[c][r][t] for r in range(delay))
                      for c in range(C)) for t in range(T + 1)]
        co2 = [q * (sum(vr[v][t] for v in range(n))
                    + sum(hr[c][t] + sum(pipe[c][r][t] for r in range(delay)) for c in range(C)))
               for t in range(T + 1)]
        completion = [sum(pipe[c][0][t] for c in range(C)) for t in range(T)]
        make = [sum(makeup[c][t] for c in range(C)) for t in range(T)]
        base_after_completion = [base[t] - loss * completion[t] + make[t] for t in range(T)]
        for t in range(T + 1):
            checks.compare(f"stock_boundary:{t}", base[t], stock, "le")
            checks.compare(f"shore_lean_boundary:{t}", sum(hl[c][t] for c in range(C)), Lcap, "le")
            checks.compare(f"shore_rich_boundary:{t}", gross * sum(hr[c][t] for c in range(C)), Rcap, "le")
            wip = sum(pipe[c][r][t] for c in range(C) for r in range(delay))
            checks.compare(f"pipeline_capacity:{t}", wip, delay * K, "le")
            for v in range(n):
                checks.compare(f"vessel_lean_cap:{v}:{t}", vl[v][t], lean_caps[v], "le")
                checks.compare(f"vessel_rich_cap:{v}:{t}", gross * vr[v][t], rich_caps[v], "le")
                checks.compare(f"vessel_mass_cap:{v}:{t}", vl[v][t] + gross * vr[v][t], mass_caps[v], "le")
        used_heat = []
        for t in range(T):
            checks.compare(f"stock_peak:{t}", base_after_completion[t], stock, "le")
            lean_peak = sum(hl[c][t] + eta * pipe[c][0][t] + makeup[c][t] for c in range(C))
            rich_peak = gross * (sum(hr[c][t] for c in range(C)) + sum(unload[v][t] for v in range(n)))
            checks.compare(f"shore_lean_peak:{t}", lean_peak, Lcap, "le")
            checks.compare(f"shore_rich_peak:{t}", rich_peak, Rcap, "le")
            checks.compare(f"regeneration_start_calendar:{t}", sum(regen[c][t] for c in range(C)), K * opened[t], "le")
            checks.compare(f"exchange_throughput:{t}", sum(load[v][t] + gross * unload[v][t] for v in range(n)), Xcap, "le")
            if duty is not None:
                active_base = sum(regen[c][t] + sum(pipe[c][k][t] for k in range(1, delay)) for c in range(C))
                this_heat = q * duty * active_base / delay
                used_heat.append(this_heat)
                if heat is not None:
                    checks.compare(f"distributed_process_heat:{t}", this_heat, heat[t], "le")
            checks.compare(f"base_conservation:{t}", base[t + 1] - base[t], make[t] - loss * completion[t])
            checks.compare(f"co2_conservation:{t}", co2[t + 1] - co2[t], q * sum(a[v][t] for v in range(n)) - q * completion[t])
            for v in range(n):
                if calls[v][t]:
                    checks.compare(f"no_voyage_capture_at_call:{v}:{t}", emissions[v][t], 0.0)
                    if policy in ("full_rich", "full_rich_no_carry") and not calls[v][(t + 1) % T]:
                        checks.compare(f"full_rich_by_departure:{v}:{t}", vr[v][t + 1], 0.0)
                    if policy in ("no_lean_carryover", "full_rich_no_carry") and not calls[v][(t - 1) % T]:
                        checks.compare(f"no_lean_carryover_at_arrival:{v}:{t}", vl[v][t], 0.0)
                else:
                    checks.compare(f"load_eligible:{v}:{t}", load[v][t], 0.0)
                    checks.compare(f"unload_eligible:{v}:{t}", unload[v][t], 0.0)
                checks.compare(f"unload_existing_rich:{v}:{t}", unload[v][t], vr[v][t], "le")
                checks.compare(f"lean_loading_peak:{v}:{t}", vl[v][t] + load[v][t], lean_caps[v], "le")
                checks.compare(f"capture_available_lean:{v}:{t}", a[v][t], vl[v][t] + load[v][t], "le")
                checks.compare(f"capture_emissions:{v}:{t}", q * a[v][t], emissions[v][t], "le")
                if fractions is not None:
                    checks.compare(f"constant_capture_fraction:{v}:{t}", q * a[v][t], fractions[v] * emissions[v][t])
                if fixed_capture is not None:
                    checks.compare(f"fixed_capture_profile:{v}:{t}", q * a[v][t], fixed_capture[v][t])
                checks.compare(f"vessel_lean_balance:{v}:{t}", vl[v][t + 1], vl[v][t] + load[v][t] - a[v][t])
                checks.compare(f"vessel_rich_balance:{v}:{t}", vr[v][t + 1], vr[v][t] - unload[v][t] + a[v][t])
            for c in range(C):
                owner_load = sum(load[v][t] for v in owners[c])
                owner_unload = sum(unload[v][t] for v in owners[c])
                checks.compare(f"load_available_lean:{c}:{t}", owner_load, hl[c][t] + eta * pipe[c][0][t] + makeup[c][t], "le")
                checks.compare(f"regen_available_rich:{c}:{t}", regen[c][t], hr[c][t] + owner_unload, "le")
                checks.compare(f"shore_lean_balance:{c}:{t}", hl[c][t + 1], hl[c][t] + eta * pipe[c][0][t] + makeup[c][t] - owner_load)
                checks.compare(f"shore_rich_balance:{c}:{t}", hr[c][t + 1], hr[c][t] + owner_unload - regen[c][t])
                for r in range(delay):
                    incoming = regen[c][t] if r == delay - 1 else pipe[c][r + 1][t]
                    checks.compare(f"pipeline_delay:{c}:{r}:{t}", pipe[c][r][t + 1], incoming)
        for name, values in (("vessel_lean", vl), ("vessel_rich", vr), ("shore_lean", hl), ("shore_rich", hr)):
            for i, row in enumerate(values):
                checks.compare(f"matched_boundary:{name}:{i}", row[-1], row[0])
        for c in range(C):
            for r in range(delay):
                checks.compare(f"matched_boundary:pipeline:{c}:{r}", pipe[c][r][-1], pipe[c][r][0])
        if campaign:
            for name, values in (("vessel_lean", vl), ("vessel_rich", vr), ("shore_rich", hr)):
                for i, row in enumerate(values):
                    checks.compare(f"clean_campaign_initial:{name}:{i}", row[0], 0.0)
            for c in range(C):
                for r in range(delay):
                    checks.compare(f"clean_campaign_initial:pipeline:{c}:{r}", pipe[c][r][0], 0.0)
        captured = q * sum(sum(row) for row in a)
        stripped = q * sum(completion)
        lost = loss * sum(completion)
        target = _number(result["target"], "target")
        checks.compare("fleet_capture_target", target, captured, "le")
        if total_upper is not None:
            checks.compare("fleet_capture_upper", captured, total_upper, "le")
        for v in range(n):
            checks.compare(f"vessel_capture_minimum:{v}", vessel_minimum[v], q * sum(a[v]), "le")
        captured_per_trip = []
        for j, (v, slots) in enumerate(trip_membership):
            quantity = q * sum(a[v][t] for t in slots)
            captured_per_trip.append(quantity)
            checks.compare(f"trip_capture_minimum:{j}", trip_minimum[j], quantity, "le")
            if trip_fractions is not None:
                for t in slots:
                    checks.compare(f"constant_trip_fraction:{j}:{t}", q * a[v][t], trip_fractions[j] * emissions[v][t])
        checks.compare("cyclic_total_co2", captured, stripped)
        checks.compare("cyclic_total_base", sum(make), lost)
        if duty is not None:
            checks.compare("total_regeneration_heat", sum(used_heat), duty * stripped)

        prices = case.get("costs", {})
        unknown = sorted(set(prices) - set(_CAPITAL + _OPERATING))
        if unknown:
            raise ValueError("unknown cost components: " + ", ".join(unknown))
        quantities = {
            "stock": stock, "regen_capacity": K, "shore_lean_capacity": Lcap,
            "shore_rich_capacity": Rcap, "exchange_capacity": Xcap,
            "capture": captured, "regen": q * sum(sum(row) for row in regen),
            "loading": sum(sum(row) for row in load),
            "unloading": gross * sum(sum(row) for row in unload),
            "holding": dt * sum(base[:-1]), "makeup": sum(make), "disposal": lost,
        }
        expected_costs = {key: _number(prices.get(key, 0.0), "costs." + key) * quantities[key]
                          for key in _CAPITAL + _OPERATING}
        expected_costs["total"] = sum(expected_costs.values())
        supplied = result.get("cost_breakdown", {})
        for key, expected in expected_costs.items():
            if key not in supplied:
                checks.failure("cost:" + key, "missing cost component")
            else:
                checks.compare("cost:" + key, _number(supplied[key], "cost_breakdown." + key), expected)
        kind = result.get("objective_kind", result.get("objective_type"))
        if kind not in ("stock", "cost", "max_capture", "regen_cap", "shore_lean_cap", "shore_rich_cap", "exchange_cap"):
            raise ValueError("objective_kind must be cost or a resource name")
        objective_expected = expected_costs["total"] if kind == "cost" else captured if kind == "max_capture" else resource[kind]
        checks.compare("objective", _number(result["objective"], "objective"), objective_expected)
        metrics = {"captured_co2": captured, "regenerated_co2": stripped,
                   "base_makeup": sum(make), "base_loss": lost,
                   "maximum_base_stock": max(base + base_after_completion),
                   "initial_base_stock": base[0], "terminal_base_stock": base[-1],
                   "initial_added_co2": co2[0], "terminal_added_co2": co2[-1],
                   "recomputed_costs": expected_costs,
                   "cost_quantities": quantities,
                   "gross_mass_factor": gross,
                   "capture_policy": capture_policy,
                   "captured_co2_per_vessel": [q * sum(row) for row in a],
                   "captured_co2_per_trip": captured_per_trip,
                   "processing_heat_gj_by_slot": used_heat,
                   "total_processing_heat_gj": sum(used_heat) if duty is not None else None,
                   "shared_or_dedicated_colors": C}
    except (KeyError, ValueError, TypeError, IndexError, OverflowError) as error:
        checks.failure("schema_or_input", f"{type(error).__name__}: {error}")
    return {"ok": checks.failed == 0, "checks": checks.count,
            "failed_checks": checks.failed, "violations": checks.violations,
            "max_scaled_violation": checks.max_scaled_violation,
            "tolerance": tolerance, "metrics": metrics,
            "scope": "COUNTERFACTUAL_PLANNING_ABLATION" if relaxations else "CONDITIONAL_CAMPAIGN_MODEL" if campaign else "CONDITIONAL_CYCLIC_MODEL",
            "boundary_rule": "MATCHED_CLEAN_CAMPAIGN" if campaign else "CYCLIC",
            "relaxations": relaxations,
            "operational_schedule_check": False,
            "conditional_process_assumptions": True,
            "independent_of_optimizer": True}
