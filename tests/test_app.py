"""Local web app: security guards, API endpoints, a real solver job, and a browser smoke test."""
import http.client
import json
import os
import shutil
import subprocess
import threading
import time

import pytest

from convergelab.app.server import CSP, TOKEN_HEADER, annotate, make_server

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "calculix")
TOKEN = "test-token-0123456789abcdefghijklmnop"


@pytest.fixture
def app(tmp_path, request):
    allow = getattr(request, "param", False)
    httpd, state, url = make_server(port=0, runs=str(tmp_path / "runs"), allow_execute=allow, token=TOKEN)
    t = threading.Thread(target=httpd.serve_forever, kwargs={"poll_interval": 0.05}, daemon=True)
    t.start()
    yield state
    for j in state.jobs.jobs.values():
        j.stop_requested = True
    httpd.shutdown()
    httpd.server_close()
    shutil.rmtree(state.upload_root, ignore_errors=True)


def call(app, method, path, body=None, token=TOKEN, headers=None, raw=None):
    c = http.client.HTTPConnection("127.0.0.1", app.port, timeout=120)
    hdr = {"Host": f"127.0.0.1:{app.port}"}
    if token is not None:
        hdr[TOKEN_HEADER] = token
    data = raw
    if body is not None:
        data = json.dumps(body).encode()
        hdr["Content-Type"] = "application/json"
    hdr.update(headers or {})
    c.request(method, path, body=data, headers=hdr)
    r = c.getresponse()
    payload = r.read()
    c.close()
    try:
        doc = json.loads(payload)
    except ValueError:
        doc = payload
    return r.status, dict(r.getheaders()), doc


# ---------------------------------------------------------------------------- guards
def test_page_is_served_with_strict_headers(app):
    st, hdr, body = call(app, "GET", "/", token=None)
    assert st == 200 and b"ConvergeLab" in body
    assert hdr["Content-Security-Policy"] == CSP and "script-src 'self'" in CSP and "unsafe" not in CSP
    assert hdr["X-Content-Type-Options"] == "nosniff" and hdr["Referrer-Policy"] == "no-referrer"
    assert hdr["Cache-Control"] == "no-store" and "Access-Control-Allow-Origin" not in hdr
    for p in ("/app.js", "/app.css", "/favicon.svg"):
        assert call(app, "GET", p, token=None)[0] == 200
    for p in ("/../server.py", "/static/app.js", "/server.py", "/%2e%2e/server.py"):
        assert call(app, "GET", p, token=None)[0] == 404


def test_page_loads_no_external_resource():
    static = os.path.join(os.path.dirname(os.path.dirname(__file__)), "src", "convergelab", "app", "static")
    for f in os.listdir(static):
        text = open(os.path.join(static, f), encoding="utf-8").read()
        assert "http://" not in text.replace("http://www.w3.org/2000/svg", "") and "https://" not in text, f
        assert "innerHTML" not in text and "eval(" not in text, f


def test_api_needs_the_session_token(app):
    assert call(app, "GET", "/api/status", token=None)[0] == 403
    assert call(app, "GET", "/api/status", token="wrong")[0] == 403
    assert call(app, "POST", "/api/check", {"path": "x"}, token=None)[0] == 403
    assert call(app, "GET", "/api/status")[0] == 200


def test_foreign_host_origin_and_content_type_are_refused(app):
    assert call(app, "GET", "/api/status", headers={"Host": f"evil.example:{app.port}"})[0] == 421
    assert call(app, "POST", "/api/check", {"path": "x"}, headers={"Origin": "http://evil.example"})[0] == 403
    st, _, doc = call(app, "POST", "/api/check", raw=b'{"path": "x"}', headers={"Content-Type": "text/plain"})
    assert st == 415
    assert call(app, "OPTIONS", "/api/check")[0] == 405
    assert call(app, "PUT", "/api/check")[0] == 405


# ---------------------------------------------------------------------------- endpoints
def test_status_reports_frozen_models_and_execution_setting(app):
    st, _, doc = call(app, "GET", "/api/status")
    assert st == 200
    assert doc["freeze"]["checked"] and doc["freeze"]["ok"], doc["freeze"]
    assert set(doc["models"]) == {"preflight_risk", "early_warning", "action_success", "recoverability"}
    assert doc["allow_execute"] is False and doc["policy_d"] is True
    assert set(doc["evidence"]) == set(doc["models"])
    assert all(v["level"] in ("better", "not_shown", "worse", "pending") for v in doc["evidence"].values())


