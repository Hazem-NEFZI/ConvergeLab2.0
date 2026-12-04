# Database schema

One local SQLite file (`convergelab.sqlite`); schema in
`src/convergelab/database/schema.sql` (version 1).

| table | one row per | key columns |
|---|---|---|
| `meta` | key/value | `schema_version` |
| `cases` | frozen physical model + as-submitted numerics | `case_id`, `family`, `group_id` (base model: all variants stay in one data split), `solver`, `spec_json`, `deck_path`, `deck_sha256`, `physics_hash`, `provenance` |
| `attempts` | execution or imported log | `case_id`, `action_id` (`baseline`, an action, `reference_fine`, `reference_finer`, `import`), `purpose` (`baseline`/`matrix`/`reference`/`policy`/`import`), `mode`, `run_dir`, `input_sha256`, `process_completed`, `solver_converged`, `return_code`, `timed_out`, `wall_time_s`, `cpu_time_s`, `queue_time_s`; unique (`case_id`, `action_id`, `purpose`) |
| `signatures` | attempt | `category`, `signature` (JSON: every feature with value, source and missing reason; evidence list) |
| `verifications` | attempt | `state` (`verification_passed`, `verification_failed`, `converged_verification_incomplete`, `not_applicable`), `result` (JSON: every check with value, tolerance, required flag, detail), `tolerances_hash` |
| `reference_solutions` | case | `reliable`, `data` (force-travel history, final force, stored energy, agreement of the two refined runs) |
| `experiments` | experiment | `kind`, `config` (JSON), `config_hash`, `results` |
| `decisions` | policy decision | `experiment_id`, `policy`, `case_id`, `seq`, `kind` (`run`/`abstain`/`stop`), `action_id`, `rationale` (the full recommendation card as JSON), `outcome`, `cost_s` |

`abstain` rows record the action that the fallback (policy A) then ran.
Export any table: `convergelab export --db work/benchmark/convergelab.sqlite --table attempts --out attempts.csv`.
