"""Local web app: ``convergelab app``.

The app can start solver processes, so it is guarded like a local admin tool:

* it binds to the loopback address only (127.0.0.1);
* every ``/api/`` request must carry the per-session token in the
  ``X-ConvergeLab-Token`` header.  The token reaches the browser in the URL
  *fragment*, which browsers never send to a server, so it is not logged;
* the ``Host`` header must name the loopback address and this port (guard
  against DNS rebinding);
* ``POST`` requests must be ``application/json`` and, when the browser sends an
  ``Origin``, it must be this app's own origin; no CORS headers are ever sent;
* responses carry a strict Content-Security-Policy, ``nosniff``,
  ``no-referrer`` and ``no-store``; static files come from a fixed whitelist;
* a solver is started only by ``POST /api/run`` or a solver tool of ``POST /api/lab``
  with ``"confirm": true``, and never when the app was started with ``--no-execute``;
* lab tools (:mod:`convergelab.app.lab`) are ``convergelab`` commands whose arguments
  the server builds from checked fields: no command line, no shell, and outputs only
  to new paths.

Nothing is sent anywhere: the page loads no external resource and the server
makes no outbound connection.
"""
from __future__ import annotations

import hmac
import json
import math
import os
import re
import secrets
import shutil
import sys
import tempfile
import threading
import time
import webbrowser
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlsplit

from .. import __version__
from ..predict import service
from . import lab
from .jobs import JobManager

STATIC_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "static")
STATIC_FILES = {"/": ("index.html", "text/html; charset=utf-8"),
                "/index.html": ("index.html", "text/html; charset=utf-8"),
                "/app.css": ("app.css", "text/css; charset=utf-8"),
                "/app.js": ("app.js", "text/javascript; charset=utf-8"),
                "/favicon.svg": ("favicon.svg", "image/svg+xml")}
MAX_BODY = 64 * 1024 * 1024  # uploads of solver logs (.dat files can be large)
CSP = ("default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:; connect-src 'self'; "
       "font-src 'self'; object-src 'none'; base-uri 'none'; form-action 'none'; frame-ancestors 'none'")
TOKEN_HEADER = "X-ConvergeLab-Token"
UPLOAD_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,120}$")
UPLOAD_EXT = (".inp", ".sta", ".cvg", ".dat", ".stdout", ".log", ".txt", ".json", ".frd_header", ".msg")
POLICIES = ("A", "B", "D")

EXAMPLES = {
    "block_direct": {
        "title": "Block compression, fixed increments (DIRECT)",
        "text": "Rubber-like block pressed by a rigid platen, 60 % compression, friction 0.4, written with "
                "*STATIC,DIRECT and fixed increments of 0.1.",
        "spec": {"family": "block", "geometry": {"a": 20.0, "b": 10.0}, "mesh": {"nx": 8, "ny": 4},
                 "compression": 0.6, "contact": {"friction": 0.4, "ctype": "NODE TO SURFACE"},
                 "numerics": {"initial_increment": 0.1, "direct": True}}},
    "block_default": {
        "title": "Block compression, solver defaults",
        "text": "Same block, 30 % compression, frictionless, whole step as the first increment and CalculiX "
                "default increment controls.",
        "spec": {"family": "block", "geometry": {"a": 20.0, "b": 10.0}, "mesh": {"nx": 8, "ny": 4},
                 "compression": 0.3, "contact": {"friction": 0.0, "ctype": "NODE TO SURFACE"},
                 "numerics": {"initial_increment": 1.0}}},
    "ring_tight": {
        "title": "Ring with a stiff band, tight Newton controls",
        "text": "Ring pressed between platens with a stiff band in the outer row, 55 % travel, friction 0.3 and "
                "*CONTROLS that allow at most 10 Newton iterations per increment.",
        "spec": {"family": "ring", "geometry": {"r_out": 20.0, "t": 2.5}, "mesh": {"nr": 3, "nt": 32},
                 "compression": 0.55, "contact": {"friction": 0.3, "ctype": "SURFACE TO SURFACE"},
                 "reinforcement": {"row_from_outside": 1, "youngs": 500.0},
                 "numerics": {"initial_increment": 0.1,
                              "controls_time_incrementation": "4,8,9,10,10,4,12,3,6,3"}}},
}


class ApiError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status


