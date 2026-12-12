# Result tables and figures

The analysis module computes every numerical table from solver records and
their matching case inputs. Figure code reads those generated tables. Neither
module imports a solver or reads transcribed result spreadsheets. CSV values
retain numerical precision; an infeasible objective is an empty cell, never
zero or an infinite percentage saving.

## Generation

The command-line `reference`, `reproduce`, and `export` workflows write a
`tables/` directory and a `figures/` directory beneath the selected output
directory. `reference` replays archived schedules without solving, `reproduce`
solves and verifies the selected experiments, and `export` verifies an existing
result collection before computing its displays. See the main README for
installation and command syntax.

The Python entry points are:

```python
from pathlib import Path
from maritime_capture.analysis import export_results, summarize
from maritime_capture.figures import generate

report = export_results(rows, jobs, Path("results/example/tables"))
paths = generate(Path("results/example/tables"), Path("results/example/figures"))
# Alternatively: summarize(jsonl_path, cases_by_run_id, tables_directory).
```

Each job contains `run_id` and `case`. The raw result records include their
experiment labels, primary objective/status and saved primal arrays. Partial
collections are allowed: the analysis report identifies unavailable tables
rather than manufacturing missing outcomes. An optional
`source_data={"emissions": load_emissions()}` includes contextual annual rows
that were not used as experiment parameters.

## Table index

| Generated CSV | Quantity |
|---|---|
| `outcomes.csv` | Every query, its status, objective, target, ownership, allocation rule, resource parameters and units. |
| `comparisons.csv` | Four-policy contrasts, with finite effects only when all four corners are optimal. |
| `allocations.csv` | Every available per-voyage capture total and fraction computed from saved slot flows. |
| `table02_timetable.csv` | Repeated hub windows, complete departure/return pairs and opportunity durations. |
| `table03_emissions.csv` | Selected 2024 physical emissions numerator, sea-hour denominator and derived rates. |
| `table04_reference_design.csv` | The reference physical parameters, their mass/rate bases and evidence categories. |
| `table05_stock.csv` | Continuing-service four-policy stocks at both exact capture targets. |
| `table06_allocations.csv` | Lower-target C/V voyage quantities and fractions without minimum service. |
| `supplement_s01_emissions.csv` | Annual source-field transformations, including additional years if supplied. |
| `supplement_s02_process_points.csv` | Paired loading, temperature, duty and working-capacity inputs, with concentration/molar-mass basis. |
| `supplement_s03_timetable.csv` | Repeated timetable and opportunity durations; exact slot arrays are also supplied in the figure tables. |
| `supplement_s04_service.csv` | Continuing and minimum-service queries, including the separate vessel-floor variants. |
| `supplement_s05_heat_campaign.csv` | Heat-phase queries and the separate finite campaigns. |
| `supplement_s06_design.csv` | Separate minimum-stock and maximum-capture answers for the physical designs. |
| `supplement_s07_capacity_vectors.csv` | Exact onboard, storage, processing, handling and heat vectors for each physical design. |
| `nested_controls.csv` | Voyage-dependent versus slot-flexible objective differences. |
| `horizon_origin.csv` | Repeated-period and common-clock comparisons, normalized appropriately. |
| `analytical_checks.csv` | Ordinary stock and mass-balance bounds, their assumptions' reference cases and attained values where available. |

The supporting `floors`, `design`, `heat`, `vessel_floors` and `finite_campaign`
tables preserve the individual query rows. `summary.json` reports counts,
statuses, representative schedule coverage and unavailable selections.

Table 1 is a literature comparison rather than an optimization output and is
not synthesized from solver values.

## Figure index

Figures default to PNG and SVG. Matplotlib uses the noninteractive Agg backend;
SVG identifiers and figure metadata are fixed for deterministic regeneration.

| Output basename | Computed data |
|---|---|
| `figure01_solvent_cycle` | A schematic of carrier circulation, restoration and the separate CO2 outlet. |
| `figure02_service_timeline` | `timeline_intervals.csv`, `hub_events.csv` and the full `figure2_slots.csv` input grid. |
| `figure03_voyage_allocations` | `figure3_allocations.csv`: no-floor and 20%-floor saved voyage totals. |
| `figure04_minimum_service_stock` | `floors.csv`, including the actual 0% baseline and explicit 25% infeasibility. |
| `figure05_design_capture` | `design.csv`: separate fixed-budget maximum-capture comparisons. |
| `figure06_heat_alignment` | `heat_calendar.csv` aligned with vessel calls and departures; these are input permissions. |
| `figure07_solvent_trajectories` | `schedules.csv`: two representative higher-target heat-phase stock optima. |

The 0% floor baseline is selected from the existing no-floor continuing case.
It is not a newly invented minimum-service solve. Figure 5 changes all three
onboard limits together in the 95/950 t configurations. The reduced-start
design also reduces its derived heat ceiling. Process-point comparisons retain
their paired loading and duty values.

## Representative schedules

`schedule_index.csv` identifies up to nine available representatives:
lower-target SC/SV; 20%-voyage-floor SC/SV; higher-target SV; and heat phases
0/+6 h, each for minimum stock and separate maximum capture.

`schedules.csv` includes every boundary observation, including the terminal
cyclic duplicate. It contains vessel lean/rich states and gross mass, shore
lean/rich, processing WIP and its compact full stage vector, starts,
completions, makeup, thermal duty/availability, transfers, handling and input
call transitions. All slot actions and events are blank on the terminal row:
there is no extra slot at the end of the horizon.

Reference-lean and rich carrier amounts use tonnes of reference lean unless a
column explicitly says gross mass or additional CO2. Flow amounts are per slot;
rates explicitly divide by `dt_hours`. Heat is GJ per slot; MW is
`GJ/(3.6*dt_hours)`. `v0` and `v1` correspond to the vessel list in the schedule
index. All selected full-study representatives use shared ownership.

Processing vector order is `[P0, P1, ..., P(d−1)]`. `P0` completes before current
heat use. The slot's active thermal material is new starts plus `P1...P(d−1)`.
This distinction is preserved across the weekly boundary. Empty thermal
availability means the input has no thermal ceiling; it does not mean zero
available heat. `heat_constraint_present` makes that distinction explicit in
the outcome table.

## Interpretation

For minimized resources, pooling effects are `DC−SC` and `DV−SV`; allocation
effects are `DC−DV` and `SC−SV`. The benefit-signed interaction is
`SC+DV−DC−SV`. Maximum-capture effects reverse those signs. All four cells must
be finite and optimal to report these numerical contrasts. A feasibility
separation from an infeasible restricted policy has no finite percentage stock
saving.

Stock minimization fixes an exact captured amount. Maximum capture fixes
resources and stock. Their optima are different frontier queries and cannot be
combined into a single plan. The secondary objective is carrier-tonne-hours,
with the primary objective fixed; no monetary cost follows from these tables.

The periodic tests check implementation consistency under repeated identical
inputs and common clock changes. They do not establish resilience to disrupted
service. The thermal phase experiment shifts the joint input profile without
changing energy or peak power. It is a conditional timing comparison, not
observed utility availability or a special pooling effect.

Outputs describe a prospective source-derived service benchmark. Installed
solvent compatibility, tank permission, actual process turnaround, delivered
heat and commercial viability require separate evidence.