def test_check_example_deck_and_annotations(app):
    _, _, ex = call(app, "GET", "/api/examples")
    assert {e["id"] for e in ex["examples"]} >= {"block_direct", "block_default", "ring_tight"}
    st, _, made = call(app, "POST", "/api/examples", {"id": "block_direct"})
    assert st == 200 and os.path.isfile(made["deck_path"])
    st, _, rep = call(app, "POST", "/api/check", {"path": made["deck_path"]})
    assert st == 200
    assert any(r["id"] == "direct_no_cutback" for r in rep["rules"])
    risk = rep["steps"][0]["risk"]
    assert 0.0 <= risk["score"] <= 1.0 and rep["verdict"]["level"] in ("ok", "warning", "error")
    assert all(d["description"] for d in risk["explanation"])
    assert len(rep["steps"][0]["feature_list"]) == 39


def test_check_upload_and_rejected_names(app, tmp_path):
    text = open(os.path.join(FIX, "converged_block", "job.inp"), encoding="latin-1").read()
    st, _, rep = call(app, "POST", "/api/check", {"name": "model.inp", "text": text})
    assert st == 200 and rep["uploaded"] and rep["deck"] == "model.inp"
    for bad in ("../x.inp", "x.sh", ".hidden.inp", "a/b.inp"):
        assert call(app, "POST", "/api/check", {"name": bad, "text": text})[0] == 400, bad
    assert call(app, "POST", "/api/check", {"path": str(tmp_path / "missing.inp")})[0] == 400


def test_diagnose_fixture_run_by_path_and_by_upload(app):
    rd = os.path.join(FIX, "increment_below_minimum")
    st, _, d = call(app, "POST", "/api/diagnose", {"run_dir": rd})
    assert st == 200 and d["converged"] is False
    assert 0.0 <= d["recoverability"]["score"] <= 1.0
    assert set(d["decisions"]) == {"A", "B", "D"}
    assert d["timeline"]["points"] and d["timeline"]["threshold"] > 0.5
    files = {n: open(os.path.join(rd, n), encoding="latin-1").read()
             for n in ("job.sta", "job.cvg", "job.inp", "job.stdout", "job.dat")}
    up = [{"name": "job.sta", "text": files["job.sta"]}, {"name": "job.cvg", "text": files["job.cvg"]},
          {"name": "job.inp", "text": files["job.inp"]}, {"name": "screen.log", "text": files["job.stdout"]},
          {"name": "job.dat", "text": files["job.dat"]}]
    st, _, u = call(app, "POST", "/api/diagnose", {"files": up})
    assert st == 200 and u["category"] == d["category"]
    assert u["recoverability"]["score"] == pytest.approx(d["recoverability"]["score"])
    assert u["upload_notes"] == ["screen.log used as the solver screen output"]
    st, _, partial = call(app, "POST", "/api/diagnose", {"files": up[:3]})
    assert st == 200 and any("no solver screen output" in n for n in partial["upload_notes"])
    assert call(app, "POST", "/api/diagnose", {"files": [up[2]]})[0] == 400  # no .sta/.cvg


def test_models_endpoint_lists_models_and_baselines(app):
    st, _, m = call(app, "GET", "/api/models")
    assert st == 200
    names = {c["name"] for c in m["cards"]}
    assert {"preflight_risk", "early_warning", "action_success", "recoverability"} <= names
    assert sum(n.startswith("baseline_") for n in names) == 8
    pf = next(c for c in m["cards"] if c["name"] == "preflight_risk")
    assert pf["cv"]["auc"] > 0.5 and len(pf["reliability"]) == 5 and pf["input_names"][0]["description"]
    assert m["policy_d"]["beta"] is not None
    ev = m["evidence"]
    assert set(ev) == {"current", "other"}
    for e in ev["current"]:  # evidence about these exact files appears on the cards too
        for name in e["models"]:
            card = next(c for c in m["cards"] if c["name"] == name)
            assert any(x["experiment"] == e["id"] for x in card["evidence"])
    for c in m["cards"]:
        if not c["baseline"]:
            assert c["evidence_level"]["level"] in ("better", "not_shown", "worse", "pending")


