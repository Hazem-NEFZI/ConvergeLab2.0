<div align="center">

# ConvergeLab

**An experimental toolkit to predict, diagnose and recover failed nonlinear finite-element runs.**

Score the risk of a deck before running it and of a run while it iterates, read why a run
failed from its own logs; try a purely numerical fix with the physics frozen; accept the
result only if it passes verification. Every prediction comes with its held-out evidence.

[![Licence: BSD-3-Clause](https://img.shields.io/badge/licence-BSD--3--Clause-blue)](LICENSE)
![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab)
![Solver: CalculiX 2.21](https://img.shields.io/badge/solver-CalculiX%202.21-2e7d32)
![Data stays local](https://img.shields.io/badge/data-stays%20local-555555)
![Status: experimental](https://img.shields.io/badge/status-experimental-orange)
![Version 2.1](https://img.shields.io/badge/version-2.1-1f6feb)

**[Website and live dashboards of experiments 1-2](https://hazem-nefzi.github.io/convergelab/)** ·
**[Local app](docs/app.md)** · **[Model cards](docs/model_cards.md)**

<img src="docs/images/demo.gif" width="900" alt="Terminal session: convergelab analyzes a CalculiX run that stopped at 78 % of its load, recommends conservative incrementation, previews the two-line input change with the physics fingerprint unchanged, then runs it and reports a verified recovery in a new run directory.">

<sub>Recorded session: every line of output is real output of ConvergeLab and CalculiX 2.21 on a failed benchmark run
(<a href="docs/demo/README.md">how it was recorded</a>).</sub>

</div>

## What it does

When an incremental nonlinear analysis stops (too many cutbacks, minimum
increment, singular matrix, crash), ConvergeLab:

1. **diagnoses** it: parses the run's own logs into a documented **failure
   signature** (27 features, each with formula, units, source and
   missing-value reason) and an evidence-based **category** (infrastructure /
   nonlinear solver / invalid input / physical instability *suspected* /
   unknown);
2. **proposes** **numerical** recovery actions that the adapter can actually
   execute, with the physical model frozen (geometry, material, friction,
   boundary conditions, load history, mesh, tolerances: checked by a
   fingerprint);
3. **runs** them, only on request, in fresh **immutable run directories**
   under a per-case **budget**;
4. **verifies** before accepting: a result counts only if it converged *and*
   passed every required check; "converged, verification incomplete" is never
   counted as a recovery;
5. **records** cases, attempts, signatures, verifications and every decision
   with its rationale in a local SQLite database.

```mermaid
flowchart LR
  A["Failed run<br/>(its own logs)"] --> B["Failure<br/>signature"]
  B --> C["Policy picks a<br/>numerical action"]
  C --> D["Run in a new<br/>immutable directory"]
  D --> E{"Verified?"}
  E -- yes --> F(["Accept"])
  E -- no --> G{"Budget<br/>left?"}
  G -- yes --> C
  G -- no --> H(["Stop and hand<br/>to the engineer"])
```

Three policies are implemented and compared on the same cases and budget:
**A** fixed sequence, **B** evidence rules, **C** history-guided
nearest-neighbour ranking with abstention.

### What it never does automatically

| never | why |
|---|---|
| remove friction, soften materials or contact, change the target load | that changes the problem, not the numerics (such actions are preview only) |
| relax acceptance tolerances | a recovered result must meet the same criteria |
| add artificial stabilization or switch a static analysis to explicit dynamics | changes the physics |
| overwrite the original input or results | every attempt runs in a new, read-only run directory |
| send models or logs anywhere | everything stays on the local disk |

Execution is a **dry run by default**: nothing is executed without `--execute`.

## Predictions before, during and after a run (2.x)

Four models trained on the benchmark runs. They are plain JSON files scored in pure
Python (scikit-learn is needed only to retrain), and every score lists the inputs that
drove it and every input outside the training range.

| when | question | model | command |
|---|---|---|---|
| before a run | Will this deck fail as written? Which settings are risky? | `preflight_risk` + rule checks | `convergelab check model.inp` (or a folder of decks) |
| during a run | Is this run heading for failure? | `early_warning`, from the `.sta`/`.cvg` logs so far | `convergelab watch run_dir` |
| after a failure | Can a numerical change recover it, and which one first? | `recoverability`, `action_success` (ranking of policy D) | `convergelab diagnose run_dir` (or a folder of runs) |

All of it is also in a local app, `convergelab app`. It listens on 127.0.0.1 only, needs a
per-session token, loads nothing from the internet and starts a solver only after you
confirm ([docs/app.md](docs/app.md)). Checks and diagnoses can be saved as Markdown or JSON
reports. A folder of decks or runs gives a table, riskiest or most recoverable first.
The app's **Lab** runs every other workflow from the same page: benchmarks, datasets,
training your own models, held-out evaluation, policy comparison, reports, CSV exports and
solver checks, each with its live output and the exact command it ran.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/app-check-dark.png">
  <img src="docs/images/app-check-light.png" width="900" alt="Local app, Check deck: a deck written with fixed increments gets a high failure-risk score, the rule that fired, the held-out status of the model, and the inputs that drove the score.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/app-diagnose-dark.png">
  <img src="docs/images/app-diagnose-light.png" width="900" alt="Local app, Diagnose run: a failed run classified as physical instability suspected, with its evidence, the chance of recovery and the next step of each policy.">
</picture>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/app-lab-dark.png">
  <img src="docs/images/app-lab-light.png" width="900" alt="Local app, Lab: a smoke benchmark started from the page has finished; the page shows the exact command, the outputs written, the suggested next steps and the live output.">
</picture>

### How far the predictions can be trusted

Each version of the models was frozen before its held-out test was run: the SHA-256 of
the model files and of the scoring code were committed and pushed first. The held-out base
models share no geometry, mesh or physics with the training data. A model is called better
only when the 95 % interval of the paired Brier-score difference (cluster bootstrap over
the 10 held-out base models) excludes zero against every baseline. The app and
`convergelab models` show this verdict next to every score, for the exact model files that
were tested.

<!-- heldout:start -->
| model | 2.0 models on experiment 3 (120 cases) | 2.1 models on experiment 4 (120 cases) |
|---|---|---|
| Pre-flight risk | AUC 0.835, Brier 0.176 vs 0.335: **better than every baseline** | AUC 0.930, Brier 0.111 vs 0.263: **better than every baseline** |
| Early warning | AUC 0.892, Brier 0.158 vs 0.242: **better than every baseline** | AUC 0.898, Brier 0.111 vs 0.197: **better than every baseline** |
| Action success | AUC 0.419, Brier 0.384 vs 0.103: **not shown better** (point estimate worse) | AUC 0.967, Brier 0.041 vs 0.082: **better than every baseline** |
| Recoverability | AUC 0.675, Brier 0.382 vs 0.164: **not shown better** (point estimate worse) | AUC 0.732, Brier 0.165 vs 0.124: **not shown better** (point estimate worse) |
| Policy D vs policy B | verified A/B/C/D/oracle 5/5/5/5/5 of 64; CPU-s B 972, D 1657: same verified recoveries, B cheaper | verified A/B/C/D/oracle 6/6/6/6/6 of 57; CPU-s B 1051, D 851: same verified recoveries, D cheaper |

Plainly: three of the four 2.1 models generalize to the ten new base models of experiment 4
and beat every baseline. The pre-flight and early-warning models passed, as their 2.0
versions did on experiment 3 (at its frozen threshold the early warning flagged 68 % of the
failing runs before they ended, with 3 false alarms in 103 converging runs). The action-success model, which
failed on experiment 3, now passes, on thin evidence: 26 successful changes in 7 groups. The
**recoverability model still fails**: it ranks cases better than its baselines but its
probabilities are badly calibrated, and its Brier score is worse on the point estimate, so
its "chance of recovery" should not be read as a probability. All policies recovered the
same 6 of 57 cases, the most any ranking could; policy D needed the least CPU time
(199 CPU-s less than policy B, 95 % interval 35 to 386).
<!-- heldout:end -->

Details: [model cards](docs/model_cards.md), [experiment 3](results/exp3/holdout_report.md)
([protocol](docs/experiment3_protocol.md), [notes](results/exp3/NOTES.md)),
[experiment 4](results/exp4/holdout_report.md) ([protocol](docs/experiment4_protocol.md),
[notes](results/exp4/NOTES.md)). These are results on generated benchmark models of two
families run with CalculiX 2.21, not on industrial models.

## The dashboard of experiments 1-2

One static HTML file with its data embedded (no server, no network requests).
Try it live: [experiment 1](https://hazem-nefzi.github.io/convergelab/app/experiment-1.html) ·
[experiment 2](https://hazem-nefzi.github.io/convergelab/app/experiment-2.html), or open
`results/dashboard.html` / `results/exp2/dashboard.html` locally.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/dashboard-dark.png">
  <img src="docs/images/dashboard-light.png" alt="Dashboard for experiment 2: 305 benchmark cases, 48 recovery cases, 43 recoverable by one action; policies A, B and C each verify 43 recoveries, equal to the oracle bound; budget sweep chart.">
</picture>

Every case opens its **decision trail**: what was tried, why, at what cost, and
what verification said. Below, policy B on a ring case: the first attempt
converged but was **rejected by verification**, the second did not converge,
the third was verified.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/images/cases-dark.png">
  <img src="docs/images/cases-light.png" alt="Case table with status labels and the decision trail of one case: newton_patience converged but rejected, line_search_wide did not converge, inc_conservative_patience verified.">
</picture>

## Quick start

Anyone can use it on their own runs (BSD-3-Clause licence; it runs locally,
nothing is uploaded). To use the command-line tool only:

```bash
pip install git+https://github.com/Hazem-NEFZI/ConvergeLab2.0.git
```

To also get the tests, fixtures and benchmark results, clone the repository:

```bash
git clone https://github.com/Hazem-NEFZI/ConvergeLab2.0.git
```

```bash
cd ConvergeLab2.0
```

```bash
pip install -e ".[test]"
```

Diagnose a failed CalculiX run that ships with the tests (no solver needed):

```bash
convergelab analyze tests/fixtures/calculix/increment_below_minimum
```

Get a recommendation card, then see the exact input change it would make:

```bash
convergelab recommend tests/fixtures/calculix/increment_below_minimum --deck tests/fixtures/calculix/increment_below_minimum/job.inp
```

```bash
convergelab preview tests/fixtures/calculix/increment_below_minimum/job.inp --action inc_very_conservative
```

With CalculiX installed, `convergelab recover <deck> --baseline-run <run_dir> --execute`
runs the recovery loop. See [Install](#install) and [Use](#use).

## Results at a glance

Two benchmark experiments on generated 2D compression/contact models solved
with CalculiX (the second pre-registered). Full details in [Results](#results).

| | experiment 1 | experiment 2 |
|---|---|---|
| benchmark cases | 168 | 305 |
| recovery cases (did not converge, or rejected by verification) | 78 | 48 |
| recoverable by any numerical action | 5 | 43 |
| verified recoveries, A / B / C / oracle | 5 / 5 / 5 / 5 | 43 / 43 / 43 / 43 |
| total CPU-s, A / B / C / oracle | 1376 / 1310 / 1376 / 14 | 140 / 175 / 140 / 108 |
| converged runs rejected by verification (as submitted) | 9 of 99 | 4 of 261 |

**Plainly:** the signature-guided policies (B, C) never recovered more cases
than the fixed sequence (A), because one conservative incrementation action
recovered every case that any action could recover. The value measured here is
in **verification** (rejecting "converged" but wrong results) and in **knowing
when to stop** (in experiment 1, A spends 1362 of its 1376 CPU-s on cases that
no action can recover).

> Scope. The benchmark is 2D compression of rubber-like blocks and rings with
> penalty contact and friction, with illustrative material values. It contains
> **no industrial model and no industrial data**. Nothing here shows that the
> workflow would help on real industrial models; that requires their solver, logs
> and acceptance criteria (see [What would be needed](#what-would-be-needed-to-test-it-on-real-industrial-runs)).

## Install

Requirements: Python >= 3.10, PyYAML; CalculiX `ccx` on the `PATH` for execution
(log-only analysis works without it). Versions used for every result here:
Python 3.13.18, PyYAML 6.0.3, pytest 9.1.1, CalculiX ccx 2.21 (Ubuntu package
`calculix-ccx 2.21-1`; linear solvers in this build: SPOOLES, iterative scaling,
iterative Cholesky).

```bash
sudo apt-get install -y calculix-ccx
```

```bash
pip install -e ".[test]"
```

```bash
convergelab info
```

Optional, for the stage-1 check against the official CalculiX example:
`apt-get download calculix-ccx-test` and extract it, or set
`CONVERGELAB_CCX_EXAMPLES` to the directory containing `contact1.inp`.

## Use

### Predictions and the local app (2.x)

The local app (127.0.0.1 only, per-session token, no external resources; see
[docs/app.md](docs/app.md)):

```bash
convergelab app
```

```bash
convergelab app --no-execute --models my_models
```

Check a deck before running it, or every deck below a folder (riskiest first; files
pulled in by `*INCLUDE` are skipped; `--strict` exits with 1 when a deck has an error,
for CI scripts):

```bash
convergelab check model.inp
```

```bash
convergelab check path/to/decks --csv deck_check.csv
```

Follow a running job's early-warning score (advisory; it sends SIGTERM to the solver
only if you give `--stop-above` and `--pid`):

```bash
convergelab watch path/to/running_job
```

Diagnose a failed run (category, chance of recovery, ranked numerical changes, next step
of each policy, early-warning replay), or triage every run below a folder:

```bash
convergelab diagnose path/to/failed_run
```

```bash
convergelab diagnose path/to/runs --csv run_triage.csv
```

List the models with their cross-validation and held-out results:

```bash
convergelab models
```

Retrain the models (needs `pip install -e ".[train]"`; the shipped models are never
overwritten), then use them with `--models my_models`:

```bash
convergelab train --datasets datasets/exp1 datasets/exp2 datasets/exp3 --out my_models
```

Training rows come from experiment databases written by `convergelab benchmark`
(`convergelab dataset --db <db> --out <dir> --name <label>`): each case run as submitted,
then every applicable numerical action on each failed case, with verification. Runs added
with `convergelab import` have neither, so they give no training rows. Training on your
own model family needs that matrix for your own decks and your own acceptance checks;
ConvergeLab has no command for it yet.

### Recovery workflow

Analyse a failed CalculiX run directory (or a log in the neutral JSON format):

```bash
convergelab analyze path/to/run_dir --family crush
```

Recommendation card (policy B by default; C needs a history database):

```bash
convergelab recommend path/to/run_dir --deck model.inp --policy B
```

```bash
convergelab recommend path/to/run_dir --deck model.inp --policy C --history work/benchmark/convergelab.sqlite
```

See exactly what an action would change (nothing is executed):

```bash
convergelab preview model.inp --action newton_patience
```

Recovery loop -- **dry run by default**; `--execute` runs the solver in new
immutable directories under the budget:

```bash
convergelab recover model.inp --baseline-run path/to/failed_run --policy B
```

```bash
convergelab recover model.inp --baseline-run path/to/failed_run --policy B --execute --runs my_runs
```

Policy D (`--policy D`) ranks the changes with the learned action-success model. Check
its held-out results first (`convergelab models`): policy B is the reference.

For an external model no physical checks are configured, so a converged result
is reported as *converged, verification incomplete* and handed to the engineer.

Import runs into a database, export tables:

```bash
convergelab import path/to/run_dir --db mine.sqlite --case-id case42 --group base-model-7
```

```bash
convergelab export --db mine.sqlite --table attempts --out attempts.csv
```

Logs of solvers without an adapter: export them to `convergelab-log-v1`
(`examples/import_log_example.json`, specification in
`src/convergelab/adapters/log_import.py`) and use `analyze` / `recommend`
(advisory only).

## Reproduce the benchmark

```bash
convergelab stage1 --work work/stage1 --out results/stage1.json
```

```bash
convergelab benchmark --work work/benchmark --workers 4
```

```bash
convergelab compare --db work/benchmark/convergelab.sqlite --out results
```

```bash
python -m convergelab.experiments.live_check --db work/benchmark/convergelab.sqlite --out results/live_check.json
```

```bash
convergelab dashboard --results results/benchmark_results.json --db work/benchmark/convergelab.sqlite --out results/dashboard.html
```

The full benchmark (168 cases, every supported action on every failed case,
two refined reference runs per case) consists of 892 CalculiX runs totalling 2.9 CPU-hours
(sum of solver CPU time recorded in the database); with 4 parallel workers that is
about 50 minutes of solver time plus verification post-processing. The run
reported here took longer because it was interrupted once and resumed (see
`docs/experiment_protocol.md`). A 4-case version runs in about two minutes:
`convergelab benchmark --smoke --work work/smoke`.

Experiment 2 (as-submitted numerical settings, 305 cases; protocol written before
the run: `docs/experiment2_protocol.md`) took about 45 minutes on 4 cores:

```bash
convergelab benchmark --case-set exp2 --work work/exp2 --workers 4
```

```bash
convergelab compare --db work/exp2/convergelab.sqlite --out results/exp2 --experiment-id policy-comparison-exp2
```

```bash
python -m convergelab.experiments.live_check --db work/exp2/convergelab.sqlite --runs work/live_check_exp2 --out results/exp2/live_check.json
```

Tolerance sensitivity (re-verifies the stored runs; no solver runs):

```bash
python -m convergelab.experiments.sensitivity --db work/benchmark/convergelab.sqlite --out results/tolerance_sensitivity.json
```

```bash
python -m convergelab.experiments.sensitivity --db work/exp2/convergelab.sqlite --out results/exp2/tolerance_sensitivity.json
```

## Tests

```bash
python -m pytest -q
```

`-m "not solver"` skips the tests that need `ccx`. See [Test status](#test-status).

## Results

All numbers below were produced by the commands above on 2026-12-04 and are in
`results/` (experiment 1: `benchmark_report.md`, `benchmark_results.json`,
`per_case_outcomes.csv`, `live_check.json`, `tolerance_sensitivity.json`,
`dashboard.html`; `stage1.json`) and `results/exp2/` (experiment 2, same files).
They are **benchmark results on generated 2D models, not results on any industrial model**.

**In one sentence.** In two experiments (168 and 305 cases), the signature-guided
policies never recovered more cases than the fixed sequence, because a single
conservative incrementation action recovered every case that any action could
recover. The value measured here lies in **verification** (rejecting "converged"
but wrong results) and in **deciding when to stop**, not in ranking actions.

### Experiment 1 (primary benchmark)

**Solver checks (stage 1).** The official CalculiX example `contact1` is
reproduced (195 values, max. difference 1.7e-16). Homogeneous plane-strain
compression of a frictionless block matches the closed-form Neo-Hooke solution
within 3.3e-6 at every increment (2 meshes x 3 compression levels). The ring
small-deflection check is a plausibility check only: C3D8I stiffness is 3-10 %
above curved-beam theory; CPE4 is 1.4-4.9 times too stiff (locking), which is why
the benchmark uses C3D8I.

**Case set.** 168 cases in 16 base-model groups (96 blocks, 72 rings). As
submitted, 99 converged and 69 did not. Of the 99 converged runs, 72 passed
verification, **9 were rejected** by verification (2 with inverted elements,
det F < 0; others with force deviations of 2-16 %, a 6.9 % deviation from the
analytic solution, or contact penetration; 3 of the 9 are within 1.5x of a
tolerance and are therefore sensitive to the tolerance choice) and 18 could not be
verified because the two refined reference runs disagreed. Failures are
concentrated in **frictional block compression**: 62 of the 72 frictional block
cases failed, against 3 of 24 frictionless blocks and 4 of 72 rings. The failure
rate was not tuned.

**Action matrix.** Every supported action was run on each of the 78 recovery
cases (69 non-converged + 9 rejected), each from the same initial state (508
runs). Only **5 of 78** cases can be recovered with a verified solution by any
action (4 rings, 1 block). In 6 more cases an action converges but cannot be
verified (unreliable reference). The rest either still fail to converge or converge
to a rejected solution. `newton_patience`, `line_search_wide` and
`linear_solver_alt` recovered no case.

**Policy comparison** (same 78 cases, same budget: 4 attempts, 300 CPU-s per
case, 120 s per attempt; policy C fitted and frozen per grouped fold):

| policy | verified recoveries | total CPU-s | first-attempt successes | manual-review flags |
|---|---|---|---|---|
| A fixed sequence | 5 / 78 | 1376 | 5 | 6 |
| B evidence rules | 5 / 78 | 1310 | 4 | 8 |
| C history-guided ranking | 5 / 78 | 1376 | 5 | 6 |
| C, abstentions go to manual review | 1 / 78 | 3 | 1 | 77 |
| random action order (mean of 20) | 5 / 78 | 1773 | - | - |
| oracle (knows all outcomes; bound) | 5 / 78 | 14 | 5 | 0 |

What this shows, plainly:

* **The experimental policy does not outperform the fixed sequence.** A, B and C all
  reach the oracle's 5 recoveries. On this case set, the first action of the
  fixed sequence (`inc_conservative`) already recovers every recoverable case. The
  comparison therefore **cannot discriminate** between policies on recoveries.
  The hypothesis that signature-guided ranking increases verified recoveries
  within a budget is **neither supported nor refuted** here.
* B used 4.8 % less CPU than A (it stops for manual review on 3 suspected
  instabilities). The paired mean difference is -0.8 CPU-s per case, with a 95 %
  cluster-bootstrap interval of [-2.4, +0.8]: no demonstrated difference. B was
  slower on one recoverable case, where its contact rule tried
  `newton_patience` first.
* C abstained in 279 decisions: 243 for "no action with sufficient support", 32
  for "history thin", 4 for "out of distribution". It then fell back to A, so its
  results are identical to A's, and both ablations change nothing. This is the
  designed behaviour when the history is mostly failures, not a gain.
* The real lever on this benchmark is **when to stop**. 73 of the 78 cases cannot
  be recovered numerically, and A spends 1362 of its 1376 CPU-s on them.
  Handing C's abstentions to manual review costs 3 CPU-s instead of 1376 but
  loses 4 of the 5 recoveries. Which trade-off is acceptable is an engineering
  decision (question 7 below).
* **Verification changes the answer.** Under A, in 7 recovery cases the first
  attempt that converged was rejected by verification; without verification
  those would have been counted as recoveries. The CalculiX "linear solver"
  alternative once produced a "converged" run with NaN forces.

**Live check.** The offline comparison replays stored outcomes. To check that the
replay matches the real loop, policy B was run live on 13 cases with fresh
CalculiX runs: 8 drawn at random (seed 5), plus the 5 that the replay recovers.
The action sequence and final state agree in 13/13 cases, including 5 live
verified recoveries. CPU costs differ by up to about 25 % (timing noise).

### Experiment 2 (as-submitted numerical settings; separately reported)

Experiment 1 could not discriminate between the policies. Experiment 2 was
therefore designed afterwards, and its protocol, decision rule and policy-code
fingerprint (`b58f98636c1b30a0`) were written down before any run. (After the
runs, one comment line of `tolerances.yaml` was reworded, with no value
changed; the current fingerprint is therefore `8834f4c1b409a21e`. See the
protocol.)

* **Physics**: the 61 models of experiment 1 with a reliable reference (52 rings,
  9 node-to-surface blocks).
* **As-submitted settings**: each model is submitted with five realistic
  numerical settings (whole-step increment; large minimum increment; few
  increments allowed; tight Newton controls; coarse fixed increments), giving 305
  cases.
* **Recovery cases**: 48. Of these, 43 are recoverable with a verified solution,
  and `inc_conservative` alone recovers all 43.
* **Unrecoverable cases**: the other 5 are one model whose own refined reference
  violates the element-validity floor (det F 0.153 < 0.2), which is a mesh
  problem for the engineer.

| policy | verified | total CPU-s | first-attempt successes |
|---|---|---|---|
| A fixed sequence | 43 / 48 | 140 | 43 |
| B evidence rules | 43 / 48 | 175 | 42 |
| C history ranking | 43 / 48 | 140 | 43 |
| C, abstentions to manual review | 40 / 48 | 111 | 40 |
| random order (mean of 20) | 43 / 48 | 416 | - |
| oracle (bound) | 43 / 48 | 108 | 43 |

* **Primary endpoint (pre-registered):** C - A = 0 verified recoveries, 95 %
  interval [0, 0]. The hypothesis is **not demonstrated**.
* **B is measurably more expensive than A**: +0.7 CPU-s per case, 95 % interval
  [+0.4, +1.0], +25 % in total. Its increment-limit rule proposes the costlier
  `inc_very_conservative` first. C costs the same as A.
* A perfect choice of action (oracle) would save at most 23 % of A's compute.
* Live check: 43/43 cases agree between live CalculiX runs and the replay,
  including 43 live verified recoveries.
* One deviation from the written protocol: 8 groups contained recovery cases,
  not 12, so the folds hold 1-3 groups each. This is documented in the
  protocol.

### Tolerance sensitivity (both experiments)

All stored runs were re-verified with every relative tolerance multiplied by 0.5
and by 2 (`min_detF` unchanged). At factor 1, the re-verification reproduces the
reported numbers exactly. The frozen tolerances are not changed by this analysis.

| | rejected converged baselines | recoverable cases | verified A / B / C / oracle |
|---|---|---|---|
| exp. 1, x0.5 | 18 of 99 | 5 | 5 / 4 / 5 / 5 |
| exp. 1, x1 | 9 of 99 | 5 | 5 / 5 / 5 / 5 |
| exp. 1, x2 | 6 of 99 | 3 | 3 / 3 / 3 / 3 |
| exp. 2, x0.5 | 33 of 261 | 43 | 43 / 42 / 43 / 43 |
| exp. 2, x1 | 4 of 261 | 43 | 43 / 43 / 43 / 43 |
| exp. 2, x2 | 2 of 261 | 41 | 41 / 41 / 41 / 41 |

The number of "converged but wrong" results depends strongly on the tolerances.
The conclusion about the policies does not depend on them.

### Not tested

Nothing here was run on an industrial model or on industrial data.
Restart from a checkpoint works in CalculiX 2.21, but is refused for runs that
requested `*EL PRINT ELSE` output, because ccx then crashes (observed, tested).
The benchmark therefore uses full reruns only.

## Test status

`python -m pytest -q`: **167 passed** (156 without the solver, 11 integration tests
with the real `ccx` 2.21), on 2026-12-06 in this environment.

## Repository layout

```
src/convergelab/
  model.py            data model (RunLog, FailureSignature, VerificationResult, AttemptOutcome)
  actions.py          action catalogue: numerical vs physics-altering (manual only)
  budget.py           per-case budget and stop rules
  orchestrator.py     recovery loop shared by live execution and offline replay
  adapters/           contract (base.py), calculix/, log_import.py, template.py
  diagnostics/        features (registry + computation), classification
  verification/       verification states and benchmark checks
  policies/           A fixed, B rules, C history kNN, D learned ranking
  predict/            deck and log features, datasets, training, JSON scorer, pre-flight
                      rules, freeze manifest, held-out evidence, service layer
  models/             the shipped 2.1 models (JSON) and FROZEN.json
  app/                local web app (server.py, jobs.py, static/)
  benchmarks/         deck generator, analytic references, stage-1 checks
  experiments/        case sets (experiments 1-4), runner, references, evaluation, report, live check
  database/           SQLite schema and store
  cli/, dashboard/    command line, static HTML dashboard
  data/               frozen tolerances, default budget, held-out summary
tests/                unit + integration tests, real CalculiX fixtures (PROVENANCE.md)
docs/                 adapter guide, configuration, schema, features, verification,
                      policies, protocol, provenance, research note, French report;
                      images/ (README screenshots), demo/ (recorded demo session);
                      index.html + app/ (the project website, served by GitHub Pages)
examples/             import-format example, budget, verification context
datasets/             feature tables built from experiments 1-4 (CSV + manifest)
results/              generated results (JSON, CSV, Markdown, dashboard); results/exp2/, exp3/, exp4/
```

## Documentation

* [Adapter guide and capability matrix](docs/adapter_guide.md)
* [Configuration (budget, tolerances, import format, policy C)](docs/configuration.md)
* [Database schema](docs/database_schema.md)
* [Failure-signature features and categories](docs/features.md)
* [Verification](docs/verification.md)
* [Policies A, B, C](docs/policies.md)
* [Experiment protocol](docs/experiment_protocol.md)
* [Experiment 2 protocol and results](docs/experiment2_protocol.md) (protocol written before the run)
* [Data provenance](docs/data_provenance.md)
* [Research note: prior art and positioning](docs/research_note.md)
* [Dashboard](docs/dashboard.md)
* [Local app](docs/app.md)
* [Model cards](docs/model_cards.md): what each model predicts, its training data, development and held-out results
* [Experiment 3 protocol](docs/experiment3_protocol.md) and [results](results/exp3/holdout_report.md) (held-out test of the 2.0 models; [notes](results/exp3/NOTES.md))
* [Experiment 4 protocol](docs/experiment4_protocol.md) and [results](results/exp4/holdout_report.md) (held-out test of the 2.1 models; [notes](results/exp4/NOTES.md))
* [Rapport court (français)](docs/fr/rapport_court.md) and [explication de 90 secondes](docs/fr/explication_90s.md)

## What would be needed to test it on real industrial runs

1. Which solver and version is used, and which of its diagnostics (status file,
   iteration history, messages) are accessible?
2. What counts as a failed run: solver aborts only, or also time-outs, crashes
   and converged-but-rejected results? How often does each occur?
3. What is the exact loading sequence of the cases that fail?
4. Which logs and checkpoints (restart files) are kept for failed runs?
5. Which numerical settings may be changed during a recovery, and which are frozen
   by the method or by validation?
6. What defines an acceptable recovered solution (checks, tolerances)?
7. What compute budget is acceptable for a recovery, per case and in total?

## Licence

BSD-3-Clause ([LICENSE](LICENSE)). CalculiX is GPL v2 and is used as an external
executable only; see [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md).
