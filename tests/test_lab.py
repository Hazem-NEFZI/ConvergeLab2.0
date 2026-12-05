"""Lab: every command-line workflow from the local app.

The browser sends field values only; the server checks them and builds the command itself.
Outputs go to new paths only, and Stop ends the command and the solver processes it started.
"""
import http.client
import json
import os
import shutil
import subprocess
import sys
import threading
import time

import pytest

from convergelab.app import lab
from convergelab.app.jobs import descendants, kill_tree
from convergelab.app.server import TOKEN_HEADER, make_server
from convergelab.cli.main import build_parser, main
from convergelab.predict.freeze import MODELS_DIR

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "calculix")
FAILED = os.path.join(FIX, "increment_below_minimum")
TOKEN = "lab-token-0123456789abcdefghijklmnopq"


@pytest.fixture
def app(tmp_path, request):
    allow = getattr(request, "param", False)
    httpd, state, _url = make_server(port=0, runs=str(tmp_path / "runs"), allow_execute=allow, token=TOKEN)
    t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    yield state
    for j in state.jobs.jobs.values():
        state.jobs.stop(j)
    httpd.shutdown()
    httpd.server_close()
    shutil.rmtree(state.upload_root, ignore_errors=True)


def call(app, method, path, body=None):
    c = http.client.HTTPConnection("127.0.0.1", app.port, timeout=120)
    hdr = {"Host": f"127.0.0.1:{app.port}", TOKEN_HEADER: TOKEN}
    data = None
    if body is not None:
        data = json.dumps(body).encode()
        hdr["Content-Type"] = "application/json"
    c.request(method, path, body=data, headers=hdr)
    r = c.getresponse()
    doc = json.loads(r.read())
    c.close()
    return r.status, doc


def wait_job(app, job_id, timeout=120.0):
    t0 = time.time()
    while time.time() - t0 < timeout:
        st, j = call(app, "GET", f"/api/jobs/{job_id}")
        assert st == 200
        if j["state"] not in ("queued", "running"):
            return j
        time.sleep(0.2)
    raise AssertionError("job did not finish")


# ---------------------------------------------------------------------------- coverage of the CLI
def test_every_cli_command_can_be_run_from_the_app():
    """Each command is a Lab tool, or is covered by another view of the app."""
    sub = next(a for a in build_parser()._actions if a.dest == "cmd")
    other_views = {"check": "Check deck", "diagnose": "Diagnose run", "analyze": "Diagnose run",
                   "recommend": "Diagnose run", "preview": "Preview change", "recover": "Run & recover",
                   "watch": "Run & recover", "models": "Models", "app": "the app itself"}
    assert set(sub.choices) - set(other_views) == set(lab.TOOLS)


# ---------------------------------------------------------------------------- field checks
def test_fields_are_checked_and_outputs_are_never_overwritten(tmp_path):
    d = {"models_dir": MODELS_DIR}
    db = tmp_path / "x.sqlite"
    db.write_text("")
    out = tmp_path / "exists.csv"
    out.write_text("keep")
    with pytest.raises(lab.LabError, match="already exists"):
        lab.build("export", {"db": str(db), "table": "attempts", "out": str(out)}, d)
    assert out.read_text() == "keep"
    with pytest.raises(lab.LabError, match="one of"):
        lab.build("export", {"db": str(db), "table": "meta; DROP TABLE cases", "out": str(tmp_path / "n.csv")}, d)
    with pytest.raises(lab.LabError, match="unknown field"):
        lab.build("export", {"db": str(db), "out": str(tmp_path / "n.csv"), "extra": "--execute"}, d)
    with pytest.raises(lab.LabError, match="letters, digits"):
        lab.build("dataset", {"db": str(db), "out": str(tmp_path / "ds"), "name": "--execute"}, d)
    with pytest.raises(lab.LabError, match=r"must end with \.csv"):
        lab.build("export", {"db": str(db), "out": str(tmp_path / "n.txt")}, d)
    with pytest.raises(lab.LabError, match="not a dataset folder"):
        lab.build("train", {"datasets": str(tmp_path), "out": str(tmp_path / "m")}, d)
    with pytest.raises(lab.LabError, match="between 1 and"):
        lab.build("dataset", {"db": str(db), "out": str(tmp_path / "ds"), "name": "a", "per_attempt_limit": 0}, d)
    with pytest.raises(lab.LabError, match="no such file"):
        lab.build("export", {"db": str(tmp_path / "missing.sqlite"), "out": str(tmp_path / "n.csv")}, d)
    spec = lab.build("export", {"db": str(db), "out": str(tmp_path / "n.csv")}, d)
    assert spec["argv"] == ["export", "--db", str(db), "--table", "attempts", "--out", str(tmp_path / "n.csv")]
    assert not spec["solver"]


