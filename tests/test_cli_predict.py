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


def test_diagnose_text_and_json(capsys):
    rc, out = run(capsys, "diagnose", FAILED)
    assert rc == 0 and "did not converge" in out and "recoverability score" in out
    rc, out = run(capsys, "diagnose", FAILED, "--json")
    d = json.loads(out)
    assert d["converged"] is False and set(d["decisions"]) == {"A", "B", "D"}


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
