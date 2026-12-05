# Experiment 3 protocol: held-out test of the 2.0 predictive models

Status: **written and committed before any experiment-3 run, before any 2.0 model was
trained, and before any 2.0 model was selected.** Later edits to this file are listed at
the end with their reason.

## 1. Purpose

ConvergeLab 2.0 adds trained models that make predictions from data a user has before or
during a run. Experiments 1 and 2 are the training data. Their cases come from 16 base
models (groups). A cross-validation estimate on those 16 groups is optimistic when the
models are used on other models, so experiment 3 is a new, separate test set. It is never
used for training, feature design, model selection or threshold selection.

The question is simple: on base models the models have never seen, do the predictions beat
simple baselines, and does the learned policy D recover more failed runs, or the same number
for less compute, than policies A, B and C?

## 2. Test cases (fixed in code: `src/convergelab/experiments/cases3.py`)

* **10 new groups** (6 block, 4 ring). Every group differs from all training groups in
  geometry or mesh. Most also differ in material constants (three generic compressible
  Neo-Hooke parameter sets, `M1` = training values) and in contact penalty (20, 50 or
  150 MPa/mm; training: 50). No experiment-3 physics hash occurs in experiments 1 or 2.
* **Physics per group:** 4 (friction, compression) pairs, a seeded sample (seed 20261205)
  of friction {0, 0.3, 0.5} x compression {0.35, 0.5, 0.65} (block) or {0.4, 0.5, 0.6}
  (ring).
* **As-submitted numerical settings:** 3 per physics, seeded sample from 9 settings. Six
  occur in the training data (`initial_full`, `initial_0.2`, `min_inc_large`,
  `inc_count_tight`, `tight_controls`, `direct_coarse`). Three never occur there
  (`direct_fine`: `*STATIC,DIRECT` with 20 fixed increments; `max_inc_cap`: initial and
  maximum 0.1, `INC=30`; `min_inc_mid`: initial 0.5, minimum 0.02).
* **Total:** 120 cases, 40 physics, 10 groups. All cases are kept. None is removed after
  its outcome is known.

The material values are illustrative. They are not data for any real compound.

## 3. Execution

Same pipeline, solver, limits and tolerances as experiments 1 and 2:

```bash
convergelab benchmark --case-set exp3 --work work/exp3 --workers 4
```

* Baseline (as submitted), then every applicable numerical action from the same initial
  state for every case that needs recovery. Two refined reference runs per physics, shared
  by cases with the same physics hash. Verification uses `data/tolerances.yaml`
  (unchanged).
* Runner exceptions are recorded in `runner_errors.json`. A run that fails because of the
  environment (not the solver) may be re-run once, and that re-run is reported.
* While experiment 3 runs and until the models are frozen (section 5), only progress
  counts are read. No outcome, verification state or signature is read.

## 4. What is predicted (definitions fixed now)

| Model | Input (available when the prediction is made) | Label |
|---|---|---|
| `preflight_risk` | the input deck only (generic CalculiX deck features, section 6) | the as-submitted run does **not** converge (includes time-outs and solver errors) |
| `early_warning` | the `.sta`/`.cvg` logs up to a checkpoint of *k* cumulative Newton iterations, *k* in {8, 16, 32, 64, 128, 256, 512}, for runs still running at that checkpoint | that run ends without convergence |
| `action_success` | failure signature of the as-submitted run + deck features + the action | that action's run passes verification within the per-attempt limit (120 CPU-s, `data/budget_default.yaml`) |
| `recoverability` | failure signature + deck features | at least one applicable numerical action passes verification within the limit |

`early_warning` uses as-submitted runs and recovery-action runs (reference runs are not
used). Each run's checkpoints are weighted 1/(number of its checkpoints), so every run
counts once. Recovery cases are defined as in 1.0 (`needs_recovery`: no convergence, or a
converged result rejected by verification).

## 5. Training, selection and freeze (experiments 1 + 2 only)

* **Candidates:** L2 logistic regression on standardized features (C in {0.03, 0.3, 3})
  and gradient-boosted trees (scikit-learn `GradientBoostingClassifier`, depth {2, 3},
  {150, 400} trees, learning rate 0.05, subsample 0.8, min. 5 samples per leaf, fixed
  random state). Missing values are filled with the training median, plus a missing flag
  for every feature that has missing training values.
