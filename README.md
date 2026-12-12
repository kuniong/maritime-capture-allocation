# Maritime capture allocation

Continuous optimization of capture allocation, circulating solvent stock, and timed shore regeneration for a prospective two-vessel Rotterdam service.

This repository contains the complete experiment implementation for **Voyage Allocation and Shore-Service Timing for Maritime Carbon Capture: A Rotterdam Case Study**. It includes the linear program, independent schedule checker, numerical source inputs, all 242 experiment definitions, archived primal solutions, and code to regenerate the result tables and seven figures.

The setting combines published planned calls and annual emissions records with prospective capture, storage, handling, and regeneration assumptions. It is a deterministic planning case; the inputs do not describe an operating shared solvent bank. Captured quantities are gross additional CO₂, with no monetary or net-emissions objective.

## Installation

Use Python 3.11 or newer. The recorded local verification uses Python 3.14 and the versions in `requirements.txt`.

```sh
python -m venv .venv
```

Activate the environment with `.venv\Scripts\Activate.ps1` in PowerShell or `source .venv/bin/activate` on Linux/macOS, then install:

```sh
python -m pip install -r requirements.txt
python -m pip install --no-deps .
```

No commercial solver, external service, source download, or adjacent project is required. Optimization uses SciPy's HiGHS interface with one requested solver thread.

## Reproduce the results

Regenerate tables and figures from the archived numerical solutions, checking all available schedules first:

```sh
maritime-capture reference --output results/reference
```

Solve all 242 registered queries from their input data, compare statuses and primary objectives with the archive, independently replay all feasible schedules, and regenerate tables and figures:

```sh
maritime-capture reproduce --output results/reproduced
```

The full registry contains 190 optimal solutions and 52 infeasible queries. Infeasible results are retained explicitly. Alternative optimal flow timings can differ without changing the primary results. The run writes full state/flow trajectories, input snapshots, dependency versions, and verification results. Outputs are excluded from Git by default.

To resume an interrupted run, repeat the same command with `--resume`. Resume requires matching input and implementation fingerprints. Use a new output directory after changing the model or inputs.

```sh
maritime-capture list
maritime-capture list --runs
maritime-capture reproduce --experiment B_continuing --output results/continuing
maritime-capture verify results/reproduced/solutions.jsonl
maritime-capture export results/reproduced/solutions.jsonl --output results/exports
```

`python -m maritime_capture` provides the same commands. `run` solves and verifies without drawing figures. `--run-id` selects individual registered queries; identifiers are shown by `list --runs`. `verify --allow-subset` checks an intentionally partial collection. The requested solver limit defaults to 120 seconds per query, shared by its two lexicographic stages.

## Experiment registry

| Group | Queries | Purpose |
| --- | ---: | --- |
| `A_campaign` | 16 | Four- and five-voyage finite participation campaigns |
| `A_flex_control` | 8 | Slot-flexible controls for finite campaigns |
| `B_continuing` | 12 | Complete continuing week, two commitments and fixed-budget maxima |
| `B_flex_control` | 6 | Slot-flexible continuing controls |
| `B_horizon` | 16 | Two- and four-week repeated periods |
| `B_origin` | 16 | Common clock-origin shifts of 24 and 72 hours |
| `C_minimum` | 64 | Vessel or voyage participation minima of 5%, 10%, 20%, and 25% |
| `D_design` | 72 | Nine paired process/resource configurations |
| `D_heat_phase` | 32 | Identical thermal/open calendars shifted by 0, 6, 12, and 18 hours |

`D` and `S` in a run's final identifier mean dedicated and shared carrier ownership. `C`, `V`, and `F` mean one capture fraction per vessel, one per complete voyage, and independent slot fractions. Equipment limits are identical across ownership alternatives. Only the circulating stock ceiling is sized in minimum-stock queries; all resources are fixed in maximum-capture queries.

## Project layout

```text
src/maritime_capture/
  data/             Selected public-source numerical records and reference solutions
  instances.py      Timetable construction and complete experiment registry
  linear.py         Sparse LP assembly
  model.py          Continuous solvent-service formulation
  validation.py     Independent arithmetic schedule replay
  invariants.py     Ownership aggregation and cyclic schedule constructions
  checks.py         Cross-experiment nesting and invariance checks
  runner.py         Execution, fingerprints, and reference comparisons
  analysis.py       Derived tables and trajectories
  figures.py        Seven reproducible diagrams and plots
  cli.py            Command-line interface
docs/               Formulation, data provenance, and result interpretation
tests/              Analytical controls, invalid-schedule checks, and regressions
.github/workflows/  Automated tests and a continuing-service reproduction
```

See [the model](docs/model.md), [input provenance](docs/data.md), [results](docs/results.md), [reproducibility details](docs/reproducibility.md), and [recorded verification](docs/verification.md). Source-record URLs and transformations are retained in the packaged numerical data. Bulk third-party documents and workbooks are not redistributed.

![Archived minimum-stock trajectories under two thermal-service phases](docs/images/solvent_trajectories.png)

## Tests

```sh
python -m pip install -r requirements-dev.txt
python -m pytest
```

Tests cover small LPs with known answers, physical-balance and thermal constraints, invalid schedule rejection, input construction, result calculations, and the archived experiment registry. The complete solve-and-compare command provides the full numerical regression check.
