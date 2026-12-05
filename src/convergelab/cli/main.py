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
from typing import Any, List, Optional, Tuple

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
    if sup.get("count") is None and sup.get("note"):
        out.append(f"  support      : {sup['note']}")
    else:
        out.append(f"  support      : {sup.get('count', 0)} comparable experiments"
                   + (f", {sup.get('verified')} verified" if "verified" in sup else "")
                   + (f" ({sup.get('note')})" if sup.get("note") else ""))
    if r.get("abstained"):
        out.append(f"  NOTE         : policy C abstained ({r.get('abstain_reason')}); fixed-sequence fallback")
    ec = r.get("estimated_cost_s")
    out.append(f"  expected cost: {f'{ec:.1f} CPU-s' if isinstance(ec, (int, float)) else 'unknown'}"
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


def _make_policy(name: str, history_db: Optional[str], budget, d_features: Optional[dict] = None,
                 models: Optional[str] = None):
    from ..policies import FixedSequencePolicy, HistoryConfig, HistoryPolicy, RulePolicy
    n = name.upper()
    if n == "D":
        from ..policies.learned import LearnedPolicy
        from ..predict.service import Bundle
        b = Bundle(models)
        if b.get("action_success") is None or not b.policy_doc:
            raise SystemExit(f"policy D needs action_success.json and policy_d.json in {b.directory}")
        return LearnedPolicy.from_doc(b.policy_doc, b.get("action_success"), d_features if d_features is not None
                                      else {})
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
    raise SystemExit(f"unknown policy {name!r} (A, B, C or D)")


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
    feats = None
    if a.policy.upper() == "D":
        if not a.deck:
            raise SystemExit("policy D needs --deck (its scores use features of the input deck)")
        from ..predict.service import case_inputs
        feats = {"query": case_inputs(sig, open(a.deck, encoding="latin-1").read(),
                                      os.path.dirname(os.path.abspath(a.deck)))}
    pol = _make_policy(a.policy, a.history, budget, feats, getattr(a, "models", None))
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
    d_feats: dict = {}
    pol = _make_policy(a.policy, a.history, budget, d_feats, getattr(a, "models", None))
    ad = CalculiXAdapter()
    cid = a.case_id or os.path.splitext(os.path.basename(a.deck))[0]

    def fill_d_features(sig):
        if a.policy.upper() == "D" and sig is not None:
            from ..predict.service import case_inputs
            d_feats[cid] = case_inputs(sig, open(a.deck, encoding="latin-1").read(),
                                       os.path.dirname(os.path.abspath(a.deck)))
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
            fill_d_features(sig)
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
    fill_d_features(base.signature)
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
    from ..experiments.runner import BenchmarkRunner, select_case_set
    cases = select_case_set(a.case_set, a.smoke)
    BenchmarkRunner(a.work, cases, a.workers, share_references_by_physics=a.case_set in ("exp2", "exp3", "exp4")).run_pipeline(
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


# ---------------------------------------------------------------------------- 2.0: predictions
def _bar(p: float, width: int = 20) -> str:
    n = max(0, min(width, int(round(p * width))))
    return "#" * n + "." * (width - n)


def _drivers_text(expl, indent="      ") -> List[str]:
    from ..predict.service import describe_feature
    out = []
    for e in expl or []:
        v = e.get("value")
        vs = f"{v:.4g}" if isinstance(v, (int, float)) else ("missing" if v is None else str(v))
        sign = "raises" if e["contribution"] > 0 else "lowers"
        out.append(f"{indent}{sign} the score {abs(e['contribution']):.2f}: {describe_feature(e['feature'])} = {vs}")
    return out


def _check_batch(a, decks: List[str], skipped: List[str]) -> int:
    import csv
    from ..predict.service import Bundle, check_row, sort_check_rows
    bundle = Bundle(a.models)
    rows = [check_row(d, bundle) for d in decks]
    if a.csv:
        with open(a.csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=list(rows[0]) if rows else ["deck"])
            w.writeheader()
            w.writerows(rows)
    if a.json:
        _print_json({"decks": rows, "skipped_include_files": skipped})
    else:
        rows_sorted = sort_check_rows(rows)
        common = os.path.commonpath(decks) if len(decks) > 1 else os.path.dirname(decks[0])
        print(f"PRE-FLIGHT CHECK of {len(rows)} deck(s) under {common}  (riskiest first)")
        print(f"  {'verdict':10s} {'risk':>5s}  {'err':>3s} {'warn':>4s} {'out':>3s}  deck / first finding")
        for r in rows_sorted:
            risk = "  -  " if r["risk"] is None else f"{r['risk']:5.2f}"
            print(f"  {r['verdict']:10s} {risk}  {r['errors'] if r['errors'] is not None else '-':>3} "
                  f"{r['warnings'] if r['warnings'] is not None else '-':>4} "
                  f"{r['inputs_outside_training'] if r['inputs_outside_training'] is not None else '-':>3}  "
                  f"{os.path.relpath(r['deck'], common)}" + (f"\n{'':33s}{r['first_finding']}" if r["first_finding"] else ""))
        print("  risk: learned failure-risk score of the riskiest step (calibrated on the training decks, not a "
              "guarantee); out: inputs outside the training range")
        if skipped:
            print(f"  {len(skipped)} file(s) skipped because another deck includes them: "
                  + ", ".join(os.path.relpath(f, common) for f in skipped[:5]) + (" ..." if len(skipped) > 5 else ""))
        if a.csv:
            print(f"  table written to {a.csv}")
    return 1 if a.strict and any(r["verdict"] in ("error", "unreadable") for r in rows) else 0


def cmd_check(a) -> int:
    from ..predict.service import Bundle, expand_decks, preflight
    try:
        decks, skipped = expand_decks(a.deck)
    except FileNotFoundError as exc:
        raise SystemExit(f"not found: {exc}")
    if not decks:
        raise SystemExit("no input deck (.inp) found")
    if len(decks) > 1 or a.csv or os.path.isdir(a.deck[0]):
        return _check_batch(a, decks, skipped)
    a.deck = decks[0]
    rep = preflight(a.deck, bundle=Bundle(a.models))
    if a.json:
        _print_json(rep)
        return 0
    v = rep["verdict"]
    print(f"PRE-FLIGHT CHECK: {rep['deck']}  ->  {v['level'].upper()}: {v['text']}")
    if not rep["rules"]:
        print("  no rule fired")
    for r in rep["rules"]:
        print(f"  [{r['level']:7s}] {r['title']}" + (f" (step {r['step']})" if r.get("step") else ""))
        print(f"            {r['evidence']}")
        print(f"            why: {r['why']}")
        if r.get("suggested_action"):
            print(f"            numerical remedy (dry run): convergelab preview {a.deck} --action {r['suggested_action']}")
    for st in rep["steps"]:
        risk = st.get("risk")
        if not risk:
            continue
        print(f"\n  step {st['step']}: learned risk of non-convergence {risk['score']:.2f}  [{_bar(risk['score'])}]")
        print("    (calibrated model score from the training runs, not a guarantee; " + risk["reliability"] + ")")
        for line in _drivers_text(risk["explanation"]):
            print(line)
        for o in risk["out_of_training_range"][:6]:
            print(f"      outside the training range: {o['feature']} = {o['value']:.4g} "
                  f"(training {o['training_min']:.4g} .. {o['training_max']:.4g})")
        if len(risk["out_of_training_range"]) > 6:
            print(f"      ... and {len(risk['out_of_training_range']) - 6} more inputs outside the training range")
    for w in rep["warnings"]:
        print(f"  note: {w}")
    return 1 if v["level"] == "error" and a.strict else 0


def _diagnose_batch(a, runs: List[Tuple[str, str]]) -> int:
    import csv
    from ..predict.service import Bundle, diagnose_row, sort_run_rows
    bundle, budget = Bundle(a.models), _budget(a.budget)
    rows = [diagnose_row(rd, job, bundle, budget) for rd, job in runs]
    if a.csv:
        keys = list(dict.fromkeys(k for r in rows for k in r))
        with open(a.csv, "w", newline="") as fh:
            w = csv.DictWriter(fh, fieldnames=keys)
            w.writeheader()
            w.writerows(rows)
    if a.json:
        _print_json({"runs": rows})
        return 0
    common = os.path.commonpath([r for r, _ in runs]) if len(runs) > 1 else os.path.dirname(runs[0][0])
    failed = [r for r in rows if r["state"] == "failed"]
    print(f"DIAGNOSIS of {len(rows)} run(s) under {common}: {len(failed)} failed, "
          f"{sum(r['state'] == 'converged' for r in rows)} converged, {sum(r['state'] == 'unreadable' for r in rows)} "
          f"unreadable  (failed runs, most recoverable first)")
    print(f"  {'recov':>5s}  {'category':30s} {'policy B next':27s} {'policy D next':27s} run")
    for r in sort_run_rows(rows):
        rec = "  -  " if r.get("recoverability") is None else f"{r['recoverability']:5.2f}"
        cat = r.get("category") or r["state"]
        name = os.path.relpath(r["run_dir"], common) + (f" ({r['job']})" if r["job"] != "job" else "")
        print(f"  {rec}  {cat[:30]:30s} {(r.get('policy_B_next') or '-')[:27]:27s} "
              f"{(r.get('policy_D_next') or '-')[:27]:27s} {name}")
    print("  recov: learned recoverability score (calibrated on training runs, not a guarantee); "
          "details of one run: convergelab diagnose <run_dir>")
    if a.csv:
        print(f"  table written to {a.csv}")
    return 0


def cmd_diagnose(a) -> int:
    from ..predict.service import Bundle, diagnose, expand_runs
    try:
        runs = expand_runs(a.run)
    except NotADirectoryError as exc:
        raise SystemExit(f"not a directory: {exc}")
    if not runs:
        raise SystemExit("no CalculiX run (directory with a .sta file) found")
    if len(a.run) > 1 or len(runs) > 1 or a.csv:
        if a.job or a.deck:
            raise SystemExit("--job and --deck apply to a single run directory")
        return _diagnose_batch(a, runs)
    a.run = a.run[0]
    d = diagnose(a.run, a.job, a.deck, Bundle(a.models), _budget(a.budget))
    if a.json:
        _print_json(d)
        return 0
    print(f"RUN {d['run_dir']} (job {d['job']}): {'converged' if d['converged'] else 'did not converge'}")
    print(f"  category: {d['category']}  (log evidence, not proof of a physical cause)")
    for e in d["category_evidence"]:
        print(f"    - {e}")
    if d.get("terminal_message"):
        print(f"  terminal message: {d['terminal_message']}")
    print(f"  {d['increments_converged']} converged increments, {d['increment_attempts']} attempts, "
          f"{d['newton_iterations']} Newton iterations")
    tl = d["timeline"]
    if tl.get("points"):
        fa = tl.get("first_alarm_at_iterations")
        print(f"  early warning replay: " + ", ".join(f"{p['iterations']}:{p['score']:.2f}" for p in tl["points"]) +
              (f"  -> alarm (>= {tl['threshold']:.2f}) at iteration {fa} of {tl['iterations']}" if fa else
               "  -> no alarm"))
    if d.get("note"):
        print(f"  note: {d['note']}")
    if d.get("recoverability"):
        r = d["recoverability"]
        print(f"\n  recoverability score {r['score']:.2f} [{_bar(r['score'])}]  ({r['reliability']})")
        for line in _drivers_text(r["explanation"][:4]):
            print(line)
    if d.get("action_scores"):
        print("\n  learned success score per numerical action (policy D ranking):")
        for r in d["action_scores"]:
            c = r["median_cost_s"]
            cost = f"median training cost {c:.1f} CPU-s" if c is not None else "no cost estimate"
            print(f"    {r['score']:.2f} [{_bar(r['score'], 10)}] {r['action']:27s} "
                  f"{'' if r['supported'] else '(not applicable to this deck) '}{cost}")
    if d.get("decisions"):
        print("\n  what each policy would try first:")
        for k, v in d["decisions"].items():
            print(f"    {k} ({v['policy']}): {v['kind']} {v['action_id'] or ''}")
            if v.get("why"):
                print("       " + textwrap.shorten(v["why"], 160))
        if a.deck or d.get("deck"):
            print(f"\n  preview a change: convergelab preview {d.get('deck')} --action <action>")
    return 0


def cmd_watch(a) -> int:
    import time
    from ..predict.service import Bundle, early_warning_timeline
    b = Bundle(a.models)
    if b.get("early_warning") is None:
        raise SystemExit(f"no early_warning model in {b.directory}")
    if a.stop_above is not None and a.pid is None:
        raise SystemExit("--stop-above needs --pid (the solver process to stop); without it watch only reports")
    seen = 0
    t0 = time.time()
    print(f"watching {a.run} (Ctrl-C to quit). Advisory only" +
          (f"; will send SIGTERM to pid {a.pid} when the score reaches {a.stop_above}" if a.stop_above else "") + ".")
    while True:
        tl = early_warning_timeline(a.run, a.job, b)
        for p in tl.get("points", [])[seen:]:
            flag = "ALARM" if p["alarm"] else "ok   "
            oor = "  (outside training range)" if p["outside_training_range"] else ""
            print(f"  iteration {p['iterations']:>6}: score {p['score']:.2f} [{_bar(p['score'])}] {flag} "
                  f"progress {p['progress']:.0%} cut-backs {int(p['cutbacks'])}{oor}", flush=True)
            if a.stop_above is not None and p["score"] >= a.stop_above:
                import signal
                os.kill(a.pid, signal.SIGTERM)
                print(f"  score {p['score']:.2f} >= {a.stop_above}: SIGTERM sent to pid {a.pid}")
                return 0
        seen = len(tl.get("points", []))
        done = os.path.exists(os.path.join(a.run, "manifest.json"))
        if a.once or done or (a.timeout and time.time() - t0 > a.timeout):
            if done:
                print("  run finished (manifest.json written)")
            return 0
        time.sleep(a.interval)


def cmd_models(a) -> int:
    from ..predict import evidence
    from ..predict.service import Bundle, model_cards
    b = Bundle(a.models)
    cards = model_cards(b)
    ev = evidence.for_bundle(evidence.load_summary(), evidence.bundle_hashes(b.directory))
    if a.json:
        _print_json({"directory": b.directory, "frozen": bool(b.frozen), "models": cards, "policy_d": b.policy_doc,
                     "held_out": ev["levels"], "held_out_experiments": [e["id"] for e in ev["current"]]})
        return 0
    print(f"models in {b.directory}" + (" (shipped, frozen)" if b.shipped and b.frozen else ""))
    for c in cards:
        if c["baseline"] and not a.all:
            continue
        cv = c.get("cv") or {}
        auc = cv.get("auc")
        print(f"  {c['name']:18s} {c['label']}")
        print(f"     {c['selected'] or c['kind']}; trained on {c['n_training_rows']} rows from "
              f"{c['n_training_groups']} groups ({', '.join(c['trained_on'] or [])}); grouped-CV "
              f"Brier {cv.get('brier', float('nan')):.3f}, AUC {auc if auc is None else round(auc, 3)}; "
              f"sha256 {c['sha256_16']}")
        lv = ev["levels"].get(c["name"])
        if lv:
            print("     held-out" + (f" ({lv['experiment']})" if lv.get("experiment") else "") + f": {lv['text']}")
    if b.policy_doc:
        print(f"  policy D: beta={b.policy_doc['beta']:g}, p_stop={b.policy_doc['p_stop']:g}")
    print("Model cards: docs/model_cards.md. Held-out results: results/exp3/ and results/exp4/")
    return 0


def cmd_dataset(a) -> int:
    from ..predict.dataset import build
    man = build(a.db, a.out, a.name, a.per_attempt_limit)
    print(f"dataset {a.name}: {man['rows']} written to {a.out}")
    if not man["rows"]["cases"]:
        print("no training row: the dataset builder reads experiment databases written by `convergelab benchmark` "
              "(each case run as submitted, then every applicable numerical action on each failed case, with "
              "verification). Runs added with `convergelab import` have no action runs and no verification, so "
              "they give no rows.", file=sys.stderr)
        return 1
    return 0


def cmd_train(a) -> int:
    from ..predict.train import train_all
    if os.path.abspath(a.out) == os.path.abspath(os.path.join(os.path.dirname(os.path.dirname(__file__)), "models")):
        raise SystemExit("refusing to overwrite the shipped, frozen models; choose another --out directory")
    train_all(a.datasets, a.out)
    print(f"use them with --models {a.out} (or set CONVERGELAB_MODELS={a.out})")
    return 0


def cmd_holdout(a) -> int:
    from ..experiments.evaluate3 import run_holdout
    from ..predict.freeze import MODELS_DIR
    run_holdout(a.test, a.train, a.out, models_dir=a.models or MODELS_DIR, allow_unfrozen=a.allow_unfrozen)
    print(open(os.path.join(a.out, "holdout_report.md")).read())
    return 0


def cmd_app(a) -> int:
    from ..app.server import serve
    return serve(port=a.port, open_browser=not a.no_browser, models=a.models, runs=a.runs,
                 allow_execute=not a.no_execute)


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
    s.add_argument("--policy", default="B", help="A (fixed), B (rules, default), C (history; needs --history), "
                                                 "D (learned; needs --deck)")
    s.add_argument("--models", help="model directory for policy D (default: shipped models)")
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
    s.add_argument("--policy", default="B", help="A, B (default), C (needs --history) or D (learned)")
    s.add_argument("--models", help="model directory for policy D (default: shipped models)")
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
    s.add_argument("--case-set", choices=("exp1", "exp2", "exp3", "exp4"), default="exp1",
                   help="exp1: 168-case benchmark; exp2: as-submitted numerics experiment (docs/experiment2_protocol.md); "
                        "exp3, exp4: held-out test sets (docs/experiment3_protocol.md, docs/experiment4_protocol.md)")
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

    # ------------------------------------------------------------ 2.0
    def models_arg(s):
        s.add_argument("--models", help="model directory (default: the shipped models, or $CONVERGELAB_MODELS)")

    s = sub.add_parser("check", help="pre-flight check of input decks: rules + learned risk (no run)")
    s.add_argument("deck", nargs="+", help="one or more decks or folders (folders: every *.inp below them; "
                                           "files included by another deck are skipped)")
    s.add_argument("--json", action="store_true")
    s.add_argument("--csv", help="write the summary table of all decks to this CSV file")
    s.add_argument("--strict", action="store_true", help="exit code 1 when an error rule fires (for CI scripts)")
    models_arg(s)
    s.set_defaults(func=cmd_check)

    s = sub.add_parser("diagnose", help="diagnose a finished or failed run: category, recoverability, action "
                                        "scores, policy proposals, early-warning replay")
    s.add_argument("run", nargs="+", help="CalculiX run directory; several, or a folder of runs, give a summary "
                                          "table (every directory with a .sta file below it)")
    s.add_argument("--job", default=None, help="job name (default: detected from the *.sta file)")
    s.add_argument("--deck", help="the as-submitted input deck (default: <run>/<job>.inp)")
    s.add_argument("--budget")
    s.add_argument("--json", action="store_true")
    s.add_argument("--csv", help="write the summary table of all runs to this CSV file")
    models_arg(s)
    s.set_defaults(func=cmd_diagnose)

    s = sub.add_parser("watch", help="early warning for a running CalculiX job (advisory)")
    s.add_argument("run", help="the job's working directory")
    s.add_argument("--job", default=None)
    s.add_argument("--interval", type=float, default=5.0, help="seconds between checks")
    s.add_argument("--once", action="store_true", help="report the current state and exit")
    s.add_argument("--timeout", type=float, default=None, help="stop watching after this many seconds")
    s.add_argument("--stop-above", type=float, default=None,
                   help="send SIGTERM to --pid when the score reaches this value (only if you ask for it)")
    s.add_argument("--pid", type=int, default=None, help="process id of the solver (needed for --stop-above)")
    models_arg(s)
    s.set_defaults(func=cmd_watch)

    s = sub.add_parser("models", help="list the predictive models and their cross-validated quality")
    s.add_argument("--json", action="store_true")
    s.add_argument("--all", action="store_true", help="also list the baseline models")
    models_arg(s)
    s.set_defaults(func=cmd_models)

    s = sub.add_parser("dataset", help="build training tables (CSV) from an experiment database")
    s.add_argument("--db", required=True)
    s.add_argument("--out", required=True)
    s.add_argument("--name", required=True, help="dataset label (e.g. myruns)")
    s.add_argument("--per-attempt-limit", type=float, default=120.0, help="CPU-s limit for a successful action")
    s.set_defaults(func=cmd_dataset)

    s = sub.add_parser("train", help="train your own models from dataset directories (needs scikit-learn)")
    s.add_argument("--datasets", nargs="+", required=True)
    s.add_argument("--out", required=True)
    s.set_defaults(func=cmd_train)

    s = sub.add_parser("holdout", help="evaluate the frozen models on a held-out test set (experiment 3 or 4)")
    s.add_argument("--test", default="datasets/exp4")
    s.add_argument("--train", nargs="+", default=["datasets/exp1", "datasets/exp2", "datasets/exp3"],
                   help="the models' training datasets (policy C is refitted on them)")
    s.add_argument("--out", default="results/exp4")
    s.add_argument("--models", default=None, help="model directory (default: the shipped, frozen models)")
    s.add_argument("--allow-unfrozen", action="store_true",
                   help="evaluate even when the models or scoring code differ from FROZEN.json (the report says so)")
    s.set_defaults(func=cmd_holdout)

    s = sub.add_parser("app", help="local web app (127.0.0.1 only, opens your browser)")
    s.add_argument("--port", type=int, default=8765, help="first port to try on 127.0.0.1 (the next ones if busy)")
    s.add_argument("--no-browser", action="store_true", help="print the session URL without opening a browser")
    s.add_argument("--no-execute", action="store_true", help="disable solver execution from the app")
    s.add_argument("--runs", default="convergelab_runs", help="parent directory for runs started from the app")
    models_arg(s)
    s.set_defaults(func=cmd_app)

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
