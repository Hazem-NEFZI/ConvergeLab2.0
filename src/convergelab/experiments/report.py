"""Markdown report of a policy comparison (generated from benchmark_results.json, never edited by hand)."""
from __future__ import annotations

from typing import Any, Dict, List

POLICY_LABELS = {
    "A_fixed_sequence": "A - fixed sequence",
    "B_rules": "B - evidence rules",
    "C_history_knn": "C - history-guided ranking",
    "C_without_contact_features": "C ablation - no contact features",
    "C_without_residual_features": "C ablation - no residual features",
    "C_abstain_to_manual": "C variant - abstain to manual review",
    "oracle_upper_bound": "oracle (uses outcomes; bound only)",
}


def _f(x, nd=1):
    if x is None:
        return "-"
    if isinstance(x, float):
        return f"{x:.{nd}f}"
    return str(x)


def _ci(t, pct=False, nd=1):
    if t is None:
        return "-"
    p, lo, hi = t
    if pct:
        return f"{100 * p:.0f} % [{100 * lo:.0f}, {100 * hi:.0f}]"
    return f"{p:.{nd}f} [{lo:.{nd}f}, {hi:.{nd}f}]"


def write_markdown_report(r: Dict[str, Any], path: str) -> None:
    d = r["descriptive"]
    L: List[str] = []
    L.append("# ConvergeLab benchmark: policy comparison\n")
    L.append("Generated automatically from `benchmark_results.json`. Benchmark results on generated 2D "
             "compression/contact models solved with CalculiX; **not** results on any industrial model or data.\n")
    L.append("## Case set and baseline outcomes\n")
    L.append(f"- Cases: {d['n_cases']} in {d['n_groups']} base-model groups; by family: "
             + ", ".join(f"{k}: {v['cases']} ({v['baseline_verified']} verified as submitted)"
                         for k, v in d["by_family"].items()))
    L.append(f"- Baseline (as-submitted) verification states: {d['baseline_states']}")
    L.append(f"- Baseline failure categories: {d['baseline_categories']}")
    L.append(f"- Recovery cases (baseline did not converge, or converged to a result rejected by verification): "
             f"**{d['recovery_cases']}**; of these "
             f"{d['recoverable_within_limit_by_some_action']} can be recovered by at least one single action "
             f"within the per-attempt limit (from the executed matrix).")
    L.append(f"- Reference solutions: {d['references']['cases_with_reference']} cases, "
             f"{d['references']['reliable']} reliable (two refined runs agree).")
    if d["notes"].get("missing_matrix_entries"):
        L.append(f"- Missing matrix entries (runner errors): {d['notes']['missing_matrix_entries']}")
    L.append("\n### Action matrix (each action run once from the same initial state, recovery cases)\n")
    L.append("| action | applicable | verified | verified within limit | converged but rejected | "
             "converged, verification incomplete | median cost (CPU-s) |")
    L.append("|---|---|---|---|---|---|---|")
    for a, v in d["action_matrix"].items():
        L.append(f"| {a} | {v['applicable']} | {v['verified']} | {v['verified_within_limit']} | "
                 f"{v['converged_but_rejected']} | {v['converged_incomplete']} | {_f(v['median_cost_s'])} |")
    b = r["budget"]
    L.append(f"\n## Policy comparison (budget: {b['max_attempts']} attempts, {b['max_cost_s']:g} CPU-s per case, "
             f"{b['per_attempt_timeout_s']:g} s per attempt)\n")
    L.append("| policy | verified recoveries | verified fraction (95 % CI, cluster bootstrap) | total cost (CPU-s) | "
             "mean cost/case (95 % CI) | cost per verified recovery | first-attempt successes | wasted attempts | "
             "converged-but-rejected attempts | abstentions | manual-review flags |")
    L.append("|---|---|---|---|---|---|---|---|---|---|---|")
    unc = r["uncertainty_95ci"]
    for name, m in r["summary"].items():
        if name.startswith("random"):
            continue
        u = unc.get(name, {})
        L.append(f"| {POLICY_LABELS.get(name, name)} | {m['verified_recoveries']} / {m['n_cases']} | "
                 f"{_ci(u.get('verified_fraction'), pct=True)} | {_f(m['total_cost_s'], 0)} | "
                 f"{_ci(u.get('mean_cost_s'))} | {_f(m['cost_per_verified_recovery_s'])} | "
                 f"{m['first_attempt_verified']} | {m['wasted_attempts']} | {m['converged_but_rejected_attempts']} | "
                 f"{m['abstentions']} | {m['manual_review_flags']} |")
    rnd = r["summary"].get("random_order_mean_of_20")
    if rnd:
        L.append(f"\nRandom action order (context, mean of 20 seeds): {rnd['verified_recoveries']:.1f} verified "
                 f"(range {rnd['verified_recoveries_min_max']}), mean total cost {rnd['total_cost_s']:.0f} CPU-s.")
    S = r["summary"]
    main = [k for k in ("A_fixed_sequence", "B_rules", "C_history_knn") if k in S]
    if "oracle_upper_bound" in S and main and all(
            S[k]["verified_recoveries"] == S["oracle_upper_bound"]["verified_recoveries"] for k in main):
        L.append(f"\n**A, B and C all reach the oracle's count of verified recoveries "
                 f"({S['oracle_upper_bound']['verified_recoveries']}). On this case set the comparison cannot "
                 f"discriminate between the policies on recoveries; only their costs differ.**")
    L.append("\nCases in which the first recovery attempt that converged was **rejected by verification** "
             "(without verification the loop would have stopped there with a wrong result): " + ", ".join(
                 f"{POLICY_LABELS.get(k, k)}: {S[k].get('cases_first_converged_attempt_rejected', '-')}"
                 for k in S if not k.startswith("random")) + ".")
    for k in ("C_history_knn", "C_abstain_to_manual"):
        if k in S and S[k].get("abstention_reasons"):
            L.append(f"\nAbstention reasons, {POLICY_LABELS.get(k, k)} (decisions): " + "; ".join(
                f"{reason}: {n}" for reason, n in sorted(S[k]["abstention_reasons"].items(), key=lambda x: -x[1])))
    for k in main:
        L.append(f"\nStop reasons, {POLICY_LABELS.get(k, k)}: " + "; ".join(
            f"{reason}: {n}" for reason, n in sorted(S[k]["stop_reasons"].items(), key=lambda x: -x[1])))
    L.append("\n### Paired differences (same cases; 95 % cluster-bootstrap interval)\n")
    L.append("| comparison | verified count difference | mean cost difference per case (CPU-s) | discordant cases |")
    L.append("|---|---|---|---|")
    for k, v in r["paired_vs_baselines"].items():
        L.append(f"| {k} | {_ci(v['verified_count_diff'])} | {_ci(v['mean_cost_diff_s'])} | {v['discordant']} |")
    L.append("\n### Breakdown\n")
    for name, by in r["breakdown"].items():
        L.append(f"- {POLICY_LABELS.get(name, name)}: " + "; ".join(
            f"{k}: {v['verified']}/{v['n']}" for k, v in sorted(by.items())))
    if r.get("sweeps"):
        L.append("\n### Budget sweep (verified recoveries, total CPU-s)\n")
        L.append("| max cost per case (CPU-s) | A | B | C | oracle |")
        L.append("|---|---|---|---|---|")
        for mc, v in r["sweeps"]["max_cost_s"].items():
            L.append(f"| {mc} | " + " | ".join(f"{v[k][0]} ({v[k][1]:.0f})" for k in ("A", "B", "C", "oracle")) + " |")
        L.append("\n| max attempts (no cost cap) | A | B | C | oracle |")
        L.append("|---|---|---|---|---|")
        for ma, v in r["sweeps"]["max_attempts"].items():
            L.append(f"| {ma} | " + " | ".join(f"{v[k][0]} ({v[k][1]:.0f})" for k in ("A", "B", "C", "oracle")) + " |")
    L.append("\n### Policy C model selection per outer fold (inner grouped CV, then frozen)\n")
    for f in r["folds"]:
        L.append(f"- fold {f['fold']}: test groups {f['test_groups']}; {f['n_train_cases']} training / "
                 f"{f['n_test_cases']} test cases; selected {f['c_selection']['selected']}; frozen hash "
                 f"`{f['c_frozen_hash']}`")
    L.append("")
    with open(path, "w") as fh:
        fh.write("\n".join(L))
