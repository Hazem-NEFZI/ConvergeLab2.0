"""Lab: every command-line workflow, started from the local app.

Each tool is one ``convergelab`` command.  The browser never sends a command line:
it sends the values of a fixed list of fields.  The server checks every value and
builds the argument list itself, then runs ``python -m convergelab <arguments>``
(no shell) as a background job whose output the page shows live.

The rules are those of the command line, checked before anything starts:

* outputs go to new paths: an existing output file or folder is refused, so earlier
  results are never overwritten (a benchmark work folder may be given again: the
  runner then resumes it and re-runs only what is missing);
* tools that start the solver need the user's confirmation and are unavailable when
  the app was started with ``--no-execute``;
* the shipped, frozen models can never be the output of training.
"""
from __future__ import annotations

import importlib.util
import os
import re
from typing import Any, Dict, List, Optional

from ..predict.freeze import MODELS_DIR

NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
CASE_SETS = ("exp1", "exp2", "exp3", "exp4")
TABLES = ("attempts", "cases", "signatures", "verifications", "reference_solutions", "experiments", "decisions")
MAX_LIST = 20


class LabError(ValueError):
    """A field value the server refuses (shown to the user as is)."""


def F(name: str, label: str, kind: str, **kw: Any) -> Dict[str, Any]:
    return {"name": name, "label": label, "kind": kind, **kw}


def _cpu() -> int:
    return max(1, os.cpu_count() or 1)


def _has_sklearn() -> bool:
    return importlib.util.find_spec("sklearn") is not None


