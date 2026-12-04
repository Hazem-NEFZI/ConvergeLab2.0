"""SQLite store for cases, attempts, signatures, verifications, references and decisions."""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from typing import Any, Dict, Iterable, List, Optional

from ..model import AttemptOutcome, FailureSignature, VerificationResult

SCHEMA_PATH = os.path.join(os.path.dirname(__file__), "schema.sql")
SCHEMA_VERSION = "1"


def now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def config_hash(cfg: Any) -> str:
    return hashlib.sha256(json.dumps(cfg, sort_keys=True, default=str).encode()).hexdigest()[:16]


class Store:
    def __init__(self, path: str):
        self.path = path
        d = os.path.dirname(os.path.abspath(path))
        os.makedirs(d, exist_ok=True)
        self.con = sqlite3.connect(path, timeout=60)
        self.con.row_factory = sqlite3.Row
        with open(SCHEMA_PATH) as fh:
            self.con.executescript(fh.read())
        self.con.execute("INSERT OR IGNORE INTO meta(key, value) VALUES ('schema_version', ?)", (SCHEMA_VERSION,))
        self.con.commit()

    def close(self) -> None:
        self.con.close()

    # ------------------------------------------------------------------ cases
    def add_case(self, case_id: str, family: str, group_id: str, solver: str, spec: Optional[dict],
                 deck_path: Optional[str], deck_sha256: Optional[str], physics_hash: Optional[str],
                 provenance: str) -> None:
        self.con.execute(
            "INSERT OR IGNORE INTO cases VALUES (?,?,?,?,?,?,?,?,?,?)",
            (case_id, family, group_id, solver, json.dumps(spec) if spec is not None else None, deck_path,
             deck_sha256, physics_hash, provenance, now()))
        self.con.commit()

    def case(self, case_id: str) -> Optional[sqlite3.Row]:
        return self.con.execute("SELECT * FROM cases WHERE case_id=?", (case_id,)).fetchone()

    def cases(self, family: Optional[str] = None) -> List[sqlite3.Row]:
        q, a = "SELECT * FROM cases", ()
        if family:
            q, a = q + " WHERE family=?", (family,)
        return self.con.execute(q + " ORDER BY case_id", a).fetchall()

    # ------------------------------------------------------------------ attempts
    def has_attempt(self, case_id: str, action_id: str, purpose: str) -> bool:
        return self.con.execute("SELECT 1 FROM attempts WHERE case_id=? AND action_id=? AND purpose=?",
                                (case_id, action_id, purpose)).fetchone() is not None

    def add_attempt(self, o: AttemptOutcome, purpose: str, input_sha256: Optional[str] = None,
                    timed_out: bool = False, tolerances_hash: Optional[str] = None) -> None:
        self.con.execute(
            "INSERT INTO attempts VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (o.attempt_id, o.case_id, o.action_id, purpose, o.mode, o.run_dir, input_sha256,
             int(o.process_completed), int(o.solver_converged), o.return_code, int(timed_out), o.wall_time_s,
             o.cpu_time_s, o.queue_time_s, now()))
        if o.signature is not None:
            self.con.execute("INSERT INTO signatures VALUES (?,?,?)",
                             (o.attempt_id, o.signature.category.value, json.dumps(o.signature.to_dict())))
        if o.verification is not None:
            self.set_verification(o.attempt_id, o.verification, tolerances_hash, commit=False)
        self.con.commit()

    def set_verification(self, attempt_id: str, v: VerificationResult, tolerances_hash: Optional[str],
                         commit: bool = True) -> None:
        self.con.execute("INSERT OR REPLACE INTO verifications VALUES (?,?,?,?)",
                         (attempt_id, v.state.value, json.dumps(v.to_dict()), tolerances_hash))
        if commit:
            self.con.commit()

    def attempts(self, case_id: Optional[str] = None, purpose: Optional[str] = None) -> List[sqlite3.Row]:
        q = ("SELECT a.*, s.category, s.signature, v.state AS vstate, v.result AS vresult, v.tolerances_hash "
             "FROM attempts a LEFT JOIN signatures s USING(attempt_id) LEFT JOIN verifications v USING(attempt_id)")
        cond, args = [], []
        if case_id:
            cond.append("a.case_id=?")
            args.append(case_id)
        if purpose:
            cond.append("a.purpose=?")
            args.append(purpose)
        if cond:
            q += " WHERE " + " AND ".join(cond)
        return self.con.execute(q + " ORDER BY a.case_id, a.created_at", args).fetchall()

    @staticmethod
    def row_to_outcome(r: sqlite3.Row) -> AttemptOutcome:
        sig = FailureSignature.from_dict(json.loads(r["signature"])) if r["signature"] else None
        ver = VerificationResult.from_dict(json.loads(r["vresult"])) if r["vresult"] else None
        return AttemptOutcome(attempt_id=r["attempt_id"], case_id=r["case_id"], action_id=r["action_id"],
                              mode=r["mode"], run_dir=r["run_dir"], process_completed=bool(r["process_completed"]),
                              solver_converged=bool(r["solver_converged"]), return_code=r["return_code"],
                              wall_time_s=r["wall_time_s"], cpu_time_s=r["cpu_time_s"],
                              queue_time_s=r["queue_time_s"], signature=sig, verification=ver,
                              extra={"purpose": r["purpose"], "timed_out": bool(r["timed_out"])})

    # ------------------------------------------------------------------ references
    def set_reference(self, case_id: str, reliable: bool, data: dict) -> None:
        self.con.execute("INSERT OR REPLACE INTO reference_solutions VALUES (?,?,?)",
                         (case_id, int(reliable), json.dumps(data)))
        self.con.commit()

    def reference(self, case_id: str) -> Optional[dict]:
        r = self.con.execute("SELECT * FROM reference_solutions WHERE case_id=?", (case_id,)).fetchone()
        if r is None:
            return None
        d = json.loads(r["data"])
        d["reliable"] = bool(r["reliable"])
        return d

    # ------------------------------------------------------------------ experiments
    def add_experiment(self, experiment_id: str, kind: str, config: dict, results: Optional[dict] = None) -> str:
        self.con.execute("INSERT OR REPLACE INTO experiments VALUES (?,?,?,?,?,?)",
                         (experiment_id, kind, json.dumps(config, default=str), config_hash(config), now(),
                          json.dumps(results, default=str) if results is not None else None))
        self.con.commit()
        return experiment_id

    def experiment(self, experiment_id: str) -> Optional[sqlite3.Row]:
        return self.con.execute("SELECT * FROM experiments WHERE experiment_id=?", (experiment_id,)).fetchone()

    def add_decisions(self, experiment_id: str, policy: str, case_id: str, rows: Iterable[Dict[str, Any]]) -> None:
        self.con.execute("DELETE FROM decisions WHERE experiment_id=? AND policy=? AND case_id=?",
                         (experiment_id, policy, case_id))
        for i, d in enumerate(rows):
            self.con.execute("INSERT INTO decisions VALUES (?,?,?,?,?,?,?,?,?)",
                             (experiment_id, policy, case_id, i, d["kind"], d.get("action_id"),
                              json.dumps(d.get("rationale", {}), default=str), d.get("outcome"), d.get("cost_s")))
        self.con.commit()

    def export_csv(self, table: str, path: str) -> None:
        import csv
        if table not in {"cases", "attempts", "signatures", "verifications", "reference_solutions", "experiments",
                         "decisions"}:
            raise ValueError(table)
        rows = self.con.execute(f"SELECT * FROM {table}").fetchall()
        with open(path, "w", newline="") as fh:
            w = csv.writer(fh)
            if rows:
                w.writerow(rows[0].keys())
            for r in rows:
                w.writerow(list(r))
