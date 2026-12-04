# Failure-signature features

Generated from the registry in `src/convergelab/diagnostics/features.py` (`feature_table_markdown()`).
Every feature is computed only from information present in the run's own files; a feature that cannot be
computed is stored as **missing with a reason** and is never imputed. Residual features use the solver's own
residual definition and are compared only between runs that declare the same `residual_definition`
(CalculiX: `calculix:max_residual_force/time_avg_force[%]`).

Feature groups used in the ablations: *contact* features (`contact_*`) and *residual* features
(iteration-history features of the last attempt).

| feature | group | formula | units | source | missing values | cross-run comparability |
|---|---|---|---|---|---|---|
| `progress_at_failure` | progress | (sum of periods of completed steps + step time of last converged increment) / total target period | dimensionless, [0, 1] | .sta + step periods from input deck | missing if no .sta or no step period | Comparable within a calculation family (same model topology / loading type); scale-free by construction. |
| `n_converged_increments` | increment | count of converged increments | count | .sta | missing if no .sta | Comparable within a calculation family (same model topology / loading type); scale-free by construction. |
| `n_cutbacks_total` | increment | count of unconverged attempts (ATT suffix 'U') | count | .sta | missing if no .sta | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `cutbacks_at_last_increment` | increment | number of unconverged attempts recorded for the last increment number in .sta | count | .sta | missing if no .sta | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `log10_last_increment_size` | increment | log10(increment size of last attempt / step period) | decades | .sta | missing if no .sta rows | Comparable within a calculation family (same model topology / loading type); scale-free by construction. |
| `log10_min_converged_increment` | increment | log10(min converged increment size / step period) | decades | .sta | missing if no converged increment | Comparable within a calculation family (same model topology / loading type); scale-free by construction. |
| `mean_iterations_per_increment` | increment | mean Newton iterations over converged increments | iterations | .sta | missing if no converged increment | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `iterations_last_attempt` | residual | number of iterations in the last attempted increment | iterations | .cvg (fallback stdout) | missing if no iteration history | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `resid_last_log10` | residual | log10(residual at last iteration of last attempt) | decades of the solver's normalized residual | .cvg RESID.FORCE(%) | missing if no .cvg or residual <= 0 | Comparable only between runs with the same residual definition (RunLog.residual_definition) and the same convergence controls; never pooled across solvers. |
| `resid_slope_last5` | residual | least-squares slope of log10(residual) vs iteration over the last <=5 iterations of last attempt | decades/iteration (negative = converging) | .cvg RESID.FORCE(%) | missing if fewer than 3 positive residuals | Comparable only between runs with the same residual definition (RunLog.residual_definition) and the same convergence controls; never pooled across solvers. |
| `resid_oscillation_last5` | residual | fraction of sign changes of successive differences of log10(residual) over last <=5 iterations | dimensionless, [0, 1] | .cvg RESID.FORCE(%) | missing if fewer than 3 positive residuals | Comparable only between runs with the same residual definition (RunLog.residual_definition) and the same convergence controls; never pooled across solvers. |
| `resid_best_reduction_last_attempt` | residual | log10(min residual in last attempt / first residual in last attempt) | decades (<= 0) | .cvg RESID.FORCE(%) | missing if fewer than 2 positive residuals | Comparable only between runs with the same residual definition (RunLog.residual_definition) and the same convergence controls; never pooled across solvers. |
| `corr_last_log10` | residual | log10(correction at last iteration of last attempt) | decades of solver's normalized correction | .cvg CORR.DISP(%) | missing if no .cvg or correction <= 0 | Comparable only between runs with the same residual definition (RunLog.residual_definition) and the same convergence controls; never pooled across solvers. |
| `max_correction_rel_last` | residual | largest absolute displacement correction at last iteration / characteristic model length | dimensionless | stdout 'largest correction to disp' + deck bounding box | missing if not printed or no characteristic length | Comparable within a calculation family (same model topology / loading type); scale-free by construction. |
| `contact_change_rate_last5` | contact | mean |delta contact element count| / max(1, mean count) over last <=5 iterations of last attempt | dimensionless | .cvg CONT.EL (fallback stdout) | missing if no contact count history (also missing for models without contact) | Comparable within a calculation family (same model topology / loading type); scale-free by construction. |
| `contact_oscillation_last5` | contact | fraction of sign changes of successive contact-count differences over last <=5 iterations | dimensionless, [0, 1] | .cvg CONT.EL | missing if fewer than 3 contact counts | Comparable within a calculation family (same model topology / loading type); scale-free by construction. |
| `contact_heuristic_msgs_per_iter` | contact | (# 'divergence allowed: ...' contact messages in last attempt) / iterations in last attempt | messages/iteration | stdout | missing if no stdout or no iterations | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `nonpositive_jacobian_msgs` | distortion | count of 'nonpositive jacobian' messages | count | stdout | missing if no stdout | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `linear_solver_failure` | linear_solver | 1 if singular-matrix or iterative-solver non-convergence messages were found, else 0 | indicator | stdout + spooles.out | missing if no stdout | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `nan_residual` | residual | 1 if a NaN residual was printed, else 0 | indicator | stdout | missing if no stdout | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `force_drop_before_failure` | load_path | (max |F| - |F_last|) / max |F| over converged increments of the monitored reaction | dimensionless, [0, 1] | .dat reaction totals (set given by the case context) | missing if no reaction set given or fewer than 3 converged increments | Comparable within a calculation family (same model topology / loading type); scale-free by construction. |
| `term_too_many_cutbacks` | termination | 1 if the run ended with 'too many cutbacks', else 0 | indicator | stdout | missing if no stdout | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `term_increment_below_minimum` | termination | 1 if the run ended with 'increment size smaller than minimum', else 0 | indicator | stdout | missing if no stdout | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `term_max_increments` | termination | 1 if the maximum number of increments was reached, else 0 | indicator | stdout | missing if no stdout | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `term_direct_divergence` | termination | 1 if a fixed-increment (DIRECT) run stopped on divergence, else 0 | indicator | stdout | missing if no stdout | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `term_abnormal_exit_without_message` | termination | 1 if the process exited non-zero without any *ERROR message and was not timed out (crash), else 0 | indicator | return code + stdout | missing if return code unknown | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |
| `timed_out` | resource | 1 if the run was stopped by the wall-clock limit | indicator | executor | never missing for executed runs; missing for imported logs without the field | Comparable across runs of the same solver; across solvers only if the quantity has the same definition. |

## Failure categories (`diagnostics/classify.py`)

Categories describe what the logs show, not the physical cause. Precedence:

1. **none**: every step reached its period in `.sta` and the process exited 0.
2. **infrastructure_or_resource**: wall-clock limit, kill signal, return codes 126/127/137/143, memory-allocation
   message, solver library not linked.
3. **invalid_input_or_model**: an `*ERROR` before the first increment (e.g. `*ERROR in splitline`).
4. **nonlinear_solver_failure**: a termination message (too many cutbacks, increment below minimum, maximum number
   of increments, divergence with fixed increments) or a linear-solver breakdown (singular matrix, PCG failure).
   Upgraded to **physical_instability_suspected** only when the reaction force under displacement control dropped by
   more than 5 % before the failure (negative tangent stiffness). The word *suspected* is deliberate: a force drop
   can also come from contact loss or folding, and a numerical signature is not proof of a physical cause.
5. **unknown**: anything else (e.g. no termination evidence because stdout is missing).