# ---------------------------------------------------------------------------- tools
# kind: in_file | in_dir | in_any | in_dirs (one per line) | db_new_or_existing | out_file | out_dir | work_dir
#       | choice | int | float | bool | name
TOOLS: Dict[str, Dict[str, Any]] = {
    "benchmark": {
        "group": "Make data", "title": "Run a benchmark", "solver": True,
        "text": "Generate a case set, run every case as written, then every applicable numerical change on each "
                "failed case, then the reference runs and the verification. This is how the training and test "
                "data of the shipped models were made.",
        "fields": [
            F("case_set", "Case set", "choice", choices=list(CASE_SETS), default="exp1",
              help="exp1: the 168-case benchmark; exp2: as-submitted numerics; exp3, exp4: the held-out test "
                   "sets. Each is described in its protocol in docs/."),
            F("smoke", "Smoke version: 4 cases, a few minutes", "bool", default=False),
            F("work", "Work folder", "work_dir", placeholder="work/my_benchmark",
              help="A new or empty folder. Give the folder of an interrupted benchmark to resume it: only the "
                   "missing runs are run."),
            F("workers", "Solver processes in parallel", "int", min=1, max=_cpu(), default=min(3, _cpu())),
        ],
        "argv": lambda v: ["benchmark", "--case-set", v["case_set"], "--work", v["work"],
                           "--workers", str(v["workers"])] + (["--smoke"] if v["smoke"] else []),
        "outputs": lambda v: [v["work"], os.path.join(v["work"], "convergelab.sqlite")],
    },
    "import": {
        "group": "Make data", "title": "Import a run",
        "text": "Add one finished CalculiX run (or a solver log in the ConvergeLab JSON/CSV format) to a local "
                "database, with its failure signature and verification state.",
        "fields": [
            F("run", "Run directory or log file", "in_any", placeholder="/path/to/run_dir"),
            F("db", "Database", "db_new_or_existing", placeholder="my_runs.sqlite",
              help="Created if it does not exist; otherwise the run is added to it."),
            F("job", "CalculiX job name", "name", default="job", required=False),
            F("case_id", "Case id", "name", required=False, help="Default: the name of the run folder."),
            F("group", "Base-model group", "name", required=False,
              help="Runs of the same base model share a group, so data splits keep them together."),
            F("family", "Calculation family label", "name", required=False),
        ],
        "argv": lambda v: ["import", v["run"], "--db", v["db"]] + _opt(v, "job", "case_id", "group", "family"),
        "outputs": lambda v: [v["db"]],
    },
    "dataset": {
        "group": "Make data", "title": "Build a training dataset",
        "text": "Turn a benchmark database into the training tables of the four models (pre-flight, early "
                "warning, action success, recoverability). Needs a database written by a benchmark: imported "
                "runs have no action matrix and give no rows.",
        "fields": [
            F("db", "Benchmark database", "in_file", placeholder="work/my_benchmark/convergelab.sqlite"),
            F("out", "New dataset folder", "out_dir", placeholder="datasets/mine"),
            F("name", "Dataset label", "name", placeholder="mine"),
            F("per_attempt_limit", "CPU-s limit for a successful change", "float", min=1, max=86400, default=120),
        ],
        "argv": lambda v: ["dataset", "--db", v["db"], "--out", v["out"], "--name", v["name"],
                           "--per-attempt-limit", _num(v["per_attempt_limit"])],
        "outputs": lambda v: [v["out"]],
    },
    "train": {
        "group": "Models", "title": "Train models",
        "text": "Train the four models, their baselines and policy D on one or more datasets, with the same "
                "grouped cross-validation, selection and calibration as the shipped models.",
        "needs": ("sklearn", 'scikit-learn is not installed: pip install -e ".[train]"'),
        "fields": [
            F("datasets", "Dataset folders (one per line)", "in_dirs", dataset=True,
              placeholder="datasets/exp1\ndatasets/exp2\ndatasets/exp3"),
            F("out", "New model folder", "out_dir", placeholder="my_models"),
        ],
        "argv": lambda v: ["train", "--datasets", *v["datasets"], "--out", v["out"]],
        "outputs": lambda v: [v["out"]],
        "models_out": "out",
    },
    "holdout": {
        "group": "Models", "title": "Held-out evaluation",
        "text": "Score a model folder on a dataset it was not trained on, against the baselines, with cluster-"
                "bootstrap intervals and the policy comparison. Refuses models that differ from their freeze "
                "manifest unless you allow it (the report then says so).",
        "fields": [
            F("test", "Held-out dataset folder", "in_dir", dataset=True, placeholder="datasets/exp4"),
            F("train", "The models' training datasets (one per line)", "in_dirs", dataset=True,
              placeholder="datasets/exp1\ndatasets/exp2\ndatasets/exp3",
              help="Used to refit the baselines and policy C on the same data as the models."),
            F("models", "Model folder", "in_dir", models=True, default_from="models_dir"),
            F("out", "New results folder", "out_dir", placeholder="results/my_holdout"),
            F("allow_unfrozen", "Evaluate even if the models differ from their freeze manifest", "bool",
              default=False),
        ],
        "argv": lambda v: ["holdout", "--test", v["test"], "--train", *v["train"], "--models", v["models"],
                           "--out", v["out"]] + (["--allow-unfrozen"] if v["allow_unfrozen"] else []),
        "outputs": lambda v: [os.path.join(v["out"], "holdout_report.md"),
                              os.path.join(v["out"], "holdout_results.json"),
                              os.path.join(v["out"], "holdout_per_case.csv")],
    },
    "compare": {
        "group": "Results", "title": "Compare recovery policies",
        "text": "Replay policies A, B, C and the oracle on the executed action matrix of a benchmark database, "
                "under the recovery budget, and write the results and the report.",
        "fields": [
            F("db", "Benchmark database", "in_file", placeholder="work/my_benchmark/convergelab.sqlite"),
            F("out", "New results folder", "out_dir", placeholder="results/my_comparison"),
            F("experiment_id", "Experiment id", "name", default="policy-comparison-v1"),
            F("budget", "Budget file (optional)", "in_file", required=False, placeholder="default budget"),
            F("no_sweeps", "Skip the budget and tolerance sweeps (faster)", "bool", default=False),
        ],
        "argv": lambda v: ["compare", "--db", v["db"], "--out", v["out"], "--experiment-id", v["experiment_id"]]
                          + (["--budget", v["budget"]] if v.get("budget") else [])
                          + (["--no-sweeps"] if v["no_sweeps"] else []),
        "outputs": lambda v: [os.path.join(v["out"], "benchmark_report.md"),
                              os.path.join(v["out"], "benchmark_results.json")],
    },
    "report": {
        "group": "Results", "title": "Write the report",
        "text": "Write the markdown report from a results file of the policy comparison.",
        "fields": [
            F("results", "Results file", "in_file", ext=".json", placeholder="results/benchmark_results.json"),
            F("out", "New report file", "out_file", ext=".md", placeholder="results/my_report.md"),
        ],
        "argv": lambda v: ["report", "--results", v["results"], "--out", v["out"]],
        "outputs": lambda v: [v["out"]],
    },
    "dashboard": {
        "group": "Results", "title": "Write the static dashboard",
        "text": "Write the self-contained HTML dashboard of a policy comparison (one file, no external "
                "resources), to open in a browser or share.",
        "fields": [
            F("results", "Results file", "in_file", ext=".json", placeholder="results/benchmark_results.json"),
            F("db", "Benchmark database", "in_file", placeholder="work/my_benchmark/convergelab.sqlite"),
            F("out", "New HTML file", "out_file", ext=".html", placeholder="results/my_dashboard.html"),
        ],
        "argv": lambda v: ["dashboard", "--results", v["results"], "--db", v["db"], "--out", v["out"]],
        "outputs": lambda v: [v["out"]],
    },
    "export": {
        "group": "Results", "title": "Export a table to CSV",
        "text": "Write one table of a ConvergeLab database to a CSV file, for a spreadsheet or your own analysis.",
        "fields": [
            F("db", "Database", "in_file", placeholder="work/my_benchmark/convergelab.sqlite"),
            F("table", "Table", "choice", choices=list(TABLES), default="attempts"),
            F("out", "New CSV file", "out_file", ext=".csv", placeholder="attempts.csv"),
        ],
        "argv": lambda v: ["export", "--db", v["db"], "--table", v["table"], "--out", v["out"]],
        "outputs": lambda v: [v["out"]],
    },
    "stage1": {
        "group": "Solver", "title": "Verify the solver",
        "text": "Check the CalculiX installation: the official contact example compared with its reference "
                "output (when the example set is installed), a frictionless block compared with the closed-form "
                "solution, and a ring compared with the classical ring stiffness (plausibility only).",
        "solver": True,
        "fields": [
            F("work", "New work folder", "out_dir", placeholder="work/stage1_check"),
            F("out", "New results file", "out_file", ext=".json", placeholder="results/stage1_check.json"),
        ],
        "argv": lambda v: ["stage1", "--work", v["work"], "--out", v["out"]],
        "outputs": lambda v: [v["out"]],
    },
    "info": {
        "group": "Solver", "title": "Adapter capabilities",
        "text": "What each solver adapter can and cannot do on this computer: solver version, linear solvers, "
                "restart, monitoring and the numerical changes it supports.",
        "fields": [],
        "argv": lambda v: ["info"],
        "outputs": lambda v: [],
    },
}
GROUPS = ("Make data", "Models", "Results", "Solver")


