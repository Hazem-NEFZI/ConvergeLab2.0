# Experiment protocol (benchmark comparison of recovery policies)

This is experiment 1, the primary benchmark. A second experiment, designed after
this one could not discriminate between the policies, is described and reported
separately in `experiment2_protocol.md`.

Hypothesis under test (a hypothesis, not a result): *ranking recovery
strategies by failure signature increases the number of acceptable (verified)
completed solutions within a fixed compute budget, compared with a fixed retry
sequence.*

## Cases

`experiments/cases.py`: 16 base models (groups) = 8 block groups (2 aspect
ratios x 2 meshes x node-to-surface / face-to-face contact) + 8 ring groups
(2 wall thicknesses x with/without stiff band x 2 contact formulations). Each
group gets a seeded random sample of a factorial variant grid (friction,
compression level, as-submitted initial increment): 12 variants per block group,
9 per ring group, **168 cases**. The failure rate is whatever CalculiX produces
on this grid; it was not tuned towards any ratio.

## Execution (`experiments/runner.py`)

1. Baseline: every case as submitted (limit 300 s).
2. Action matrix: for every case whose baseline is not a verified solution,
   **every supported numerical action** is executed once, each from the same
   initial state (the as-submitted deck), each in its own immutable run
   directory (limit 300 s).
3. References: two refined runs per case with at least one converged attempt.
4. Verification of every converged attempt with the frozen tolerances.

Runs are single-threaded (`OMP_NUM_THREADS=1`), 4 in parallel; cost = CPU time
of the solver process (from `wait4` rusage) + verification post-processing time.

## Policy evaluation (`experiments/evaluate.py`)

* Recovery cases = baseline did not converge, or converged to a result that
  verification rejected. A baseline that converged with verification
  *incomplete* (no reliable reference) is reported separately: no numerical
  action can complete its verification, so it goes to engineer review and is not
  counted as a recovery case. All policies see the same cases, the
  same budget (`data/budget_default.yaml`) and the same stored outcomes; the
  orchestrator (`run_recovery`) is the same code used for live recovery.
* An attempt whose stored cost exceeds the per-attempt limit or the remaining
  budget is treated as killed at that limit (no solution, cost = limit).
* Grouped 4-fold cross-validation over base models (each fold: 2 block and 2
  ring groups, seeded). In each fold, policy C's hyper-parameters (k in {5, 9},
  beta in {0, 0.5, 1}) are chosen by an inner grouped 3-fold CV on the training
  groups only (criterion: verified recoveries, then lower cost), C is fitted on
  the training groups, frozen (hash recorded) and then run on the test groups.
  Assertions check that no group and no case is shared between training and
  test and that the frozen hash is unchanged after the test run. A and B have no
  trainable parameters and are run on the same test cases.
* Features come only from the baseline run's logs (the information available
  when the first decision is made); later decisions add only the identity of
  actions already tried and failed.
* Context comparators: random action order (20 seeds) and an **oracle** that
  knows every outcome (cheapest verified action) -- an upper bound, not a
  policy.
* Metrics: verified recoveries; converged-but-rejected attempts; converged with
  verification incomplete; total and mean CPU cost; cost per verified recovery;
  time (CPU) to the first verified solution; attempts; wasted attempts;
  abstentions; manual-review flags; stop reasons; breakdown by family and by
  baseline failure category.
* Ablations: A vs B, B vs C, C without contact features, C without residual
  features, C abstaining to manual review, budget sweep (15-600 CPU-s per case),
  attempt sweep (1-7 attempts).
* Uncertainty: 95 % percentile intervals from a cluster bootstrap over base
  models (2000 resamples); paired differences vs A on the same cases.

## Live check (`experiments/live_check.py`)

The comparison replays stored outcomes. To check the replay against the real
loop, policy B is run live (fresh CalculiX runs, same budget, same tolerances)
on a seeded random sample of 8 recovery cases plus every recovery case that the
replay of B recovers with a verified solution (declared second stratum, because
a random sample of a set with few recoverable cases may contain none). Action
sequences and final states are compared; CPU costs are expected to differ
(timing noise).

## Disclosures

* The rule thresholds (policy B) and the action catalogue were designed after
  looking at 6 calibration runs and a 4-case smoke run. The 4 smoke cases are
  also part of the 168 benchmark cases (one of them is a recovery case).
* The verification checks were corrected during the smoke run (energy from the
  displacement field; NaN detection) **before** the full matrix was evaluated;
  the tolerance values themselves were not changed.
* The recovery-case definition above (excluding converged baselines whose
  verification is incomplete) was fixed before the first policy comparison on
  the full benchmark was run; it was not changed after seeing results.
* The CalculiX restart guard (`restart_blockers`) was added after the benchmark,
  when the restart integration test failed; the benchmark uses full reruns only
  and is unaffected.
* The benchmark run was interrupted once by a restart of the execution
  environment after 192 of 451 matrix runs; the idempotent runner resumed.
  Four run directories that were being written at the interruption were
  renamed `*.incomplete-<time>` (kept) and the runs repeated.
