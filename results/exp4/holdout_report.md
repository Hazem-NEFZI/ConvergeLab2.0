# Experiment 4: held-out results of the ConvergeLab 2.1 models

Protocol: `docs/experiment4_protocol.md` (committed before any experiment 4 run). Freeze check: **identical**. Intervals: cluster bootstrap over the experiment 4 base-model groups (2000 resamples). A model is called better than a baseline only when the 95 % interval of the paired difference excludes zero.

These are results on generated benchmark models (two families, CalculiX 2.21); they are **not** results on any industrial model or data.

Test set: 120 cases; as-submitted runs converged: 66; verification states of the as-submitted runs: {'converged_verification_incomplete': 15, 'verification_failed': 3, 'not_applicable': 54, 'verification_passed': 48}.

## Pre-flight risk (deck only)

120 rows, 10 groups, prevalence 0.450; rows with inputs outside the training range: 24.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| preflight_risk | 0.111 | 0.354 | 0.930 | 0.067 |
| baseline_preflight_settings_only | 0.263 | 0.720 | 0.589 | 0.156 |
| baseline_preflight_rule_count | 0.272 | 0.743 | 0.525 | 0.156 |
| baseline_preflight_prevalence | 0.270 | 0.739 | 0.500 | 0.151 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_preflight_settings_only | -0.152 | [-0.240, -0.037] | model better |
| AUC vs baseline_preflight_settings_only | 0.341 | [0.195, 0.438] | model better |
| Brier vs baseline_preflight_rule_count | -0.161 | [-0.259, -0.041] | model better |
| AUC vs baseline_preflight_rule_count | 0.405 | [0.275, 0.513] | model better |
| Brier vs baseline_preflight_prevalence | -0.159 | [-0.255, -0.041] | model better |
| AUC vs baseline_preflight_prevalence | 0.430 | [0.305, 0.499] | model better |

## Early warning (running job)

2155 rows, 10 groups, prevalence 0.783; rows with inputs outside the training range: 1.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| early_warning | 0.111 | 0.362 | 0.898 | 0.106 |
| baseline_watch_cutbacks | 0.197 | 0.580 | 0.574 | 0.177 |
| baseline_watch_prevalence | 0.199 | 0.590 | 0.500 | 0.171 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_watch_cutbacks | -0.086 | [-0.127, -0.051] | model better |
| AUC vs baseline_watch_cutbacks | 0.324 | [0.252, 0.398] | model better |
| Brier vs baseline_watch_prevalence | -0.088 | [-0.129, -0.054] | model better |
| AUC vs baseline_watch_prevalence | 0.398 | [0.331, 0.443] | model better |

**At the frozen operating points** (threshold chosen on training data for at most 5 % false alarms):

| rule | failing runs flagged before their end | iterations of failing runs saved | converging runs flagged (false alarms) |
|---|---|---|---|
| early_warning (score >= 0.9003) | 252 / 371 (0.68, [0.53, 0.80]) | 0.60 [0.34, 0.76] | 3 / 103 (0.029, [0.000, 0.054]) |
| cut-backs so far >= 6 | 109 / 371 (0.29) | 0.09 | 0 / 103 (0.000) |

| paired difference (model - cut-back rule) | point | 95 % interval |
|---|---|---|
| failing_flagged_fraction | 0.385 | [0.208, 0.585] |
| iterations_saved_fraction | 0.517 | [0.247, 0.693] |
| false_alarm_fraction | 0.029 | [0.000, 0.054] |

## Action success

367 rows, 7 groups, prevalence 0.071; rows with inputs outside the training range: 86.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| action_success | 0.041 | 0.151 | 0.967 | 0.061 |
| baseline_action_prior | 0.082 | 0.294 | 0.665 | 0.108 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_action_prior | -0.041 | [-0.076, -0.014] | model better |
| AUC vs baseline_action_prior | 0.302 | [0.271, 0.380] | model better |

## Recoverability

57 rows, 7 groups, prevalence 0.105; rows with inputs outside the training range: 14.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| recoverability | 0.165 | 0.464 | 0.732 | 0.200 |
| baseline_recoverability_category | 0.124 | 0.414 | 0.529 | 0.165 |
| baseline_recoverability_prevalence | 0.125 | 0.428 | 0.500 | 0.175 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_recoverability_category | 0.041 | [-0.054, 0.143] | no difference shown |
| AUC vs baseline_recoverability_category | 0.203 | [0.009, 0.567] | model better |
| Brier vs baseline_recoverability_prevalence | 0.040 | [-0.063, 0.155] | no difference shown |
| AUC vs baseline_recoverability_prevalence | 0.232 | [0.024, 0.500] | model better |

## Recovery policies

57 recovery cases in 10 groups. Policy D parameters (frozen): beta=1, p_stop=0.03. Policy C was refitted on the training datasets (exp1, exp2, exp3; selected {'k': 9, 'beta': 0.5}).

| policy | verified recoveries | total CPU-s | CPU-s per verified recovery | attempts (mean) |
|---|---|---|---|---|
| A_fixed_sequence | 6 / 57 | 1207 | 201.2 | 3.68 |
| B_rules | 6 / 57 | 1051 | 175.1 | 3.54 |
| C_history_knn | 6 / 57 | 1168 | 194.7 | 3.68 |
| D_learned | 6 / 57 | 851 | 141.9 | 2.56 |
| oracle_upper_bound | 6 / 57 | 8 | 1.4 | 0.11 |
| random_order_mean_of_20 | 6.0 (mean) | 2236 | | |

| paired difference | verified (point, 95 %) | claim | total CPU-s (point, 95 %) | claim |
|---|---|---|---|---|
| D_learned_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | -356 [-843, -47] | first cheaper |
| D_learned_minus_B_rules | +0 [+0, +0] | no difference shown | -199 [-386, -35] | first cheaper |
| D_learned_minus_C_history_knn | +0 [+0, +0] | no difference shown | -317 [-811, +31] | no difference shown |
| B_rules_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | -156 [-478, +21] | no difference shown |
| C_history_knn_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | -39 [-108, +0] | no difference shown |

Verified recoveries by as-submitted numerical setting (A / D / oracle):

| setting | cases | A | D | oracle |
|---|---|---|---|---|
| direct_coarse | 11 | 3 | 3 | 3 |
| direct_fine | 6 | 0 | 0 | 0 |
| inc_count_tight | 6 | 1 | 1 | 1 |
| initial_0.2 | 7 | 0 | 0 | 0 |
| initial_full | 6 | 0 | 0 | 0 |
| max_inc_cap | 6 | 0 | 0 | 0 |
| min_inc_large | 6 | 2 | 2 | 2 |
| min_inc_mid | 6 | 0 | 0 | 0 |
| tight_controls | 3 | 0 | 0 | 0 |
