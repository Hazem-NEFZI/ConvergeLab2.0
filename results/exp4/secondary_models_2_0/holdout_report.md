# Experiment 4: held-out results of the ConvergeLab 2.1 models

Protocol: `docs/experiment4_protocol.md` (committed before any experiment 4 run). Freeze check: **DIFFERENT**. Intervals: cluster bootstrap over the experiment 4 base-model groups (2000 resamples). A model is called better than a baseline only when the 95 % interval of the paired difference excludes zero.

These are results on generated benchmark models (two families, CalculiX 2.21); they are **not** results on any industrial model or data.

Test set: 120 cases; as-submitted runs converged: 66; verification states of the as-submitted runs: {'converged_verification_incomplete': 15, 'verification_failed': 3, 'not_applicable': 54, 'verification_passed': 48}.

## Pre-flight risk (deck only)

120 rows, 10 groups, prevalence 0.450; rows with inputs outside the training range: 120.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| preflight_risk | 0.184 | 0.608 | 0.815 | 0.126 |
| baseline_preflight_settings_only | 0.295 | 0.828 | 0.598 | 0.220 |
| baseline_preflight_rule_count | 0.297 | 0.817 | 0.525 | 0.220 |
| baseline_preflight_prevalence | 0.292 | 0.794 | 0.500 | 0.211 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_preflight_settings_only | -0.110 | [-0.291, 0.102] | no difference shown |
| AUC vs baseline_preflight_settings_only | 0.217 | [-0.049, 0.422] | no difference shown |
| Brier vs baseline_preflight_rule_count | -0.113 | [-0.297, 0.105] | no difference shown |
| AUC vs baseline_preflight_rule_count | 0.289 | [0.068, 0.485] | model better |
| Brier vs baseline_preflight_prevalence | -0.108 | [-0.290, 0.113] | no difference shown |
| AUC vs baseline_preflight_prevalence | 0.315 | [0.059, 0.495] | model better |

## Early warning (running job)

2155 rows, 10 groups, prevalence 0.783; rows with inputs outside the training range: 1.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| early_warning | 0.160 | 0.484 | 0.877 | 0.212 |
| baseline_watch_cutbacks | 0.247 | 0.681 | 0.574 | 0.281 |
| baseline_watch_prevalence | 0.244 | 0.681 | 0.500 | 0.272 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_watch_cutbacks | -0.087 | [-0.134, -0.040] | model better |
| AUC vs baseline_watch_cutbacks | 0.303 | [0.229, 0.371] | model better |
| Brier vs baseline_watch_prevalence | -0.084 | [-0.126, -0.041] | model better |
| AUC vs baseline_watch_prevalence | 0.377 | [0.302, 0.425] | model better |

**At the frozen operating points** (threshold chosen on training data for at most 5 % false alarms):

| rule | failing runs flagged before their end | iterations of failing runs saved | converging runs flagged (false alarms) |
|---|---|---|---|
| early_warning (score >= 0.8449) | 229 / 371 (0.62, [0.50, 0.70]) | 0.31 [0.24, 0.47] | 6 / 103 (0.058, [0.024, 0.099]) |
| cut-backs so far >= 6 | 109 / 371 (0.29) | 0.09 | 0 / 103 (0.000) |

| paired difference (model - cut-back rule) | point | 95 % interval |
|---|---|---|
| failing_flagged_fraction | 0.323 | [0.191, 0.481] |
| iterations_saved_fraction | 0.222 | [0.185, 0.306] |
| false_alarm_fraction | 0.058 | [0.024, 0.099] |

## Action success

367 rows, 7 groups, prevalence 0.071; rows with inputs outside the training range: 367.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| action_success | 0.335 | 11.495 | 0.715 | 0.336 |
| baseline_action_prior | 0.112 | 0.361 | 0.665 | 0.177 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_action_prior | 0.224 | [-0.077, 0.565] | no difference shown |
| AUC vs baseline_action_prior | 0.049 | [-0.458, 0.244] | no difference shown |

## Recoverability

57 rows, 7 groups, prevalence 0.105; rows with inputs outside the training range: 57.

| model | Brier | log loss | AUC | ECE |
|---|---|---|---|---|
| recoverability | 0.531 | 17.634 | 0.275 | 0.544 |
| baseline_recoverability_category | 0.172 | 0.520 | 0.588 | 0.271 |
| baseline_recoverability_prevalence | 0.171 | 0.532 | 0.500 | 0.277 |

| paired difference (model - baseline) | point | 95 % interval | claim |
|---|---|---|---|
| Brier vs baseline_recoverability_category | 0.359 | [0.060, 0.716] | baseline better |
| AUC vs baseline_recoverability_category | -0.314 | [-0.482, 0.286] | no difference shown |
| Brier vs baseline_recoverability_prevalence | 0.360 | [0.041, 0.732] | baseline better |
| AUC vs baseline_recoverability_prevalence | -0.225 | [-0.441, 0.375] | no difference shown |

## Recovery policies

57 recovery cases in 10 groups. Policy D parameters (frozen): beta=1, p_stop=0. Policy C was refitted on the training datasets (exp1, exp2; selected {'k': 5, 'beta': 0.0}).

| policy | verified recoveries | total CPU-s | CPU-s per verified recovery | attempts (mean) |
|---|---|---|---|---|
| A_fixed_sequence | 6 / 57 | 1207 | 201.2 | 3.68 |
| B_rules | 6 / 57 | 1051 | 175.1 | 3.54 |
| C_history_knn | 6 / 57 | 1207 | 201.2 | 3.68 |
| D_learned | 6 / 57 | 1455 | 242.5 | 3.68 |
| oracle_upper_bound | 6 / 57 | 8 | 1.4 | 0.11 |
| random_order_mean_of_20 | 6.0 (mean) | 2236 | | |

| paired difference | verified (point, 95 %) | claim | total CPU-s (point, 95 %) | claim |
|---|---|---|---|---|
| D_learned_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | +248 [+8, +562] | second cheaper |
| D_learned_minus_B_rules | +0 [+0, +0] | no difference shown | +405 [-13, +965] | no difference shown |
| D_learned_minus_C_history_knn | +0 [+0, +0] | no difference shown | +248 [+8, +562] | second cheaper |
| B_rules_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | -156 [-478, +21] | no difference shown |
| C_history_knn_minus_A_fixed_sequence | +0 [+0, +0] | no difference shown | +0 [+0, +0] | no difference shown |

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
