# Verification

Four states are kept apart for every attempt:

| state | meaning |
|---|---|
| process completed | exit code 0 and not killed |
| solver converged | every step reached its period according to `.sta` |
| `verification_passed` | converged **and** every required check passed |
| `verification_failed` | converged but at least one required check failed (a "converged but wrong" result) |
| `converged_verification_incomplete` | converged, no required check failed, but at least one required check could not be evaluated. **Never counted as a recovery.** |
| `not_applicable` | not converged |

A model supplied from outside the benchmark has no configured physical checks,
so its converged runs are always "converged, verification incomplete".

## Benchmark checks (`verification/compression.py`)

Tolerances: `src/convergelab/data/tolerances.yaml`, fixed before the policy
comparison, hash stored with every result.

| check | required | definition | tolerance |
|---|---|---|---|
| `solver_reports_convergence` | yes | `.sta` | - |
| `finite_results` | yes | no NaN/Inf among printed platen travel, reaction and displacements | 0 |
| `target_displacement_reached` | yes | final platen travel vs imposed travel | 1e-6 relative |
| `global_equilibrium` | yes | platen reaction vs reaction on the symmetry plane y = 0 | 1 % |
| `final_force_vs_reference` | yes | final reaction vs refined reference | 2 % |
| `force_displacement_curve_vs_reference` | yes | max deviation over printed increments, relative to the final reference force | 3 % |
| `analytic_homogeneous_compression` | yes, frictionless block only | reaction vs closed-form plane-strain Neo-Hooke solution | 1 % |
| `element_validity_min_detF` | yes | min det(F) at 2x2 Gauss points of all rubber elements | >= 0.2 |
| `contact_penetration` | yes | max slave-node penetration of the deformed platen face / element size | <= 0.1 |
| `no_inner_self_penetration` | yes, ring | inner-surface nodes stay off the symmetry planes (self-contact is not modelled) | > 0 |
| `strain_energy_vs_reference` | yes | stored energy computed from the nodal displacement field (Neo-Hooke; Saint Venant-Kirchhoff for the ring band), same post-processing for attempt and reference | 3 % |
| `work_vs_stored_energy` | no (informational, block only) | trapezoidal external work vs computed stored energy | - |

Two findings while building these checks are part of the result:

* CalculiX's own internal-energy output (`ELSE`) is **accumulated incrementally**
  in nonlinear analyses (manual, `*EL PRINT`), so it depends on the increment
  sizes: a correct one-increment frictionless solution differed by 51 % from the
  reference. The energy check therefore recomputes the stored energy from the
  displacement field. For the bending-dominated ring, bilinear post-processing
  of the nodal field contains parasitic shear (the incompatible modes of C3D8I
  are not output), so the computed value is a consistent *displacement-field
  norm* rather than the physical energy; the informational work check is
  limited to the block family for that reason.
* `linear_solver_alt` (ITERATIVE CHOLESKY) produced a run that CalculiX reported
  as **converged with all forces NaN** (fixture `converged_nan`). The
  `finite_results` check rejects it. Without verification it would have been
  counted as a successful recovery.

## Reference solutions

For each case with at least one converged attempt, the same frozen model is
solved twice with refined increments (`reference_fine`: 0.4 % of the step,
`reference_finer`: 0.2 %, Newton patience controls). The finer run is the
reference. It is **reliable** only if the two agree within one third of the
corresponding tolerances (final force, energy, curve); otherwise every
reference-based check is unavailable and converged attempts of that case are
"converged, verification incomplete".

Frictional contact is path dependent: an attempt with large increments can
converge to a slightly different state than the reference. Such attempts fail
`force_displacement_curve_vs_reference` or `strain_energy_vs_reference` and are
counted as *converged but rejected*, never as recoveries.

## What verification does not cover

Mesh convergence, material model adequacy, and physical validation against
experiments are outside these checks. Passing them on this benchmark says
nothing about a real industrial model.
