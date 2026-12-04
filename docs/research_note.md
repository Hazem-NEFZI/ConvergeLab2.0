# Research note: prior art and positioning

**Status: an experimental, failure-signature-guided recovery workflow.** This
note explains why the work is not presented as a new method.

## Sources and how they were accessed

The execution environment's network policy blocked several sites (HTTP 403 from
the proxy for petsc.org, doc.comsol.com, pmc.ncbi.nlm.nih.gov and arxiv.org).
Each source below says how it was read.

| # | source | access |
|---|---|---|
| 1 | PETSc users manual, chapter "SNES: Nonlinear Solvers" (`doc/manual/snes.md`) | **read in full** from the PETSc source repository (gitlab.com/petsc/petsc, main branch, December 2026) |
| 2 | PETSc `SNESConvergedReason` (enum and documentation in `include/petscsnes.h`) | **read in full** from the same repository |
| 3 | COMSOL documentation on solving contact problems | search-result summaries only (site blocked) |
| 4 | PMC13277628: *Data-driven linear solver selection and performance tuning for multiphysics simulations in porous media* (2026; DOI 10.1007/s44207-026-00013-y; arXiv 2510.04920) | search-result summaries and abstract only (PMC and arXiv blocked) |
| 5 | CalculiX ccx 2.11 manual (local copy from the Debian documentation package) | **read** (relevant sections: contact, `*CONTROLS`, `*STATIC`, `*RESTART`, output) |
| 6 | Abaqus documentation on contact convergence troubleshooting | search-result summaries only |
| 7 | Rice (1976) *The algorithm selection problem*, Advances in Computers 15 | known reference, not re-read |
| 8 | Xu, Hutter, Hoos, Leyton-Brown (2008) *SATzilla: portfolio-based algorithm selection for SAT*, JAIR 32 | known reference, not re-read |
| 9 | Kotthoff (2014) *Algorithm selection for combinatorial search problems: a survey*, AI Magazine 35(3) | known reference, not re-read |
| 10 | Kerschke, Hoos, Neumann, Trautmann (2019) *Automated algorithm selection: survey and perspectives*, Evolutionary Computation 27(1) | known reference, not re-read |
| 11 | Brune, Knepley, Smith, Tu (2015) *Composing scalable nonlinear algebraic solvers*, SIAM Review 57(4) | known reference, not re-read |
| 12 | Bhowmick, Eijkhout, Freund, Fuentes, Keyes: machine-learning selection of sparse linear solvers (mid-2000s papers) | known line of work; bibliographic details **not re-verified** in this session |
| 13 | learned time-step / increment control in reservoir simulation (SPE 2025 contribution found by search) | search result only; not read |

## What the sources establish

* **Structured termination reasons exist in some solver libraries.** PETSc's
  `SNESConvergedReason` reports *why* a nonlinear solve stopped (for example
  `SNES_DIVERGED_LINEAR_SOLVE`, `SNES_DIVERGED_FUNCTION_NANORINF`,
  `SNES_DIVERGED_MAX_IT`, `SNES_DIVERGED_LINE_SEARCH`, `SNES_DIVERGED_LOCAL_MIN`,
  `SNES_DIVERGED_DTOL`, domain errors). CalculiX has no such enum: its reasons
  are free-text messages, which ConvergeLab maps to normalized kinds with
  regular expressions (`adapters/calculix/parsers.py`). Commercial solvers
  differ again; this is why every adapter declares its residual definition and
  why histories of different solvers are never pooled.
* **Nonlinear-solver robustness is usually addressed inside the solver**: line
  searches (e.g. backtracking `SNESLINESEARCHBT`), trust regions
  (`SNESNEWTONTR`), quasi-Newton, nonlinear Krylov acceleration (NGMRES,
  Anderson), FAS, nonlinear domain decomposition and *composition* of solvers
  (`SNESCOMPOSITE`, nonlinear preconditioning; Brune et al. 2015). ConvergeLab
  works one level higher: it cannot change the Newton algorithm of a closed
  solver, only the documented increment/iteration controls between runs.
* **Engineering guidance is checklist-based.** Vendor guidance for contact
  convergence (COMSOL, Abaqus; summaries only) lists remedies such as load
  ramping, smaller increments, contact stabilization, penalty adjustment and
  initial adjustments. Many of these change the model (penalty, stabilization,
  offsets); ConvergeLab keeps them in a separate, manual, preview-only category.
* **Selecting a solver configuration from problem features is established.**
  Algorithm selection (Rice 1976) with per-instance features and portfolios
  (SATzilla; surveys by Kotthoff and Kerschke et al.) is a mature field;
  nearest-neighbour selection is one of its standard baselines. In numerical
  computing, learning-based selection of sparse *linear* solvers has been
  studied for about two decades (Bhowmick et al.), and source 4 applies
  data-driven selection and tuning of linear solvers to multiphysics porous-media
  simulations (per its abstract).

## Distinctions kept explicit

* **Linear-solver selection vs nonlinear recovery.** Sources 4 and 12 choose a
  linear solver/preconditioner to solve each linear system faster or more
  reliably. ConvergeLab reacts to a *failed nonlinear incremental analysis*
  (Newton/cutback failure, contact chattering, distortion) and chooses a rerun
  action under a budget, with mandatory result verification. Only one of its
  seven actions touches the linear solver, and in this CalculiX build that
  action is largely ineffective for frictional (asymmetric) systems and once
  produced a "converged" NaN result.
* **Generic benchmark vs industrial models.** The benchmark is 2D plane-strain
  compression of rubber-like blocks and rings against a rigid-like platen with
  penalty contact and Coulomb friction. Industrial models often involve
  reinforced composites, nearly incompressible materials, 3D geometry,
  preloads, several contact zones and multi-step loading. None of that is
  modelled. Nothing measured here transfers to industrial models without new
  data.

## Positioning

ConvergeLab applies known ideas -- feature-based algorithm selection,
nearest-neighbour ranking with abstention, budgeted sequential retries -- to the
recovery of failed nonlinear FE runs, and adds engineering safeguards
(physics freeze, immutable runs, verification states, grouped evaluation).
Within the limited search possible here (several key sources blocked), no
source was found that evaluates failure-signature-guided selection of *rerun
recovery actions* for contact FE analyses with verified outcomes, but the
search was too limited to support a novelty claim, and none is made.
