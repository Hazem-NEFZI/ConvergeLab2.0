# Model cards (ConvergeLab 2.1)

ConvergeLab 2.1 ships four predictive models and eight baselines in
`src/convergelab/models/`. Every model is a JSON file: data, not code. A pure-Python
scorer (`convergelab.predict.models`) evaluates it. scikit-learn is needed only to train.
`FROZEN.json` records the SHA-256 of every model file and of every source file that
turns inputs into scores. The 2.1 models were frozen, committed and pushed before any
experiment-4 outcome was read. The held-out evaluation refuses to run when a hash
differs.

Read every score as **a model score calibrated on the training runs**. It is not a
guarantee. Every score comes with:

* the inputs that pushed it up or down (log-odds contributions: path attribution for the
  tree models, coefficient times the standardized value for the logistic models);
* every input outside the range seen in training;
* the inputs that were missing and were filled with the training median;
* the result of the held-out test of that exact model file (*better than every
  baseline*, *not shown better*, *worse* or *pending*), in the app and in
  `convergelab models`.

## Held-out results

| Version | Trained on | Held-out test | Pre-flight risk | Early warning | Action success | Recoverability |
|---|---|---|---|---|---|---|
| 2.0 | experiments 1-2 | [experiment 3](../results/exp3/holdout_report.md) | better than every baseline | better than every baseline | not shown better (point estimate worse) | not shown better (point estimate worse) |
| 2.1 | experiments 1-3 | [experiment 4](../results/exp4/holdout_report.md) | better than every baseline | better than every baseline | better than every baseline | not shown better (point estimate worse) |

"Better" means that the 95 % interval of the paired Brier-score difference (cluster
bootstrap over the 10 held-out base models) excludes zero against every baseline. The
held-out base models share no geometry, mesh or physics with the training data.

On experiment 4 ([notes](../results/exp4/NOTES.md)), three of the four 2.1 models beat
every baseline: pre-flight risk (AUC 0.930, Brier 0.111 against 0.263 to 0.272), early
warning (AUC 0.898, Brier 0.111 against 0.197 to 0.199) and action success (AUC 0.967, Brier
0.041 against 0.082; only 26 successful changes in 7 groups). The recoverability model did
not: it ranks cases better than its baselines (AUC 0.732), but it is badly calibrated (ECE
0.200) and its Brier score is worse on the point estimate (0.165 against 0.124). Do not read
its score as a probability.

### What changed between 2.0 and 2.1, and why

Experiment 3 showed that the two 2.0 logistic models (action success, recoverability)
did not transfer. After that evaluation the cause was found
([results/exp3/NOTES.md](../results/exp3/NOTES.md)). One deck input
(`d_log10_stiffness_contrast`) was constant in the 2.0 training data. Because of
floating-point noise its standardization scale was about 1e-13 instead of zero, and new
decks pushed it to millions of standard deviations. That single term decided 131 of the
135 confident false positives of the action model.

Experiment 3 cannot test a fix found by looking at its results. So the fix was written
into the [experiment-4 protocol](experiment4_protocol.md) before training, and tested on
new data:

1. In a logistic model, an input whose training values span less than
   1e-9 × max(1, |median|) gets a coefficient of exactly 0.
2. Standardized inputs are clipped to [-5, 5], in training and in scoring. The clip is
   stored in the model file (`clip_z`). Model files without it (the 2.0 models) are
   scored with the earlier arithmetic, so the 2.0 results can still be reproduced.

The 2.1 models were also trained on more data: experiment 3 was added to the training
set.

## Common facts

| | |
|---|---|
| Training data | experiments 1, 2 and 3 (`datasets/exp1`, `datasets/exp2`, `datasets/exp3`): synthetic contact-compression benchmarks (2D-extruded blocks and rings, one layer of C3D8I elements, a rigid-like platen, penalty contact, compressible Neo-Hooke and linear-elastic materials) run with CalculiX 2.21 |
| Groups | 26 base models (14 block, 12 ring); 23 of them have recovery cases, for the recovery models |
| Candidates | L2 logistic regression (C = 0.03, 0.3, 3) on standardized, clipped inputs; gradient-boosted trees (depth 2 or 3; 150 or 400 trees; learning rate 0.05; subsample 0.8; at least 5 samples per leaf; seed 20261205) |
| Selection | grouped 4-fold cross-validation (no group in two folds); criterion: out-of-fold log loss |
| Calibration | the selected model is refitted on all training rows, then a 2-parameter Platt map is fitted on its out-of-fold scores |
| Export check | the JSON scorer reproduces scikit-learn to better than 1e-9 on every training row |
| Protocol | [experiment4_protocol.md](experiment4_protocol.md), committed before any experiment-4 run and before the 2.1 models were trained |