def test_relative_paths_become_absolute(tmp_path, monkeypatch):
    """Every path is absolute in the command, so no value can be read as an option."""
    monkeypatch.chdir(tmp_path)
    (tmp_path / "x.sqlite").write_text("")
    spec = lab.build("export", {"db": "x.sqlite", "out": "-n.csv"}, {})
    assert spec["argv"][2] == str(tmp_path / "x.sqlite") and spec["argv"][-1] == str(tmp_path / "-n.csv")


def test_benchmark_work_folder_is_new_empty_or_resumed(tmp_path):
    ok = lab.build("benchmark", {"case_set": "exp4", "work": str(tmp_path / "new"), "workers": 1, "smoke": True}, {})
    assert ok["argv"] == ["benchmark", "--case-set", "exp4", "--work", str(tmp_path / "new"), "--workers", "1",
                          "--smoke"]
    assert ok["solver"]
    (tmp_path / "other").mkdir()
    (tmp_path / "other" / "notes.txt").write_text("x")
    with pytest.raises(lab.LabError, match="not a benchmark work folder"):
        lab.build("benchmark", {"work": str(tmp_path / "other")}, {})
    (tmp_path / "old").mkdir()
    (tmp_path / "old" / "convergelab.sqlite").write_text("")
    assert lab.build("benchmark", {"work": str(tmp_path / "old")}, {})["values"]["work"] == str(tmp_path / "old")
    with pytest.raises(lab.LabError, match="between 1 and"):
        lab.build("benchmark", {"work": str(tmp_path / "w"), "workers": 10 ** 6}, {})


def test_holdout_defaults_to_the_models_in_use(tmp_path):
    ds = tmp_path / "ds"
    ds.mkdir()
    (ds / "manifest.json").write_text("{}")
    spec = lab.build("holdout", {"test": str(ds), "train": f"{ds}\n", "out": str(tmp_path / "r")},
                     {"models_dir": MODELS_DIR})
    a = spec["argv"]
    assert a[a.index("--models") + 1] == os.path.abspath(MODELS_DIR) and "--allow-unfrozen" not in a
    with pytest.raises(lab.LabError, match="listed twice"):
        lab.build("holdout", {"test": str(ds), "train": f"{ds}\n{ds}", "out": str(tmp_path / "r")},
                  {"models_dir": MODELS_DIR})


# ---------------------------------------------------------------------------- stop
def _alive(pid):
    try:
        with open(f"/proc/{pid}/stat") as fh:
            return fh.read().rsplit(")", 1)[1].split()[0] != "Z"
    except FileNotFoundError:
        return False
    except OSError:
        pass
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


@pytest.mark.skipif(not hasattr(os, "killpg"), reason="POSIX process groups")
def test_stop_ends_the_command_and_the_solver_processes_it_started():
    # like the benchmark runner: the command starts a "solver" in its own session
    code = ("import subprocess, sys, time; p = subprocess.Popen([sys.executable, '-c', 'import time; "
            "time.sleep(120)'], start_new_session=True); print(p.pid, flush=True); time.sleep(120)")
    proc = subprocess.Popen([sys.executable, "-c", code], stdout=subprocess.PIPE, text=True, start_new_session=True)
    solver = int(proc.stdout.readline())
    assert solver in descendants(proc.pid)
    kill_tree(proc)
    proc.wait(timeout=10)
    t0 = time.time()
    while _alive(solver) and time.time() - t0 < 10:
        time.sleep(0.1)
    assert not _alive(solver)


