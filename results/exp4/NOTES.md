# Experiment 4: execution notes and reading of the results

`holdout_report.md`, `holdout_results.json` and `holdout_per_case.csv` are written by
`convergelab holdout` and are published unedited. The folder `secondary_models_2_0/` holds
the secondary, descriptive comparison of the protocol (section 6), also unedited. This file
adds what the generated reports cannot know.

## Execution notes (no change to the design)

* The protocol and the held-out case set were committed at 21:02:55 UTC (commit
  `f12c39f`). The benchmark started at 21:03:00 with 3 worker processes, as written in
  the protocol.
* The 2.1 models were trained from 21:04:19 to 21:05:16 on the experiment 1, 2 and 3
  datasets only, while the experiment-4 runs were executing; training reads no file of
  experiment 4. Before the freeze, the evaluation code was run once on experiment-3 data
  to check that it works with the 2.1 files (experiment 3 is training data of the 2.1
  models, so those numbers are not a test and are not published). The freeze manifest was
  written at 21:08:30, committed at 21:09:05 (commit `12f90c7`) and pushed. While the
  benchmark ran, only progress counts were read.
* After the first verification the runner ran a second matrix pass of 21 runs. This is the
  pipeline's normal behaviour, unchanged since experiment 1: an as-submitted run that
  converged but failed verification needs a recovery matrix, and that is known only after
  verification. No runner, benchmark, adapter or verification code changed after the
  protocol commit.
* The runner recorded no exception (no `runner_errors.json`); no run was repeated.
* The freeze check before the evaluation reported the models and the scoring code
  **identical** to `FROZEN.json`.
* Checks made after the evaluation:
  * the current code, given the 2.0 model files, reproduces all 581 numbers of the
    published experiment-3 results exactly (largest difference 0.0), so the change of the
    scoring arithmetic for clipped models left the 2.0 models untouched;
  * `convergelab train` on the experiment 1-3 datasets reproduces the 13 shipped model and
    policy files byte for byte; only the training time in `training_report.json` differs.

## Results in plain words

On the ten new base models (54 of 120 as-submitted runs failed; 6 of the 57 recovery cases
could be recovered by any numerical action):

* **Pre-flight risk: better than every baseline.** AUC 0.930, Brier 0.111 against 0.263 to
  0.272, intervals excluding zero. Well calibrated (ECE 0.067). 24 of 120 decks had inputs
  outside the training range.
* **Early warning: better than every baseline.** AUC 0.898, Brier 0.111 against 0.197 to
  0.199. At the frozen threshold it flagged 68 % of the failing runs before they ended
  (252 of 371) against 29 % for the cut-back rule, and would have saved 60 % of their
  Newton iterations against 9 %. False alarms: 3 of 103 converging runs (2.9 %), within the
  5 % the threshold was set for (on experiment 3, the 2.0 model gave 9.2 %).
* **Action success: better than its baseline.** AUC 0.967, Brier 0.041 against 0.082,
  interval excluding zero. The evidence is thin: 26 successful actions out of 367, in 7
  groups, and 86 of the 367 rows had inputs outside the training range.
* **Recoverability: not shown better, and not usable as a probability.** It ranks the
  cases better than its baselines (AUC 0.732 against 0.529 and 0.500; intervals of the AUC
  difference exclude zero), but it is badly calibrated (ECE 0.200) and its Brier score is
  worse than both baselines on the point estimate (0.165 against 0.124 and 0.125; the
  intervals include zero). With 6 recoverable cases out of 57, this test cannot say much
  either way.
* **Policies.** All policies recovered the same 6 of 57 cases, which is also the oracle's
  maximum: no ranking could recover more. Policy D used the least CPU time: 851 CPU-s
  against 1,051 for policy B (difference −199 CPU-s, 95 % interval −386 to −35) and 1,207
  for policy A (−356, interval −843 to −47). Against policy C the difference (−317) has an
  interval that includes zero. On experiment 3 the 2.0 policy D was the most expensive;
  here the 2.1 policy D is the cheapest at equal recoveries. The saving rests on the 6
  recoverable cases and on the order in which the policies try changes that fail.

## What changed from 2.0, descriptively (no claim)

The protocol scores the frozen 2.0 models on the same data. The 2.0 logistic models fail
again in the way diagnosed after experiment 3: action success Brier 0.335 (log loss 11.5)
and recoverability Brier 0.531, against 0.041 and 0.165 for 2.1. The 2.0 pre-flight model
(Brier 0.184, AUC 0.815) and early-warning model (Brier 0.160, AUC 0.877; 5.8 % false
alarms) are also weaker than their 2.1 versions. The 2.0 policy D used 1,455 CPU-s, the
2.1 policy D 851. Two things changed at once (the logistic fix and the experiment-3 data
added to training), so these differences cannot be attributed to either one.

## What this does and does not show

It shows that three of the four 2.1 models generalize to new base models of the two
benchmark families (blocks and rings in compression with contact, CalculiX 2.21), and that
the recoverability model does not give usable probabilities. It says nothing about other
geometries, element formulations, solvers or industrial models.
