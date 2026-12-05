# Experiment 4 protocol: held-out test of the 2.1 models

Status: **written and committed before any experiment-4 run, before the 2.1 models were
trained, and before any 2.1 model was selected.** Later edits to this file are listed at
the end with their reason.

## 1. Why a fourth experiment

Experiment 3 tested the frozen 2.0 models on ten new groups
([results/exp3](../results/exp3/holdout_report.md)). The two tree models (pre-flight risk,
early warning) beat every baseline. The two logistic models (action success,
recoverability) did not. After the evaluation, the cause was found: a deck input that was
constant in the training data kept a standardization scale of 1e-13 because of
floating-point noise, and new decks drove it to about 1e12 standard deviations
([results/exp3/NOTES.md](../results/exp3/NOTES.md)).

Experiment 3 cannot test a fix found by looking at its results. Experiment 4 is a new,
separate test set for the 2.1 models: the fixed training code, trained on experiments 1,
2 and 3.

The questions are the same as in experiment 3: on base models the models have never
seen, do the predictions beat simple baselines, and does policy D recover more failed
runs, or the same number for less compute, than policies A, B and C?

## 2. Test cases (fixed in code: `src/convergelab/experiments/cases4.py`)

* **10 new groups** (6 block, 4 ring). No geometry-and-mesh combination of experiment 4
  occurs in experiments 1 to 3, and no experiment-4 physics hash does (checked by
  `tests/test_experiment4.py`).
* **Materials:** two new generic compressible Neo-Hooke parameter sets (`M4`: C10 = 0.32
  MPa, D1 = 0.035 1/MPa; `M5`: C10 = 0.55 MPa, D1 = 0.018 1/MPa) and the three sets of
  experiment 3. **Contact penalty:** 30, 80 or 100 MPa/mm (never used before) in eight
  groups, 50 or 150 in two.
* **Physics per group:** 4 (friction, compression) pairs, a seeded sample (seed 20261206)
  of friction {0, 0.25, 0.45} x compression {0.35, 0.5, 0.65} (block) or {0.4, 0.5, 0.6}
  (ring). The friction values 0.25 and 0.45 occur in no earlier experiment.
* **As-submitted numerical settings:** 3 per physics, seeded sample of the nine settings
  of experiment 3.
* **Total:** 120 cases, 40 physics, 10 groups. All cases are kept. None is removed after
  its outcome is known.

The material values are illustrative. They are not data for any real compound.

## 3. Execution

Same pipeline, solver, limits and tolerances as experiments 1 to 3:

```bash
convergelab benchmark --case-set exp4 --work work/exp4 --workers 3
```

Runner exceptions are recorded in `runner_errors.json`. A run that fails because of the
environment (not the solver) may be re-run once, and that re-run is reported. Until the
2.1 models are frozen (section 5), only progress counts are read: no outcome,
verification state or signature.

## 4. What is predicted

Unchanged from the experiment-3 protocol, section 4 (same four models, same inputs, same
labels, same weighting of the early-warning checkpoints).

## 5. Training, selection and freeze of the 2.1 models

* **Training data:** experiments 1, 2 and 3 (26 groups).
* **Candidates, selection, calibration, policy D grid and objective, early-warning
  threshold rule:** unchanged from the experiment-3 protocol, section 5. The grouped
  4-fold cross-validation now runs over 26 groups.
* **Two changes to the training code, both fixed now:**
  1. In the logistic models, an input whose values in the training fold span less than
     1e-9 x max(1, |median|) gets a coefficient of exactly 0 (it carries no information
     about the label in that fold).
  2. In the logistic models, every standardized input is clipped to [-5, 5], in training
     and in scoring. The clip is stored in the model file (`clip_z`), so models without it
     (the 2.0 models) score exactly as before.
  The tree models are unchanged.
* **Freeze:** model files and scoring code are hashed into
  `src/convergelab/models/FROZEN.json` and committed and pushed **before** the
  experiment-4 outcomes are read. The evaluation refuses to run if a hash differs.

## 6. Baselines, metrics and claims

Unchanged from the experiment-3 protocol, section 8: the same baselines (refitted the
same way on experiments 1 to 3), metrics, operating points, cluster bootstrap over the
10 experiment-4 groups (2,000 resamples) and claim rule (better only when the 95 %
interval of the paired difference excludes zero; otherwise "no difference shown").

**Secondary, descriptive only:** the frozen 2.0 models are also scored on experiment 4
(point estimates in the same tables), to show what the fix and the extra training data
changed. No claim is made from this comparison.

## 7. What a positive result would and would not mean

As in the experiment-3 protocol, section 9: a positive result means the models generalize
to new base models of these two benchmark families in CalculiX 2.21. It says nothing about
other geometries, element formulations, solvers or industrial models. Scores are model
scores calibrated on the training data, never guarantees.

## Later edits

(none)
