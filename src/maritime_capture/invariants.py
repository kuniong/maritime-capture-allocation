"""Construct feasible circulation witnesses without invoking an optimizer.

Ownership aggregation and periodic transformations use only saved arrays and
case metadata. They can be checked with :func:`validation.check_schedule`.
Their feasibility does not establish an independent optimality certificate.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any


_STATE_ARRAYS = ("vessel_lean", "vessel_rich", "shore_lean", "shore_rich")
_TIME_COSTS = ("capture", "regen", "loading", "unloading", "holding", "makeup", "disposal")


def _constructed(result: dict[str, Any], operation: str) -> dict[str, Any]:
    answer = deepcopy(result)
    answer["source_status"] = result.get("status")
    answer["source_solver"] = result.get("solver")
    answer["source_case_id"] = result.get("case_id")
    for key in ("input_sha256", "engine_sha256"):
        if key in answer:
            answer["source_" + key] = answer.pop(key)
    answer.update(status="CONSTRUCTED", solver="none", bound=None, construction=operation)
    for key in ("variables", "equalities", "inequalities", "solver_message", "timing",
                "max_equality_residual", "max_inequality_violation", "lexicographic_cost_status",
                "checker", "validation"):
        answer.pop(key, None)
    return answer


def _sum_rows(rows: list[list[float]]) -> list[float]:
    return [sum(column) for column in zip(*rows, strict=True)]


def aggregate_ownership(result: dict[str, Any]) -> dict[str, Any]:
    """Remove material owner labels while retaining vessels and resource budgets."""
    if result.get("mode") != "dedicated":
        raise ValueError("Ownership aggregation requires a dedicated schedule")
    answer = _constructed(result, "ownership_aggregation")
    for key in ("shore_lean", "shore_rich"):
        answer["states"][key] = [_sum_rows(result["states"][key])]
    pipeline = result["states"]["pipeline"]
    answer["states"]["pipeline"] = [[
        _sum_rows([owner[k] for owner in pipeline])
        for k in range(len(pipeline[0]))
    ]]
    for key in ("regen", "makeup"):
        answer["flows"][key] = [_sum_rows(result["flows"][key])]
    answer["mode"] = "shared"
    return answer


def _rotate(row: list[Any], shift: int) -> list[Any]:
    shift %= len(row)
    return row[-shift:] + row[:-shift] if shift else list(row)


def rotate_case(case: dict[str, Any], shift: int) -> dict[str, Any]:
    """Move every action/profile cell forward by ``shift`` slots on the cycle.

    Slot t becomes (t+shift) modulo T. This is a common change of clock, not a
    relative intervention on heat or on one vessel's service calendar.
    """
    if case.get("campaign_clean", False):
        raise ValueError("Clock rotation requires carried cyclic inventories")
    answer = deepcopy(case)
    horizon = case["T"]
    for key in ("call", "capture_max", "fixed_capture"):
        if key in case:
            answer[key] = [_rotate(row, shift) for row in case[key]]
    for key in ("regen_open", "heat_gj_available"):
        if case.get(key) is not None:
            answer[key] = _rotate(case[key], shift)
    for trip in answer.get("metadata", {}).get("trips", []):
        trip["slots"] = [(t + shift) % horizon for t in trip["slots"]]
    answer["id"] = f"{case['id']}__rotation_{shift}"
    return answer


def _map_states(answer: dict[str, Any], source: dict[str, Any], transform: Any) -> None:
    for key in _STATE_ARRAYS:
        answer["states"][key] = [transform(row) for row in source["states"][key]]
    answer["states"]["pipeline"] = [
        [transform(row) for row in owner] for owner in source["states"]["pipeline"]
    ]


def rotate_schedule(result: dict[str, Any], shift: int) -> dict[str, Any]:
    """Apply the same common clock rotation to a cyclic primal witness."""
    answer = _constructed(result, "common_clock_rotation")

    def rotate_state(row: list[float]) -> list[float]:
        rotated = _rotate(row[:-1], shift)
        return rotated + rotated[:1]

    _map_states(answer, result, rotate_state)
    for key, rows in result["flows"].items():
        answer["flows"][key] = [_rotate(row, shift) for row in rows]
    if "case_id" in result:
        answer["case_id"] = f"{result['case_id']}__rotation_{shift}"
    return answer


def _positive_periods(periods: int) -> None:
    if isinstance(periods, bool) or not isinstance(periods, int) or periods < 1:
        raise ValueError("periods must be a positive integer")


def _unwrap_slots(slots: list[int], horizon: int) -> list[int]:
    """Keep a wrapping voyage contiguous before extending the outer horizon."""
    unwrapped: list[int] = []
    offset = 0
    previous = -1
    for t in slots:
        if t < previous:
            offset += horizon
        unwrapped.append(t + offset)
        previous = t
    return unwrapped


def repeat_case(case: dict[str, Any], periods: int) -> dict[str, Any]:
    """Repeat all operative inputs, including complete wrapping voyages.

    Trip records are emitted repetition-major. Their order is not assumed when
    constructing witnesses for a separately generated target case.
    """
    _positive_periods(periods)
    if case.get("campaign_clean", False):
        raise ValueError("Period repetition requires a cyclic service case")
    answer = deepcopy(case)
    horizon = case["T"]
    total = horizon * periods
    answer["T"] = total
    for key in ("call", "capture_max", "fixed_capture"):
        if key in case:
            answer[key] = [row * periods for row in case[key]]
    for key in ("regen_open", "heat_gj_available"):
        if case.get(key) is not None:
            answer[key] = case[key] * periods
    for key in ("capture_total_upper",):
        if key in case:
            answer[key] = case[key] * periods
    if "vessel_minimum_tco2" in case:
        answer["vessel_minimum_tco2"] = [x * periods for x in case["vessel_minimum_tco2"]]
    trips = case.get("metadata", {}).get("trips", [])
    if trips:
        repeated = []
        for repetition in range(periods):
            for trip in trips:
                item = deepcopy(trip)
                item["slots"] = [
                    (t + repetition * horizon) % total
                    for t in _unwrap_slots(trip["slots"], horizon)
                ]
                repeated.append(item)
        answer["metadata"]["trips"] = repeated
    if "trip_minimum_tco2" in case:
        answer["trip_minimum_tco2"] = case["trip_minimum_tco2"] * periods
    answer["id"] = f"{case['id']}__repeat_{periods}"
    return answer


def _scale_totals(answer: dict[str, Any], factor: float) -> None:
    for key in ("target", "captured_tco2", "regenerated_tco2"):
        if key in answer:
            answer[key] *= factor
    costs = answer.get("cost_breakdown")
    if costs is not None:
        for key in _TIME_COSTS:
            if key in costs:
                costs[key] *= factor
        costs["total"] = sum(value for key, value in costs.items() if key != "total")
    if answer.get("objective_kind") == "max_capture":
        answer["objective"] *= factor
    elif answer.get("objective_kind") == "cost":
        answer["objective"] = answer["cost_breakdown"]["total"]


def _trip_fractions(answer: dict[str, Any], case: dict[str, Any]) -> None:
    if "trip_fractions" not in answer:
        return
    names = case["metadata"]["vessels"]
    fractions = []
    for trip in case["metadata"]["trips"]:
        v = names.index(trip["vessel"])
        opportunity = sum(case["capture_max"][v][t] for t in trip["slots"])
        captured = case["q"] * sum(answer["flows"]["capture"][v][t] for t in trip["slots"])
        fractions.append(captured / opportunity if opportunity else 0.0)
    answer["trip_fractions"] = fractions
    answer["case_id"] = case["id"]


def repeat_schedule(
    result: dict[str, Any], periods: int, *, case: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Repeat paid states and flows, retaining the same stock/resource ceilings.

    Pass the target case when its voyage ordering differs from ``repeat_case``;
    fractions are then recovered from actual membership rather than list order.
    """
    _positive_periods(periods)
    answer = _constructed(result, "period_repetition")
    _map_states(answer, result, lambda row: row[:-1] * periods + row[-1:])
    for key, rows in result["flows"].items():
        answer["flows"][key] = [row * periods for row in rows]
    _scale_totals(answer, float(periods))
    if "trip_fractions" in result:
        if case is None:
            answer["trip_fractions"] = result["trip_fractions"] * periods
        else:
            _trip_fractions(answer, case)
    if case is not None:
        answer["case_id"] = case["id"]
    elif "case_id" in result:
        answer["case_id"] = f"{result['case_id']}__repeat_{periods}"
    return answer