def test_check_and_triage_a_folder(app, tmp_path):
    good = open(os.path.join(FIX, "converged_block", "job.inp"), encoding="latin-1").read()
    (tmp_path / "a.inp").write_text(good)
    i = good.index("*STEP")
    (tmp_path / "part.inp").write_text(good[:i])
    (tmp_path / "main.inp").write_text("*INCLUDE, INPUT=part.inp\n" + good[i:])
    st, _, res = call(app, "POST", "/api/check_folder", {"path": str(tmp_path)})
    assert st == 200 and {r["name"] for r in res["rows"]} == {"a.inp", "main.inp"}
    assert res["skipped_include_files"] == ["part.inp"]
    assert all(r["verdict"] in ("ok", "warning", "error") and r["risk"] is not None for r in res["rows"])
    st, _, res = call(app, "POST", "/api/diagnose_folder", {"path": FIX})
    assert st == 200
    states = [r["state"] for r in res["rows"]]
    assert states == sorted(states, key=lambda x: {"failed": 0, "unreadable": 1, "converged": 2}[x])
    failed = [r for r in res["rows"] if r["state"] == "failed"]
    assert failed and [r["recoverability"] for r in failed] == sorted((r["recoverability"] for r in failed), reverse=True)
    st, _, err = call(app, "POST", "/api/check_folder", {"path": str(tmp_path / "missing")})
    assert st == 400 and "no such directory" in err["error"]


def test_folder_too_large_is_refused_not_truncated(app, tmp_path, monkeypatch):
    from convergelab.predict import service
    monkeypatch.setattr(service, "BATCH_LIMIT", 2)
    good = open(os.path.join(FIX, "converged_block", "job.inp"), encoding="latin-1").read()
    for n in ("a", "b"):
        (tmp_path / f"{n}.inp").write_text(good)
    (tmp_path / "part.inp").write_text(good[:good.index("*STEP")])  # 3 files found, 2 of them decks
    (tmp_path / "c.inp").write_text("*INCLUDE, INPUT=part.inp\n" + good[good.index("*STEP"):])
    st, _, err = call(app, "POST", "/api/check_folder", {"path": str(tmp_path)})
    assert st == 400 and "more than 2 decks" in err["error"]
    st, _, err = call(app, "POST", "/api/diagnose_folder", {"path": FIX})
    assert st == 400 and "more than 2 runs" in err["error"]


def test_preview_shows_a_diff_and_never_writes(app):
    _, _, made = call(app, "POST", "/api/examples", {"id": "block_direct"})
    before = open(made["deck_path"]).read()
    st, _, p = call(app, "POST", "/api/preview", {"deck": made["deck_path"], "action": "inc_conservative"})
    assert st == 200 and p["applicable"] and "*STATIC" in p["diff"]
    assert open(made["deck_path"]).read() == before
    assert call(app, "POST", "/api/preview", {"deck": made["deck_path"], "action": "soften_material"})[0] == 400


def test_run_refused_without_execution_or_confirmation(app):
    _, _, made = call(app, "POST", "/api/examples", {"id": "block_default"})
    st, _, doc = call(app, "POST", "/api/run", {"deck": made["deck_path"], "mode": "run", "confirm": True})
    assert st == 403 and "no-execute" in doc["error"]
    assert call(app, "POST", "/api/run", {"deck": made["deck_path"], "mode": "run"})[0] == 400


def test_annotate_adds_descriptions_only_next_to_feature_names():
    out = annotate({"a": [{"feature": "d_nlgeom", "value": 1}], "feature_free": {"x": 1}})
    assert out["a"][0]["description"].startswith("deck:")
    assert "description" not in out["feature_free"]


# ---------------------------------------------------------------------------- solver jobs
def _wait(app, job_id, timeout=300):
    t0 = time.time()
    while time.time() - t0 < timeout:
        _, _, j = call(app, "GET", f"/api/jobs/{job_id}")
        if j["state"] not in ("queued", "running"):
            return j
        time.sleep(0.3)
    raise AssertionError("job did not finish")


