# Solvent-service model

## Mass and time bases

Carrier is measured in tonnes of reference-lean solution, denoted `b`. If `q` tonnes of additional CO₂ can be captured per `b`, rich material has gross mass `(1 + q)` tonnes per `b`. Captured CO₂ leaves the carrier during shore regeneration. Capturing `Q` tonnes therefore requires `Q / q` of cumulative conversion throughput; this is not generally the amount of stock that must be owned.

The continuing cases use 0.25-hour slots over a 168-hour cycle. State arrays have `T + 1` observations, including both endpoints; flow arrays have `T` slots. The finite campaigns use their own complete input horizons. All variables are continuous and nonnegative. There are no integer assignments or batch decisions.

## Variables

| Result field | Meaning | Unit |
| --- | --- | --- |
| `states.vessel_lean[v][t]` | Lean carrier aboard vessel `v` | b |
| `states.vessel_rich[v][t]` | Rich carrier aboard vessel `v`, before added CO₂ mass | b |
| `states.shore_lean[c][t]` | Shore lean carrier with ownership label `c` | b |
| `states.shore_rich[c][t]` | Shore rich carrier with ownership label `c` | b |
| `states.pipeline[c][k][t]` | Processing carrier at residual stage `k` | b |
| `flows.capture[v][t]` | Lean carrier converted during capture | b/slot |
| `flows.load[v][t]` | Lean carrier loaded aboard | b/slot |
| `flows.unload[v][t]` | Rich carrier unloaded from vessel | b/slot |
| `flows.regen[c][t]` | Carrier admitted to regeneration | b/slot |
| `flows.makeup[c][t]` | Carrier replenishment | b/slot |
| `resource.stock` | Owned circulating stock ceiling | b |

The exact flow field names and output schema are also visible in `model.py`. Added CO₂ is counted in gross-rich tanks, combined onboard mass and gross handling, while carrier stock counts the base mass once.

## Slot chronology and balances

At each slot boundary, processing stage zero completes. Lean completion is available to load in that slot. Rich material already on a vessel can be unloaded, but capture generated later in the slot cannot be unloaded immediately. Rich receiving capacity is checked before current processing starts; shore lean capacity is checked after completions and makeup, before loading.

For vessel lean `L`, vessel rich base `R`, converted carrier `a`, loading `l` and unloading `u`:

$$L_{v,t+1}=L_{vt}+l_{vt}-a_{vt},\qquad R_{v,t+1}=R_{vt}-u_{vt}+a_{vt}.$$

Unloading cannot exceed the opening rich state. Loading cannot temporarily exceed the vessel lean tank. All state observations satisfy the lean limit, gross-rich limit, and combined gross-mass limit:

$$L_{vt}\leq\bar L_v,\quad (1+q)R_{vt}\leq\bar R_v,\quad L_{vt}+(1+q)R_{vt}\leq\bar M_v.$$

Both loading and unloading are zero outside eligible hub call slots. Capture is bounded by the per-slot opportunity `capture_max / q`.

For shore lean `A`, shore rich base `B`, processing start `g`, makeup `z`, and loss fraction `lambda`:

$$A_{c,t+1}=A_{ct}+(1-\lambda)P_{c0t}+z_{ct}-\sum_{v\in c}l_{vt},$$
$$B_{c,t+1}=B_{ct}+\sum_{v\in c}u_{vt}-g_{ct}.$$

A start enters stage `d-1` at the next observation. Existing stages shift down one at each observation. A start in slot `t` completes at the opening of slot `t+d`. Dedicated operation has a separate shore label for each vessel; shared operation has one shore label for all vessels. Aggregate equipment capacities remain the same.

## Processing, handling, heat and storage

Aggregate starts satisfy `sum(g) <= regen_cap * regen_open[t]`; capacities are per slot. Shared processing holdup is bounded by `d * regen_cap`. Combined handling is `sum(load) + (1 + q) * sum(unload) <= exchange_cap`.

Every processing batch requires uninterrupted active residence. Its heat is distributed uniformly across `d` slots. With specific duty `h` in GJ/tCO₂ and available heat `E[t]` in GJ/slot:

$$\frac{qh}{d}\left(\sum_c g_{ct}+\sum_c\sum_{k=1}^{d-1}P_{ckt}\right)\leq E_t.$$

Stage zero has already completed and consumes no heat in the current slot. Zero heat precludes unfinished active stages and new starts; processing cannot pause. Closing starts alone does not stop previously active work. The phase experiments close both starts and heat. A batch may complete at the beginning of a closed slot if it received all heat in preceding slots.

Shore lean and rich limits apply to aggregate owner states and the within-slot receiving/completion peaks. Owned stock bounds carrier aboard, ashore and in all processing stages, including a check after completion loss and makeup. At zero loss and a cyclic boundary, the balances imply zero makeup; this is a consequence rather than an extra fixed bound in the experiment cases.

## Capture rules, obligations and boundaries

For capture opportunity `e[v,t]`, vessel-constant allocation imposes `q * a[v,t] = theta[v] * e[v,t]` with `theta` between zero and one. Voyage-dependent allocation instead uses one fraction per complete voyage. Voyage slot sets partition every positive-opportunity slot exactly once, including voyages crossing the cycle boundary. Slot-flexible allocation keeps only the opportunity bounds.

Minimum-stock queries impose exactly the requested fleet amount using both lower and upper capture constraints. Optional participation minima apply either to each vessel's total opportunity or separately to each complete voyage's opportunity. These percentages concern modeled opportunities, which already include the 30% capability proxy; they are not measured emissions-reduction requirements.

Continuing cases match every vessel, shore and processing-stage state between observations zero and `T`. Initial carried material is paid for by the stock bound. Finite campaigns instead start and finish with zero vessel, shore-rich and processing inventory; shore lean is optimized. The two boundary conditions represent different participation arrangements.

## Objectives and numerical checks

Minimum-stock queries size only `resource.stock`, with all other resources fixed. Maximum-capture queries fix every resource and maximize gross captured CO₂; their solutions are distinct from the minimum-stock schedules. The continuing maximum-capture budget is 1,500 b.

After a primary optimum, a second LP fixes that primary value exactly and minimizes total carrier-tonne-hours. The experiments assign zero to every other secondary weight. With loss-free cyclic stock, this tie-break is redundant among stock-minimal trajectories and does not ensure unique flow timing. No monetary interpretation is attached to it.

The sparse LP is solved using SciPy `linprog(method='highs')`, presolve, one requested thread, and a requested 120-second query budget shared across stages. Solver feasibility/optimality tolerances use HiGHS defaults. Independent arithmetic replay uses `1e-6 * (1 + max(abs(lhs), abs(rhs)))` and checks the physical rows without importing the optimizer. Replay confirms primal feasibility; the solver's optimality report is separate.
