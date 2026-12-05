"""ConvergeLab command-line interface.

All commands work locally; nothing is uploaded anywhere.  Commands that would
execute a solver on a user-supplied model default to dry-run: they show the
proposed action and the exact input diff, and only execute with ``--execute``.
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import textwrap
from typing import Any, List, Optional

from .. import __version__


# ---------------------------------------------------------------------------- helpers
def _print_json(obj: Any) -> None:
    print(json.dumps(obj, indent=2, default=str))


def _load_run(path: str, job: str, family: Optional[str]):
    """Parse a CalculiX run directory or a JSON/CSV import file -> (adapter, RunLog, signature)."""
    from ..adapters.calculix import CalculiXAdapter
    from ..adapters.log_import import LogImportAdapter
    if os.path.isfile(path) and path.endswith(".json"):
        ad = LogImportAdapter()
        log = ad.parse_run(path)
        return ad, log, ad.extract_signature(log, family)
    ad = CalculiXAdapter()
    log = ad.parse_run(path, job)
    rh = ad.reaction_history(path, "PTOP", job=job) if os.path.exists(os.path.join(path, f"{job}.dat")) else None
    return ad, log, ad.extract_signature(log, family, rh or None)


def _signature_text(sig) -> str:
    from ..diagnostics.features import FEATURES
    lines = [f"solver: {sig.solver} {sig.solver_version or ''}".rstrip(),
             f"residual definition: {sig.residual_definition}",
             f"category: {sig.category.value}  (log evidence, not proof of a physical cause)"]
    lines += [f"  - {e}" for e in sig.category_evidence]
    if sig.terminal_message:
        lines.append(f"terminal message: {sig.terminal_message}")
    lines.append("features (missing values are shown with the reason; never imputed):")
    for n, fv in sig.features.items():
        unit = FEATURES[n].units if n in FEATURES else ""
        val = f"{fv.value:.4g}" if not fv.missing else f"missing ({fv.missing_reason})"
        lines.append(f"  {n:38s} {val:28s} {unit}")
    return "\n".join(lines)


def _card_text(dec) -> str:
    r = dec.rationale
    if dec.kind == "stop":
        out = [f"DECISION: stop -- {r.get('reason')}"]
        if r.get("abstained"):
            out.append(f"  (policy abstained: {r.get('abstain_reason')})")
        return "\n".join(out)
    out = [f"PROPOSED ACTION: {r.get('proposed_action')} -- {r.get('action_title')}",
           f"  what changes : {r.get('action_description')}",
           f"  why ranked   : {r.get('why_ranked')}"]
    sup = r.get("supporting_experiments") or {}
    out.append(f"  support      : {sup.get('count', 0)} comparable experiments"
               + (f", {sup.get('verified')} verified" if "verified" in sup else "")
               + (f" ({sup.get('note')})" if sup.get("note") else ""))
    if r.get("abstained"):
        out.append(f"  NOTE         : policy C abstained ({r.get('abstain_reason')}); fixed-sequence fallback")
    out.append(f"  expected cost: {r.get('estimated_cost_s') if r.get('estimated_cost_s') is not None else 'unknown'}"
               f" ({r.get('cost_basis')})")
    out.append("  limitations  :")
    out += [f"    - {x}" for x in r.get("known_limitations", [])]
    out.append("  before accepting a recovered result:")
    out += [f"    - {x}" for x in r.get("verification_requirements", [])]
    ev = r.get("observed_evidence") or {}
    if ev.get("category"):
        out.append(f"  observed evidence: category={ev['category']}; " +
                   ", ".join(f"{k}={v}" for k, v in (ev.get("features") or {}).items() if v is not None))
    return "\n".join(out)


def _make_policy(name: str, history_db: Optional[str], budget):
    from ..policies import FixedSequencePolicy, HistoryConfig, HistoryPolicy, RulePolicy
    n = name.upper()
    if n == "A":
        return FixedSequencePolicy()
    if n == "B":
        return RulePolicy()
    if n == "C":
        if not history_db or not os.path.exists(history_db):
            raise SystemExit("policy C needs --history <database with an executed action matrix>")
        from ..database import Store
        from ..experiments.evaluate import load_cases, recovery_cases, training_examples
        cases, _ = load_cases(Store(history_db))
        pol = HistoryPolicy(HistoryConfig()).fit(training_examples(cases, recovery_cases(cases)),
                                                 budget.per_attempt_timeout_s)
        pol.freeze()
        return pol
    raise SystemExit(f"unknown policy {name!r} (A, B or C)")


def _supported(deck: Optional[str]) -> tuple:
    from ..actions import NUMERICAL_ACTIONS
    if not deck:
        return ()
    from ..adapters.calculix.actions import applicability
    from ..adapters.calculix.adapter import _probe
    from ..adapters.calculix import CalculiXAdapter
    text = open(deck, encoding="latin-1").read()
    lin = _probe(CalculiXAdapter().executable)["linear_solvers"]
    return tuple(a for a in NUMERICAL_ACTIONS if applicability(text, a, lin)[0])


def _budget(path: Optional[str]):
    from ..experiments.evaluate import load_budget
    return load_budget(path)


# ---------------------------------------------------------------------------- commands
def cmd_info(a) -> int:
    from ..adapters import get_adapter
    caps = {n: get_adapter(n).inspect_capabilities().to_dict() for n in ("calculix", "log_import", "template")}
    if a.json:
        _print_json(caps)
        return 0
    for n, c in caps.items():
        print(f"[{n}] solver={c['solver']} version={c['solver_version']} executable={c['executable']} "
              f"tested={c['tested']}")
        print(f"   log-only analysis={c['log_only_analysis']} full rerun={c['full_rerun']} "
              f"restart={c['restart_from_checkpoint']} monitoring={c['monitoring_during_execution']} "
              f"online intervention={c['online_intervention']}")
        print(f"   after restart: {c['settings_change_after_restart']}")
        print(f"   linear solvers: {c['linear_solvers']}  supported actions: {c['supported_actions']}")
        for note in c["notes"]:
            print("   - " + textwrap.shorten(note, 150))
    return 0


def cmd_analyze(a) -> int:
    _ad, log, sig = _load_run(a.run, a.job, a.family)
    if a.json:
        _print_json({"signature": sig.to_dict(), "parse_warnings": log.parse_warnings})
        return 0
    print(_signature_text(sig))
    if log.parse_warnings:
        print("parse warnings:")
        for w in log.parse_warnings:
            print("  - " + w)
    return 0


def cmd_import(a) -> int:
    from ..database import Store
    from ..model import AttemptOutcome
    ad, log, sig = _load_run(a.run, a.job, a.family)
    ver = ad.verify_result(a.run, log, {}) if not a.run.endswith(".json") else ad.verify_result(a.run, log, {})
    st = Store(a.db)
    cid = a.case_id or os.path.splitext(os.path.basename(os.path.normpath(a.run)))[0]
    st.add_case(cid, a.family or "imported", a.group or cid, log.solver, None, None, None, None, "imported")
    o = AttemptOutcome(f"{cid}:import:{len(st.attempts(cid))}", cid, "import", "log_import", os.path.abspath(a.run),
                       ver.process_completed, ver.solver_converged, log.return_code, log.wall_time_s,
                       log.cpu_time_s, log.queue_time_s, sig, ver)
    if st.has_attempt(cid, "import", "import"):
        raise SystemExit(f"case {cid!r} already has an imported run (use --case-id to import under another id)")
    st.add_attempt(o, "import")
    print(f"imported {a.run} as case {cid!r} into {a.db}: category={sig.category.value}, "
          f"verification={ver.state.value}")
    return 0


def cmd_recommend(a) -> int:
    from ..budget import Ledger
    from ..model import AttemptOutcome
    from ..policies.base import CaseState
    budget = _budget(a.budget)
    ad, log, sig = _load_run(a.run, a.job, a.family)
    base = AttemptOutcome("query:baseline", "query", "baseline", "log_import", a.run, log.return_code == 0,
                          False, log.return_code, log.wall_time_s, log.cpu_time_s, log.queue_time_s, sig, None)
    supported = _supported(a.deck)
    if not supported:
        print("note: no deck given (--deck) -- support of actions unknown; showing the ranking only.",
              file=sys.stderr)
        from ..actions import NUMERICAL_ACTIONS
        supported = NUMERICAL_ACTIONS
    pol = _make_policy(a.policy, a.history, budget)
    state = CaseState("query", a.family or "unknown", sig.solver, sig.residual_definition, supported, [base],
                      Ledger(budget))
    dec = pol.decide(state)
    if a.json:
        _print_json({"kind": dec.kind, "action_id": dec.action_id, "rationale": dec.rationale})
        return 0
    print(f"policy {pol.name}" + (f" (frozen {pol.frozen_hash})" if getattr(pol, "frozen_hash", None) else ""))
    print(f"failure category: {sig.category.value}")
    print(_card_text(dec))
    if dec.kind == "run" and a.deck:
        print(f"\npreview with: convergelab preview {a.deck} --action {dec.action_id}")
    return 0


def cmd_preview(a) -> int:
    from ..adapters.calculix import CalculiXAdapter
    plan = CalculiXAdapter().prepare_recovery(a.deck, a.action)
    if not plan.applicable:
        print(f"action {a.action!r} not applicable: {plan.reason}")
        return 2
    print(f"# action {a.action} | mode {plan.mode} | {plan.reason}")
    print("# physics fingerprint unchanged (numerical action)" if plan.diff else "# no change")
    print(plan.diff)
    return 0


def cmd_recover(a) -> int:
    from ..adapters.calculix import CalculiXAdapter
    from ..orchestrator import CaseInfo, LiveExecutor, execute_attempt, run_recovery
    from ..adapters.calculix.parsers import RESIDUAL_DEFINITION
    budget = _budget(a.budget)
    pol = _make_policy(a.policy, a.history, budget)
    ad = CalculiXAdapter()
    cid = a.case_id or os.path.splitext(os.path.basename(a.deck))[0]
    case = CaseInfo(cid, a.family or "unknown", cid, "calculix", RESIDUAL_DEFINITION, _supported(a.deck))
    if not a.execute:
        print("DRY RUN (default): nothing is executed. Add --execute to run the baseline (if needed) and the "
              "recovery loop in fresh, immutable run directories.")
        if a.baseline_run:
            _ad, log, sig = _load_run(a.baseline_run, a.job, a.family)
            from ..budget import Ledger
            from ..model import AttemptOutcome
            from ..policies.base import CaseState
            base = AttemptOutcome("dry:baseline", cid, "baseline", "full_rerun", a.baseline_run, False, False,
                                  log.return_code, log.wall_time_s, log.cpu_time_s, None, sig, None)
            dec = pol.decide(CaseState(cid, case.family, "calculix", RESIDUAL_DEFINITION, case.supported_actions,
                                       [base], Ledger(budget)))
            print(_card_text(dec))
            if dec.kind == "run":
                print(ad.prepare_recovery(a.deck, dec.action_id).diff)
        else:
            print("give --baseline-run <run dir of the failed run> to see the first proposed action and its diff")
        print(f"budget: {budget.to_dict()}")
        return 0
    os.makedirs(a.runs, exist_ok=True)
    ctx = json.load(open(a.verification_context)) if a.verification_context else {}
    if a.baseline_run:
        base = None
        _ad, log, sig = _load_run(a.baseline_run, a.job, a.family)
        from ..model import AttemptOutcome
        ver = ad.verify_result(a.baseline_run, log, ctx)
        base = AttemptOutcome(f"{cid}:baseline", cid, "baseline", "full_rerun", a.baseline_run,
                              ver.process_completed, ver.solver_converged, log.return_code, log.wall_time_s,
                              log.cpu_time_s, log.queue_time_s, sig, ver)
    else:
        base = execute_attempt(ad, a.deck, os.path.join(a.runs, f"{cid}__baseline"), cid, "baseline",
                               budget.per_attempt_timeout_s, case.family, "PTOP" if ctx.get("benchmark") else None,
                               ctx)
        print(f"baseline: converged={base.solver_converged} verification={base.verification.state.value}")
    ex = LiveExecutor(ad, a.deck, a.runs, case, reaction_set="PTOP" if ctx.get("benchmark") else None,
                      verification_context=ctx)
    res = run_recovery(case, base, pol, budget, ex)
    for d in res.decisions:
        print(f"- {d['kind']:7s} {d.get('action_id') or '':28s} -> {d.get('outcome', '')} "
              f"({(d.get('cost_s') or 0):.1f} CPU-s)")
    print(f"final state: {res.final_state} | {res.stop_reason} | cost {res.cost_s:.1f} CPU-s in "
          f"{res.attempts_used} attempts")
    if res.final_state == "converged_verification_incomplete":
        print("A converged result exists but required checks are unavailable for this model: "
              "engineer review required; it is NOT a verified recovery.")
    with open(os.path.join(a.runs, f"{cid}__recovery_summary.json"), "w") as fh:
        json.dump(res.summary(), fh, indent=1, default=str)
    return 0


def cmd_benchmark(a) -> int:
    from ..experiments.cases import build_case_set, smoke_case_set
    from ..experiments.runner import BenchmarkRunner
    if a.case_set == "exp2":
        from ..experiments.cases2 import build_numerics_case_set
        cases = build_numerics_case_set()
    else:
        cases = smoke_case_set() if a.smoke else build_case_set()
    BenchmarkRunner(a.work, cases, a.workers, share_references_by_physics=a.case_set == "exp2").run_pipeline(
        a.stages.split(","))
    return 0


def cmd_compare(a) -> int:
    from ..experiments.evaluate import run_comparison
    r = run_comparison(a.db, a.out, budget=_budget(a.budget), sweeps=not a.no_sweeps, experiment_id=a.experiment_id)
    for k, v in r["summary"].items():
        if "n_cases" in v:
            print(f"{k:32s} verified {v['verified_recoveries']:>4} / {v['n_cases']:<4} "
                  f"total cost {v['total_cost_s']:8.0f} CPU-s")
    print(f"report: {os.path.join(a.out, 'benchmark_report.md')}")
    return 0


def cmd_report(a) -> int:
    from ..experiments.report import write_markdown_report
    r = json.load(open(a.results))
    out = a.out or os.path.join(os.path.dirname(a.results), "benchmark_report.md")
    write_markdown_report(r, out)
    print(out)
    return 0


def cmd_dashboard(a) -> int:
    from ..dashboard.static import build_dashboard
    out = build_dashboard(a.results, a.db, a.out, back_link=a.back_link)
    print(f"dashboard written to {out} (static file, open it locally in a browser)")
    return 0


def cmd_export(a) -> int:
    from ..database import Store
    Store(a.db).export_csv(a.table, a.out)
    print(a.out)
    return 0


def cmd_stage1(a) -> int:
    from ..benchmarks.stage1 import run_all
    r = run_all(a.work, a.out)
    _print_json({k: v.get("status") for k, v in r.items() if isinstance(v, dict) and "status" in v})
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="convergelab", description="Failure-signature-guided recovery workflow for "
                                "nonlinear FE runs (experimental). Local only.")
    p.add_argument("--version", action="version", version=f"convergelab {__version__}")
    sub = p.add_subparsers(dest="cmd", required=True)

    s = sub.add_parser("info", help="adapter capabilities (what each solver adapter can and cannot do)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_info)

    def run_args(s):
        s.add_argument("run", help="CalculiX run directory, or a convergelab-log-v1 JSON file")
        s.add_argument("--job", default="job", help="CalculiX job name (default: job)")
        s.add_argument("--family", default=None, help="calculation family label (e.g. block, ring, crush)")

    s = sub.add_parser("analyze", help="failure signature of a run (category, evidence, features)")
    run_args(s)
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_analyze)

    s = sub.add_parser("import", help="import a run (CalculiX dir or JSON/CSV log) into a local database")
    run_args(s)
    s.add_argument("--db", default="convergelab.sqlite")
    s.add_argument("--case-id")
    s.add_argument("--group", help="base-model group id (keeps variants together in data splits)")
    s.set_defaults(func=cmd_import)

    s = sub.add_parser("recommend", help="recommendation card for a failed run (no execution)")
    run_args(s)
    s.add_argument("--deck", help="the input deck (to know which actions are supported)")
    s.add_argument("--policy", default="B", help="A (fixed), B (rules, default), C (history; needs --history)")
    s.add_argument("--history", help="database with an executed action matrix (for policy C)")
    s.add_argument("--budget", help="budget YAML (default: data/budget_default.yaml)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=cmd_recommend)

    s = sub.add_parser("preview", help="show the exact input change an action would make (dry run)")
    s.add_argument("deck")
    s.add_argument("--action", required=True)
    s.set_defaults(func=cmd_preview)

    s = sub.add_parser("recover", help="recovery loop for a CalculiX deck (dry run unless --execute)")
    s.add_argument("deck")
    s.add_argument("--policy", default="B")
    s.add_argument("--history")
    s.add_argument("--budget")
    s.add_argument("--baseline-run", help="run directory of the failed as-submitted run (else it is run first)")
    s.add_argument("--job", default="job")
    s.add_argument("--family")
    s.add_argument("--case-id")
    s.add_argument("--runs", default="convergelab_runs", help="parent directory for new immutable run dirs")
    s.add_argument("--verification-context", help="JSON with benchmark/reference/tolerances (benchmark models)")
    s.add_argument("--execute", action="store_true", help="actually run the solver (default: dry run)")
    s.set_defaults(func=cmd_recover)

    s = sub.add_parser("benchmark", help="run the CalculiX benchmark pipeline (cases, matrix, references)")
    s.add_argument("--work", default="work/benchmark")
    s.add_argument("--workers", type=int, default=max(1, os.cpu_count() or 1))
    s.add_argument("--smoke", action="store_true", help="4-case smoke version (a few minutes)")
    s.add_argument("--case-set", choices=("exp1", "exp2"), default="exp1",
                   help="exp1: 168-case benchmark; exp2: as-submitted numerics experiment (docs/experiment2_protocol.md)")
    s.add_argument("--stages", default="generate,baseline,matrix,reference,verify")
    s.set_defaults(func=cmd_benchmark)

    s = sub.add_parser("compare", help="compare policies A/B/C on the executed matrix")
    s.add_argument("--db", default="work/benchmark/convergelab.sqlite")
    s.add_argument("--out", default="results")
    s.add_argument("--budget")
    s.add_argument("--no-sweeps", action="store_true")
    s.add_argument("--experiment-id", default="policy-comparison-v1")
    s.set_defaults(func=cmd_compare)

    s = sub.add_parser("report", help="regenerate the markdown report from results JSON")
    s.add_argument("--results", default="results/benchmark_results.json")
    s.add_argument("--out")
    s.set_defaults(func=cmd_report)

    s = sub.add_parser("dashboard", help="write a static local HTML dashboard")
    s.add_argument("--results", default="results/benchmark_results.json")
    s.add_argument("--db", default="work/benchmark/convergelab.sqlite")
    s.add_argument("--out", default="results/dashboard.html")
    s.add_argument("--back-link", help="optional URL of a home page, shown as a link at the top (website copies)")
    s.set_defaults(func=cmd_dashboard)

    s = sub.add_parser("export", help="export a database table to CSV")
    s.add_argument("--db", default="work/benchmark/convergelab.sqlite")
    s.add_argument("--table", default="attempts")
    s.add_argument("--out", required=True)
    s.set_defaults(func=cmd_export)

    s = sub.add_parser("stage1", help="stage-1 solver verification (official example, analytic, Roark)")
    s.add_argument("--work", default="work/stage1")
    s.add_argument("--out", default="results/stage1.json")
    s.set_defaults(func=cmd_stage1)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        rc = a.func(a)
        sys.stdout.flush()  # surface a closed pipe here, not at interpreter exit
        return rc
    except BrokenPipeError:
        # output piped into a command that stopped reading (e.g. `| head`): not an error
        os.dup2(os.open(os.devnull, os.O_WRONLY), sys.stdout.fileno())
        return 0


if __name__ == "__main__":
    sys.exit(main())
