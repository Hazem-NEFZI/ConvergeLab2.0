# Provenance of the CalculiX test fixtures

All fixtures are **real outputs of CalculiX ccx 2.21** (Debian package `calculix-ccx 2.21-1`)
produced by ConvergeLab's adapter on generated benchmark decks (illustrative Neo-Hooke
rubber, mm/N/MPa). None is synthetic. Two stdout files were shortened (marked below);
the shortening line is written into the file itself.

| directory | how it was produced | solver outcome |
|---|---|---|
| `converged_block/` | block, a=20, b=10, mesh 8x4, frictionless node-to-surface contact, 30 % compression, one increment (benchmark case `blk01_a20_b10_coarse_n2s_v01`, baseline). `verification_context.json` holds the case spec and the reference (finer run, 0.2 % increments) computed by `experiments.reference.reference_data`. | converged (rc 0) |
| `increment_below_minimum/` | same group, friction 0.4, 60 % compression, initial increment 0.2 (`..._v09`, baseline) | `*ERROR: increment size smaller than minimum` (rc 201), reaction force drops 7.3 % before failure |
| `crash_rc255/` | thick ring r_out=20, t=4, stiff band E=500 MPa, face-to-face contact, friction 0.5, 65 % crush, initial increment 0.25 (calibration case `r2`, baseline) | SPOOLES "matrix found to be singular", process exit 255 |
| `converged_nan/` | `converged_block` deck with action `linear_solver_alt` (ITERATIVE CHOLESKY) | `.sta` reports convergence but all printed forces are NaN. **stdout shortened** to its first and last 300 lines (56 879 lines of PCG iterations) |
| `invalid_input_splitline/` | `converged_block`-type deck with one `*NSET` data line of 4x the node ids (> 16 entries) | `*ERROR in splitline` before the first increment (rc 201) |
| `timed_out_killed/` | thick ring (calibration case `r1`) with `linear_solver_alt`; killed by the adapter's wall-clock limit (SIGKILL, 396 s) | no converged increment. **stdout shortened** to its first and last 300 lines (4.1 million lines) |

Derived (non-solver) variants used by the parser robustness tests -- truncated or
corrupted copies of these files -- are created inside the tests in temporary
directories and are labelled as derived there.