def average_periods(
    result: dict[str, Any], periods: int, *, case: dict[str, Any],
) -> dict[str, Any]:
    """Fold aligned cyclic periods into the supplied single-period case.

    State/flow averages preserve linear capacity and balance rows. Fractions are
    derived from the target voyage membership, including boundary-wrapping
    voyages, so vessel-major and repetition-major input orderings are both valid.
    """
    _positive_periods(periods)
    if case.get("campaign_clean", False):
        raise ValueError("Period averaging requires a cyclic service case")
    source_horizon = len(result["flows"]["capture"][0])
    horizon = case["T"]
    if source_horizon != periods * horizon:
        raise ValueError("Target horizon must divide the source into aligned periods")
    answer = _constructed(result, "period_averaging")

    def average_state(row: list[float]) -> list[float]:
        return [sum(row[t + k * horizon] for k in range(periods)) / periods
                for t in range(horizon + 1)]

    def average_flow(row: list[float]) -> list[float]:
        return [sum(row[t + k * horizon] for k in range(periods)) / periods
                for t in range(horizon)]

    _map_states(answer, result, average_state)
    for key, rows in result["flows"].items():
        answer["flows"][key] = [average_flow(row) for row in rows]
    _scale_totals(answer, 1.0 / periods)
    _trip_fractions(answer, case)
    answer["case_id"] = case["id"]
    return answer
