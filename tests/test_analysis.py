"""Accounting checks for derived result tables using a small physical cycle."""
import copy
import csv
import tempfile
import unittest
from pathlib import Path

from maritime_capture.analysis import comparison_effects, export_results


def cycle_records():
    """One carrier batch is captured twice and restored over two slots."""
    case = dict(id="cycle", n_vessels=1, T=8, dt_hours=1., q=1., delay_steps=2,
                call=[[True, True, False, False, True, True, False, False]],
                capture_max=[[0., 0., 1., 0., 0., 0., 1., 0.]],
                vessel_lean_cap=[.75], vessel_rich_cap=[1.5], vessel_mass_cap=[1.5],
                stock=1.5, regen_cap=.75, exchange_cap=1.5,
                shore_lean_cap=.75, shore_rich_cap=1.5, campaign_clean=False,
                heat_gj_per_tco2=4., heat_gj_available=[3.]*8,
                metadata=dict(vessels=["A"], trips=[
                    dict(vessel="A", slots=[2], trip_in_week=0,
                         unwrapped_departure_h=2., unwrapped_arrival_h=4.),
                    dict(vessel="A", slots=[6], trip_in_week=1,
                         unwrapped_departure_h=6., unwrapped_arrival_h=10.)]))
    states = dict(vessel_lean=[[0, 0, .75, 0, 0, 0, .75, 0, 0]],
                  vessel_rich=[[.75, 0, 0, .75, .75, 0, 0, .75, .75]],
                  shore_lean=[[.75, .75, 0, .75, .75, .75, 0, .75, .75]],
                  shore_rich=[[0.]*9],
                  pipeline=[[[0, 0, .75, 0, 0, 0, .75, 0, 0],
                             [0, .75, 0, 0, 0, .75, 0, 0, 0]]])
    flows = dict(capture=[[0, 0, .75, 0, 0, 0, .75, 0]],
                 load=[[0, .75, 0, 0, 0, .75, 0, 0]],
                 unload=[[.75, 0, 0, 0, .75, 0, 0, 0]],
                 regen=[[.75, 0, 0, 0, .75, 0, 0, 0]], makeup=[[0.]*8])
    rows, jobs = [], []
    for corner in ("DC", "DV", "SC", "SV"):
        c = copy.deepcopy(case)
        c["id"] = "cycle/"+corner
        c["capture_policy"] = "per_vessel_constant" if corner.endswith("C") else "per_trip_constant"
        r = dict(run_id=c["id"], case_id=c["id"], experiment="B_continuing", setting="1week",
                 quota=.3, floor_kind="none", beta=0., objective_kind="stock", corner=corner,
                 mode="shared" if corner.startswith("S") else "dedicated",
                 status="OPTIMAL", objective=1.5, bound=1.5, target=1.5,
                 captured_tco2=1.5, regenerated_tco2=1.5, size_resources=["stock"],
                 resource=dict(stock=1.5, regen_cap=.75, exchange_cap=1.5,
                               shore_lean_cap=.75, shore_rich_cap=1.5),
                 states=copy.deepcopy(states), flows=copy.deepcopy(flows))
        if corner.endswith("C"):
            r["capture_fractions"] = [.75]
        else:
            r["trip_fractions"] = [.75, .75]
        rows.append(r)
        jobs.append(dict(run_id=r["run_id"], case=c))
    return rows, jobs


def read_csv(path):
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class AnalysisTests(unittest.TestCase):
    def test_effect_direction_and_infeasible_comparators(self):
        effects = comparison_effects(dict(DC=100., DV=90., SC=95., SV=70.), "stock")
        self.assertEqual(effects, dict(pooling_C=5., pooling_V=20., allocation_D=10.,
                                       allocation_S=25., interaction=15., joint_gain=30.))
        capture = comparison_effects(dict(DC=10., DV=12., SC=11., SV=16.), "max_capture")
        self.assertEqual(capture["interaction"], 3.)
        self.assertEqual(capture["allocation_S"], 5.)
        for missing in (None, float("inf"), float("nan")):
            invalid = comparison_effects(dict(DC=missing, DV=2., SC=3., SV=4.), "stock")
            self.assertTrue(all(v is None for v in invalid.values()))

    def test_cycle_heat_completion_and_terminal_observation(self):
        rows, jobs = cycle_records()
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            summary = export_results(rows, jobs, folder)
            self.assertEqual(summary["results"], 4)
            schedule = [r for r in read_csv(folder/"schedules.csv") if r["scenario"] == "continuing_low_SV"]
            self.assertEqual(len(schedule), 9)
            self.assertEqual(float(schedule[0]["heat_GJ"]), 1.5)
            self.assertEqual(float(schedule[1]["pipeline_P1plus_active"]), .75)
            self.assertEqual(float(schedule[1]["heat_GJ"]), 1.5)
            self.assertEqual(float(schedule[2]["completion"]), .75)
            self.assertEqual(float(schedule[2]["heat_GJ"]), 0.)
            self.assertEqual(sum(float(r["heat_GJ"]) for r in schedule[:-1]), 6.)
            self.assertEqual(schedule[-1]["heat_GJ"], "")
            self.assertEqual(schedule[-1]["v0_capture_tco2"], "")
            self.assertEqual(schedule[-1]["v0_departure"], "")
            self.assertEqual(float(schedule[-1]["stock_at_boundary"]), 1.5)
            allocations = [r for r in read_csv(folder/"allocations.csv") if r["corner"] == "SV"]
            self.assertEqual([float(r["capture_tco2"]) for r in allocations], [.75, .75])

    def test_baseline_is_included_and_infeasibility_remains_blank(self):
        rows, jobs = cycle_records()
        for corner in ("SC", "SV"):
            c = copy.deepcopy(jobs[0]["case"])
            c["id"] = "floor25/"+corner
            r = dict(rows[0], run_id=c["id"], case_id=c["id"], experiment="C_minimum",
                     floor_kind="voyage", beta=.25, corner=corner, status="INFEASIBLE",
                     objective=None, bound=None)
            for key in ("states", "flows", "captured_tco2", "regenerated_tco2", "resource"):
                r.pop(key, None)
            rows.append(r)
            jobs.append(dict(run_id=c["id"], case=c))
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            export_results(rows, jobs, folder)
            data = read_csv(folder/"floors.csv")
            self.assertEqual(sum(float(r["minimum_percent"]) == 0 for r in data), 4)
            invalid = [r for r in data if r["status"] == "INFEASIBLE"]
            self.assertEqual(len(invalid), 2)
            self.assertTrue(all(r["objective"] == "" for r in invalid))

    def test_duplicate_result_is_rejected(self):
        rows, jobs = cycle_records()
        with tempfile.TemporaryDirectory() as temporary:
            with self.assertRaisesRegex(ValueError, "Duplicate result"):
                export_results(rows+[rows[0]], jobs, Path(temporary))

    def test_absent_heat_limit_is_not_reported_as_zero_heat(self):
        rows, jobs = cycle_records()
        for job in jobs:
            job["case"].pop("heat_gj_available")
        with tempfile.TemporaryDirectory() as temporary:
            folder = Path(temporary)
            export_results(rows, jobs, folder)
            data = read_csv(folder/"outcomes.csv")
            self.assertTrue(all(r["heat_constraint_present"] == "False" for r in data))
            self.assertTrue(all(r["available_heat_GJ"] == "" and r["peak_heat_MW"] == "" for r in data))


if __name__ == "__main__":
    unittest.main()
