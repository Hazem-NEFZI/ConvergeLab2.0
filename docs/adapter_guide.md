# Adapter guide

An adapter is the only solver-specific part of ConvergeLab. Solvers differ in
what they expose, so each adapter **declares its capabilities** and must refuse
what it cannot do. Contract: `src/convergelab/adapters/base.py`.

| method | purpose |
|---|---|
| `inspect_capabilities()` | executable, version, linear solvers, what is possible (below) |
| `prepare_run(source, run_dir, action_id=None, checkpoint=None, restart_step=None)` | create a **new** run directory, copy the input, apply a numerical action; never modify `source` |
| `execute_run(prepared, timeout_s, monitor=None)` | run with a wall-clock limit; record wall, CPU and queue time separately; freeze the directory (manifest with SHA-256 of every file, write bits removed) |
| `parse_run(run_dir, job)` | normalized `RunLog`; missing information stays empty |
| `extract_signature(log, family, reaction_history)` | features + evidence-based category |
| `verify_result(run_dir, log, context)` | verification checks; with no checks configured: "converged, verification incomplete" |
| `prepare_recovery(source, action_id, checkpoint=None)` | dry run: edited input + unified diff, no execution |

## Capability matrix (as implemented and tested here)

| capability | CalculiX adapter (`calculix`) | log import (`log_import`) | template (`template`) |
|---|---|---|---|
| log-only analysis | yes | yes | no |
| full rerun | yes | no | no |
| restart from checkpoint | **step boundary only** (`*RESTART,WRITE` / `*RESTART,READ,STEP=k`); tested. Refused when the checkpoint run requested `*EL PRINT` `ELSE` output: ccx 2.21 crashes (SIGSEGV) reading such a restart file (observed, test `test_restart_refused_after_energy_output_and_ccx_crash_documented`). The benchmark decks request `ELSE`, so the benchmark uses full reruns only | no | no |
| monitoring during execution | log polling (`.sta`, `.cvg`); the only intervention is stopping the process | no | no |
| settings change while running | no (no API) | no | no |
| settings change after restart | step-level numerical cards of the restarted steps only (`*STATIC` increments/solver, `*CONTROLS` TIME INCREMENTATION / LINE SEARCH, `*STEP INC`) | n/a | unknown |
| residual definition | `calculix:max_residual_force/time_avg_force[%]` | as declared per file | must be declared |
| linear solvers (this build) | SPOOLES, ITERATIVE SCALING, ITERATIVE CHOLESKY (PARDISO/PaStiX not linked: probed at start-up) | n/a | n/a |
| tested | yes (`tests/test_solver_integration.py`, end-to-end test) | yes | **no** |

`convergelab info` prints this for your installation.

## CalculiX: numerical actions and their applicability

| action | change | applicable when |
|---|---|---|
| `inc_conservative` | `*STATIC` initial <= 2 %, max 5 %, min 1e-5 of the step; `INC>=1000` | `*STATIC` steps |
| `inc_very_conservative` | initial 0.5 %, max 1 %, min 1e-6; `INC>=3000` | idem; refused if the case's minimum-increment floor is higher |
| `newton_patience` | `*CONTROLS,PARAMETERS=TIME INCREMENTATION` 8,12,9,30,12,4,12,10,6,3 (more iterations / cutbacks; tolerances unchanged); `INC>=500` | idem |
| `inc_conservative_patience` | both | idem |
| `fixed_increments` | `*STATIC,DIRECT`, 100 increments | idem |
| `line_search_wide` | `*CONTROLS,PARAMETERS=LINE SEARCH` min scaling 0.05 | **only face-to-face (SURFACE TO SURFACE) contact** (CalculiX ignores line search otherwise) |
| `linear_solver_alt` | `SOLVER=ITERATIVE CHOLESKY` | only if the build has it; for asymmetric (frictional) systems ccx falls back to SPOOLES |

Every numerical action is checked by a **physics fingerprint**: the deck with all
numerical cards masked must be byte-identical before and after
(`adapters/calculix/deck.py::assert_physics_frozen`). `*CONTROLS,PARAMETERS=FIELD`
(convergence tolerances) is never edited: it is an acceptance criterion.

Physics-altering actions (`contact_penalty_soften`, `contact_node_to_surface`,
`remove_friction`) exist only for **preview** (`convergelab preview`) and raise
`PhysicsChangeError` unless `allow_physics_changes=True` is passed explicitly in
code; no policy can execute them.

## Writing an adapter for another solver (e.g. an in-house commercial one)

1. Start from `src/convergelab/adapters/template.py` (all methods raise
   `NotImplementedError`, `tested=False`).
2. Fill `inspect_capabilities()` from the solver documentation **and** a probe on
   your installation. Do not declare a capability you have not exercised.
3. Write the residual definition precisely (norm, normalization, which
   quantities). Two histories are compared only if these strings are equal.
4. Implement `parse_run` from the solver's status/message files. If the solver
   prints no iteration history, leave it empty: the residual features become
   missing and policy C abstains on "diagnostics missing" rather than guessing.
5. Implement actions as minimal text edits plus a physics fingerprint that masks
   only numerical controls; add a unit test per action that the fingerprint is
   unchanged.
6. Before any execution, use log-only mode: export logs to the neutral format
   (`docs/configuration.md`, `examples/import_log_example.json`) and run
   `convergelab analyze` / `recommend`.
7. Add an integration test that runs a small model of your own through
   `prepare_run` -> `execute_run` -> `parse_run` -> `verify_result`. Only then
   set `tested=True`.

No compatibility with any commercial solver is claimed by this repository.
