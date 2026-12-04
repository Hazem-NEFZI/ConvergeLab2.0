"""Recovery action catalogue (solver-independent descriptions).

Two categories are kept strictly apart:

``numerical``
    Changes only how the solver traverses the *same* frozen problem
    (increment control, Newton patience/cutback rules, line search bounds,
    linear solver choice).  Policies may execute these automatically if the
    adapter supports them and the case allowlist permits them.  Note that
    increment size can still change a path-dependent (frictional) solution,
    which is why every recovered result must pass verification.

``physics_altering``
    Changes the physical model (contact compliance, contact discretization,
    friction, stabilization, target load, tolerances, analysis type).  These
    are listed so that an engineer can *preview* them, but the orchestrator
    refuses to execute them automatically; they belong to a separate,
    manually reviewed experimental category.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, Tuple

NUMERICAL = "numerical"
PHYSICS_ALTERING = "physics_altering"


@dataclass(frozen=True)
class ActionSpec:
    action_id: str
    title: str
    category: str
    description: str
    rationale: str
    prior_cost_factor: float  # documented a-priori guess of cost relative to the baseline attempt (not measured)
    limitations: Tuple[str, ...] = ()


CATALOG: Dict[str, ActionSpec] = {a.action_id: a for a in [
    ActionSpec(
        "inc_conservative", "Conservative automatic incrementation", NUMERICAL,
        "Initial increment <= 2% of the step, maximum increment 5%, minimum 1e-5, up to 1000 increments.",
        "Smaller increments keep each Newton problem closer to the previous converged state; in CalculiX "
        "face-to-face contact the slave/master matching is frozen within an increment, so large deformation "
        "'may require small increments' (CalculiX manual, face-to-face penalty contact).",
        3.0,
        ("Increases the number of increments; does not help if the failure is a genuine limit point or a model error.",
         "Changes the increment path; frictional results remain path dependent and must be verified.")),
    ActionSpec(
        "inc_very_conservative", "Very conservative automatic incrementation", NUMERICAL,
        "Initial increment 0.5% of the step, maximum 1%, minimum 1e-6, up to 3000 increments.",
        "Last-resort increment refinement for strongly nonlinear contact evolution.",
        8.0,
        ("Expensive: at least 100 increments.",)),
    ActionSpec(
        "newton_patience", "More Newton iterations and cutbacks per increment", NUMERICAL,
        "*CONTROLS TIME INCREMENTATION: I0 4->8, IR 8->12, IC 16->30, IL 10->12, IA (max cutbacks) 5->10; "
        "convergence tolerances (FIELD) unchanged; INC >= 500.",
        "Contact status changes can make residuals rise temporarily before converging; the default divergence "
        "checks may abandon such increments too early.",
        1.5,
        ("Iterations beyond I_P use CalculiX's documented alternative residual tolerance R_P (default 2%), as they "
         "already do by default after iteration 9; tolerances themselves are not changed.",)),
    ActionSpec(
        "inc_conservative_patience", "Conservative incrementation + Newton patience", NUMERICAL,
        "Combination of inc_conservative and newton_patience.",
        "Combines the two most common remedies.", 4.0),
    ActionSpec(
        "fixed_increments", "Fixed increments (no automatic cutback)", NUMERICAL,
        "*STATIC,DIRECT with 100 equal increments (1% of the step).",
        "A uniform, predetermined increment path avoids the extrapolation/cutback sequence of automatic "
        "incrementation; the solver stops on the first divergent increment.",
        4.0,
        ("Fails without retry if any increment diverges.",)),
    ActionSpec(
        "line_search_wide", "Wider line-search bounds", NUMERICAL,
        "*CONTROLS LINE SEARCH: minimum scaling 0.25 -> 0.05 (maximum unchanged 1.01).",
        "Stronger damping of Newton corrections; in CalculiX the line search only acts for face-to-face penalty "
        "contact.",
        1.2,
        ("Only applicable to SURFACE TO SURFACE contact in CalculiX.",)),
    ActionSpec(
        "linear_solver_alt", "Alternative linear solver configuration", NUMERICAL,
        "*STATIC,SOLVER=ITERATIVE CHOLESKY (if the build provides it).",
        "Rules out direct-solver breakdown (e.g. SPOOLES 'matrix found to be singular').",
        1.5,
        ("CalculiX 2.21 warns that iterative Cholesky cannot be used for asymmetric (frictional) systems and "
         "then uses SPOOLES; observed to change the cutback sequence, not the linear algebra.",)),
    # ------------------------------------------------------------ manual review only
    ActionSpec(
        "contact_penalty_soften", "Soften contact penalty (x0.1)", PHYSICS_ALTERING,
        "Divide the pressure-overclosure slope by 10.",
        "Reduces stiffness jumps at contact status changes but increases penetration: changes the model.",
        1.0, ("Changes contact compliance and results; requires validation.",)),
    ActionSpec(
        "contact_node_to_surface", "Switch to node-to-surface contact", PHYSICS_ALTERING,
        "TYPE=NODE TO SURFACE instead of SURFACE TO SURFACE.",
        "Different contact discretization; changes pressure distribution and results.",
        1.0, ("Changes the contact formulation; requires validation.",)),
    ActionSpec(
        "remove_friction", "Remove friction", PHYSICS_ALTERING,
        "Delete the *FRICTION card.", "Changes the physics. Never automatic.", 1.0,
        ("Changes the physical problem.",)),
]}

NUMERICAL_ACTIONS = tuple(a for a, s in CATALOG.items() if s.category == NUMERICAL)
