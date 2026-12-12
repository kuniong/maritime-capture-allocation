"""Command-line entry points for experiments, verification, and visualization."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
import sys

from .io import read_results, reference_results, write_json
from .runner import export_outputs, run_experiments, select_jobs, verify_results


def _print(value: dict) -> None:
    print(json.dumps(value, ensure_ascii=False, allow_nan=False), flush=True)


def main(argv: list[str] | None = None) -> int:
    from .instances import build_jobs

    parser = argparse.ArgumentParser(description="Maritime capture allocation and shore-service experiments")
    commands = parser.add_subparsers(dest="command", required=True)
    listing = commands.add_parser("list", help="List registered experiment groups and run identifiers")
    listing.add_argument("--runs", action="store_true", help="Include every run identifier")
    reference = commands.add_parser("reference", help="Verify archived schedules and regenerate tables and figures")
    reference.add_argument("--output", type=Path, default=Path("results/reference"))
    for command in ("run", "reproduce"):
        run = commands.add_parser(command, help="Solve experiments" if command == "run" else "Solve, compare, and regenerate all outputs")
        run.add_argument("--output", type=Path, default=Path("results/reproduced"))
        run.add_argument("--experiment", help="Select an exact experiment group")
        run.add_argument("--run-id", action="append", help="Select a run identifier; may be repeated")
        run.add_argument("--resume", action="store_true")
        run.add_argument("--time-limit", type=float, default=120.0, help="Solver seconds per query, including both objectives")
    verification = commands.add_parser("verify", help="Compare and independently replay saved solutions")
    verification.add_argument("solutions", type=Path)
    verification.add_argument("--output", type=Path)
    verification.add_argument("--allow-subset", action="store_true")
    export = commands.add_parser("export", help="Regenerate tables and figures from saved solutions")
    export.add_argument("solutions", type=Path)
    export.add_argument("--output", type=Path, default=Path("results/exported"))
    args = parser.parse_args(argv)
    jobs = build_jobs()
    try:
        if args.command == "list":
            from collections import Counter
            _print({"runs": len(jobs), "groups": dict(Counter(job["experiment"] for job in jobs)),
                    **({"run_ids": [job["run_id"] for job in jobs]} if args.runs else {})})
        elif args.command == "reference":
            rows = reference_results()
            report = verify_results(rows, jobs)
            write_json(args.output / "verification.json", report)
            if not report["ok"]:
                _print(report)
                return 1
            generated = export_outputs(rows, jobs, args.output)
            _print({"verification": report, "generated": generated})
        elif args.command in ("run", "reproduce"):
            if args.time_limit <= 0:
                raise ValueError("--time-limit must be positive")
            selected = select_jobs(jobs, args.experiment, args.run_id)
            rows = run_experiments(selected, args.output, resume=args.resume,
                                   time_limit=args.time_limit, progress=_print)
            report = verify_results(rows, selected)
            write_json(args.output / "verification.json", report)
            if args.command == "reproduce" and report["ok"]:
                export_outputs(rows, selected, args.output)
            _print(report)
            return 0 if report["ok"] else 1
        elif args.command == "verify":
            report = verify_results(read_results(args.solutions), jobs, require_complete=not args.allow_subset)
            if args.output:
                write_json(args.output, report)
            _print(report)
            return 0 if report["ok"] else 1
        elif args.command == "export":
            rows = read_results(args.solutions)
            report = verify_results(rows, jobs, require_complete=False)
            if not report["ok"]:
                _print(report)
                return 1
            _print(export_outputs(rows, jobs, args.output))
        return 0
    except (ValueError, FileExistsError, RuntimeError) as error:
        print(str(error), file=sys.stderr)
        return 1
