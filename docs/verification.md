# Recorded verification

The complete registry was solved from scratch on 9 November 2026 using Python 3.14.7, NumPy 2.4.1, SciPy 1.17.0 and Matplotlib 3.10.8 on Windows. Every primary objective and status matched the archived numerical results exactly.

| Check | Result |
| --- | --- |
| Registered LP queries | 242 |
| Optimal / infeasible statuses | 190 / 52 |
| Primary objective difference from archive | 0 |
| Independently replayed feasible schedules | 190 passed |
| Maximum scaled feasibility violation | 4.502 × 10⁻¹¹ |
| Aggregated ownership witnesses | 95 passed |
| Periodic horizon/origin comparisons | 32 passed |
| Ownership/allocation nesting comparisons | 366 checked |
| Successive participation-floor comparisons | 64 checked |
| Automated tests | 68 passed |
| Generated figures | 7, in PNG and SVG |

Nesting and floor comparisons retain unavailable numeric values when a required result is infeasible. Feasible constructed trajectories demonstrate the corresponding transformation; they do not provide independent optimality certificates.

A wheel was built from a clean copy outside the source workspace and installed with its numerical dependencies into an isolated target. The installed package passed the test suite, solved the 12-query continuing-service subset, and independently replayed all archived feasible schedules before regenerating every table and figure. The test process imported the installed wheel package from a different working directory.

[The machine-readable record](verification.json) includes software versions, the model/checker implementation fingerprint, full regression totals, and portability results. The commands in the README repeat these checks; this dated record describes the tested version.