def _opt(v: Dict[str, Any], *names: str) -> List[str]:
    out: List[str] = []
    for n in names:
        if v.get(n):
            out += ["--" + n.replace("_", "-"), str(v[n])]
    return out


def _num(x: float) -> str:
    return str(int(x)) if float(x).is_integer() else repr(float(x))


def _abs(p: str) -> str:
    return os.path.abspath(os.path.expanduser(p.strip()))


def _is_dataset(d: str) -> bool:
    return os.path.isfile(os.path.join(d, "manifest.json"))


def _is_models(d: str) -> bool:
    return os.path.isfile(os.path.join(d, "policy_d.json")) and os.path.isfile(os.path.join(d, "action_success.json"))


def check_field(f: Dict[str, Any], raw: Any) -> Any:
    """The checked value of one field (paths made absolute), or :class:`LabError`."""
    kind, label = f["kind"], f["label"]
    required = f.get("required", kind not in ("bool",))
    if kind == "bool":
        if raw is None:
            return bool(f.get("default", False))
        if not isinstance(raw, bool):
            raise LabError(f"{label}: true or false expected")
        return raw
    if raw is None or (isinstance(raw, str) and not raw.strip()):
        if "default" in f:
            raw = f["default"]
        elif not required:
            return None
        else:
            raise LabError(f"{label}: required")
    if kind == "choice":
        if raw not in f["choices"]:
            raise LabError(f"{label}: one of {', '.join(f['choices'])}")
        return raw
    if kind in ("int", "float"):
        if isinstance(raw, bool) or not isinstance(raw, (int, float, str)):
            raise LabError(f"{label}: a number is expected")
        try:
            x = float(raw)
        except ValueError:
            raise LabError(f"{label}: a number is expected")
        if kind == "int" and not x.is_integer():
            raise LabError(f"{label}: a whole number is expected")
        if not (f["min"] <= x <= f["max"]):
            raise LabError(f"{label}: between {_num(f['min'])} and {_num(f['max'])}")
        return int(x) if kind == "int" else x
    if kind == "name":
        if not isinstance(raw, str) or not NAME.match(raw.strip()):
            raise LabError(f"{label}: letters, digits, '.', '_' and '-' only (at most 64, not starting with '-')")
        return raw.strip()
    if kind == "in_dirs":
        items = raw if isinstance(raw, list) else str(raw).splitlines()
        items = [_abs(x) for x in items if isinstance(x, str) and x.strip()]
        if not items:
            raise LabError(f"{label}: give at least one folder")
        if len(items) > MAX_LIST:
            raise LabError(f"{label}: at most {MAX_LIST} folders")
        if len(set(items)) != len(items):
            raise LabError(f"{label}: a folder is listed twice")
        for d in items:
            _check_in(f, d, "dir")
        return items
    if not isinstance(raw, str):
        raise LabError(f"{label}: a path is expected")
    p = _abs(raw)
    if kind in ("in_file", "in_dir", "in_any"):
        _check_in(f, p, {"in_file": "file", "in_dir": "dir", "in_any": "any"}[kind])
        return p
    if kind == "db_new_or_existing":
        if os.path.isdir(p):
            raise LabError(f"{label}: {p} is a folder; give a database file")
        if not os.path.isfile(p) and not os.path.isdir(os.path.dirname(p) or "."):
            raise LabError(f"{label}: the folder {os.path.dirname(p)} does not exist")
        return p
    if kind in ("out_file", "out_dir"):
        if os.path.lexists(p):
            raise LabError(f"{label}: {p} already exists. Choose a new path: results are never overwritten")
        ext = f.get("ext")
        if ext and not p.lower().endswith(ext):
            raise LabError(f"{label}: the file name must end with {ext}")
        if os.path.abspath(p) == os.path.abspath(MODELS_DIR):
            raise LabError(f"{label}: the shipped, frozen models cannot be written")
        return p
    if kind == "work_dir":
        if os.path.isfile(p):
            raise LabError(f"{label}: {p} is a file")
        if os.path.isdir(p) and os.listdir(p) and not os.path.isfile(os.path.join(p, "convergelab.sqlite")):
            raise LabError(f"{label}: {p} is not empty and is not a benchmark work folder. Choose a new folder "
                           "(or the folder of a benchmark to resume)")
        return p
    raise LabError(f"{label}: unknown field kind {kind}")


