"""Freeze manifest for the shipped models (written before the experiment-3 outcomes are read).

``FROZEN.json`` records the SHA-256 of every model file and of every source file
that turns inputs into features, scores, policy decisions or evaluation metrics.
:func:`check` refuses to continue when any of them differs, so a held-out
evaluation can only run with exactly the frozen models and code.
"""
from __future__ import annotations

import hashlib
import json
import os
import time
from typing import Dict, List

PKG = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MODELS_DIR = os.path.join(PKG, "models")

FROZEN_CODE = (
    "predict/deck_features.py", "predict/watch_features.py", "predict/dataset.py", "predict/models.py",
    "predict/preflight.py", "predict/metrics.py", "predict/train.py", "predict/freeze.py",
    "experiments/evaluate3.py", "experiments/evaluate.py", "policies/learned.py", "policies/base.py",
    "policies/fixed.py", "policies/rules.py", "policies/history.py", "orchestrator.py", "budget.py", "actions.py",
    "diagnostics/features.py", "diagnostics/classify.py", "adapters/calculix/parsers.py",
    "adapters/calculix/deck.py", "data/budget_default.yaml", "data/tolerances.yaml",
)


def _sha(path: str) -> str:
    with open(path, "rb") as fh:
        return hashlib.sha256(fh.read()).hexdigest()


def snapshot(models_dir: str = MODELS_DIR) -> Dict[str, Dict[str, str]]:
    models = {f: _sha(os.path.join(models_dir, f)) for f in sorted(os.listdir(models_dir))
              if f.endswith(".json") and f != "FROZEN.json"}
    code = {f: _sha(os.path.join(PKG, f)) for f in FROZEN_CODE}
    return {"models": models, "code": code}


def write(models_dir: str = MODELS_DIR, note: str = "") -> Dict[str, object]:
    doc = {"frozen_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "note": note, **snapshot(models_dir)}
    with open(os.path.join(models_dir, "FROZEN.json"), "w") as fh:
        json.dump(doc, fh, indent=1, sort_keys=True)
    return doc


def check(models_dir: str = MODELS_DIR) -> List[str]:
    """Differences between the current files and the freeze manifest (empty list = identical)."""
    path = os.path.join(models_dir, "FROZEN.json")
    if not os.path.exists(path):
        return ["no FROZEN.json manifest"]
    frozen = json.load(open(path))
    now = snapshot(models_dir)
    diffs = []
    for kind in ("models", "code"):
        for f in sorted(set(frozen[kind]) | set(now[kind])):
            if frozen[kind].get(f) != now[kind].get(f):
                diffs.append(f"{kind}/{f}: frozen {str(frozen[kind].get(f))[:12]} now {str(now[kind].get(f))[:12]}")
    return diffs