The development numbers below come from grouped cross-validation on the training
groups. They are **optimistic**, and the held-out test is the reference. The AUC, Brier
and log-loss figures use out-of-fold scores before calibration, so no number below was
fitted on the rows it is measured on.

## `preflight_risk`: risk that the run fails, from the input deck alone

* **Use:** before a run (`convergelab check`, *Check deck* in the app).
* **Input:** 39 features read from the deck's keyword cards only: increment settings,
  `*CONTROLS`, model size and element types, stiffness contrast and compressibility,
  contact type, penalty relative to the softest material, friction and stick slope,
  prescribed displacement relative to the model extent, `NLGEOM`. Comment lines are never
  read. Unit-free.
* **Label:** the as-submitted run does not converge (time-outs and solver errors
  included). 593 runs, 29.8 % positive.
* **Selected:** gradient-boosted trees, depth 3, 150 trees.

| Grouped CV (26 groups) | AUC | Brier | log loss |
|---|---|---|---|
| **preflight_risk** | **0.916** | **0.099** | **0.335** |
| settings only (logistic on the increment settings) | 0.600 | 0.202 | 0.594 |
| number of pre-flight rules fired | 0.515 | 0.210 | 0.612 |
| training failure rate (constant) | 0.455 | 0.211 | 0.612 |

**Limitation: group proxies.** The strongest inputs include the penalty relative to the
softest material and the number of materials. In the training data these also identify
the benchmark family and its mesh. Part of the development accuracy can come from
recognising the family rather than from the numerical settings. The held-out tests use
new penalties, materials and meshes to measure how much of it transfers.

## `early_warning`: risk that a running job fails, from its logs so far

* **Use:** during a run (`convergelab watch`, *Run & recover* in the app), and as a
  replay in every diagnosis.
* **Input:** 18 features of the `.sta`/`.cvg` logs up to a checkpoint of *k* cumulative
  Newton iterations (*k* = 8, 16, 32, … 512): step progress, progress rate, cut-backs,
  increment sizes, iterations per increment, residual level and slope. Nothing after the
  checkpoint is used (a test checks this).
* **Label:** the run ends without convergence. 1,782 runs (as-submitted and recovery
  runs), 8,266 checkpoints. Every run is weighted 1/(its number of checkpoints), so each
  run counts once. 61.2 % positive (weighted).
* **Selected:** gradient-boosted trees, depth 3, 400 trees.

| Grouped CV (26 groups) | AUC | Brier | log loss |
|---|---|---|---|
| **early_warning** | **0.845** | **0.158** | **0.475** |
| cut-backs so far (logistic) | 0.555 | 0.231 | 0.651 |
| training failure rate (constant) | 0.460 | 0.239 | 0.670 |

**Operating point (frozen):** alarm when the score reaches **0.900**. This is the smallest
threshold for which at most 5 % of converging training runs are flagged at any checkpoint
(out-of-fold). At this threshold it flags **69 %** of the failing training runs (751 of
1,091) before they end and would save **60 %** of their Newton iterations, with **4.3 %**
false alarms (30 of 691 converging runs). The cut-back rule chosen the same way (6 or more
cut-backs) flags 30 % and saves 13 %, with 3.0 % false alarms.

**Limitation:** beyond 512 iterations the app still shows a score, marked "beyond the
training checkpoints". Treat it as an extrapolation. The watcher is advisory. It stops a
solver only when you ask it to (`--stop-above` with `--pid`, or *Stop* in the app).

## `action_success`: will this numerical change give a verified result?

* **Use:** for a failed run (`convergelab diagnose`, *Diagnose run*); the ranking input of
  policy D.
* **Input:** the failure signature of the as-submitted run (`s_*`), the deck features
  (`d_*`) and the action (one-hot `a_*`). 73 inputs.
* **Label:** the action's run passes verification within the per-attempt limit (120
  CPU-s). 1,224 action runs from 190 recovery cases, 17.7 % positive.
* **Selected:** gradient-boosted trees, depth 2, 150 trees (2.0: logistic regression).

| Grouped CV (23 groups) | AUC | Brier | log loss |
|---|---|---|---|
| **action_success** | **0.922** | **0.074** | **0.248** |
| success rate of each action in training | 0.682 | 0.131 | 0.402 |

