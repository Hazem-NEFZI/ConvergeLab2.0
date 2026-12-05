# Experiment 3: execution notes and post-hoc diagnosis

`holdout_report.md`, `holdout_results.json` and `holdout_per_case.csv` are written by
`convergelab holdout` and are published unedited. This file adds what the generated
report cannot know.

## Execution notes (no change to the design)

* The runner used 3 worker processes, not the 4 written in the protocol. Labels and costs
  use CPU time per process, and every attempt has its own process, so this changes wall
  time only.
* A restart of the machine interrupted the run once, during the reference stage (after all
  120 as-submitted runs and all 412 recovery-action runs had finished). The idempotent
  runner was started again with the same arguments. It renamed the three interrupted
  reference run directories (`reference_finer.incomplete-*`; kept, not deleted) and re-ran
  them. No other run was repeated. The runner recorded no exception.
* The freeze check before the evaluation reported the models and the scoring code
  **identical** to `FROZEN.json` (commit `079fd4a`, pushed before the evaluation).

## Results in one paragraph

Two of the four models generalize to the ten new groups and beat every baseline with
intervals that exclude zero: the pre-flight risk model (AUC 0.835, Brier 0.176 against
0.335 to 0.351) and the early-warning model (AUC 0.892, Brier 0.158 against 0.242 to
0.252; at the frozen threshold it flags 66 % of failing runs before they end against
26 % for the cut-back rule). Both are less well calibrated than in training (ECE 0.122
and 0.252), and the early-warning false-alarm rate was 9.2 % (7 of 76 converging runs),
above the 5 % it was set for on the training runs. The two recovery models failed: the
action-success model (AUC 0.419, Brier 0.384) and the recoverability model (Brier 0.382)
are worse than their simple baselines on point estimates; the intervals of the
differences include zero, so the report says "no difference shown", but neither model
can be recommended. Policy D recovered the same 5 of 64 cases as policies A, B and C
(and as the oracle: only 5 cases were recoverable by any action) and used more CPU time;
policy B was cheaper than D with an interval that excludes zero.

## Post-hoc diagnosis of the two failed models (found after the evaluation)

Both failed models are logistic regressions. The deck input `d_log10_stiffness_contrast`
had a single value in the training decks (4.943453293896…). Floating-point noise in the
feature computation made its training standard deviation 9.9e-14 instead of 0, so the
standardization kept it with a scale of 1e-13. On experiment-3 decks with another
stiffness contrast the standardized input becomes about 1e12, and its (tiny) coefficient
adds up to millions to the log-odds, in either direction. This term exceeds 100 in
magnitude for 270 of the 412 action rows and for 42 of the 64 recovery cases, which pins
their scores at 0 or 1. Of the 394 action runs that failed, 135 were scored above 0.9,
131 of them with this term; of the 59 unrecoverable cases, 23 were scored above 0.9, 18
of them with this term. The tree models (pre-flight, early
warning) are not affected: a tree never multiplies an input by a coefficient.

This is a defect in the training code, not a property of the data. It is fixed in a later
version and the fixed models are tested on a new pre-registered held-out experiment;
experiment 3 cannot test the fix, because the fix was found by looking at its results.
The numbers above remain the result for the frozen 2.0 models.