def _json_safe(v: Any) -> Any:
    if isinstance(v, float) and not math.isfinite(v):
        return None
    if isinstance(v, dict):
        return {str(k): _json_safe(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [_json_safe(x) for x in v]
    return v


_DESCRIPTIONS: Dict[str, str] = {}


def annotate(v: Any) -> Any:
    """Add a plain-language ``description`` next to every model input name found in a result."""
    if isinstance(v, dict):
        out = {k: annotate(x) for k, x in v.items()}
        f = v.get("feature")
        if isinstance(f, str) and "description" not in v:
            if f not in _DESCRIPTIONS:
                _DESCRIPTIONS[f] = service.describe_feature(f)
            out["description"] = _DESCRIPTIONS[f]
        return out
    if isinstance(v, list):
        return [annotate(x) for x in v]
    return v


def _experiment_brief(e: Dict[str, Any]) -> Dict[str, Any]:
    """One held-out experiment for the Models view: verdicts, headline metrics and policy results."""
    return {"id": e["id"], "title": e["title"], "models_version": e.get("models_version"),
            "protocol": e.get("protocol"), "train_datasets": e.get("train_datasets"), "n_cases": e.get("n_cases"),
            "models": {n: {k: m.get(k) for k in ("n", "n_groups", "prevalence", "auc", "brier", "ece", "verdict",
                                                  "baselines")} for n, m in (e.get("models") or {}).items()},
            "early_warning_operating_point": e.get("early_warning_operating_point"),
            "policies": e.get("policies")}


def _path(value: Any, what: str, kind: str = "file") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ApiError(400, f"{what}: give a path")
    p = os.path.abspath(os.path.expanduser(value.strip()))
    ok = os.path.isfile(p) if kind == "file" else os.path.isdir(p)
    if not ok:
        raise ApiError(400, f"{what}: no such {'file' if kind == 'file' else 'directory'}: {p}")
    return p


class App:
    """State of one app session (models, jobs, upload area) and the API handlers."""

    def __init__(self, models: Optional[str], runs: str, allow_execute: bool, token: Optional[str] = None):
        self.bundle = service.Bundle(models)
        self.token = token or secrets.token_urlsafe(32)
        self.allow_execute = allow_execute
        self.runs_root = os.path.abspath(runs)
        self.cwd = os.getcwd()
        self.jobs = JobManager(self.runs_root, self.bundle, allow_execute, cwd=self.cwd)
        self.upload_root = tempfile.mkdtemp(prefix="convergelab-app-")
        self.port = 0
        self._solver: Optional[Dict[str, Any]] = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------------ helpers
    def solver(self) -> Dict[str, Any]:
        with self._lock:
            if self._solver is None:
                from ..adapters.calculix.adapter import _probe
                exe = shutil.which("ccx")
                info = _probe(exe) if exe else {"version": None, "linear_solvers": []}
                self._solver = {"available": bool(exe), "executable": exe, "version": info.get("version"),
                                "linear_solvers": list(info.get("linear_solvers") or [])}
            return self._solver

    def freeze_state(self) -> Dict[str, Any]:
        if not self.bundle.shipped:
            return {"checked": False, "ok": None, "note": f"custom model directory {self.bundle.directory}: "
                                                         "not covered by the freeze manifest"}
        from ..predict.freeze import check
        diffs = check(self.bundle.directory)
        return {"checked": True, "ok": not diffs, "differences": diffs[:12],
                "frozen_at_utc": (self.bundle.frozen or {}).get("frozen_at_utc")}

    def evidence(self) -> Dict[str, Any]:
        """Held-out experiments, split into those run with exactly these model files and the others."""
        from ..predict import evidence
        return evidence.for_bundle(evidence.load_summary(), evidence.bundle_hashes(self.bundle.directory))

    def _new_upload_dir(self) -> str:
        return tempfile.mkdtemp(prefix="u", dir=self.upload_root)

    def _save_files(self, files: Any) -> Tuple[str, List[str]]:
        if not isinstance(files, list) or not files:
            raise ApiError(400, "files: give a non-empty list of {name, text}")
        d = self._new_upload_dir()
        names = []
        for f in files:
            if not isinstance(f, dict):
                raise ApiError(400, "files: each entry must be {name, text}")
            name, text = f.get("name"), f.get("text")
            if not isinstance(name, str) or not UPLOAD_NAME.match(name) or not name.lower().endswith(UPLOAD_EXT):
                raise ApiError(400, f"file name not accepted: {name!r} (allowed endings: {', '.join(UPLOAD_EXT)})")
            if not isinstance(text, str):
                raise ApiError(400, f"{name}: text content expected")
            with open(os.path.join(d, name), "w", encoding="latin-1", errors="replace", newline="") as fh:
                fh.write(text)
            names.append(name)
        return d, names

    @staticmethod
    def _complete_upload(d: str, job: str, names: List[str]) -> List[str]:
        """Name the solver screen output as the parser expects it; say what is missing."""
        notes = []
        if f"{job}.stdout" not in names:
            screen = [n for n in names if n.lower().endswith((".stdout", ".log", ".txt"))]
            if len(screen) == 1:
                os.replace(os.path.join(d, screen[0]), os.path.join(d, f"{job}.stdout"))
                notes.append(f"{screen[0]} used as the solver screen output")
            else:
                notes.append("no solver screen output uploaded (the text CalculiX prints while it runs): its error "
                             "messages are missing, so the failure category can be 'unknown'")
        if f"{job}.inp" not in names:
            notes.append("no input deck uploaded: deck inputs, applicable changes and policy D are unavailable")
        if f"{job}.dat" not in names:
            notes.append("no .dat file uploaded: reaction-force features are missing")
        return notes

    # ------------------------------------------------------------------ GET
    def status(self, _body=None) -> Dict[str, Any]:
        b = self.bundle
        return {"version": __version__, "models_dir": b.directory, "shipped_models": b.shipped,
                "models": sorted(n for n in b.models if not n.startswith("baseline_")),
                "policy_d": bool(b.policy_doc), "freeze": self.freeze_state(), "solver": self.solver(),
                "allow_execute": self.allow_execute, "runs_root": self.runs_root, "busy": self.jobs.busy(),
                "evidence": self.evidence()["levels"], "python": sys.version.split()[0], "cwd": self.cwd,
                "shipped_models_dir": os.path.abspath(service.MODELS_DIR)}

    def models(self, _body=None) -> Dict[str, Any]:
        b = self.bundle
        ev = self.evidence()
        cards = service.model_cards(b)
        for c in cards:
            c["evidence"] = [{"experiment": e["id"], "title": e["title"], "n_cases": e["n_cases"],
                              **e["models"][c["name"]]} for e in ev["current"] if c["name"] in e["models"]]
            if c["name"] in ev["levels"]:
                c["evidence_level"] = ev["levels"][c["name"]]
            m = b.get(c["name"])
            c["input_names"] = [{"feature": n} for n in m.inputs]
            tr = b.report.get("tasks", {}).get(c["name"], {})
            cv = tr.get("oof_selected_calibrated_in_sample") or tr.get("oof")
            c["reliability"] = cv.get("reliability") if cv else None
            c["operating_point"] = tr.get("operating_point_oof") or tr.get("operating_point_train")
            c["candidates"] = tr.get("candidates")
        rep = {k: b.report.get(k) for k in ("seed", "sklearn_version", "datasets", "seconds")}
        pol = dict(b.policy_doc or {})
        return annotate({"cards": cards, "training": rep, "policy_d": {k: pol.get(k) for k in
                                                                       ("beta", "p_stop", "action_costs")},
                         "policy_d_selection": (b.report.get("policy_d") or {}).get("inner_table"),
                         "evidence": {"current": [_experiment_brief(e) for e in ev["current"]],
                                      "other": [_experiment_brief(e) for e in ev["other"]]},
                         "freeze": self.freeze_state()})

    def list_jobs(self, _body=None) -> Dict[str, Any]:
        return {"jobs": [{"id": j.id, "kind": j.kind, "state": j.state, "deck": j.params.get("deck"),
                          "tool": j.params.get("tool"), "argv": j.params.get("argv"), "created": j.created,
                          "elapsed_s": round((j.finished or time.time()) - j.created, 1)}
                         for j in sorted(self.jobs.jobs.values(), key=lambda j: -j.created)]}

    def lab_tools(self, _body=None) -> Dict[str, Any]:
        return {**lab.describe(self.allow_execute, self.solver()["available"], self._lab_defaults()),
                "cwd": self.cwd}

    def _lab_defaults(self) -> Dict[str, str]:
        return {"models_dir": self.bundle.directory}

    def job(self, job_id: str) -> Dict[str, Any]:
        j = self.jobs.get(job_id)
        if j is None:
            raise ApiError(404, "no such job")
        snap = j.snapshot()
        rd = snap.get("current_run_dir")
        if rd and os.path.isdir(rd):
            running = j.state == "running" and (not snap["attempts"] or snap["attempts"][-1]["run_dir"] != rd)
            try:
                snap["timeline"] = service.early_warning_timeline(rd, "job", self.bundle, finished=not running)
            except Exception as exc:  # partial logs while the solver writes them
                snap["timeline"] = {"error": f"{type(exc).__name__}: {exc}"}
            snap["timeline_running"] = running
        return annotate(snap)

    def recent_runs(self, _body=None) -> Dict[str, Any]:
        out = []
        if os.path.isdir(self.runs_root):
            for name in os.listdir(self.runs_root):
                d = os.path.join(self.runs_root, name)
                if os.path.isdir(d) and os.path.exists(os.path.join(d, "job.inp")):
                    out.append({"run_dir": d, "name": name, "mtime": os.path.getmtime(d)})
        out.sort(key=lambda r: -r["mtime"])
        return {"runs_root": self.runs_root, "runs": out[:50]}

    def examples(self, _body=None) -> Dict[str, Any]:
        return {"examples": [{"id": k, "title": v["title"], "text": v["text"]} for k, v in EXAMPLES.items()]}

    # ------------------------------------------------------------------ POST
    def make_example(self, body: Dict[str, Any]) -> Dict[str, Any]:
        from ..benchmarks.compression import CaseSpec, write_deck
        ex = EXAMPLES.get(body.get("id"))
        if ex is None:
            raise ApiError(400, "unknown example")
        d = self._new_upload_dir()
        p = os.path.join(d, f"{body['id']}.inp")
        with open(p, "w", encoding="latin-1") as fh:
            fh.write(write_deck(CaseSpec.from_dict(ex["spec"]), title=f"ConvergeLab synthetic example: "
                                                                       f"{ex['title']}"))
        return {"deck_path": p, "title": ex["title"]}

    def check(self, body: Dict[str, Any]) -> Dict[str, Any]:
        if body.get("text") is not None:
            name = body.get("name") or "uploaded.inp"
            d, _ = self._save_files([{"name": name, "text": body["text"]}])
            path = os.path.join(d, name)
        else:
            path = _path(body.get("path"), "deck")
        rep = service.preflight(path, bundle=self.bundle)
        rep["deck_path"] = path
        rep["uploaded"] = body.get("text") is not None
        for st in rep.get("steps", []):
            st["feature_list"] = [{"feature": f"d_{k}", "value": v} for k, v in st.get("features", {}).items()]
        return annotate(rep)

    def diagnose(self, body: Dict[str, Any]) -> Dict[str, Any]:
        if body.get("files"):
            d, names = self._save_files(body["files"])
            stems = sorted({os.path.splitext(n)[0] for n in names if n.lower().endswith((".sta", ".cvg"))})
            if not stems:
                raise ApiError(400, "upload at least the .sta and .cvg files of the run")
            if len(stems) > 1:
                raise ApiError(400, f"files of several jobs uploaded ({', '.join(stems)}): upload one run")
            run_dir, job = d, stems[0]
            deck = body.get("deck")
            notes = self._complete_upload(d, job, names)
        else:
            run_dir = _path(body.get("run_dir"), "run directory", "dir")
            job, deck, notes = body.get("job") or None, body.get("deck") or None, []
        if deck:
            deck = _path(deck, "deck")
        res = service.diagnose(run_dir, job, deck, self.bundle)
        res["upload_notes"] = notes
        res["feature_list"] = [{"feature": f"s_{k}", "value": v} for k, v in (res.get("features") or {}).items()]
        return annotate(res)

    def timeline(self, body: Dict[str, Any]) -> Dict[str, Any]:
        run_dir = _path(body.get("run_dir"), "run directory", "dir")
        return annotate(service.early_warning_timeline(run_dir, body.get("job") or None, self.bundle,
                                                       finished=bool(body.get("finished", False))))

    def preview(self, body: Dict[str, Any]) -> Dict[str, Any]:
        from ..actions import CATALOG
        if body.get("action") not in CATALOG:
            raise ApiError(400, "unknown action")
        return service.preview(_path(body.get("deck"), "deck"), body["action"])

    def run(self, body: Dict[str, Any]) -> Dict[str, Any]:
        if body.get("confirm") is not True:
            raise ApiError(400, "starting the solver needs explicit confirmation")
        if not self.allow_execute:
            raise ApiError(403, "solver execution is disabled (the app was started with --no-execute)")
        if not self.solver()["available"]:
            raise ApiError(400, "the CalculiX executable 'ccx' was not found on PATH")
        mode = body.get("mode")
        if mode not in ("run", "recover"):
            raise ApiError(400, "mode must be 'run' or 'recover'")
        params: Dict[str, Any] = {"deck": _path(body.get("deck"), "deck")}
        if mode == "recover":
            pol = str(body.get("policy") or "B").upper()
            if pol not in POLICIES:
                raise ApiError(400, "policy must be A, B or D")
            if pol == "D" and not self.bundle.policy_doc:
                raise ApiError(400, "policy D needs policy_d.json in the model directory")
            params["policy"] = pol
            if body.get("baseline_run"):
                params["baseline_run"] = _path(body["baseline_run"], "failed run", "dir")
        else:
            t = body.get("timeout_s", 600)
            if not isinstance(t, (int, float)) or not 1 <= t <= 86400:
                raise ApiError(400, "timeout_s must be between 1 and 86400 seconds")
            params["timeout_s"] = float(t)
        try:
            j = self.jobs.start(mode, params)
        except (PermissionError, RuntimeError, FileNotFoundError) as exc:
            raise ApiError(409 if isinstance(exc, RuntimeError) else 400, str(exc))
        return {"job": j.id}

    def stop(self, job_id: str) -> Dict[str, Any]:
        j = self.jobs.get(job_id)
        if j is None:
            raise ApiError(404, "no such job")
        self.jobs.stop(j)
        return {"ok": True}

    def lab_run(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Start one lab tool: the server checks every field and builds the command itself."""
        name = body.get("tool")
        if name not in lab.TOOLS:
            raise ApiError(400, "unknown tool")
        why = lab.availability(name, self.allow_execute, self.solver()["available"])
        if why:
            raise ApiError(403 if "--no-execute" in why else 400, why)
        try:
            spec = lab.build(name, body.get("values") or {}, self._lab_defaults())
        except lab.LabError as exc:
            raise ApiError(400, str(exc))
        if spec["solver"] and body.get("confirm") is not True:
            raise ApiError(400, "starting the solver needs explicit confirmation")
        kinds = {f["name"]: f["kind"] for f in lab.TOOLS[name]["fields"]}
        spec["make_parents"] = sorted({os.path.dirname(v) for k, v in spec["values"].items()
                                       if kinds[k] in ("out_file", "out_dir", "work_dir", "db_new_or_existing")
                                       and isinstance(v, str)})
        try:
            j = self.jobs.start_command(spec)
        except (PermissionError, RuntimeError) as exc:
            raise ApiError(409 if isinstance(exc, RuntimeError) else 403, str(exc))
        return {"job": j.id}

    def use_models(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Score with another model folder from now on (``dir`` null: back to the shipped models)."""
        if self.jobs.busy():
            raise ApiError(409, "a job is running; switch models when it has finished")
        d = body.get("dir")
        d = os.path.abspath(service.MODELS_DIR) if d in (None, "") else _path(d, "model folder", "dir")
        if not lab._is_models(d):
            raise ApiError(400, f"{d} is not a model folder (no policy_d.json and action_success.json)")
        b = service.Bundle(d)
        missing = [n for n in ("preflight_risk", "early_warning", "action_success", "recoverability")
                   if b.get(n) is None]
        if missing:
            raise ApiError(400, f"{d}: model file(s) missing: {', '.join(missing)}")
        self.bundle = b
        self.jobs.bundle = b
        return self.status()

    def check_folder(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Every deck below a folder, riskiest first (files included by another deck are skipped)."""
        folder = _path(body.get("path"), "folder", kind="dir")
        decks, skipped = service.expand_decks([folder], limit=service.BATCH_LIMIT)
        if len(decks) + len(skipped) > service.BATCH_LIMIT:  # the search stopped early: never show a partial list
            raise ApiError(400, f"more than {service.BATCH_LIMIT} decks below {folder}: "
                                f"choose a smaller folder or use the command line (convergelab check)")
        rows = service.sort_check_rows([service.check_row(d, self.bundle) for d in decks])
        for r in rows:
            r["name"] = os.path.relpath(r["deck"], folder)
        return {"folder": folder, "rows": rows, "skipped_include_files": [os.path.relpath(f, folder) for f in skipped]}

    def diagnose_folder(self, body: Dict[str, Any]) -> Dict[str, Any]:
        """Every CalculiX run below a folder: failed runs first, the most recoverable at the top."""
        folder = _path(body.get("path"), "folder", kind="dir")
        runs = service.expand_runs([folder], limit=service.BATCH_LIMIT)
        if len(runs) > service.BATCH_LIMIT:
            raise ApiError(400, f"more than {service.BATCH_LIMIT} runs below {folder}: "
                                f"choose a smaller folder or use the command line (convergelab diagnose)")
        rows = service.sort_run_rows([service.diagnose_row(rd, job, self.bundle) for rd, job in runs])
        for r in rows:
            r["name"] = os.path.relpath(r["run_dir"], folder)
        return {"folder": folder, "rows": rows}

    # ------------------------------------------------------------------ routing
    def route(self, method: str, path: str) -> Tuple[Callable[..., Dict[str, Any]], Tuple[Any, ...]]:
        get = {"/api/status": self.status, "/api/models": self.models, "/api/jobs": self.list_jobs,
               "/api/runs": self.recent_runs, "/api/examples": self.examples, "/api/lab": self.lab_tools}
        post = {"/api/check": self.check, "/api/diagnose": self.diagnose, "/api/timeline": self.timeline,
                "/api/preview": self.preview, "/api/run": self.run, "/api/examples": self.make_example,
                "/api/check_folder": self.check_folder, "/api/diagnose_folder": self.diagnose_folder,
                "/api/lab": self.lab_run, "/api/models/use": self.use_models}
        m = re.fullmatch(r"/api/jobs/([0-9a-f]{12})(/stop)?", path)
        if method == "GET":
            if path in get:
                return get[path], ()
            if m and not m.group(2):
                return self.job, (m.group(1),)
        elif method == "POST":
            if path in post:
                return post[path], ()
            if m and m.group(2):
                return self.stop, (m.group(1),)
        raise ApiError(404, "not found")


def make_handler(app: App):
    class Handler(BaseHTTPRequestHandler):
        server_version = "ConvergeLab"
        sys_version = ""

        def log_message(self, fmt, *args):  # quiet: requests are not logged (paths may be private)
            return

        def version_string(self):
            return "ConvergeLab"

        # ------------------------------------------------------------ responses
        def _headers(self, status: int, ctype: str, length: int) -> None:
            self.send_response(status)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(length))
            self.send_header("Content-Security-Policy", CSP)
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("Referrer-Policy", "no-referrer")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Cache-Control", "no-store")
            self.send_header("Cross-Origin-Resource-Policy", "same-origin")
            self.end_headers()

        def _send_json(self, status: int, obj: Any) -> None:
            data = json.dumps(_json_safe(obj), allow_nan=False, default=str).encode()
            self._headers(status, "application/json; charset=utf-8", len(data))
            self.wfile.write(data)

        def _error(self, status: int, msg: str) -> None:
            self._send_json(status, {"error": msg})

        # ------------------------------------------------------------ guards
        def _host_ok(self) -> bool:
            host = (self.headers.get("Host") or "").lower()
            return host in {f"127.0.0.1:{app.port}", f"localhost:{app.port}"}

        def _origin_ok(self) -> bool:
            origin = self.headers.get("Origin")
            if origin is None:
                return True
            return origin.lower() in {f"http://127.0.0.1:{app.port}", f"http://localhost:{app.port}"}

        def _token_ok(self) -> bool:
            got = self.headers.get(TOKEN_HEADER) or ""
            return hmac.compare_digest(got.encode(), app.token.encode())

        # ------------------------------------------------------------ methods
        def do_GET(self):
            if not self._host_ok():
                return self._error(HTTPStatus.MISDIRECTED_REQUEST, "unexpected Host header")
            path = urlsplit(self.path).path
            if path.startswith("/api/"):
                return self._api("GET", path, None)
            if path not in STATIC_FILES:
                return self._error(404, "not found")
            fname, ctype = STATIC_FILES[path]
            with open(os.path.join(STATIC_DIR, fname), "rb") as fh:
                data = fh.read()
            self._headers(200, ctype, len(data))
            self.wfile.write(data)

        def do_POST(self):
            if not self._host_ok():
                return self._error(HTTPStatus.MISDIRECTED_REQUEST, "unexpected Host header")
            if not self._origin_ok():
                return self._error(403, "cross-origin request refused")
            ctype = (self.headers.get("Content-Type") or "").split(";")[0].strip().lower()
            if ctype != "application/json":
                return self._error(415, "Content-Type must be application/json")
            try:
                n = int(self.headers.get("Content-Length") or 0)
            except ValueError:
                return self._error(400, "bad Content-Length")
            if n > MAX_BODY:
                return self._error(413, f"request larger than {MAX_BODY // (1024 * 1024)} MB")
            path = urlsplit(self.path).path
            if not path.startswith("/api/"):
                return self._error(404, "not found")
            if not self._token_ok():  # before reading the body
                return self._error(403, "missing or wrong session token: open the link printed by "
                                        "'convergelab app'")
            try:
                body = json.loads(self.rfile.read(n) or b"{}")
            except (ValueError, UnicodeDecodeError):
                return self._error(400, "body is not valid JSON")
            if not isinstance(body, dict):
                return self._error(400, "body must be a JSON object")
            return self._api("POST", path, body)

        def do_PUT(self):
            self._error(405, "method not allowed")

        do_DELETE = do_PATCH = do_HEAD = do_PUT

        def do_OPTIONS(self):  # no CORS: pre-flight requests are refused
            self._error(405, "method not allowed")

        def _api(self, method: str, path: str, body: Optional[Dict[str, Any]]):
            if not self._token_ok():
                return self._error(403, "missing or wrong session token: open the link printed by "
                                        "'convergelab app'")
            try:
                fn, args = app.route(method, path)
                res = fn(*args) if args else fn(body)
                return self._send_json(200, res)
            except ApiError as exc:
                return self._error(exc.status, str(exc))
            except (FileNotFoundError, ValueError, KeyError, OSError) as exc:
                return self._error(400, f"{type(exc).__name__}: {exc}")
            except Exception as exc:  # reported, not hidden
                return self._error(500, f"{type(exc).__name__}: {exc}")

    return Handler


def make_server(port: int = 8765, models: Optional[str] = None, runs: str = "convergelab_runs",
                allow_execute: bool = True, token: Optional[str] = None, tries: int = 20):
    """Create (but do not start) the server; tries the next ports when ``port`` is busy (0 = any free port)."""
    app = App(models, runs, allow_execute, token)
    last: Optional[OSError] = None
    for p in ([0] if port == 0 else range(port, port + tries)):
        try:
            httpd = ThreadingHTTPServer(("127.0.0.1", p), make_handler(app))
        except OSError as exc:
            last = exc
            continue
        httpd.daemon_threads = True
        app.port = httpd.server_address[1]
        return httpd, app, f"http://127.0.0.1:{app.port}/#token={app.token}"
    raise OSError(f"no free port in {port}..{port + tries - 1}: {last}")


def serve(port: int = 8765, open_browser: bool = True, models: Optional[str] = None,
          runs: str = "convergelab_runs", allow_execute: bool = True) -> int:
    httpd, app, url = make_server(port, models, runs, allow_execute)
    print("ConvergeLab app (local only; nothing leaves this machine)")
    print(f"  open: {url}")
    print(f"  models: {app.bundle.directory}" + ("  [shipped, frozen]" if app.bundle.shipped else ""))
    print(f"  solver runs: {'enabled, after confirmation in the page' if allow_execute else 'disabled'}; "
          f"run directories under {app.runs_root}")
    print("  stop with Ctrl+C")
    if open_browser:
        threading.Timer(0.5, lambda: webbrowser.open(url)).start()
    try:
        httpd.serve_forever(poll_interval=0.25)
    except KeyboardInterrupt:
        print("\nstopping")
        for j in app.jobs.jobs.values():
            if j.state in ("queued", "running"):
                app.jobs.stop(j)  # a lab command runs in its own session: it would outlive the app otherwise
                print(f"  stopped job {j.id} ({j.params.get('tool') or j.kind})"
                      + ("; start the benchmark again with the same work folder to resume it"
                         if j.params.get("tool") == "benchmark" else ""))
    finally:
        httpd.server_close()
        shutil.rmtree(app.upload_root, ignore_errors=True)
    return 0
