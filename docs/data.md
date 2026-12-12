# Numerical inputs and scenario construction

The case study uses published planned vessel calls, selected annual emissions records, paired land-based monoethanolamine (MEA) process measurements, and prospective equipment assumptions. These categories remain separate in the packaged data and generated metadata. A modeled exchange window means eligibility to transfer solvent; it is not an observed transfer. The repeated weekly service is a declared regularization of source fragments, not a claim that an identical timetable was observed indefinitely.

## Packaged data

The numerical inputs are installed with the Python package under [`src/maritime_capture/data`](../src/maritime_capture/data). The constructors use `importlib.resources`, so they work outside the repository working directory and require no source downloads.

| File | Contents |
| --- | --- |
| [`emissions.json`](../src/maritime_capture/data/emissions.json) | Two IMO numbers × two annual MRV records; raw values, exact worksheet/row/column/header locators, public workbook URLs and source-workbook hashes; derived proxy rates and the operator capture factor. |
| [`process_points.json`](../src/maritime_capture/data/process_points.json) | The three paired MEA points used by the scenarios, molecular-mass/concentration basis, calculated working capacities, primary URLs/DOIs and source locators. |
| [`timetable.json`](../src/maritime_capture/data/timetable.json) | Vessel identifiers, source schedule citation, weekly hub/remote windows, complete voyages, opportunity hours and clock/repetition assumptions. |
| [`finite_campaigns.json`](../src/maritime_capture/data/finite_campaigns.json) | Two finite-campaign parameter vectors and compact half-open slot intervals, including the distinct elapsed-time clock conventions. |

The finite interval records are derived numerical inputs. Binary calls default to false, capture defaults to zero, and each stored `[start,end)` range fills the indicated zero-based quarter-hour slots. Positive capture values are the selected vessel's 2024 proxy rate multiplied by 0.25 hours. Voyage memberships retain their original chronological order, including wrapping intervals. The finite seeds store evaluated elapsed-time intervals and UTC event records where applicable, so regeneration of these cases does not depend on a system time-zone database.

The package distributes numerical transcriptions and transformations, not complete publisher PDFs or annual-report workbooks. URLs and source-workbook hashes identify the source versions. No external project checkout, local user path or cached document directory is needed at runtime.

## Annual emissions proxy

The primary rate for vessel `v` is

```text
annual_rate = (total_co2_t - co2_in_ms_ports_t) / time_at_sea_h
capture_opportunity_rate = 0.30 * annual_rate
```

The operation order above also preserves the recorded floating-point values. Total CO₂ is used rather than the smaller ETS-reportable emissions field. The within-Member-State-port subtotal does not identify every non-sea activity; dividing the annual residual by time at sea remains a planning proxy, not a metered sea-leg or engine-load profile. The 30% operator statement is not a measured availability guarantee. Land-pilot process removal percentages and biofuel/ETS adjustments are not multiplied onto it.

| Vessel/year | Total CO₂ (t) | Within-MS-port CO₂ (t) | Time at sea (h) | Opportunity rate (tCO₂/h) |
| --- | ---: | ---: | ---: | ---: |
| Innovator 2024 | 12907.24382 | 335.81 | 4271.93 | 0.8828398747170483 |
| Endeavour 2024 | 17709.2145 | 885.56 | 4898.01 | 1.0304381473292212 |
| Innovator 2025 | 12892.57262 | 444.68872 | 4212.14 | 0.8865719491754784 |
| Endeavour 2025 | 16705.15256 | 811.96024 | 4643.6 | 1.0267804496511324 |

