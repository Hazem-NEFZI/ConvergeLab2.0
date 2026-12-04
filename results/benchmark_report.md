# ConvergeLab benchmark: policy comparison

Generated automatically from `benchmark_results.json`. Benchmark results on generated 2D compression/contact models solved with CalculiX; **not** results on any industrial model or data.

## Case set and baseline outcomes

- Cases: 168 in 16 base-model groups; by family: block: 96 (9 verified as submitted), ring: 72 (63 verified as submitted)
- Baseline (as-submitted) verification states: {'verification_passed': 72, 'converged_verification_incomplete': 18, 'verification_failed': 9, 'not_applicable': 69}
- Baseline failure categories: {'none': 99, 'physical_instability_suspected': 14, 'nonlinear_solver_failure': 54, 'infrastructure_or_resource': 1}
- Recovery cases (baseline did not converge, or converged to a result rejected by verification): **78**; of these 5 can be recovered by at least one single action within the per-attempt limit (from the executed matrix).
- Reference solutions: 108 cases, 79 reliable (two refined runs agree).

### Action matrix (each action run once from the same initial state, recovery cases)

| action | applicable | verified | verified within limit | converged but rejected | converged, verification incomplete | median cost (CPU-s) |
|---|---|---|---|---|---|---|
| inc_conservative | 78 | 5 | 5 | 6 | 4 | 2.7 |
| inc_very_conservative | 78 | 5 | 5 | 6 | 3 | 5.1 |
| newton_patience | 78 | 0 | 0 | 9 | 2 | 4.2 |
| inc_conservative_patience | 78 | 5 | 5 | 6 | 5 | 3.3 |
| fixed_increments | 78 | 5 | 5 | 4 | 1 | 3.5 |
| line_search_wide | 40 | 0 | 0 | 0 | 0 | 5.5 |
| linear_solver_alt | 78 | 0 | 0 | 0 | 0 | 6.6 |

## Policy comparison (budget: 4 attempts, 300 CPU-s per case, 120 s per attempt)

| policy | verified recoveries | verified fraction (95 % CI, cluster bootstrap) | total cost (CPU-s) | mean cost/case (95 % CI) | cost per verified recovery | first-attempt successes | wasted attempts | converged-but-rejected attempts | abstentions | manual-review flags |
|---|---|---|---|---|---|---|---|---|---|---|
| A - fixed sequence | 5 / 78 | 6 % [0, 18] | 1376 | 17.6 [9.2, 26.8] | 275.2 | 5 | 276 | 23 | 0 | 6 |
| B - evidence rules | 5 / 78 | 6 % [0, 18] | 1310 | 16.8 [9.3, 24.9] | 262.0 | 4 | 278 | 22 | 0 | 8 |
| C - history-guided ranking | 5 / 78 | 6 % [0, 18] | 1376 | 17.6 [9.2, 26.8] | 275.2 | 5 | 276 | 23 | 279 | 6 |
| C ablation - no contact features | 5 / 78 | 6 % [0, 18] | 1376 | 17.6 [9.2, 26.8] | 275.2 | 5 | 276 | 23 | 279 | 6 |
| C ablation - no residual features | 5 / 78 | 6 % [0, 18] | 1376 | 17.6 [9.2, 26.8] | 275.2 | 5 | 276 | 23 | 280 | 6 |
| C variant - abstain to manual review | 1 / 78 | 1 % [0, 4] | 3 | 0.0 [0.0, 0.1] | 3.2 | 1 | 1 | 0 | 76 | 77 |
| oracle (uses outcomes; bound only) | 5 / 78 | 6 % [0, 18] | 14 | 0.2 [0.0, 0.6] | 2.9 | 5 | 0 | 0 | 0 | 0 |

Random action order (context, mean of 20 seeds): 5.0 verified (range [5, 5]), mean total cost 1773 CPU-s.

**A, B and C all reach the oracle's count of verified recoveries (5). On this case set the comparison cannot discriminate between the policies on recoveries; only their costs differ.**

Cases in which the first recovery attempt that converged was **rejected by verification** (without verification the loop would have stopped there with a wrong result): A - fixed sequence: 7, B - evidence rules: 8, C - history-guided ranking: 7, C ablation - no contact features: 7, C ablation - no residual features: 7, C variant - abstain to manual review: 0, oracle (uses outcomes; bound only): 0.

Abstention reasons, C - history-guided ranking (decisions): no action with sufficient support among neighbours: 243; history thin (too few comparable neighbours): 32; out of distribution (nearest training case beyond the radius): 4

Abstention reasons, C variant - abstain to manual review (decisions): no action with sufficient support among neighbours: 64; history thin (too few comparable neighbours): 8; out of distribution (nearest training case beyond the radius): 4

Stop reasons, A - fixed sequence: maximum number of recovery attempts reached: 67; converged; required checks unavailable: engineer review: 6; verified solution: 5

Stop reasons, B - evidence rules: maximum number of recovery attempts reached: 65; converged; required checks unavailable: engineer review: 5; verified solution: 5; instability suspected and the conservative attempt did not help: manual review: 3

