"""High-level operations shared by the CLI and the local web app.

Everything here reads local files only and never starts a solver; execution is
in :mod:`convergelab.app.jobs` and in ``convergelab recover --execute``.
"""
from __future__ import annotations

import glob
import json
import math
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from ..actions import CATALOG, NUMERICAL_ACTIONS
from . import deck_features as dfeat
from . import preflight as pf
from . import watch_features as wfeat
from .freeze import MODELS_DIR
from .models import Model, load_bundle

WATCH_CHECKPOINTS = tuple(2 ** i for i in range(3, 17))  # 8 ... 65536; beyond 512 = outside training


class Bundle:
    def __init__(self, directory: Optional[str] = None):
        self.directory = os.path.abspath(directory or os.environ.get("CONVERGELAB_MODELS") or MODELS_DIR)
        self.models: Dict[str, Model] = load_bundle(self.directory)
        p = os.path.join(self.directory, "policy_d.json")
        self.policy_doc = json.load(open(p)) if os.path.exists(p) else None
        r = os.path.join(self.directory, "training_report.json")
        self.report = json.load(open(r)) if os.path.exists(r) else {}
        f = os.path.join(self.directory, "FROZEN.json")
        self.frozen = json.load(open(f)) if os.path.exists(f) else None
        self.shipped = self.directory == os.path.abspath(MODELS_DIR)

    def get(self, name: str) -> Optional[Model]:
        return self.models.get(name)


def detect_job(run_dir: str, job: Optional[str] = None) -> str:
    """Job name of a CalculiX run directory: the given one, else the only ``*.sta``/``*.inp`` stem."""
    if job:
        return job
    for ext in ("sta", "cvg", "inp"):
        stems = sorted({os.path.splitext(os.path.basename(p))[0] for p in glob.glob(os.path.join(run_dir, f"*.{ext}"))})
        if len(stems) == 1:
            return stems[0]
        if "job" in stems:
            return "job"
    return "job"