All 242 generated scenarios use 2024. The 2025 records are retained as source context, not as additional scenarios. The official source versions are [EMSA MRV 2024/version 254](https://mrv.emsa.europa.eu/api/public-emission-report/reporting-period-document/binary/2024/254) and [EMSA MRV 2025/version 84](https://mrv.emsa.europa.eu/api/public-emission-report/reporting-period-document/binary/2025/84). The selected 2024 rows are 5287/5294 in `2024 Full ERs`; 2025 rows are 6922/6929 in `2025 Full ERs`. One-based columns 24, 29, 34, 71 and 38 contain annual fuel, total CO₂, within-MS-port CO₂, sea hours and ETS-reportable CO₂, respectively. Exact source header strings and source-workbook hashes are in the JSON.

The factor comes from [Samskip's 23 March 2023 installation announcement](https://www.samskip.com/samskip-expands-sustainability-innovations-with-carbon-capture-utilization-ccu-system/). IMO 9436214 identifies SAMSKIP INNOVATOR and IMO 9436290 identifies SAMSKIP ENDEAVOUR. The [operator fleet description](https://www.samskip.com/vessels/) provides the 9500 DWT descriptor used only to normalize prospective mass scenarios.

## Working capacity and paired process points

One reference-lean tonne includes water, amine and the CO₂ already present at lean loading. With nominal MEA mass fraction `w=0.30` on a CO₂-free MEA/water basis,

```text
gamma = w * M_CO2 / M_MEA
q = gamma * (alpha_rich - alpha_lean) / (1 + gamma * alpha_lean)
```

The inputs are `M_CO2=44.0095 g/mol`, `M_MEA=61.08 g/mol`, and `gamma=0.2161566797642436`. Loading `alpha` is mol CO₂/mol MEA; `q` is tonnes additional CO₂ per tonne of reference lean. Rich physical mass is `(1+q)` times the rich reference inventory. Its lean residual CO₂ is not added a second time.

| Point | Lean/rich loading | Temperature (°C) | Duty (GJ/tCO₂) | Derived `q` |
| --- | --- | ---: | ---: | ---: |
| Jiangyou nominal | 0.24/0.49 | 114.5 | 4.0 | 0.05137400946609272 |
| TCM3A4 | 0.26/0.48 | 119.1 | 3.7 | 0.04502408291720235 |
| TCM baseline | 0.20/0.48 | 121.1 | 3.6 | 0.05801577104536258 |

The Jiangyou source is [Wang et al., DOI 10.1093/ce/zkaa002](https://doi.org/10.1093/ce/zkaa002), Section 2.1 and Table 3's “our work” row. TCM points come from [Gjernes et al., DOI 10.1016/j.egypro.2017.03.1276](https://doi.org/10.1016/j.egypro.2017.03.1276), Table 7, also [hosted by the operator](https://tcmda.com/publication/collection-02-operational-experience-results?ch=14). Molecular masses are attributed to [NIST CO₂](https://webbook.nist.gov/cgi/cbook.cgi?ID=C124389&Units=SI) and [PubChem MEA](https://pubchem.ncbi.nlm.nih.gov/compound/700), using the values recorded in the data file.

Loading, duty and temperature stay paired. These are land-MEA engineering points, not calibration of the vessels' proprietary installed liquid or evidence of cross-vessel acceptance. Temperature is a descriptor, not an optimization variable. Reported plant lean-circulation rates are not interpreted as shore qualified-regeneration throughput. Changing the point rederives heat availability from that point's own `q` and duty at the declared start ceiling.

## Weekly service and clocks

The numerical source is the [Samskip planned schedule dated 20 March 2025](https://www.samskip.com/wp-content/uploads/2025/03/schedule-12.pdf), whose source-document hash is recorded in `timetable.json`. Time zero is Friday 00:00 on fixed Rotterdam CET. The source does not state its time-zone convention. UK/Irish source clocks are assumed local GMT and shifted +1 hour to fixed CET; the repeated template has no daylight-saving change.

| Input | Hours after Friday 00:00, fixed CET |
| --- | --- |
| Innovator hub windows | `[9.5,27)`, `[71,89)`, `[127.5,140)` |
| Endeavour hub window | `[155,193)` modulo 168, hence `[155,168)` and `[0,25)` |
| Innovator remote stays | Hull `[45.25,55)`; Tilbury `[104.5,114.5)` and `[152.5,164.5)` |
| Endeavour remote stays | Dublin `[66,93)`; Waterford `[101,113)` |
| Innovator complete voyages | 27 → 71; 89 → 127.5; 140 → 177.5 |
| Endeavour complete voyage | 25 → 155 |

Hull's quarter hour preserves the published 20:15 arrival before the clock conversion. The chosen first Endeavour Dublin stay is 27 hours; the next published stay is 28 hours. The selected Innovator departure differs by one hour from the next corresponding published call. Repetition regularizes those variations explicitly.

The four voyage exposures are 34.25, 28.5, 25.5 and 91 hours, giving approximately 171.68049035073864 tCO₂/week at the annual proxy rates. Both vessels carry state across the boundary. Every positive capture slot belongs to one complete voyage; the last Innovator voyage retains early- and late-week pieces. Endeavour's hub stay also connects across zero. `make_weekly` rejects a coarser grid that cannot preserve the source quarter hour.

`rotate_all(case,hours)` changes the common origin: new slot `t` uses old slot `(t+k) mod T`, and old voyage slot `s` becomes `(s-k) mod T`, where `k=hours/dt_hours`. Calls, capture, open flags and heat move together. Trip wrap flags are computed from the transformed times. Unrotated source-window metadata remains explicitly source provenance. The optional `phase_hours` argument to `make_weekly` instead moves Endeavour alone and is not the common-origin comparison used in the catalog.

The four-voyage finite campaign uses a 240-hour axis using common unzoned source clocks. The five-voyage campaign uses 385 elapsed hours with Amsterdam/London/Dublin local clocks converted to UTC across DST, from `2025-03-19T23:00:00+00:00` to `2025-04-05T00:00:00+00:00`. Only specified complete voyages participate, with clean finite endpoints. These campaigns are distinct from cyclic continuing service. Their generated clock text describes the actual interval construction.

## Targets, capacities and policies

The finite five-voyage commitment is 85.84024517536932 tCO₂ and its opportunity is 263.3894854630393 tCO₂. Their ratio defines `LOW=0.32590611969366196`. Applied to the weekly opportunity, it gives 55.9517224373144 tCO₂/week. The other declared weekly share is 0.5, or 85.84024517536932 tCO₂/week. Repeated-horizon targets scale with complete repeated opportunity. These are planning design levels, not regulatory thresholds.

Minimum-stock queries impose the same lower and upper capture quantity. Maximum-capture queries pass target zero and fix resource budgets; a quota in their stable identifier is a configuration label, not a positive exact target. Voyage/vessel floors are separate constraints at 5%, 10%, 20%, 25% of the relevant opportunity. That opportunity already contains the 30% capture factor; a 20% floor is 6% of the eligible annual-average emissions proxy, not a 20% measured emissions reduction.

| Continuing reference input | Value |
| --- | --- |
| Each vessel's lean bound | 475 t reference lean |
| Each vessel's rich bound | 475 t gross rich |
| Each vessel's combined onboard bound | 475 t gross |
| Shore lean / rich bounds | 1500 t reference lean / 1500 t gross rich |
| Stock in maximum-capture queries | 1500 t reference lean; sized instead in minimum-stock queries |
| Regeneration starts | 17.5 t reference lean/slot = 70 t/h |
| Aggregate handling | 25 t gross/slot = 100 t/h |
| Restoration | 24 slots = 6 h |
| Heat at Jiangyou point | `q*4*70*0.25` GJ/slot; 3.995756291807211 MW peak |
| Loss | Zero |

The 95/475/950 scenarios set **all three** onboard bounds to that number per vessel, on their respective bases. Those values correspond to 1%, 5% and 10% of 9500 DWT; they are not measured tank volumes or approved stability/cargo limits. Other design queries change residence to 0.25/24 h, starts to 35 t/h, handling to 50 t/h, or the paired process point. The 35 t/h design also rederives its thermal ceiling, halving the peak at the same Jiangyou point. Finite campaigns retain large-capacity limits (`1e6` in the relevant inventory or per-slot flow units). `make_weekly` constructs the schedule with broad finite service ceilings; `design` applies the finite continuing reference shown above.

For the heat-phase comparison all three onboard ceilings are 950 tonnes on their respective bases. The prospective Monday–Friday 06:00–22:00 open/thermal profile has 80 open hours/week, 1150.7778120404769 GJ/week and 3.995756291807211 MW peak. Only its identical open/heat arrays shift by 0/6/12/18 h; ship calls, handling and installed start capacity remain fixed. Regeneration residence is uninterrupted and its distributed thermal accounting is implemented by the model.

Policy codes cross dedicated/shared ownership (`D/S`) with optimized vessel-constant/voyage-constant capture (`C/V`). `F` is the separate slot-flexible control. All other physical constraints and obligations remain identical within a comparison. Monetary coefficients are zero; the secondary holding coefficient is 1, with the objective measured in carrier tonne-hours.

## Complete scenario catalog and validation

[`instances.build_jobs`](../src/maritime_capture/instances.py) returns independent case dictionaries and stable identifiers for all 242 queries:

| Experiment key | Queries |
| --- | ---: |
| `A_campaign` / `A_flex_control` | 16 / 8 |
| `B_continuing` / `B_flex_control` | 12 / 6 |
| `B_horizon` / `B_origin` | 16 / 16 |
| `C_minimum` | 64 |
| `D_design` | 72 |
| `D_heat_phase` | 32 |

The baseline with no minimum supplies the 0% comparator; no extra zero-floor optimization is needed. Positive floors retain both exact target levels and both ownership modes. Tests verify a coefficient-catalog fingerprint, source arithmetic, exact repetition over one, two and four weeks, full voyage partitioning, origin and heat-calendar rotations, capacity units, targets/floors, isolated mutable inputs, and loading resources from a different working directory. Descriptive metadata is excluded from the coefficient fingerprint so clock/source clarifications do not alter mathematical-case identity.