**Limitation: the incrementation changes are barely separated.** In all 190 training
recovery cases, `inc_conservative`, `inc_very_conservative` and
`inc_conservative_patience` either all succeeded or all failed. `fixed_increments`
differed from them in 3 cases, all from one base model. The model can therefore hardly
tell these changes apart. Policy D then orders them by their typical cost, and the app
says so whenever scores are tied.

## `recoverability`: can any numerical change recover this run?

* **Use:** for a failed run (*Chance of recovery* in the app).
* **Input:** failure signature and deck features (66 inputs). 20 of them were constant
  in the training data and have a coefficient of exactly 0 (fix 1 above).
* **Label:** at least one applicable numerical action passes verification within the
  limit. 190 recovery cases, 27.9 % positive.
* **Selected:** logistic regression, C = 0.3, inputs clipped to [-5, 5].

| Grouped CV (23 groups) | AUC | Brier | log loss |
|---|---|---|---|
| **recoverability** | **0.913** | **0.107** | **0.344** |
| training recovery rate (constant) | 0.440 | 0.203 | 0.596 |
| recovery rate per failure category | 0.458 | 0.231 | 0.669 |

**Limitations:** only 190 cases. Its strongest inputs include the same group proxies as
the pre-flight model (penalty, friction). **Held-out result (experiment 4): not shown better
than its baselines, and badly calibrated** (see above). Its ranking carried some
information (AUC 0.732 against 0.529 for the best baseline), its probabilities did not. The
test had only 6 recoverable cases out of 57.

## Policy D: learned ranking of the numerical changes

Policy D scores every runnable action with `action_success` and runs them in order of
p / c^β, where c is the action's median CPU cost in the training recovery cases. It stops
and hands the case to the engineer when every remaining score is below p_stop. It uses
the same action guard, budget and ledger as policies A, B and C, so it can never change
friction, materials, loads, contact definitions, tolerances, stabilization or the
analysis type.

β and p_stop were chosen by inner grouped cross-validation (the action model was refitted
without the validation groups each time). Objective: most verified recoveries, then least
CPU cost.

| β | p_stop | verified (inner CV, 190 cases) | CPU-s |
|---|---|---|---|
| 0 | 0 | 53 | 2489 |
| 0 | 0.03 | 53 | 2084 |
| 0 | 0.1 | 49 | 895 |
| 1 | 0 | 53 | 2451 |
| **1** | **0.03** | **53** | **2053** |
| 1 | 0.1 | 49 | 894 |

Selected: **β = 1, p_stop = 0.03**. Giving up 4 recoveries (p_stop = 0.1) would cost less
than half as much CPU time. The frozen policy keeps the objective fixed in the protocol.

On experiment 3, the 2.0 policy D recovered as many runs as A, B and C (5 of 64, the
oracle maximum) but used more CPU time than policy B (95 % interval of the difference
+12 to +1,648 CPU-s). On experiment 4, the 2.1 policy D recovered as many runs as A, B
and C (6 of 57, the oracle maximum) and used the least CPU time: 851 CPU-s against 1,051
for policy B (difference −199, 95 % interval −386 to −35). This saving rests on 6
recoverable cases in one experiment. The app still preselects policy B, the rule-based
policy; policy D is one click away and its held-out results are shown next to it.

## Retraining

`convergelab train` (needs `pip install -e ".[train]"`) trains a bundle from dataset
directories. It refuses to overwrite the shipped, frozen models:

```bash
convergelab train --datasets datasets/exp1 datasets/exp2 datasets/exp3 --out my_models
convergelab app --models my_models
```

A dataset is built with `convergelab dataset` from an experiment database written by
`convergelab benchmark`: each case run as submitted, then every applicable numerical
action on each failed case, with verification. The action-success and recoverability
labels need that matrix and that verification. Runs added with `convergelab import` have
neither, so they give no training rows (the command says so). Training on your own model
family therefore needs the same matrix for your own decks and your own acceptance checks.
ConvergeLab has no command for that yet.

Retraining is deterministic: `convergelab train` on the experiment 1-3 datasets
reproduces the 13 shipped model and policy files byte for byte (only the training time in
`training_report.json` differs).

Held-out results are matched to model files by their SHA-256, not by folder. A bundle you
trained on other data therefore shows its held-out status as *pending* in the app and in
`convergelab models`, until you evaluate it (`convergelab holdout`, or *Held-out
evaluation* in the app's Lab).
