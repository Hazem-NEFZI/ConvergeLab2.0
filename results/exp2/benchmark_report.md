# ConvergeLab benchmark: policy comparison

Generated automatically from `benchmark_results.json`. Benchmark results on generated 2D compression/contact models solved with CalculiX; **not** results on any industrial model or data.

## Case set and baseline outcomes

- Cases: 305 in 12 base-model groups; by family: block: 45 (28 verified as submitted), ring: 260 (229 verified as submitted)
- Baseline (as-submitted) verification states: {'verification_passed': 257, 'not_applicable': 44, 'verification_failed': 4}
- Baseline failure categories: {'none': 261, 'nonlinear_solver_failure': 42, 'unknown': 1, 'infrastructure_or_resource': 1}
- Recovery cases (baseline did not converge, or converged to a result rejected by verification): **48**; of these 43 can be recovered by at least one single action within the per-attempt limit (from the executed matrix).
- Reference solutions: 305 cases, 305 reliable (two refined runs agree).

### Action matrix (each action run once from the same initial state, recovery cases)

| action | applicable | verified | verified within limit | converged but rejected | converged, verification incomplete | median cost (CPU-s) |
|---|---|---|---|---|---|---|
| inc_conservative | 48 | 43 | 43 | 5 | 0 | 2.4 |
| inc_very_conservative | 48 | 43 | 43 | 5 | 0 | 5.3 |
| newton_patience | 48 | 6 | 6 | 7 | 0 | 1.3 |
| inc_conservative_patience | 48 | 43 | 43 | 5 | 0 | 2.4 |
| fixed_increments | 48 | 43 | 43 | 5 | 0 | 5.3 |
| line_search_wide | 16 | 0 | 0 | 0 | 0 | 4.2 |
| linear_solver_alt | 48 | 1 | 1 | 1 | 0 | 1.1 |

## Policy comparison (budget: 4 attempts, 300 CPU-s per case, 120 s per attempt)

| policy | verified recoveries | verified fraction (95 % CI, cluster bootstrap) | total cost (CPU-s) | mean cost/case (95 % CI) | cost per verified recovery | first-attempt successes | wasted attempts | converged-but-rejected attempts | abstentions | manual-review flags |
|---|---|---|---|---|---|---|---|---|---|---|
| A - fixed sequence | 43 / 48 | 90 % [71, 100] | 140 | 2.9 [2.3, 3.4] | 3.3 | 43 | 20 | 18 | 0 | 0 |
| B - evidence rules | 43 / 48 | 90 % [71, 100] | 175 | 3.6 [3.0, 4.2] | 4.1 | 42 | 22 | 19 | 0 | 0 |
| C - history-guided ranking | 43 / 48 | 90 % [71, 100] | 140 | 2.9 [2.3, 3.4] | 3.2 | 43 | 20 | 18 | 18 | 0 |
| C ablation - no contact features | 43 / 48 | 90 % [71, 100] | 140 | 2.9 [2.3, 3.4] | 3.2 | 43 | 20 | 18 | 18 | 0 |
| C ablation - no residual features | 43 / 48 | 90 % [71, 100] | 140 | 2.9 [2.3, 3.4] | 3.3 | 43 | 20 | 18 | 16 | 0 |
| C variant - abstain to manual review | 40 / 48 | 83 % [64, 100] | 111 | 2.3 [1.4, 3.2] | 2.8 | 40 | 5 | 5 | 8 | 8 |
| oracle (uses outcomes; bound only) | 43 / 48 | 90 % [71, 100] | 108 | 2.2 [1.3, 3.1] | 2.5 | 43 | 0 | 0 | 0 | 0 |

Random action order (context, mean of 20 seeds): 43.0 verified (range [43, 43]), mean total cost 416 CPU-s.

**A, B and C all reach the oracle's count of verified recoveries (43). On this case set the comparison cannot discriminate between the policies on recoveries; only their costs differ.**

Cases in which the first recovery attempt that converged was **rejected by verification** (without verification the loop would have stopped there with a wrong result): A - fixed sequence: 5, B - evidence rules: 6, C - history-guided ranking: 5, C ablation - no contact features: 5, C ablation - no residual features: 5, C variant - abstain to manual review: 5, oracle (uses outcomes; bound only): 0.

Abstention reasons, C - history-guided ranking (decisions): history thin (too few comparable neighbours): 15; out of distribution (nearest training case beyond the radius): 3

Abstention reasons, C variant - abstain to manual review (decisions): history thin (too few comparable neighbours): 5; out of distribution (nearest training case beyond the radius): 3

Stop reasons, A - fixed sequence: verified solution: 43; maximum number of recovery attempts reached: 5

Stop reasons, B - evidence rules: verified solution: 43; maximum number of recovery attempts reached: 5

Stop reasons, C - history-guided ranking: verified solution: 43; maximum number of recovery attempts reached: 5

### Paired differences (same cases; 95 % cluster-bootstrap interval)

