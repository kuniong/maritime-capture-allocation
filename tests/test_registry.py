"""End-to-end input and archived-outcome regression checks."""

from collections import Counter
import hashlib
from importlib.resources import files
import json

import pytest

from maritime_capture.instances import build_jobs
from maritime_capture.io import input_fingerprint, reference_results
from maritime_capture.runner import select_jobs


@pytest.fixture(scope="module")
def jobs():
    return build_jobs()


def test_complete_reference_registry(jobs):
    rows = reference_results()
    assert len(rows) == len(jobs) == 242
    assert Counter(row["status"] for row in rows) == {"OPTIMAL": 190, "INFEASIBLE": 52}
    actual = {job["run_id"]: input_fingerprint(job["case"]) for job in jobs}
    assert actual == {row["run_id"]: row["input_sha256"] for row in rows}
    manifest = json.loads(files("maritime_capture").joinpath("data/reference_manifest.json").read_text(encoding="utf-8"))
    assert hashlib.sha256(files("maritime_capture").joinpath("data/reference_solutions.jsonl.gz").read_bytes()).hexdigest() == manifest["sha256"]


def test_fingerprint_covers_voyage_membership_and_physical_constraints(jobs):
    from copy import deepcopy
    case = jobs[0]["case"]
    original = input_fingerprint(case)
    narrative = deepcopy(case)
    narrative["metadata"]["description"] = "Alternate display label"
    assert input_fingerprint(narrative) == original
    changed = deepcopy(case)
    changed["metadata"]["trips"][0]["slots"].pop()
    assert input_fingerprint(changed) != original
    changed = deepcopy(case)
    changed["vessel_mass_cap"][0] += 1
    assert input_fingerprint(changed) != original


def test_selection_rejects_missing_queries(jobs):
    with pytest.raises(ValueError, match="Unknown run"):
        select_jobs(jobs, run_ids=["missing"])
    with pytest.raises(ValueError, match="No experiments"):
        select_jobs(jobs, experiment="missing")
    assert len(select_jobs(jobs, "B_continuing")) == 12


def test_nominal_capture_ceiling_has_physical_voyage_bound(jobs):
    import math
    case = next(job["case"] for job in jobs if job["experiment"] == "B_continuing")
    q = case["q"]
    maxima = {}
    for vessel, name in enumerate(case["metadata"]["vessels"]):
        opportunities = [sum(case["capture_max"][vessel][t] for t in trip["slots"])
                         for trip in case["metadata"]["trips"] if trip["vessel"] == name]
        cap = min(q * case["vessel_lean_cap"][vessel],
                  q * case["vessel_rich_cap"][vessel] / (1 + q),
                  q * case["vessel_mass_cap"][vessel] / (1 + q))
        maxima[name] = sum(opportunities) * min(1.0, min(cap / value for value in opportunities))
    maximum = sum(maxima.values())
    assert math.isclose(maximum, 83.01476581222215, rel_tol=1e-12)
    assert maximum < 0.5 * sum(map(sum, case["capture_max"]))
