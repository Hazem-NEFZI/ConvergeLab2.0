# Recovery policies

All three policies decide from the same `CaseState`: case metadata, the
adapter's supported actions, the budget ledger and the attempts already made
for this case (baseline first). Nothing from attempts not yet made is visible.
Shared guard (orchestrator, applies to all): invalid-input and
infrastructure failures (other than time-outs) are not retried numerically; they
are flagged for manual review.

The definitions below were written down before the benchmark matrix was
executed; the rule thresholds were set from 6 calibration cases and a 4-case
smoke run, which are not part of the evaluated case set except that the smoke
cases are 4 of the 168 benchmark cases (documented in `experiment_protocol.md`).

## A: fixed sequence

`inc_conservative` -> `newton_patience` -> `inc_conservative_patience` ->
`inc_very_conservative` -> `fixed_increments` -> `line_search_wide` (face-to-face
contact only) -> `linear_solver_alt`.

Rationale: smaller increments are the most common first remedy for contact
problems; then more Newton patience; then both; then a last-resort refinement;
then a uniform increment path; finally the actions that apply only to some
models. This is a reasonable engineer's sequence, not a strawman.

## B: evidence rules (with fallback to A)

Rules read the most recent informative signature (time-outs of recovery
attempts carry no new information about the model). All matching rules are
recorded; their action lists are tried in priority order, then A's order.

| rule | evidence | proposed order |
|---|---|---|
| R0 | invalid input | stop, manual review |
| R1 | infrastructure (not a time-out) | stop, fix environment |
| R2 | abnormal exit without message, linear-solver breakdown, NaN residual | inc_conservative, inc_very_conservative, linear_solver_alt |
| R3 | nonpositive Jacobians, or last correction > 5 % of the model size | inc_conservative, inc_very_conservative, inc_conservative_patience |
| R4 | contact count oscillating (>= 50 % sign changes) or CalculiX contact heuristics active | newton_patience, line_search_wide, inc_conservative_patience |
| R5 | too many cutbacks while the residual was still decreasing (slope <= -0.05 decades/iteration) | newton_patience, inc_conservative_patience |
| R6 | residual increasing (slope >= 0.05) or divergence with fixed increments | inc_conservative, inc_very_conservative, fixed_increments |
| R7 | increment below minimum / maximum increments | inc_very_conservative, inc_conservative_patience |
| R8 | physical instability suspected | inc_very_conservative, then manual review |
| R9 | converged but rejected by verification | inc_conservative, inc_very_conservative, fixed_increments |

Thresholds are policy parameters for CalculiX logs, not universal constants.

## C: history-guided ranking (experimental)

Interpretable nearest neighbours over the baseline failure signatures of
training cases, each with the outcome of **every** action executed from the
same initial state. See the docstring of `policies/history.py` and
`configuration.md`. Key properties:

* only histories with the same solver and residual definition are compared;
* missing features are never imputed (distance over common features);
* score shown to the user = smoothed neighbour success frequency
  `(s + 1/2)/(n + 1)`, explicitly **not a calibrated probability**, with its
  support count, the neighbours used and the median cost;
* ranking by frequency / cost^beta (beta selected by inner cross-validation);
* after a failed attempt, neighbours on which that action succeeded are
  dropped (conditioning on observed evidence only);
* abstention when diagnostics are missing, the case is out of distribution,
  history is thin, no action has enough support, the action is not runnable,
  or the expected cost exceeds the remaining budget; abstention hands over to
  A (default) or to manual review (variant evaluated separately);
* frozen (hash) before evaluation; refitting a frozen policy raises.

No reinforcement learning is used: the decision problem has a handful of
actions and a few dozen training cases, which is too little to justify it.