Stop reasons, C - history-guided ranking: maximum number of recovery attempts reached: 67; converged; required checks unavailable: engineer review: 6; verified solution: 5

### Paired differences (same cases; 95 % cluster-bootstrap interval)

| comparison | verified count difference | mean cost difference per case (CPU-s) | discordant cases |
|---|---|---|---|
| B_rules_minus_A | 0.0 [0.0, 0.0] | -0.8 [-2.4, 0.8] | {'only_policy': 0, 'only_A': 0} |
| C_history_knn_minus_A | 0.0 [0.0, 0.0] | 0.0 [0.0, 0.0] | {'only_policy': 0, 'only_A': 0} |
| C_without_contact_features_minus_A | 0.0 [0.0, 0.0] | 0.0 [0.0, 0.0] | {'only_policy': 0, 'only_A': 0} |
| C_without_residual_features_minus_A | 0.0 [0.0, 0.0] | 0.0 [0.0, 0.0] | {'only_policy': 0, 'only_A': 0} |
| C_abstain_to_manual_minus_A | -4.0 [-10.0, 0.0] | -17.6 [-26.8, -9.1] | {'only_policy': 0, 'only_A': 4} |
| C_history_knn_minus_B | 0.0 [0.0, 0.0] | 0.8 [-0.8, 2.4] | {'only_C': 0, 'only_B': 0} |

### Breakdown

- A - fixed sequence: baseline_category=infrastructure_or_resource: 1/1; baseline_category=none: 3/9; baseline_category=nonlinear_solver_failure: 1/54; baseline_category=physical_instability_suspected: 0/14; family=block: 1/72; family=ring: 4/6
- B - evidence rules: baseline_category=infrastructure_or_resource: 1/1; baseline_category=none: 3/9; baseline_category=nonlinear_solver_failure: 1/54; baseline_category=physical_instability_suspected: 0/14; family=block: 1/72; family=ring: 4/6
- C - history-guided ranking: baseline_category=infrastructure_or_resource: 1/1; baseline_category=none: 3/9; baseline_category=nonlinear_solver_failure: 1/54; baseline_category=physical_instability_suspected: 0/14; family=block: 1/72; family=ring: 4/6
- oracle (uses outcomes; bound only): baseline_category=infrastructure_or_resource: 1/1; baseline_category=none: 3/9; baseline_category=nonlinear_solver_failure: 1/54; baseline_category=physical_instability_suspected: 0/14; family=block: 1/72; family=ring: 4/6

### Budget sweep (verified recoveries, total CPU-s)

| max cost per case (CPU-s) | A | B | C | oracle |
|---|---|---|---|---|
| 15.0 | 5 (852) | 5 (866) | 5 (852) | 5 (14) |
| 30.0 | 5 (1191) | 5 (1178) | 5 (1191) | 5 (14) |
| 60.0 | 5 (1376) | 5 (1310) | 5 (1376) | 5 (14) |
| 120.0 | 5 (1376) | 5 (1310) | 5 (1376) | 5 (14) |
| 300.0 | 5 (1376) | 5 (1310) | 5 (1376) | 5 (14) |
| 600.0 | 5 (1376) | 5 (1310) | 5 (1376) | 5 (14) |

| max attempts (no cost cap) | A | B | C | oracle |
|---|---|---|---|---|
| 1 | 5 (272) | 4 (291) | 5 (272) | 5 (14) |
| 2 | 5 (664) | 4 (707) | 5 (664) | 5 (14) |
| 3 | 5 (960) | 5 (993) | 5 (960) | 5 (14) |
| 4 | 5 (1376) | 5 (1310) | 5 (1376) | 5 (14) |
| 7 | 5 (2677) | 5 (2618) | 5 (2677) | 5 (14) |

### Policy C model selection per outer fold (inner grouped CV, then frozen)

- fold 0: test groups ['blk02_a20_b10_coarse_s2s', 'blk04_a20_b10_fine_s2s', 'rng07_t4_E500_n2s']; 57 training / 21 test cases; selected {'k': 5, 'beta': 0.0}; frozen hash `5eca7ad25ce1eac7`
- fold 1: test groups ['blk01_a20_b10_coarse_n2s', 'blk05_a12_b10_coarse_n2s', 'rng06_t4_E0_s2s']; 60 training / 18 test cases; selected {'k': 5, 'beta': 0.0}; frozen hash `87620854a673d667`
- fold 2: test groups ['blk03_a20_b10_fine_n2s', 'blk07_a12_b10_fine_n2s', 'rng01_t2.5_E0_n2s']; 57 training / 21 test cases; selected {'k': 5, 'beta': 0.0}; frozen hash `038eb7e3bdfefd8f`
- fold 3: test groups ['blk06_a12_b10_coarse_s2s', 'blk08_a12_b10_fine_s2s']; 60 training / 18 test cases; selected {'k': 5, 'beta': 0.0}; frozen hash `52fd4b5ce896a7fc`
