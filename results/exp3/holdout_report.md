# Experiment 3: held-out results of the ConvergeLab 2.0 models

Protocol: `docs/experiment3_protocol.md` (committed before any experiment-3 run). Freeze check: **identical**. Intervals: cluster bootstrap over the experiment-3 base-model groups (2000 resamples). A model is called better than a baseline only when the 95 % interval of the paired difference excludes zero.

These are results on generated benchmark models (two families, CalculiX 2.21); they are **not** results on any industrial model or data.

Test set: 120 cases; as-submitted runs converged: 56; verification states of the as-submitted runs: {'converged_verification_incomplete': 13, 'not_applicable': 64, 'verification_passed': 43}.

## Pre-flight risk (deck only)

120 rows, 10 groups, prevalence 0.533; rows with inputs outside the training range: 120.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| preflight_risk | 0.176 | 0.584 | 0.835 | 0.122 |
| baseline_preflight_settings_only | 0.351 | 1.037 | 0.502 | 0.288 |
| baseline_preflight_rule_count | 0.349 | 0.940 | 0.481 | 0.305 |
| baseline_preflight_prevalence | 0.335 | 0.890 | 0.500 | 0.294 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_preflight_settings_only | -0.175 | [-0.317, -0.039] | model better |
| AUC vs baseline_preflight_settings_only | 0.333 | [0.171, 0.520] | model better |
| Brier vs baseline_preflight_rule_count | -0.173 | [-0.320, -0.029] | model better |
| AUC vs baseline_preflight_rule_count | 0.354 | [0.210, 0.505] | model better |
| Brier vs baseline_preflight_prevalence | -0.160 | [-0.302, -0.022] | model better |
| AUC vs baseline_preflight_prevalence | 0.335 | [0.197, 0.475] | model better |

## Early warning (running job)

2463 rows, 10 groups, prevalence 0.855; rows with inputs outside the training range: 13.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| early_warning | 0.158 | 0.482 | 0.892 | 0.252 |
| baseline_watch_cutbacks | 0.252 | 0.692 | 0.548 | 0.347 |
| baseline_watch_prevalence | 0.242 | 0.678 | 0.500 | 0.345 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_watch_cutbacks | -0.094 | [-0.133, -0.050] | model better |
| AUC vs baseline_watch_cutbacks | 0.343 | [0.267, 0.409] | model better |
| Brier vs baseline_watch_prevalence | -0.085 | [-0.120, -0.049] | model better |
| AUC vs baseline_watch_prevalence | 0.392 | [0.325, 0.453] | model better |

**At the frozen operating points** (threshold chosen on training data for at most 5 % false alarms):

| rule | failing runs flagged before their end | iterations of failing runs saved | converging runs flagged (false alarms) |
|---|---|---|---|
| early_warning (score >= 0.8449) | 295 / 449 (0.66, [0.56, 0.74]) | 0.33 [0.23, 0.45] | 7 / 76 (0.092, [0.000, 0.241]) |
| cut-backs so far >= 6 | 115 / 449 (0.26) | 0.08 | 8 / 76 (0.105) |

| paired difference (model - cut-back rule) | point | 95 % interval |
|---|---|---|
| failing_flagged_fraction | 0.401 | [0.218, 0.567] |
| iterations_saved_fraction | 0.246 | [0.183, 0.315] |
| false_alarm_fraction | -0.013 | [-0.038, 0.000] |

## Action success

412 rows, 9 groups, prevalence 0.044; rows with inputs outside the training range: 412.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| action_success | 0.384 | 11.937 | 0.419 | 0.390 |
| baseline_action_prior | 0.103 | 0.336 | 0.675 | 0.204 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_action_prior | 0.281 | [-0.045, 0.633] | no difference shown |
| AUC vs baseline_action_prior | -0.256 | [-0.546, 0.263] | no difference shown |

## Recoverability

64 rows, 9 groups, prevalence 0.078; rows with inputs outside the training range: 64.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| recoverability | 0.382 | 10.542 | 0.675 | 0.382 |
| baseline_recoverability_category | 0.171 | 0.519 | 0.551 | 0.303 |
| baseline_recoverability_prevalence | 0.164 | 0.519 | 0.500 | 0.304 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_recoverability_category | 0.211 | [-0.099, 0.599] | no difference shown |
| AUC vs baseline_recoverability_category | 0.124 | [-0.465, 0.429] | no difference shown |
| Brier vs baseline_recoverability_prevalence | 0.218 | [-0.081, 0.589] | no difference shown |
| AUC vs baseline_recoverability_prevalence | 0.175 | [-0.403, 0.443] | no difference shown |

## Recovery policies

64 recovery cases in 10 groups. Policy D parameters (frozen): beta=1, p_stop=0. Policy C was refitted on experiments 1 + 2 (selected {'k': 5, 'beta': 0.0}).

| policy | verified recoveries | total CPU-s | CPU-s per verified recovery | attempts (mean) |
|---|---|---|---|---|
| A_fixed_sequence | 5 / 64 | 1034 | 206.8 | 3.77 |
| B_rules | 5 / 64 | 972 | 194.3 | 3.70 |
| C_history_knn | 5 / 64 | 1034 | 206.8 | 3.77 |
| D_learned | 5 / 64 | 1657 | 331.5 | 3.77 |
| oracle_upper_bound | 5 / 64 | 32 | 6.3 | 0.08 |
| random_order_mean_of_20 | 5.0 (mean) | 1961 | | |

| paired difference | verified (point, 95 %) | claim | total CPU-s (point, 95 %) | claim |
|---|---|---|---|---|
| D_learned_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | +624 [-26, +1555] | no difference shown |
| D_learned_minus_B_rules | +0 [+0, +0] | no difference shown | +686 [+12, +1648] | second cheaper |
| D_learned_minus_C_history_knn | +0 [+0, +0] | no difference shown | +624 [-26, +1555] | no difference shown |
| B_rules_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | -62 [-146, +5] | no difference shown |
| C_history_knn_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | +0 [+0, +0] | no difference shown |

Verified recoveries by as-submitted numerical setting (A / D / oracle):

| setting | cases | A | D | oracle |
|---|---|---|---|---|
| direct_coarse | 7 | 1 | 1 | 1 |
| direct_fine | 9 | 0 | 0 | 0 |
| inc_count_tight | 7 | 0 | 0 | 0 |
| initial_0.2 | 7 | 0 | 0 | 0 |
| initial_full | 6 | 0 | 0 | 0 |
| max_inc_cap | 9 | 1 | 1 | 1 |
| min_inc_large | 8 | 2 | 2 | 2 |
| min_inc_mid | 3 | 1 | 1 | 1 |
| tight_controls | 8 | 0 | 0 | 0 |