LONG_DECK = """*NODE, NSET=NALL
1,0,0,0
2,1,0,0
3,1,1,0
4,0,1,0
5,0,0,2
6,1,0,2
7,1,1,2
8,0,1,2
*ELEMENT, TYPE=C3D8, ELSET=E
1,1,2,3,4,5,6,7,8
*NSET,NSET=BOT
1,2,3,4
*NSET,NSET=TOP
5,6,7,8
*MATERIAL,NAME=M
*ELASTIC
1000,0.3
*SOLID SECTION,ELSET=E,MATERIAL=M
*BOUNDARY
BOT,1,3
*STEP,NLGEOM,INC=10000000
*STATIC,DIRECT
0.000001,1.
*BOUNDARY
TOP,3,3,-0.5
*END STEP
"""


@pytest.mark.solver
@pytest.mark.parametrize("app", [True], indirect=True)
def test_run_job_executes_in_a_fresh_directory_with_live_timeline(app):
    _, _, made = call(app, "POST", "/api/examples", {"id": "block_direct"})
    before = open(made["deck_path"]).read()
    st, _, r = call(app, "POST", "/api/run", {"deck": made["deck_path"], "mode": "run", "confirm": True})
    assert st == 200
    assert call(app, "POST", "/api/run", {"deck": made["deck_path"], "mode": "run", "confirm": True})[0] in (200, 409)
    j = _wait(app, r["job"])
    assert j["state"] == "done", j
    a = j["attempts"][0]
    assert a["action"] == "baseline" and a["run_dir"].startswith(app.runs_root)
    assert os.path.exists(os.path.join(a["run_dir"], "manifest.json"))
    assert j["timeline"]["points"] and j["timeline_running"] is False
    assert open(made["deck_path"]).read() == before


@pytest.mark.solver
@pytest.mark.parametrize("app", [True], indirect=True)
def test_running_job_can_be_stopped(app, tmp_path):
    deck = tmp_path / "long.inp"
    deck.write_text(LONG_DECK)
    _, _, r = call(app, "POST", "/api/run", {"deck": str(deck), "mode": "run", "confirm": True, "timeout_s": 120})
    time.sleep(1.5)
    _, _, j = call(app, "GET", f"/api/jobs/{r['job']}")
    assert j["state"] == "running", j
    assert call(app, "POST", f"/api/jobs/{r['job']}/stop", {})[0] == 200
    j = _wait(app, r["job"], 60)
    assert j["state"] == "stopped" and j["attempts"][0]["stopped_by_user"] is True


@pytest.mark.solver
@pytest.mark.parametrize("app", [True], indirect=True)
def test_recover_job_with_policy_d_from_an_existing_failed_run(app, tmp_path):
    _, _, made = call(app, "POST", "/api/examples", {"id": "block_direct"})
    _, _, r = call(app, "POST", "/api/run", {"deck": made["deck_path"], "mode": "run", "confirm": True})
    failed = _wait(app, r["job"])["attempts"][0]
    assert failed["converged"] is False
    st, _, r2 = call(app, "POST", "/api/run", {"deck": made["deck_path"], "mode": "recover", "policy": "D",
                                               "baseline_run": failed["run_dir"], "confirm": True})
    assert st == 200
    j = _wait(app, r2["job"], 600)
    assert j["state"] == "done", j
    res = j["result"]
    assert res["final_state"] and res["decisions"]
    assert all(a["run_dir"] != failed["run_dir"] for a in j["attempts"])  # the failed run is never rerun in place
    assert all(a["action"] != "baseline" for a in j["attempts"])


# ---------------------------------------------------------------------------- browser
def _node_playwright():
    if shutil.which("node") is None:
        return False
    r = subprocess.run(["node", "-e", "require('playwright')"], capture_output=True)
    return r.returncode == 0


@pytest.mark.skipif(not _node_playwright(), reason="node with playwright not available")
def test_browser_smoke_no_console_errors(app):
    script = os.path.join(os.path.dirname(__file__), "app_smoke.js")
    url = f"http://127.0.0.1:{app.port}/#token={TOKEN}"
    r = subprocess.run(["node", script, url, os.path.join(FIX, "increment_below_minimum")], capture_output=True,
                       text=True, timeout=240)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OK" in r.stdout
