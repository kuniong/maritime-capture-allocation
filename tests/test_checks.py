"""Nesting checks must retain feasibility and objective directions."""

from copy import deepcopy

import pytest

from maritime_capture.checks import crosscheck_results
from maritime_capture.instances import build_jobs
from maritime_capture.io import reference_results


@pytest.fixture(scope="module")
def comparison():
    rows = [row for row in reference_results()
            if row["experiment"] == "B_continuing" and row["objective_kind"] == "stock"
            and row["quota"] < 0.4 and row["corner"] in ("SC", "SV")]
    identifiers = {row["run_id"] for row in rows}
    jobs = [job for job in build_jobs() if job["run_id"] in identifiers]
    return rows, jobs


def test_relaxed_allocation_cannot_require_more_stock(comparison):
    rows, jobs = comparison
    assert crosscheck_results(rows, jobs)["ok"]
    invalid = deepcopy(rows)
    constant = next(row for row in invalid if row["corner"] == "SC")
    voyage = next(row for row in invalid if row["corner"] == "SV")
    voyage["objective"] = constant["objective"] + 1.0
    assert not crosscheck_results(invalid, jobs)["ok"]


def test_relaxed_model_cannot_be_infeasible_when_restricted_is_feasible(comparison):
    rows, jobs = deepcopy(comparison)
    voyage = next(row for row in rows if row["corner"] == "SV")
    voyage.update(status="INFEASIBLE", objective=None)
    assert not crosscheck_results(rows, jobs)["ok"]


def test_feasibility_separation_has_no_numeric_nesting_contrast(comparison):
    rows, jobs = deepcopy(comparison)
    constant = next(row for row in rows if row["corner"] == "SC")
    constant.update(status="INFEASIBLE", objective=None)
    report = crosscheck_results(rows, jobs)
    assert report["ok"]
    assert report["nesting_checks"][0]["ok"] is None
