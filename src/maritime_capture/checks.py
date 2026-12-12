"""Cross-experiment nesting, periodicity and ownership witness checks."""

from __future__ import annotations

from collections import defaultdict

from .invariants import (aggregate_ownership, average_periods, repeat_schedule,
                         rotate_schedule)
from .io import canonical_json, input_fingerprint
from .validation import check_schedule


def crosscheck_results(rows: list[dict], jobs: list[dict], tolerance: float = 1e-6) -> dict:
    """Check registered comparisons without solving additional LPs.

    Constructed schedules are feasible witnesses, not new optimality results.
    Comparisons with infeasible endpoints retain an unavailable numeric value.
    """
    cases = {job["run_id"]: job["case"] for job in jobs}
    index = {(row["experiment"], row["setting"], row.get("quota"), row["floor_kind"],
              row["beta"], row["objective_kind"], row["corner"]): row for row in rows}
    failures, witnesses, periodic, nesting, floors = [], [], [], [], []

    def close(a, b):
        return abs(a - b) <= tolerance * (1 + max(abs(a), abs(b)))

    def replay(label, case, result, run_id):
        report = check_schedule(case, result, tolerance=tolerance)
        record = {"run_id": run_id, "construction": label, "ok": report["ok"],
                  "max_scaled_violation": report["max_scaled_violation"]}
        if not report["ok"]:
            failures.append({**record, "violations": report["violations"]})
        return record

    groups = defaultdict(list)
    floor_groups = defaultdict(list)
    for row in rows:
        case = cases[row["run_id"]]
        physical = {key: value for key, value in case.items() if key != "capture_policy"}
        signature = canonical_json([input_fingerprint(physical), row["target"], row["objective_kind"],
                                    row["size_resources"], row.get("resource_overrides", {}),
                                    row.get("resource_lower_bounds", {})])
        groups[signature].append(row)
        if row["status"] == "OPTIMAL" and row["mode"] == "dedicated":
            witnesses.append(replay("ownership_aggregation", case, aggregate_ownership(row), row["run_id"]))
        if row["experiment"] == "C_minimum":
            floor_groups[row["quota"], row["floor_kind"], row["corner"]].append(row)
        if row["experiment"] not in ("B_horizon", "B_origin"):
            continue
        base = index.get(("B_continuing", "1week", row["quota"], "none", 0.0,
                          row["objective_kind"], row["corner"]))
        if base is None:
            continue
        base_case = cases[base["run_id"]]
        times = case["T"] // base_case["T"] if row["experiment"] == "B_horizon" else 1
        normalized = row.get("objective")
        if normalized is not None and row["objective_kind"] == "max_capture":
            normalized /= times
        ok = row["status"] == base["status"] and (row["status"] != "OPTIMAL" or close(normalized, base["objective"]))
        record = {"run_id": row["run_id"], "reference": base["run_id"], "ok": ok,
                  "normalized_objective": normalized}
        if not ok:
            failures.append(record)
        elif row["status"] == "OPTIMAL":
            if row["experiment"] == "B_horizon":
                record["repeated"] = replay("period_repetition", case, repeat_schedule(base, times, case=case), row["run_id"])
                record["averaged"] = replay("period_averaging", base_case, average_periods(row, times, case=base_case), row["run_id"])
            else:
                shift = -round(case["metadata"]["common_origin_shift_h"] / case["dt_hours"])
                record["rotated"] = replay("common_clock_rotation", case, rotate_schedule(base, shift), row["run_id"])
        periodic.append(record)

    rank = {"C": 0, "V": 1, "F": 2}
    for group in groups.values():
        for restricted in group:
            for relaxed in group:
                own = restricted["mode"] == relaxed["mode"] or relaxed["mode"] == "shared"
                alloc = rank[restricted["corner"][-1]] <= rank[relaxed["corner"][-1]]
                strict = restricted["mode"] != relaxed["mode"] or restricted["corner"][-1] != relaxed["corner"][-1]
                if not (own and alloc and strict):
                    continue
                ok = None
                if restricted["status"] == "OPTIMAL" and relaxed["status"] == "INFEASIBLE":
                    ok = False
                elif restricted["status"] == relaxed["status"] == "OPTIMAL":
                    difference = relaxed["objective"] - restricted["objective"]
                    if relaxed["objective_kind"] == "max_capture":
                        difference = -difference
                    ok = difference <= tolerance * (1 + max(abs(restricted["objective"]), abs(relaxed["objective"])))
                record = {"restricted": restricted["run_id"], "relaxed": relaxed["run_id"], "ok": ok}
                nesting.append(record)
                if ok is False:
                    failures.append(record)
    for (quota, kind, corner), group in floor_groups.items():
        base = index.get(("B_continuing", "1week", quota, "none", 0.0, "stock", corner))
        ordered = ([base] if base else []) + sorted(group, key=lambda row: row["beta"])
        for loose, tight in zip(ordered, ordered[1:]):
            ok = None
            if loose["status"] == "INFEASIBLE" and tight["status"] == "OPTIMAL":
                ok = False
            elif loose["status"] == tight["status"] == "OPTIMAL":
                ok = loose["objective"] <= tight["objective"] + tolerance * (1 + abs(tight["objective"]))
            record = {"loose": loose["run_id"], "tight": tight["run_id"], "ok": ok}
            floors.append(record)
            if ok is False:
                failures.append(record)
    return {"ok": not failures, "ownership_witnesses": witnesses, "periodic_checks": periodic,
            "nesting_checks": nesting, "floor_checks": floors, "failures": failures,
            "counts": {"ownership_witnesses": len(witnesses), "periodic_checks": len(periodic),
                       "nesting_checks": len(nesting), "floor_checks": len(floors)}}
