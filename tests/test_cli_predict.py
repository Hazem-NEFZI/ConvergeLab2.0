"""CLI commands of the 2.0 prediction layer: check, diagnose, watch, models, train guard."""
import json
import os

import pytest

from convergelab.cli.main import main
from convergelab.predict.freeze import MODELS_DIR

FIX = os.path.join(os.path.dirname(__file__), "fixtures", "calculix")
FAILED = os.path.join(FIX, "increment_below_minimum")


def run(capsys, *argv):
    rc = main(list(argv))
    return rc, capsys.readouterr().out


def test_check_text_and_json(capsys):
    deck = os.path.join(FIX, "converged_block", "job.inp")
    rc, out = run(capsys, "check", deck)
    assert rc == 0 and "PRE-FLIGHT CHECK" in out and "not a guarantee" in out
    rc, out = run(capsys, "check", deck, "--json")
    rep = json.loads(out)
    assert rc == 0 and rep["verdict"]["level"] in ("ok", "warning", "error") and rep["steps"][0]["risk"]["score"] >= 0


def test_check_strict_fails_on_an_error_rule(tmp_path, capsys):
    deck = tmp_path / "cap.inp"
    text = open(os.path.join(FIX, "converged_block", "job.inp"), encoding="latin-1").read()
    # fixed increments of 0.005 with the default limit of 100 increments cannot reach the end of the step
    import re
    text = re.sub(r"\*STATIC[^\n]*\n[^\n]*\n", "*STATIC,DIRECT\n0.005,1.\n", text, count=1)
    deck.write_text(text)
    rc, out = run(capsys, "check", str(deck))
    assert rc == 0 and "ERROR" in out
    rc, _ = run(capsys, "check", str(deck), "--strict")
    assert rc == 1


def test_check_a_folder_of_decks_with_csv(tmp_path, capsys):
    import csv
    import re
    good = open(os.path.join(FIX, "converged_block", "job.inp"), encoding="latin-1").read()
    (tmp_path / "a_good.inp").write_text(good)
    capped = re.sub(r"\*STATIC[^\n]*\n[^\n]*\n", "*STATIC,DIRECT\n0.005,1.\n", good, count=1)
    sub = tmp_path / "sub"
    sub.mkdir()
    (sub / "b_capped.inp").write_text(capped)
    # a deck that pulls its model in with *INCLUDE: the fragment is not checked on its own
    i = good.index("*STEP")
    (sub / "part.inp").write_text(good[:i])
    (sub / "c_main.inp").write_text("*INCLUDE, INPUT=part.inp\n" + good[i:])
    (tmp_path / "notes.inp").write_text("not a deck\n")
    (tmp_path / ".snapshots").mkdir()  # hidden folders (.git, backups, ...) are not searched
    (tmp_path / ".snapshots" / "old.inp").write_text(good)
    out_csv = tmp_path / "summary.csv"
    rc, out = run(capsys, "check", str(tmp_path), "--csv", str(out_csv))
    assert rc == 0 and "4 deck(s)" in out and "skipped because another deck includes them: sub/part.inp" in out
    rows = {os.path.basename(r["deck"]): r for r in csv.DictReader(open(out_csv))}
    assert set(rows) == {"a_good.inp", "b_capped.inp", "c_main.inp", "notes.inp"}
    assert rows["b_capped.inp"]["verdict"] == "error" and int(rows["b_capped.inp"]["errors"]) >= 1
    assert rows["notes.inp"]["verdict"] == "info"  # not a static deck: reported as not checked, never "ok"
    assert rows["c_main.inp"]["risk"] and rows["c_main.inp"]["verdict"] != "info"
    # riskiest first: the error deck is listed before the others
    assert out.index("b_capped.inp") < out.index("a_good.inp")
    rc, out = run(capsys, "check", str(tmp_path), "--json")
    assert rc == 0 and len(json.loads(out)["decks"]) == 4
    rc, _ = run(capsys, "check", str(tmp_path), "--strict")
    assert rc == 1