def _clean(v: Any) -> Any:
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {k: _clean(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_clean(x) for x in v]
    return v


# ---------------------------------------------------------------------------- pre-flight
def preflight(deck_path: Optional[str] = None, text: Optional[str] = None, bundle: Optional[Bundle] = None,
              name: Optional[str] = None) -> Dict[str, Any]:
    bundle = bundle or Bundle()
    if text is None:
        with open(deck_path, encoding="latin-1", errors="replace") as fh:
            text = fh.read()
    rep = pf.check(text, os.path.dirname(os.path.abspath(deck_path)) if deck_path else None,
                   bundle.get("preflight_risk"))
    rep["deck"] = name or (os.path.basename(deck_path) if deck_path else "uploaded deck")
    rep["n_lines"] = text.count("\n") + 1
    for r in rep["rules"]:
        if r.get("suggested_action"):
            r["suggested_action_title"] = CATALOG[r["suggested_action"]].title
    rep["verdict"] = verdict_text(rep)
    return _clean(rep)


def verdict_text(rep: Dict[str, Any]) -> Dict[str, str]:
    """Plain-language verdict that names what triggered it (rules and/or the learned score)."""
    errors = [r for r in rep["rules"] if r["level"] == "error"]
    warns = [r for r in rep["rules"] if r["level"] == "warning"]
    risk = rep.get("worst_step_risk")
    oor = any(st.get("risk", {}).get("out_of_training_range") for st in rep.get("steps", []))
    tail = (" The deck is outside the range of the training decks, so treat the score as a rough indication."
            if oor else "")
    if errors:
        return {"level": "error", "text": f"{len(errors)} error(s): the deck cannot finish as written. Fix them "
                                          f"before running."}
    if any(r.get("id") == "no_static_step" for r in rep["rules"]):
        return {"level": "info", "text": "Not checked: no *STATIC step found. The rules and the risk model cover "
                                         "static steps only (is this a complete deck, or a file it includes?)."}
    parts = []
    if warns:
        parts.append(f"{len(warns)} warning(s) about the numerical settings")
    if risk is not None and risk >= 0.5:
        parts.append(f"a high learned risk score ({risk:.2f})")
    if parts:
        return {"level": "warning", "text": "Review before running: " + " and ".join(parts) + "." + tail}
    return {"level": "ok", "text": "No rule fired" + ("" if risk is None else f" and the learned risk score is "
                                                     f"{risk:.2f}") + "." + tail}


# ---------------------------------------------------------------------------- watch / early warning
def early_warning_timeline(run_dir: str, job: Optional[str] = None, bundle: Optional[Bundle] = None,
                           finished: Optional[bool] = None) -> Dict[str, Any]:
    """Early-warning score at every checkpoint the run has passed (what a watcher would have shown)."""
    bundle = bundle or Bundle()
    m = bundle.get("early_warning")
    job = detect_job(run_dir, job)
    incs, its, periods, warns = wfeat.read_run_logs(run_dir, job)
    n = len(its)
    out: Dict[str, Any] = {"job": job, "iterations": n, "increment_attempts": len(incs),
                           "cutbacks": sum(not r.converged for r in incs), "warnings": warns, "points": []}
    if m is None:
        out["note"] = "no early_warning model in the model directory"
        return out
    tau = m.doc.get("operating_threshold")
    out["threshold"] = tau
    first_alarm = None
    # a finished run is scored only at checkpoints it was still running at; a running one at all it has passed
    for k in WATCH_CHECKPOINTS:
        if k > n or (finished and k == n):
            break
        x = wfeat.features(incs, its, k, periods)
        a = m.assess(x, top=4)
        alarm = tau is not None and a["score"] >= tau
        if alarm and first_alarm is None:
            first_alarm = k
        out["points"].append({"iterations": k, "score": a["score"], "alarm": alarm,
                              "outside_training_range": bool(a["out_of_training_range"]),
                              "progress": x["w_progress"], "cutbacks": x["w_cutbacks"],
                              "drivers": a["explanation"]})
    out["first_alarm_at_iterations"] = first_alarm
    if out["points"]:
        out["latest"] = out["points"][-1]
    return _clean(out)


# ---------------------------------------------------------------------------- diagnosis of a run
def _baseline_outcome(run_dir: str, job: str):
    from ..adapters.calculix import CalculiXAdapter
    from ..model import AttemptOutcome
    ad = CalculiXAdapter()
    log = ad.parse_run(run_dir, job)
    rh = ad.reaction_history(run_dir, "PTOP", job=job) if os.path.exists(os.path.join(run_dir, f"{job}.dat")) else None
    sig = ad.extract_signature(log, None, rh or None)
    ver = ad.verify_result(run_dir, log, {})
    o = AttemptOutcome("query:baseline", "query", "baseline", "log_import", run_dir, ver.process_completed,
                       ver.solver_converged, log.return_code, log.wall_time_s, log.cpu_time_s, log.queue_time_s,
                       sig, ver, {"timed_out": bool(log.timed_out)})
    return log, sig, o


def supported_actions(deck_text: str) -> tuple:
    from ..adapters.calculix import CalculiXAdapter
    from ..adapters.calculix.actions import applicability
    from ..adapters.calculix.adapter import _probe
    try:
        lin = _probe(CalculiXAdapter().executable)["linear_solvers"]
    except Exception:  # no solver installed: assume the default solver set
        lin = ("SPOOLES",)
    return tuple(a for a in NUMERICAL_ACTIONS if applicability(deck_text, a, lin)[0])


def case_inputs(sig, deck_text: Optional[str], deck_dir: Optional[str]) -> Dict[str, Any]:
    """Inputs of the action-success / recoverability models: signature (s_*) + deck (d_*) features."""
    from ..diagnostics.features import FEATURE_NAMES
    x: Dict[str, Any] = {}
    for n in FEATURE_NAMES:
        fv = sig.features.get(n) if sig else None
        x[f"s_{n}"] = None if fv is None or fv.missing else float(fv.value)
    if deck_text:
        x.update({f"d_{k}": v for k, v in dfeat.extract(deck_text, deck_dir).vector().items()})
    return x


_ACTION_LIST = re.compile(r"\[('[a-z_]+'(?:, '[a-z_]+')*)\]")


def readable_reason(why: Any) -> Any:
    """Display form of a policy reason: a Python list of action ids becomes the action titles in order.

    Only the text shown to people changes; the policies (frozen code) are untouched.
    """
    if not isinstance(why, str):
        return why

    def titles(m: "re.Match[str]") -> str:
        ids = re.findall(r"'([a-z_]+)'", m.group(1))
        if not all(i in CATALOG for i in ids):
            return m.group(0)
        return "(" + " > ".join(CATALOG[i].title for i in ids) + ")"

    return _ACTION_LIST.sub(titles, why)


def diagnose(run_dir: str, job: Optional[str] = None, deck_path: Optional[str] = None,
             bundle: Optional[Bundle] = None, budget=None) -> Dict[str, Any]:
    from ..budget import Ledger
    from ..experiments.evaluate import load_budget
    from ..policies import FixedSequencePolicy, RulePolicy
    from ..policies.base import CaseState
    from ..policies.learned import LearnedPolicy
    bundle = bundle or Bundle()
    budget = budget or load_budget()
    job = detect_job(run_dir, job)
    log, sig, base = _baseline_outcome(run_dir, job)
    deck_path = deck_path or os.path.join(run_dir, f"{job}.inp")
    deck_text = open(deck_path, encoding="latin-1", errors="replace").read() if os.path.exists(deck_path) else None
    x = case_inputs(sig, deck_text, os.path.dirname(os.path.abspath(deck_path)))
    out: Dict[str, Any] = {
        "run_dir": os.path.abspath(run_dir), "job": job, "deck": deck_path if deck_text else None,
        "converged": base.solver_converged, "return_code": log.return_code,
        "category": sig.category.value, "category_evidence": sig.category_evidence,
        "terminal_message": sig.terminal_message,
        "increments_converged": len(log.converged_increments), "increment_attempts": len(log.increments),
        "newton_iterations": len(log.iterations), "parse_warnings": log.parse_warnings,
        "features": {n: (None if fv.missing else fv.value) for n, fv in sig.features.items()},
    }
    out["timeline"] = early_warning_timeline(run_dir, job, bundle, finished=True)
    if base.solver_converged:
        out["note"] = ("the run converged: nothing to recover. Verification needs a reference or the checks of "
                       "your own model family (see docs/verification.md)")
        return _clean(out)
    supported = supported_actions(deck_text) if deck_text else NUMERICAL_ACTIONS
    out["supported_actions"] = list(supported)
    rec = bundle.get("recoverability")
    if rec is not None:
        out["recoverability"] = rec.assess(x)
    am = bundle.get("action_success")
    decisions = {}
    pols = [("A", FixedSequencePolicy()), ("B", RulePolicy())]
    if am is not None and bundle.policy_doc and deck_text:
        dpol = LearnedPolicy.from_doc(bundle.policy_doc, am, {"query": x})
        pols.append(("D", dpol))
        out["action_scores"] = [{k: v for k, v in r.items()} for r in dpol.score_actions(x)]
        for r in out["action_scores"]:
            r["supported"] = r["action"] in supported
    for name, pol in pols:
        st = CaseState("query", "unknown", sig.solver, sig.residual_definition, supported, [base], Ledger(budget))
        d = pol.decide(st)
        decisions[name] = {"policy": pol.name, "kind": d.kind, "action_id": d.action_id,
                           "title": CATALOG[d.action_id].title if d.action_id else None,
                           "why": readable_reason(d.rationale.get("why_ranked") or d.rationale.get("reason")),
                           "rules_fired": d.rationale.get("rules_fired"), "abstained": d.abstained,
                           "limitations": d.rationale.get("known_limitations"),
                           "out_of_training_range": d.rationale.get("out_of_training_range")}
    # the recovery loop stops before any policy runs for these categories (orchestrator guard):
    # show what would really happen, and keep each policy's own proposal for reference
    from ..orchestrator import _guard
    g = _guard(base)
    if g:
        out["guard"] = g
        for d in decisions.values():
            own = d["title"] or ("stop" if d["kind"] != "run" else d["action_id"])
            d.update({"kind": "stop", "action_id": None, "title": None, "policy_alone": own,
                      "why": f"recovery loop guard: {g} (the policy alone would propose: {own})"})
    out["decisions"] = decisions
    if not deck_text:
        out["note"] = "no input deck found: deck features, action support and policy D are unavailable"
    return _clean(out)


def preview(deck_path: str, action: str) -> Dict[str, Any]:
    from ..adapters.calculix import CalculiXAdapter
    plan = CalculiXAdapter().prepare_recovery(deck_path, action)
    return {"action": action, "title": CATALOG[action].title, "category": CATALOG[action].category,
            "applicable": plan.applicable, "reason": plan.reason, "mode": plan.mode, "diff": plan.diff or ""}


def model_cards(bundle: Optional[Bundle] = None, holdout: Optional[Dict[str, Any]] = None) -> List[Dict[str, Any]]:
    bundle = bundle or Bundle()
    out = []
    for name, m in sorted(bundle.models.items()):
        tr = bundle.report.get("tasks", {}).get(name, {})
        cv = tr.get("oof_selected_uncalibrated") or tr.get("oof")
        card = {"name": name, "kind": m.kind, "label": m.card.get("label"), "selected": m.card.get("selected"),
                "inputs": len(m.inputs), "n_training_rows": m.card.get("n_training_rows"),
                "n_training_groups": m.card.get("n_training_groups"), "trained_on": m.card.get("trained_on"),
                "sha256_16": m.sha256()[:16], "baseline": name.startswith("baseline_"),
                "operating_threshold": m.doc.get("operating_threshold"),
                "cv": {k: cv.get(k) for k in ("brier", "log_loss", "auc", "ece", "prevalence")} if cv else None}
        if holdout and name in holdout:
            card["holdout"] = holdout[name]
        out.append(card)
    return _clean(out)


def describe_feature(name: str) -> str:
    """Human-readable description of a model input name (d_*, s_*, w_*, a_*)."""
    from ..diagnostics.features import FEATURES
    if name.startswith("d_") and name[2:] in dfeat.DECK_FEATURES:
        return "deck: " + dfeat.DECK_FEATURES[name[2:]][0]
    if name.startswith("s_") and name[2:] in FEATURES:
        return "failed run: " + FEATURES[name[2:]].formula
    if name in wfeat.WATCH_FEATURES:
        return "log so far: " + wfeat.WATCH_FEATURES[name]
    if name.startswith("a_") and name[2:] in CATALOG:
        return "action: " + CATALOG[name[2:]].title
    return name


# ---------------------------------------------------------------------------- folders (batch check / triage)
BATCH_LIMIT = 2000


def _walk(top: str):
    """os.walk in sorted order, without hidden directories (.git, .cache, ...)."""
    for root, dirs, files in os.walk(top):
        dirs[:] = sorted(d for d in dirs if not d.startswith("."))
        yield root, sorted(files)


def expand_decks(paths: List[str], limit: Optional[int] = None) -> Tuple[List[str], List[str]]:
    """Deck files from files and folders (folders: every *.inp below them, sorted; hidden folders skipped).

    Files that another deck of the set pulls in with *INCLUDE are not checked on their
    own: they are fragments, not decks.  With ``limit``, the search stops once more than
    ``limit`` files are found (the caller reports the folder as too large).
    Returns (decks, skipped include files)."""
    found: List[str] = []
    for p in paths:
        if os.path.isdir(p):
            for root, files in _walk(p):
                found += [os.path.join(root, f) for f in files if f.lower().endswith(".inp")]
                if limit is not None and len(found) > limit:
                    break
        elif os.path.isfile(p):
            found.append(p)
        else:
            raise FileNotFoundError(p)
    found = list(dict.fromkeys(os.path.abspath(f) for f in found))
    included = set()
    for f in found:
        with open(f, encoding="latin-1", errors="replace") as fh:
            for line in fh:
                m = dfeat._INCLUDE.match(line)
                if m:
                    included.add(os.path.abspath(os.path.join(os.path.dirname(f), m.group(1).strip().strip('"'))))
    return [f for f in found if f not in included], [f for f in found if f in included]


def check_row(deck: str, bundle: Bundle) -> Dict[str, Any]:
    """One line of a folder check: verdict, worst-step risk, rule counts, first finding."""
    try:
        rep = preflight(deck, bundle=bundle)
    except Exception as exc:  # one unreadable deck must not stop the batch
        return {"deck": deck, "verdict": "unreadable", "risk": None, "errors": None, "warnings": None,
                "inputs_outside_training": None, "first_finding": f"{type(exc).__name__}: {exc}"}
    rules = rep["rules"]
    risk = rep.get("worst_step_risk")
    oor = max((len(st.get("risk", {}).get("out_of_training_range") or []) for st in rep["steps"]), default=0)
    first = next((r for r in rules if r["level"] == "error"), None) or next(
        (r for r in rules if r["level"] == "warning"), None)
    return {"deck": deck, "verdict": rep["verdict"]["level"], "risk": None if risk is None else round(risk, 4),
            "errors": sum(r["level"] == "error" for r in rules), "warnings": sum(r["level"] == "warning" for r in rules),
            "inputs_outside_training": oor, "first_finding": first["title"] if first else ""}


CHECK_ORDER = {"error": 0, "unreadable": 1, "warning": 2, "info": 3, "ok": 4}


def sort_check_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Errors first, then the highest learned risk."""
    return sorted(rows, key=lambda r: (CHECK_ORDER.get(r["verdict"], 5), -(r["risk"] or 0), r["deck"]))


def expand_runs(paths: List[str], limit: Optional[int] = None) -> List[Tuple[str, str]]:
    """(run directory, job) pairs: every directory at or below the given ones that holds a *.sta file
    (one pair per job when a directory holds several; hidden folders skipped).  With ``limit``, the
    search stops once more than ``limit`` runs are found."""
    out: List[Tuple[str, str]] = []
    for p in paths:
        if not os.path.isdir(p):
            raise NotADirectoryError(p)
        for root, files in _walk(p):
            out += [(root, f[:-4]) for f in files if f.lower().endswith(".sta")]
            if limit is not None and len(out) > limit:
                break
    return list(dict.fromkeys((os.path.abspath(r), j) for r, j in out))


def diagnose_row(run_dir: str, job: str, bundle: Bundle, budget=None) -> Dict[str, Any]:
    """One line of a folder triage: state, category, recoverability, next step of policies B and D."""
    row: Dict[str, Any] = {"run_dir": run_dir, "job": job}
    try:
        d = diagnose(run_dir, job, None, bundle, budget)
    except Exception as exc:  # one unreadable run must not stop the batch
        return {**row, "state": "unreadable", "note": f"{type(exc).__name__}: {exc}"}
    dec = d.get("decisions") or {}
    tl = d.get("timeline") or {}
    return {**row, "state": "converged" if d["converged"] else "failed", "category": d["category"],
            "recoverability": None if not d.get("recoverability") else round(d["recoverability"]["score"], 4),
            "policy_B_next": (dec.get("B") or {}).get("action_id") or ("stop" if "B" in dec else ""),
            "policy_D_next": (dec.get("D") or {}).get("action_id") or ("stop" if "D" in dec else ""),
            "first_alarm_at_iterations": tl.get("first_alarm_at_iterations"),
            "newton_iterations": d.get("newton_iterations"), "deck_found": bool(d.get("deck")),
            "note": d.get("terminal_message") or ""}


def sort_run_rows(rows: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    """Failed runs first, the most recoverable at the top."""
    return sorted(rows, key=lambda r: ({"failed": 0, "unreadable": 1, "converged": 2}[r["state"]],
                                       -(r.get("recoverability") or 0), r["run_dir"], r["job"]))
