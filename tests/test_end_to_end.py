"""End-to-end: generate -> run (real CalculiX) -> references -> verify -> compare policies -> report/dashboard."""
import json
import os

import pytest

from convergelab.database import Store
from convergelab.experiments.cases import smoke_case_set
from convergelab.experiments.evaluate import run_comparison
from convergelab.experiments.runner import BenchmarkRunner

pytestmark = pytest.mark.solver


def test_smoke_benchmark_end_to_end(tmp_path):
    work = tmp_path / "bench"
    BenchmarkRunner(str(work), smoke_case_set(), workers=4).run_pipeline()
    st = Store(str(work / "convergelab.sqlite"))
    assert len(st.cases()) == 4
    base = st.attempts(purpose="baseline")
    assert len(base) == 4 and all(r["vstate"] for r in base)
    # idempotent: a second pass executes nothing new
    n = len(st.attempts())
    BenchmarkRunner(str(work), smoke_case_set(), workers=4).run_pipeline()
    assert len(st.attempts()) == n
    out = tmp_path / "results"
    r1 = run_comparison(str(work / "convergelab.sqlite"), str(out), sweeps=False, experiment_id="e2e")
    r2 = run_comparison(str(work / "convergelab.sqlite"), str(out), sweeps=False, experiment_id="e2e")
    assert r1["summary"] == json.loads(json.dumps(r2["summary"]))  # reproducible
    assert os.path.exists(out / "benchmark_report.md")
    # every verified recovery corresponds to a verified matrix outcome of that case
    for row in st.con.execute("SELECT case_id, action_id, outcome FROM decisions WHERE experiment_id='e2e'"):
        if row["outcome"] == "verification_passed":
            m = [a for a in st.attempts(row["case_id"], "matrix") if a["action_id"] == row["action_id"]]
            assert m and m[0]["vstate"] == "verification_passed"
    from convergelab.dashboard.static import build_dashboard
    html = build_dashboard(str(out / "benchmark_results.json"), str(work / "convergelab.sqlite"),
                           str(out / "dash.html"))
    assert "ConvergeLab" in open(html).read()