def _check_in(f: Dict[str, Any], p: str, what: str) -> None:
    label = f["label"]
    ok = {"file": os.path.isfile, "dir": os.path.isdir, "any": os.path.exists}[what](p)
    if not ok:
        raise LabError(f"{label}: no such {'file' if what == 'file' else 'folder' if what == 'dir' else 'path'}: {p}")
    if f.get("ext") and not p.lower().endswith(f["ext"]):
        raise LabError(f"{label}: a {f['ext']} file is expected")
    if f.get("dataset") and not _is_dataset(p):
        raise LabError(f"{label}: {p} is not a dataset folder (no manifest.json; build one with 'Build a "
                       "training dataset')")
    if f.get("models") and not _is_models(p):
        raise LabError(f"{label}: {p} is not a model folder (no policy_d.json and action_success.json)")


def availability(name: str, allow_execute: bool, solver_available: bool) -> Optional[str]:
    """Why a tool cannot run in this session (None: it can)."""
    t = TOOLS[name]
    if t.get("solver"):
        if not allow_execute:
            return "solver runs are disabled in this session (the app was started with --no-execute)"
        if not solver_available:
            return "CalculiX (ccx) was not found on PATH"
    need = t.get("needs")
    if need and need[0] == "sklearn" and not _has_sklearn():
        return need[1]
    return None


def describe(allow_execute: bool, solver_available: bool, defaults: Dict[str, str]) -> Dict[str, Any]:
    """The tool list for the page (fields, defaults and availability)."""
    tools = []
    for name, t in TOOLS.items():
        fields = []
        for f in t["fields"]:
            g = {k: v for k, v in f.items() if k not in ("default_from",)}
            if f.get("default_from"):
                g["default"] = defaults.get(f["default_from"])
            g.setdefault("required", f["kind"] != "bool" and f.get("required", True))
            fields.append(g)
        tools.append({"name": name, "group": t["group"], "title": t["title"], "text": t["text"],
                      "solver": bool(t.get("solver")), "fields": fields,
                      "unavailable": availability(name, allow_execute, solver_available)})
    return {"groups": list(GROUPS), "tools": tools}


def build(name: str, values: Any, defaults: Dict[str, str]) -> Dict[str, Any]:
    """Checked values, argument list and expected outputs of one tool run."""
    if name not in TOOLS:
        raise LabError("unknown tool")
    if not isinstance(values, dict):
        raise LabError("values: an object is expected")
    t = TOOLS[name]
    known = {f["name"] for f in t["fields"]}
    extra = sorted(set(values) - known)
    if extra:
        raise LabError(f"unknown field(s): {', '.join(extra)}")
    v: Dict[str, Any] = {}
    for f in t["fields"]:
        raw = values.get(f["name"])
        if (raw is None or raw == "") and f.get("default_from"):
            raw = defaults.get(f["default_from"])
        v[f["name"]] = check_field(f, raw)
    argv: List[str] = t["argv"](v)
    if not all(isinstance(a, str) for a in argv) or argv[0] != name:
        raise LabError("internal error: bad argument list")
    return {"tool": name, "values": v, "argv": argv, "outputs": t["outputs"](v), "solver": bool(t.get("solver")),
            "models_out": v.get(t["models_out"]) if t.get("models_out") else None}