# ---------------------------------------------------------------------------- API
def test_lab_lists_tools_and_refuses_solver_tools_without_execution(app, tmp_path):
    st, doc = call(app, "GET", "/api/lab")
    assert st == 200 and {t["name"] for t in doc["tools"]} == set(lab.TOOLS) and doc["cwd"] == os.getcwd()
    bench = next(t for t in doc["tools"] if t["name"] == "benchmark")
    assert bench["solver"] and "--no-execute" in bench["unavailable"]
    st, doc = call(app, "POST", "/api/lab", {"tool": "benchmark", "values": {"work": str(tmp_path / "w")},
                                            "confirm": True})
    assert st == 403 and not (tmp_path / "w").exists()
    st, doc = call(app, "POST", "/api/lab", {"tool": "rm", "values": {}})
    assert st == 400


@pytest.mark.parametrize("app", [True], indirect=True)
def test_solver_tools_need_confirmation(app, tmp_path):
    if not app.solver()["available"]:
        pytest.skip("CalculiX not installed")
    st, doc = call(app, "POST", "/api/lab", {"tool": "stage1", "values": {"work": str(tmp_path / "w"),
                                                                          "out": str(tmp_path / "s.json")}})
    assert st == 400 and "confirmation" in doc["error"] and not (tmp_path / "w").exists()


def test_lab_runs_a_command_and_refuses_to_overwrite_its_output(app, tmp_path):
    db = str(tmp_path / "mine.sqlite")
    assert main(["import", FAILED, "--db", db, "--case-id", "c1", "--group", "g1"]) == 0
    out = str(tmp_path / "exports" / "attempts.csv")  # the parent folder is created
    body = {"tool": "export", "values": {"db": db, "table": "attempts", "out": out}}
    st, doc = call(app, "POST", "/api/lab", body)
    assert st == 200
    j = wait_job(app, doc["job"])
    assert j["state"] == "done" and j["returncode"] == 0, j
    assert "convergelab export --db" in j["log"][0]
    assert j["result"]["outputs"] == [{"path": out, "exists": True}]
    assert "c1" in open(out).read()
    st, doc = call(app, "POST", "/api/lab", body)
    assert st == 400 and "already exists" in doc["error"]
    st, doc = call(app, "GET", "/api/jobs")
    assert doc["jobs"][0]["tool"] == "export" and doc["jobs"][0]["argv"][0] == "export"


def test_a_failing_command_is_reported_with_its_output(app, tmp_path):
    """A dataset of imported runs has no rows: the command explains why, and the job is marked failed."""
    db = str(tmp_path / "mine.sqlite")
    assert main(["import", FAILED, "--db", db, "--case-id", "c1", "--group", "g1"]) == 0
    st, doc = call(app, "POST", "/api/lab", {"tool": "dataset", "values": {"db": db, "out": str(tmp_path / "ds"),
                                                                           "name": "mine"}})
    assert st == 200
    j = wait_job(app, doc["job"])
    assert j["state"] == "error" and j["returncode"] == 1 and "exit code 1" in j["error"]
    assert "convergelab benchmark" in "\n".join(j["output"])


def test_use_your_models_and_go_back(app, tmp_path):
    _, shipped = call(app, "GET", "/api/status")
    mine = tmp_path / "my_models"
    shutil.copytree(MODELS_DIR, mine)
    st, doc = call(app, "POST", "/api/models/use", {"dir": str(mine)})
    assert st == 200 and doc["models_dir"] == str(mine) and doc["shipped_models"] is False
    # held-out evidence follows the bytes of the model files, not the folder they are in
    assert doc["evidence"] == shipped["evidence"]
    _, ex = call(app, "POST", "/api/examples", {"id": "block_direct"})
    st, doc = call(app, "POST", "/api/check", {"path": ex["deck_path"]})  # scored with the folder now in use
    assert st == 200 and doc["steps"][0]["risk"]["score"] > 0
    st, doc = call(app, "POST", "/api/models/use", {"dir": str(tmp_path)})
    assert st == 400 and "not a model folder" in doc["error"]
    st, doc = call(app, "POST", "/api/models/use", {"dir": None})
    assert st == 200 and doc["shipped_models"] is True
