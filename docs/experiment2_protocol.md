# Experiment 2 protocol (written before any experiment-2 run)

Written 2026-12-04T22:20Z, before any experiment-2 case was generated or
executed. Only the syntax of the five as-submitted settings was checked, by
running each once on a small stage-1 block (4x2 mesh, 10 % compression) that is
not part of experiment 2. All five converged there.

## Why a second experiment

Experiment 1 (`experiment_protocol.md`, results in `results/`) could not
discriminate between the policies. Only 5 of 78 recovery cases were recoverable
by any numerical action, and the first action of the fixed sequence recovered
all 5. Its as-submitted decks differed only in the initial increment, and
most failures were frictional-contact failures that no numerical action
repaired.

Experiment 2 tests the same hypothesis where it can be tested: failures caused
by the **numerical settings a user submitted**, on models for which a verified
answer is computable. Because it was designed after seeing experiment 1, it is
reported **separately** and labelled as a second, post-hoc-motivated
experiment. Experiment 1 remains the primary, unchanged result.

## Hypothesis (unchanged)

Ranking recovery actions by failure signature increases the number of verified
recoveries within a fixed budget, compared with the fixed sequence.

## Cases (`experiments/cases2.py`)

* **Physics**: the 61 distinct physical models (physics hash) of experiment 1
  that have a reliable reference solution (52 rings, 9 blocks; 12 base-model
  groups). The selection uses only the refined reference runs, never a policy
  or action outcome. Frozen in `src/convergelab/data/exp2_physics.json`
  (SHA-256 prefix `d56ad74d28caa2bf`).
* **As-submitted numerical settings**, all five for every model (305 cases):

| name | as submitted | CalculiX default it departs from |
|---|---|---|
| `default` | initial increment = whole step | - |
| `min_inc_large` | initial 0.25, minimum 0.05 | minimum 1e-5 of the step |
| `inc_count_tight` | initial 0.05, maximum 0.05, `INC=20` | `INC=100` |
| `tight_controls` | initial 0.1, `*CONTROLS,PARAMETERS=TIME INCREMENTATION` `4,8,9,10,10,4,12,3,6,3` (at most 10 Newton iterations, 3 cutbacks) | 16 iterations, 5 cutbacks (manual) |
| `direct_coarse` | `*STATIC,DIRECT`, 10 fixed increments of 0.1 | automatic incrementation |

  These settings are not tuned. They are plausible user choices, each one
  departing from a CalculiX default in one direction.
* Groups: the base-model group of each physics is kept; all five settings of a
  model are in the same group, hence in the same data split.

## Execution

Same runner and verification as experiment 1 (`--case-set exp2`). Two refined
reference runs are made **per physics** and shared by its five cases: the
reference decks override every numerical setting. Tolerances are unchanged
(`tolerances.yaml`, hash `f6af99d2f0e86274`). Every supported action is run
from the as-submitted deck of every recovery case (limit 300 s).

## Policies: frozen

No policy, action, feature, rule threshold, budget or tolerance is changed for
experiment 2. Code fingerprint (`evaluate.code_fingerprint`, recorded again in
the results): **combined `b58f98636c1b30a0`**.

| file | SHA-256 prefix |
|---|---|
| policies/base.py | 99d5c670a1f62d53 |
| policies/fixed.py | 936c2c172c44a797 |
| policies/rules.py | eee36eaf88fc23e0 |
| policies/history.py | e0d88272d39c1bf6 |
| orchestrator.py | d224e2630cb2052f |
| budget.py | d79a85529912fd56 |
| actions.py | ee087ec10c108270 |
| adapters/calculix/actions.py | 7cf38c297d962ada |
| diagnostics/features.py | 35d07f98ada4308c |
| diagnostics/classify.py | 516aaf96ac903934 |
| data/budget_default.yaml | 50e5e9f83158dede |
| data/tolerances.yaml | f6af99d2f0e86274 |

Policy C follows the same protocol as experiment 1:
* grouped 4-fold outer cross-validation (each fold: 1 block group and 2 ring
  groups, seed 11);
* hyper-parameters chosen by inner grouped cross-validation on the training
  groups only, from the same grid;
* fitted on the training groups of experiment 2 only, frozen, then tested.

## Endpoints and decision rule (fixed now)

* **Primary**: verified recoveries on the experiment-2 recovery cases under the
  default budget (4 attempts, 300 CPU-s per case, 120 s per attempt), paired
  difference **C - A**, with a 95 % cluster-bootstrap interval over base-model
  groups (2000 resamples).
  * The hypothesis is **supported** if the lower bound of that interval is > 0.
  * It is **contradicted** if the upper bound is < 0.
  * Otherwise it is **not demonstrated**.
* **Secondary**:
  * B - A, with the same rule;
  * total and mean CPU cost, with paired intervals;
  * first-attempt successes;
  * cases whose first converged attempt was rejected by verification;
  * the oracle bound;
  * breakdown by as-submitted setting and by family;
  * budget and attempt sweeps.
