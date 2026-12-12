"""Run the registered experiments and compare independently replayed results."""

from __future__ import annotations

from collections import Counter
import gzip
import importlib.metadata
import math
from pathlib import Path
import platform
import time
from typing import Callable

from . import __version__
from .io import (canonical_json, engine_fingerprint, input_fingerprint, read_results,
                 reference_results, write_json)


def select_jobs(jobs: list[dict], experiment: str | None = None,
                run_ids: list[str] | None = None) -> list[dict]:
    selected = [job for job in jobs if (not experiment or job["experiment"] == experiment)
                and (not run_ids or job["run_id"] in run_ids)]
    if run_ids:
        unknown = set(run_ids) - {job["run_id"] for job in jobs}
        if unknown:
            raise ValueError("Unknown run identifiers: " + ", ".join(sorted(unknown)))
    if not selected:
        raise ValueError("No experiments match the selection")
    return selected


def run_experiments(jobs: list[dict], output_dir: Path, *, resume: bool = False,
                    time_limit: float = 120.0,
                    progress: Callable[[dict], None] | None = None) -> list[dict]:
    from .model import solve
    from .validation import check_schedule

    output_dir.mkdir(parents=True, exist_ok=True)
    result_path = output_dir / "solutions.jsonl"
    if result_path.exists() and not resume:
        raise FileExistsError(f"Results already exist: {result_path}; use --resume or a new output directory")
    saved = read_results(result_path) if result_path.exists() else []
    done = {row["run_id"]: row for row in saved}
    if len(done) != len(saved):
        raise ValueError("Duplicate saved run identifiers")
    engine = engine_fingerprint()
    selected_ids = {job["run_id"] for job in jobs}
    if set(done) - selected_ids:
        raise ValueError("Saved results include runs outside the requested selection")
    for job in jobs:
        previous = done.get(job["run_id"])
        if previous and (previous.get("input_sha256") != input_fingerprint(job["case"])
                         or previous.get("engine_sha256") != engine):
            raise ValueError(f"Saved run has different inputs or implementation: {job['run_id']}")
    # Preserve every input used, including source annotations, next to its result.
    with gzip.open(output_dir / "instances.jsonl.gz", "wt", encoding="utf-8", newline="\n") as stream:
        for job in jobs:
            stream.write(canonical_json(job) + "\n")
    started = time.perf_counter()
    initial_saved = len(done)
    for job in jobs:
        if job["run_id"] in done:
            continue
        row = solve(job["case"], job["target"], mode=job["mode"], objective=job["objective"],
                    size_resources=("stock",) if job["objective"] == "stock" else (),
                    time_limit=time_limit)
        row.update({key: value for key, value in job.items()
                    if key not in ("case", "objective", "mode", "target")})
        row.update(input_sha256=input_fingerprint(job["case"]), engine_sha256=engine)
        if "states" in row:
            row["checker"] = check_schedule(job["case"], row, tolerance=1e-6)
            if not row["checker"]["ok"]:
                write_json(output_dir / "invalid_solution.json", row)
                raise RuntimeError(f"Independent feasibility check failed: {job['run_id']}")
        with result_path.open("a", encoding="utf-8", newline="\n") as stream:
            stream.write(canonical_json(row) + "\n")
        done[job["run_id"]] = row
        if progress:
            progress({"completed": len(done), "total": len(jobs), "run_id": job["run_id"],
                      "status": row["status"], "objective": row.get("objective")})
    rows = [done[job["run_id"]] for job in jobs]
    write_json(output_dir / "execution.json", {
        "package_version": __version__, "python": platform.python_version(),
        "platform": platform.platform(),
        "dependencies": {name: importlib.metadata.version(name) for name in ("numpy", "scipy", "matplotlib", "tzdata")},
        "engine_sha256": engine, "runs": len(rows),
        "status_counts": dict(Counter(row["status"] for row in rows)),
        "saved_runs_at_start": initial_saved,
        "solved_runs_this_invocation": len(done) - initial_saved,
        "wall_seconds_this_invocation": time.perf_counter() - started,
        "total_query_seconds": sum(row.get("timing", {}).get("total_s", 0.0) for row in rows),
    })
    return rows


def verify_results(rows: list[dict], jobs: list[dict], *, tolerance: float = 1e-6,
                   replay: bool = True, require_complete: bool = True) -> dict:
    """Compare statuses and primary values, then check every available schedule.

    Alternative optimal schedules are permitted. Replay establishes primal
    feasibility; optimality remains the LP solver's reported result.
    """
    from .validation import check_schedule

    by_id = {job["run_id"]: job for job in jobs}
    expected = {row["run_id"]: row for row in reference_results()}
    seen: set[str] = set()
    failures = []
    checked = 0
    max_scaled = 0.0
    largest_difference = 0.0
    for row in rows:
        key = row["run_id"]
        if key in seen or key not in by_id or key not in expected:
            failures.append({"run_id": key, "reason": "duplicate or unknown identifier"})
            continue
        seen.add(key)
        ref = expected[key]
        if row.get("input_sha256") != input_fingerprint(by_id[key]["case"]):
            failures.append({"run_id": key, "reason": "input fingerprint mismatch"})
        if row["status"] != ref["status"]:
            failures.append({"run_id": key, "reason": "status mismatch", "actual": row["status"], "expected": ref["status"]})
        elif row["status"] == "OPTIMAL":
            value = row.get("objective")
            if value is None or not math.isfinite(value):
                failures.append({"run_id": key, "reason": "nonfinite objective"})
            else:
                difference = abs(value - ref["objective"])
                largest_difference = max(largest_difference, difference)
                if difference > tolerance * (1 + abs(ref["objective"])):
                    failures.append({"run_id": key, "reason": "objective mismatch", "difference": difference})
            if replay:
                check = check_schedule(by_id[key]["case"], row, tolerance=tolerance)
                checked += 1
                max_scaled = max(max_scaled, check.get("max_scaled_violation", 0.0))
                if not check["ok"]:
                    failures.append({"run_id": key, "reason": "schedule infeasible", "violations": check["violations"]})
    missing = sorted(set(by_id) - seen)
    if require_complete and missing:
        failures.append({"reason": "missing runs", "run_ids": missing})
    from .checks import crosscheck_results
    cross = crosscheck_results(rows, jobs, tolerance=tolerance) if not failures else None
    if cross is not None and not cross["ok"]:
        failures.extend(cross["failures"])
    return {"ok": not failures, "runs": len(rows), "expected_runs": len(jobs),
            "status_counts": dict(Counter(row["status"] for row in rows)),
            "schedules_replayed": checked, "max_scaled_violation": max_scaled,
            "largest_objective_difference": largest_difference, "tolerance": tolerance,
            "missing_runs": missing, "failures": failures,
            "cross_checks": ({key: cross[key] for key in ("ok", "counts", "failures")}
                             if cross is not None else None)}


def export_outputs(rows: list[dict], jobs: list[dict], output_dir: Path) -> dict:
    from .analysis import export_results
    from .figures import generate
    from .instances import load_emissions

    tables = output_dir / "tables"
    report = export_results(rows, jobs, tables, source_data={"emissions": load_emissions()})
    figures = generate(tables, output_dir / "figures")
    return {"analysis": report, "figures": [str(path) for path in figures]}