def test_diagnose_a_folder_of_runs_with_csv(tmp_path, capsys):
    import csv
    out_csv = tmp_path / "runs.csv"
    rc, out = run(capsys, "diagnose", FIX, "--csv", str(out_csv))
    assert rc == 0 and "DIAGNOSIS of" in out
    rows = {os.path.basename(r["run_dir"]): r for r in csv.DictReader(open(out_csv))}
    assert rows["increment_below_minimum"]["state"] == "failed"
    assert rows["increment_below_minimum"]["category"] == "physical_instability_suspected"
    assert rows["converged_block"]["state"] == "converged" and not rows["converged_block"]["recoverability"]
    failed = [r for r in rows.values() if r["state"] == "failed"]
    assert failed and all(r["recoverability"] and r["policy_B_next"] for r in failed)
    # failed runs come first, the most recoverable at the top
    lines = [ln for ln in out.splitlines() if ln.startswith("   ") and ln.split()[0] != "-"]
    scores = [float(ln.split()[0]) for ln in lines]
    assert scores == sorted(scores, reverse=True)
    rc, out = run(capsys, "diagnose", FAILED, os.path.join(FIX, "converged_block"), "--json")
    assert rc == 0 and len(json.loads(out)["runs"]) == 2
    with pytest.raises(SystemExit, match="single run"):
        main(["diagnose", FIX, "--job", "job"])


def test_diagnosis_applies_the_recovery_loop_guard():
    """Invalid input: the recovery loop stops before any policy runs, and the diagnosis says so."""
    from convergelab.predict.service import diagnose
    d = diagnose(os.path.join(FIX, "invalid_input_splitline"))
    assert d["category"] == "invalid_input_or_model" and "manual review" in d["guard"]
    assert all(x["kind"] == "stop" and x["action_id"] is None and "guard" in x["why"] for x in d["decisions"].values())
    assert d["decisions"]["A"]["policy_alone"]  # the policy's own proposal is kept for reference
    # a numerical failure is not guarded
    d = diagnose(os.path.join(FIX, "crash_rc255"))
    assert "guard" not in d and any(x["action_id"] for x in d["decisions"].values())


def test_dataset_from_imported_runs_says_why_it_is_empty(tmp_path, capsys):
    db = str(tmp_path / "mine.sqlite")
    assert main(["import", FAILED, "--db", db, "--case-id", "c1", "--group", "g1"]) == 0
    capsys.readouterr()
    rc = main(["dataset", "--db", db, "--out", str(tmp_path / "ds"), "--name", "mine"])
    err = capsys.readouterr().err
    assert rc == 1 and "convergelab benchmark" in err and "convergelab import" in err


def test_diagnose_text_and_json(capsys):
    rc, out = run(capsys, "diagnose", FAILED)
    assert rc == 0 and "did not converge" in out and "recoverability score" in out
    rc, out = run(capsys, "diagnose", FAILED, "--json")
    d = json.loads(out)
    assert d["converged"] is False and set(d["decisions"]) == {"A", "B", "D"}
    # reasons are shown with action titles, not as a Python list of ids
    why = d["decisions"]["A"]["why"]
    assert "['" not in why and "Conservative automatic incrementation >" in why


def test_watch_once_replays_the_logs(capsys):
    rc, out = run(capsys, "watch", FAILED, "--once")
    assert rc == 0 and "iteration" in out and "score" in out


def test_watch_refuses_stop_without_pid(capsys):
    with pytest.raises(SystemExit) as e:
        main(["watch", FAILED, "--once", "--stop-above", "0.9"])
    assert "--pid" in str(e.value.code)


def test_models_lists_the_four_models(capsys):
    rc, out = run(capsys, "models", "--json")
    doc = json.loads(out)
    names = {c["name"] for c in doc["models"]}
    assert rc == 0 and {"preflight_risk", "early_warning", "action_success", "recoverability"} <= names
    rc, out = run(capsys, "models")
    assert rc == 0 and "policy D" in out


def test_train_refuses_to_overwrite_the_shipped_models():
    with pytest.raises(SystemExit) as e:
        main(["train", "--datasets", "datasets/exp1", "--out", MODELS_DIR])
    assert "refusing to overwrite" in str(e.value.code)
