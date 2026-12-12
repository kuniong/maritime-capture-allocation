# Reproducibility

## Numerical inputs and archived solutions

The experiment registry is constructed entirely from packaged JSON files. Each registered query has a stable identifier, exact input arrays, objective, ownership mode, capture rule, and obligation. No input is obtained from another local directory at runtime. Installation includes the numerical data and the compressed reference trajectories.

`data/reference_manifest.json` records the compressed archive's SHA-256 digest and status totals. Each archived row includes an input fingerprint covering all numerical solver inputs and the vessel-to-voyage slot membership. Narrative metadata and display identifiers are excluded from that fingerprint.

There are 242 queries, not 242 independently observed fleets. Repeated horizons and common clock-origin shifts check numerical consistency of a single prospective setting. The two finite campaigns have distinct participation horizons and are not controlled endpoint-only comparisons.

## Output structure

`reproduce --output <directory>` creates:

| Path | Contents |
| --- | --- |
| `solutions.jsonl` | One complete result per query; primal arrays for optimal results |
| `instances.jsonl.gz` | Exact query definitions and complete numerical cases |
| `execution.json` | Software versions, implementation digest, status totals and elapsed time |
| `verification.json` | Status/objective comparisons and independent schedule replay |
| `tables/` | Computed experiment outcomes, contrasts, capacity vectors, and trajectories |
| `figures/` | Seven diagrams and figures in PNG and SVG |

The `reference` command draws from the archived solutions and writes the same derived tables and figures plus verification. It does not solve the LPs again. The `run` command solves and verifies without exporting tables and figures.

Primary comparisons permit absolute differences up to `1e-6 * (1 + abs(reference))`. All 52 infeasibilities remain explicit statuses. Numeric ownership or allocation contrasts are only meaningful when every required corner has an optimal finite value. No artificial penalty replaces an infeasible result.

Cross-experiment verification also replays 95 dedicated schedules after aggregating owner labels, checks 32 horizon/origin comparisons with constructed repeated, averaged or rotated witnesses, and checks 366 nested ownership/allocation comparisons and 64 successive participation-floor comparisons. Unavailable numeric comparisons remain explicitly unavailable. These constructions do not invoke an optimizer or claim a separate optimality certificate.

Full state and flow arrays can be large; they are generated under the ignored `results/` directory. The compressed archive retains feasible trajectories so all plots can also be generated without a full solve. New optimal trajectories may differ from the archive because the secondary objective does not select unique loading and processing times.

## Testing levels

1. Unit and analytical tests check known small optima, invalid schedules, heat completion and cyclic timing, input transformations, and derived statistics.
2. The archived registry is compared to the packaged instance generator, and archived schedules are independently replayed.
3. The continuing-service subset is solved in automated CI.
4. The full `reproduce` command solves all 242 queries and compares every status and primary objective before producing its outputs.

No solver output from a different formulation or a simplified relaxation is treated as an executable schedule. Fixed-budget maximum capture and exact-obligation minimum stock remain separate query families.

## Portability

The package uses Python resource access for input files. It can be installed as a wheel and invoked from any working directory. UTF-8 is used for all text data. Plots use Matplotlib's noninteractive Agg backend. CI covers Linux; the recorded complete local run uses Windows. Figures preserve the input clock assumptions and units documented in `data.md`.

The dependency pins record a tested environment. Changing SciPy or HiGHS may change optimal trajectory details; run the primary comparisons and independent replay after an upgrade.