| comparison | verified count difference | mean cost difference per case (CPU-s) | discordant cases |
|---|---|---|---|
| B_rules_minus_A | 0.0 [0.0, 0.0] | 0.7 [0.4, 1.0] | {'only_policy': 0, 'only_A': 0} |
| C_history_knn_minus_A | 0.0 [0.0, 0.0] | -0.0 [-0.0, 0.0] | {'only_policy': 0, 'only_A': 0} |
| C_without_contact_features_minus_A | 0.0 [0.0, 0.0] | -0.0 [-0.0, 0.0] | {'only_policy': 0, 'only_A': 0} |
| C_without_residual_features_minus_A | 0.0 [0.0, 0.0] | -0.0 [-0.0, 0.0] | {'only_policy': 0, 'only_A': 0} |
| C_abstain_to_manual_minus_A | -3.0 [-9.0, 0.0] | -0.6 [-1.4, -0.0] | {'only_policy': 0, 'only_A': 3} |
| C_history_knn_minus_B | 0.0 [0.0, 0.0] | -0.7 [-1.1, -0.4] | {'only_C': 0, 'only_B': 0} |

### Breakdown

- A - fixed sequence: baseline_category=infrastructure_or_resource: 1/1; baseline_category=none: 2/4; baseline_category=nonlinear_solver_failure: 39/42; baseline_category=unknown: 1/1; family=block: 12/17; family=ring: 31/31; numerics=default: 3/4; numerics=direct_coarse: 14/15; numerics=inc_count_tight: 8/9; numerics=min_inc_large: 17/18; numerics=tight_controls: 1/2
- B - evidence rules: baseline_category=infrastructure_or_resource: 1/1; baseline_category=none: 2/4; baseline_category=nonlinear_solver_failure: 39/42; baseline_category=unknown: 1/1; family=block: 12/17; family=ring: 31/31; numerics=default: 3/4; numerics=direct_coarse: 14/15; numerics=inc_count_tight: 8/9; numerics=min_inc_large: 17/18; numerics=tight_controls: 1/2
- C - history-guided ranking: baseline_category=infrastructure_or_resource: 1/1; baseline_category=none: 2/4; baseline_category=nonlinear_solver_failure: 39/42; baseline_category=unknown: 1/1; family=block: 12/17; family=ring: 31/31; numerics=default: 3/4; numerics=direct_coarse: 14/15; numerics=inc_count_tight: 8/9; numerics=min_inc_large: 17/18; numerics=tight_controls: 1/2
- oracle (uses outcomes; bound only): baseline_category=infrastructure_or_resource: 1/1; baseline_category=none: 2/4; baseline_category=nonlinear_solver_failure: 39/42; baseline_category=unknown: 1/1; family=block: 12/17; family=ring: 31/31; numerics=default: 3/4; numerics=direct_coarse: 14/15; numerics=inc_count_tight: 8/9; numerics=min_inc_large: 17/18; numerics=tight_controls: 1/2

### Budget sweep (verified recoveries, total CPU-s)

| max cost per case (CPU-s) | A | B | C | oracle |
|---|---|---|---|---|
| 15.0 | 43 (140) | 42 (174) | 43 (140) | 43 (108) |
| 30.0 | 43 (140) | 43 (175) | 43 (140) | 43 (108) |
| 60.0 | 43 (140) | 43 (175) | 43 (140) | 43 (108) |
| 120.0 | 43 (140) | 43 (175) | 43 (140) | 43 (108) |
| 300.0 | 43 (140) | 43 (175) | 43 (140) | 43 (108) |
| 600.0 | 43 (140) | 43 (175) | 43 (140) | 43 (108) |

| max attempts (no cost cap) | A | B | C | oracle |
|---|---|---|---|---|
| 1 | 43 (118) | 42 (137) | 43 (118) | 43 (108) |
| 2 | 43 (123) | 42 (155) | 43 (122) | 43 (108) |
| 3 | 43 (129) | 43 (171) | 43 (128) | 43 (108) |
| 4 | 43 (140) | 43 (175) | 43 (140) | 43 (108) |
| 7 | 43 (157) | 43 (187) | 43 (156) | 43 (108) |

### Policy C model selection per outer fold (inner grouped CV, then frozen)

- fold 0: test groups ['blk01_a20_b10_coarse_n2s', 'rng04_t2.5_E500_s2s', 'rng05_t4_E0_n2s']; 30 training / 18 test cases; selected {'k': 5, 'beta': 0.5}; frozen hash `6fc00eca16fca5a7`
- fold 1: test groups ['blk07_a12_b10_fine_n2s', 'rng06_t4_E0_s2s']; 34 training / 14 test cases; selected {'k': 9, 'beta': 0.5}; frozen hash `b06eb97224964636`
- fold 2: test groups ['blk05_a12_b10_coarse_n2s', 'rng01_t2.5_E0_n2s']; 39 training / 9 test cases; selected {'k': 9, 'beta': 0.5}; frozen hash `9180b722570b29af`
- fold 3: test groups ['rng02_t2.5_E0_s2s']; 41 training / 7 test cases; selected {'k': 5, 'beta': 0.0}; frozen hash `4f4c72ddc78b384e`