* **Selection:** grouped 4-fold cross-validation over base-model groups (no group in two
  folds). Criterion: out-of-fold log loss. The selected configuration is refitted on all
  training data. A two-parameter Platt calibration is fitted on its out-of-fold scores.
* **Policy D** (section 7) chooses its two parameters by inner grouped cross-validation on
  the training groups. Inside each inner fold, its action model is refitted without the
  validation groups.
* **Early-warning threshold:** the smallest threshold for which, on out-of-fold training
  predictions, at most 5 % of converging runs would have been flagged at any checkpoint.
  The cut-back baseline threshold is chosen by the same rule.
* **Freeze:** model files (JSON), feature code and policy-D code are hashed into
  `src/convergelab/models/FROZEN.json` and committed **before** the experiment-3 outcomes
  are read. The evaluation refuses to run if a hash differs.

## 6. Deck features (generic, no benchmark metadata)

The features come only from keyword cards that any CalculiX deck can contain:

* increment settings: initial, minimum and maximum increment as fractions of the step
  period, `INC`, `DIRECT`, increment capacity, `*CONTROLS` values;
* model size and element types;
* material stiffness range and compressibility;
* contact pairs, contact type, normal penalty relative to the softest material, friction
  coefficient and stick slope;
* prescribed displacement relative to the model extent;
* `NLGEOM`.

The benchmark decks contain a comment line with their generating specification. It is
**never** read: comment lines are ignored.

## 7. Policy D (learned ranking)

For a recovery case, D scores every runnable action with `action_success` and ranks the
actions by p / c^beta. Here c is the action's median CPU cost in the training recovery
cases; it is used only to compare actions with each other. D stops and hands the case to
the engineer when every remaining action has p below p_stop. It uses the same guard, budget
and ledger as A, B and C. Grid: beta in {0, 1}, p_stop in {0, 0.03, 0.1}. Inner-CV
objective: most verified recoveries, then least CPU cost.

## 8. Baselines and comparisons on experiment 3

| Model | Baselines |
|---|---|
| `preflight_risk` | training prevalence; `settings_only` (logistic regression on the increment settings alone, selected the same way); pre-flight rule count (number of rule warnings and errors) |
| `early_warning` | training prevalence; cut-back rule (cut-backs so far >= n) |
| `action_success` | per-action training success rate |
| `recoverability` | training prevalence; recoverable rate per failure category in training |
| policy D | policies A, B and C (C refitted on experiments 1 + 2 with its 1.0 selection procedure), random order (mean of 20 seeds), oracle bound |

**Metrics.** For the models: Brier score (primary), AUC, log loss, calibration (reliability
table with 5 bins, expected calibration error). For early warning at the frozen threshold:
fraction of non-converging runs flagged before their end, fraction of their Newton
iterations that would have been saved, and fraction of converging runs flagged (false
alarms). For the policies: verified recoveries, total CPU cost, cost per verified recovery.

**Uncertainty and claims.** Cluster bootstrap over the 10 experiment-3 groups (2,000
resamples), with paired differences against each baseline. A model is called better than a
baseline only if the 95 % interval of the paired difference excludes zero. Otherwise the
result is reported as "no difference shown". If a metric is undefined (for example, AUC
when experiment 3 has only one class), it is reported as undefined. It is not replaced.

## 9. What a positive result would and would not mean

A positive result means the models generalize to new base models *of these two benchmark
families* in CalculiX 2.21. It does not show that they work on other geometries, other
element formulations, other solvers or industrial models. For those, the models must be
retrained or validated on the user's own runs (`convergelab train`). The prediction outputs
are model scores that were calibrated on the training data. They are labelled as such and
are never called guarantees.

## Later edits

* After the evaluation: execution notes (3 workers instead of 4; one interruption by a
  machine restart during the reference stage, resumed by the idempotent runner) and a
  post-hoc diagnosis of the two failed models are in `results/exp3/NOTES.md`. The design
  above was not changed.