* Whatever the outcome, results are reported as measured. With 12 groups the
  intervals will be wide; this is stated in advance.

## Known limitations, stated in advance

* The physics are restricted to models that are solvable with refined
  increments. The experiment says nothing about failures with no numerical
  remedy, which dominated experiment 1.
* The as-submitted settings were chosen knowing which kinds of setting each
  action changes. This is what makes the experiment able to discriminate. It
  also means the experiment measures whether a policy maps signatures of
  setting-induced failures to the right remedy, not how often such failures
  occur in practice.
* Ring-dominated (260 of 305 cases); blocks are node-to-surface only.

---

## Results (added after the run, 2026-12-04; nothing above was edited)

Output: `results/exp2/` (`benchmark_report.md`, `benchmark_results.json`,
`per_case_outcomes.csv`, `live_check.json`, `tolerance_sensitivity.json`,
`dashboard.html`). The code fingerprint in the results is `b58f98636c1b30a0`,
identical to the one recorded above: no policy, action, feature, budget or
tolerance changed.

**Deviation from the text above.** The fold assignment code is the same as in
experiment 1. It uses only the groups that contain recovery cases: 8 of the 12
groups (3 block, 5 ring), not 12. The folds therefore contain 1-3 groups each,
not "1 block and 2 ring groups". Folds are listed in the report.

**Execution.** 305 baselines, 304 action-matrix runs and 122 reference runs.
All 61 references were reliable again, as expected for a deterministic solver
with unchanged reference decks.

**Baselines.** 44 did not converge and 4 converged but were rejected, giving 48
recovery cases:

| as-submitted setting | recovery cases |
|---|---|
| `min_inc_large` | 18 |
| `direct_coarse` | 15 |
| `inc_count_tight` | 9 |
| `default` | 4 |
| `tight_controls` | 2 |

`tight_controls` rarely caused a failure; it was not changed.

**Action matrix.** 43 of 48 cases are recoverable with a verified solution.
`inc_conservative`, the first action of the fixed sequence, recovers all 43;
three other actions (`inc_conservative_patience`, `inc_very_conservative`,
`fixed_increments`) also recover all 43. The 5 unrecoverable cases are the five
settings of a single model: a coarse frictional block, mu = 0.6, 30 %
compression. Its own refined reference violates the element-validity floor
(min det F = 0.153 < 0.2), so no numerical action can produce an acceptable
result. This is a mesh/model issue for the engineer.

| policy | verified | total CPU-s | first-attempt successes |
|---|---|---|---|
| A fixed sequence | 43 / 48 | 140 | 43 |
| B evidence rules | 43 / 48 | 175 | 42 |
| C history ranking | 43 / 48 | 140 | 43 |
| C, abstentions to manual review | 40 / 48 | 111 | 40 |
| random order (mean of 20) | 43 / 48 | 416 | - |
| oracle (bound) | 43 / 48 | 108 | 43 |

**Primary endpoint.** The C - A difference in verified recoveries is 0, with a
95 % interval of [0, 0]. Under the rule fixed above, the hypothesis is **not
demonstrated**. Every recoverable case is recovered by the first action of the
fixed sequence, so ranking cannot add recoveries on this case set.

**Secondary endpoints.**
* B - A: 0 verified recoveries.
* B - A cost: **+0.7 CPU-s per case, 95 % interval [+0.4, +1.0]** (+25 %
  total). B is measurably more expensive. Its rule for "increment below the
  minimum / maximum increments" proposes `inc_very_conservative` first (8 cases),
  which costs about twice as much as `inc_conservative`.
* C - A cost: 0.0 [0.0, 0.0]. C ranked `inc_conservative_patience` first in 6
  cases at the same cost, and abstained 18 times (15 "history thin", 3 "out of
  distribution").
* The oracle bound shows that at most 23 % of A's compute could be saved by a
  perfect choice of action on this case set.
* In 5 cases, the first converged attempt under A was rejected by verification
  (all in the unrecoverable model).

**Robustness.**
* Live check: policy B run live with real CalculiX runs agrees with the replay
  in 43/43 cases (all verified recoveries); CPU cost differs by a median of 5 %
  and at most 17 %.
* Tolerance sensitivity (re-verification of the stored runs, factors 0.5 / 1 /
  2; factor 1 reproduces the reported numbers): verified recoveries for
  A / B / C / oracle are 43 / 42 / 43 / 43 at 0.5x and 41 / 41 / 41 / 41 at 2x.

**Later edit, after all runs (2026-12-05).** Before publication, the wording of
the comment on line 4 of `data/tolerances.yaml` was changed. No tolerance value
changed (the parsed file is identical). Its SHA-256 prefix is now
`2897a318237544eb` and the combined code fingerprint `8834f4c1b409a21e`. The
hashes stored in the results (`f6af99d2f0e86274`, `b58f98636c1b30a0`) are those
of the files used for the runs.
