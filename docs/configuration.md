# Configuration

All configuration is local YAML/JSON. Nothing is sent over the network.

## Budget (`src/convergelab/data/budget_default.yaml`)

```yaml
max_attempts: 4              # recovery attempts per case (the as-submitted run is not counted)
max_cost_s: 300.0            # CPU-seconds of additional compute per case: all attempts (failed ones,
                             # restarts, re-initialization) + verification post-processing
per_attempt_timeout_s: 120.0 # limit per attempt; the attempt is killed at the limit and charged in full
min_increment: 1.0e-6        # no action may request a smaller increment (fraction of the step)
allowlist: [inc_conservative, inc_very_conservative, newton_patience, inc_conservative_patience,
            fixed_increments, line_search_wide, linear_solver_alt]
```

Queue time is recorded separately (`queue_time_s`) and never charged. Stop
conditions: verified solution; converged but verification incomplete (engineer
review); budget exhausted; maximum attempts; policy stop/abstention to manual
review; no runnable action. A repeated identical action is refused.

Use another budget with `--budget file.yaml` (see `examples/budget_strict.yaml`).

## Verification tolerances (`src/convergelab/data/tolerances.yaml`)

Fixed before the policy comparison; the SHA-256 of the file is stored with every
verification result (`verifications.tolerances_hash`). See `verification.md`.

## Neutral log format (`convergelab-log-v1`)

For solvers without an adapter. Specification in the docstring of
`src/convergelab/adapters/log_import.py`; example `examples/import_log_example.json`
(exported from a real CalculiX run). Required: `format`, `solver`. Everything else
is optional; what is absent becomes a missing feature with a reason. Malformed
input is rejected with the location of the error (e.g. `increments[3]: field
'converged' has invalid value 'x'`). A CSV variant uses a JSON meta file with
`increments_csv` / `iterations_csv` pointing to CSV files with the same column
names.

## Policy C hyper-parameters (`policies/history.py::HistoryConfig`)

| parameter | default | meaning |
|---|---|---|
| `k` | 7 | neighbours (selected per fold from {5, 9} by inner grouped CV in the benchmark) |
| `beta` | 1.0 | ranking `f / cost^beta` (selected from {0, 0.5, 1}) |
| `min_support` | 3 | an action needs at least this many neighbours where it was applicable |
| `min_frequency` | 0.2 | smoothed neighbour success frequency below this: not proposed |
| `max_missing_fraction` | 0.5 | more missing features than this: abstain ("diagnostics missing") |
| `ood_quantile` | 0.95 | out-of-distribution radius = this quantile of cross-group nearest-neighbour distances in training |
| `category_penalty`, `family_penalty` | 1.0 | added distance when failure category / family differ |
| `on_abstain` | `fixed` | `fixed`: hand over to policy A; `manual`: stop for manual review |
