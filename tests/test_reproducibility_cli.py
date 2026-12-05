"""Reproducibility of the case set / decks / configuration hashes, and CLI smoke tests (no execution)."""
import json
import os
import subprocess
import sys

from conftest import FIX

from convergelab.benchmarks.compression import write_deck
from convergelab.database import config_hash
from convergelab.experiments.cases import build_case_set, smoke_case_set


def test_case_set_deterministic():
    a, b = build_case_set(), build_case_set()
    assert [c.case_id for c in a] == [c.case_id for c in b]
    assert [c.spec.physics_hash() for c in a] == [c.spec.physics_hash() for c in b]
    assert write_deck(a[5].spec, "x") == write_deck(b[5].spec, "x")
    assert len(a) == 168 and len({c.group_id for c in a}) == 16


def test_variants_of_a_group_share_base_model():
    for c in build_case_set():
        assert c.case_id.startswith(c.group_id)


def test_smoke_set_is_subset():
    ids = {c.case_id for c in build_case_set()}
    assert {c.case_id for c in smoke_case_set()} <= ids and len(smoke_case_set()) == 4


def test_config_hash_stable_and_order_independent():
    assert config_hash({"a": 1, "b": [1, 2]}) == config_hash({"b": [1, 2], "a": 1})
    assert config_hash({"a": 1}) != config_hash({"a": 2})


def cli(*args, cwd=None):
    return subprocess.run([sys.executable, "-m", "convergelab.cli.main", *args], capture_output=True, text=True,
                          cwd=cwd, timeout=300)


def test_cli_analyze_and_recommend():
    run = os.path.join(FIX, "increment_below_minimum")
    r = cli("analyze", run, "--family", "block", "--json")
    assert r.returncode == 0, r.stderr
    assert json.loads(r.stdout)["signature"]["category"] == "physical_instability_suspected"
    r = cli("recommend", run, "--family", "block", "--policy", "B")
    assert r.returncode == 0 and "PROPOSED ACTION" in r.stdout and "before accepting a recovered result" in r.stdout
    r = cli("recommend", os.path.join(FIX, "invalid_input_splitline"), "--policy", "B")
    assert r.returncode == 0 and "stop" in r.stdout


def test_cli_preview_shows_diff_only():
    deck = os.path.join(FIX, "increment_below_minimum", "job.inp")
    before = open(deck).read()
    r = cli("preview", deck, "--action", "newton_patience")
    assert r.returncode == 0 and "+*CONTROLS,PARAMETERS=TIME INCREMENTATION" in r.stdout
    assert open(deck).read() == before
    r = cli("preview", deck, "--action", "remove_friction")
    assert r.returncode == 2 and "physical" in r.stdout.lower()


def test_cli_recover_is_dry_run_by_default(tmp_path):
    deck = os.path.join(FIX, "increment_below_minimum", "job.inp")
    runs = tmp_path / "runs"
    r = cli("recover", deck, "--baseline-run", os.path.join(FIX, "increment_below_minimum"), "--runs", str(runs))
    assert r.returncode == 0 and "DRY RUN" in r.stdout
    assert not runs.exists(), "dry run must not create run directories"


def test_cli_import_into_db(tmp_path):
    db = tmp_path / "x.sqlite"
    r = cli("import", os.path.join(FIX, "crash_rc255"), "--db", str(db), "--case-id", "crash", "--family", "ring")
    assert r.returncode == 0, r.stderr
    r = cli("import", os.path.join(FIX, "crash_rc255"), "--db", str(db), "--case-id", "crash")
    assert r.returncode != 0, "re-import under the same id is refused"


def test_cli_output_piped_into_head_is_not_an_error():
    run = os.path.join(FIX, "increment_below_minimum")
    p = subprocess.Popen([sys.executable, "-m", "convergelab.cli.main", "analyze", run],
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE)
    p.stdout.close()  # the reader goes away before the output is written, as `| head` can
    err = p.stderr.read().decode()
    assert p.wait() == 0 and "BrokenPipeError" not in err


def test_dashboard_back_link_is_optional_and_escaped(tmp_path):
    from convergelab.dashboard.static import build_dashboard
    res = os.path.join(os.path.dirname(__file__), "..", "results", "benchmark_results.json")
    plain = open(build_dashboard(res, None, str(tmp_path / "a.html"))).read()
    assert 'class="back"' not in plain
    linked = open(build_dashboard(res, None, str(tmp_path / "b.html"), back_link='../"x')).read()
    assert '<a class="back" href="../&quot;x">' in linked
