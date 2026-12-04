"""Parsers for CalculiX (ccx) output files.

Files and what is read from them (CalculiX 2.21 formats, checked against real
runs):

* ``<job>.sta``   increment/attempt table: STEP INC ATT ITRS TOT-TIME STEP-TIME INC-TIME.
                  An ATT value with suffix ``U`` marks an unconverged attempt (cutback).
* ``<job>.cvg``   per-iteration table: STEP INC ATT ITER CONT.EL RESID.FORCE(%) CORR.DISP(%) ...
                  RESID.FORCE(%) = 100 * (largest residual force) / (time-averaged force);
                  CORR.DISP(%)   = 100 * (largest correction) / (largest incremental displacement)
                  (CalculiX manual, "Convergence criteria").  These are the *CalculiX
                  definitions* and must not be pooled with other solvers' residuals.
* stdout         messages (cutbacks, errors, contact heuristics), absolute residual
                  values, solver version.
* ``spooles.out`` SPOOLES diagnostics ("matrix found to be singular").
* ``<job>.dat``   printed results (reaction totals, displacements, energies).

All parsers are tolerant: unreadable lines are skipped and reported in
``RunLog.parse_warnings``; a missing file leaves the corresponding fields empty.
"""
from __future__ import annotations

import os
import re
from typing import Dict, List, Optional, Tuple

from ...model import IncrementRecord, IterationRecord, RunLog

RESIDUAL_DEFINITION = "calculix:max_residual_force/time_avg_force[%]"

# Normalized message kinds.  Patterns are taken from strings present in the
# ccx 2.21 binary and from observed runs.
MESSAGE_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("too_many_cutbacks", re.compile(r"\*ERROR: too many cutbacks")),
    ("increment_below_minimum", re.compile(r"increment size smaller than (minimum|one millionth)")),
    ("max_increments_reached", re.compile(r"max\. # of increments reached")),
    ("direct_divergence", re.compile(r"solution seems to diverge")),
    ("nonpositive_jacobian", re.compile(r"nonpositive jacobian", re.I)),
    ("singular_system", re.compile(r"singular system|matrix found to be singular", re.I)),
    ("iterative_solver_no_convergence", re.compile(r"\*ERROR in PCG: no convergence")),
    ("iterative_solver_fallback", re.compile(r"iterative Cholesky solver cannot be used for asymmetric")),
    ("memory_error", re.compile(r"error allocating memory|not enough memory", re.I)),
    ("library_not_linked", re.compile(r"library is not linked")),
    ("divergence_cutback", re.compile(r"^\s*divergence; the increment size is decreased")),
    ("slow_convergence_cutback", re.compile(r"too slow convergence; the increment size is decreased")),
    ("contact_stabilized_allowed", re.compile(r"divergence allowed: number of contact elements stabilized")),
    ("contact_residual_too_large_allowed", re.compile(r"divergence allowed: residual force too large")),
    ("contact_repetitive_pattern", re.compile(r"divergence allowed: repetitive pattern detected")),
    ("increment_increased", re.compile(r"convergence; the increment size is increased")),
    ("increment_decreased_after_convergence", re.compile(r"^\s*convergence; the increment size is decreased")),
    ("nan_residual", re.compile(r"largest residual force=\s*-?nan", re.I)),
    ("warning", re.compile(r"\*WARNING")),
    ("error", re.compile(r"\*ERROR")),
]

_RE_VERSION = re.compile(r"CalculiX Version\s+([0-9][0-9.]*)")
_RE_STEP = re.compile(r"^\s*STEP\s+(\d+)\s*$")
_RE_INC = re.compile(r"^\s*increment\s+(\d+)\s+attempt\s+(\d+)")
_RE_ITER = re.compile(r"^\s*iteration\s+(\d+)\s*$")
_RE_CONTACT = re.compile(r"Number of contact spring elements=\s*(\d+)")
_RE_RESID = re.compile(r"largest residual force=\s*([-+0-9.eEnaNinf]+)")
_RE_CORR = re.compile(r"largest correction to disp=\s*([-+0-9.eEnaNinf]+)")
_RE_INCDISP = re.compile(r"largest increment of disp=\s*([-+0-9.eEnaNinf]+)")
_RE_ERROR_LINE = re.compile(r"^\s*\*ERROR.*$", re.M)


def _f(s: str) -> Optional[float]:
    try:
        return float(s)
    except (TypeError, ValueError):
        return None


def _read(path: str) -> Optional[str]:
    if not os.path.exists(path):
        return None
    with open(path, "r", encoding="latin-1", errors="replace") as fh:
        return fh.read()


def parse_sta(text: str, warnings: List[str]) -> List[IncrementRecord]:
    rows: List[IncrementRecord] = []
    for ln, line in enumerate(text.splitlines(), 1):
        s = line.strip()
        if not s or s.startswith("SUMMARY") or s.startswith("STEP"):
            continue
        parts = s.split()
        m = re.fullmatch(r"(\d+)(U?)", parts[2]) if len(parts) == 7 else None
        if m is None:
            warnings.append(f"sta:{ln}: unparseable line {s[:60]!r}")
            continue
        vals = [_f(p) for p in parts[4:]]
        if None in vals or not parts[0].isdigit() or not parts[1].isdigit() or not parts[3].isdigit():
            warnings.append(f"sta:{ln}: non-numeric field in {s[:60]!r}")
            continue
        rows.append(IncrementRecord(
            step=int(parts[0]), increment=int(parts[1]), attempt=int(m.group(1)),
            converged=(m.group(2) != "U"), iterations=int(parts[3]),
            total_time=vals[0], step_time=vals[1], increment_size=vals[2]))
    return rows


def parse_cvg(text: str, warnings: List[str]) -> List[IterationRecord]:
    rows: List[IterationRecord] = []
    for ln, line in enumerate(text.splitlines(), 1):
        parts = line.split()
        if not parts or not parts[0].isdigit():
            continue  # header lines
        if len(parts) < 7:
            warnings.append(f"cvg:{ln}: truncated line {line.strip()[:60]!r}")
            continue
        ints = parts[:5]
        if not all(p.lstrip("-").isdigit() for p in ints):
            warnings.append(f"cvg:{ln}: non-integer field {line.strip()[:60]!r}")
            continue
        res, corr = _f(parts[5]), _f(parts[6])
        rows.append(IterationRecord(
            step=int(ints[0]), increment=int(ints[1]), attempt=int(ints[2]), iteration=int(ints[3]),
            contact_elements=int(ints[4]), residual=res, correction=corr))
    return rows


def classify_messages(lines: List[str]) -> Dict[str, int]:
    counts: Dict[str, int] = {}
    for line in lines:
        for kind, pat in MESSAGE_PATTERNS:
            if pat.search(line):
                counts[kind] = counts.get(kind, 0) + 1
    return counts


def parse_stdout(text: str, log: RunLog) -> List[IterationRecord]:
    """Fill version/messages/terminal error in ``log``; return stdout iteration records."""
    m = _RE_VERSION.search(text)
    if m:
        log.solver_version = m.group(1)
    lines = text.splitlines()
    log.message_counts = classify_messages(lines)
    # last attempt = everything after the last "increment k attempt a" marker
    last_idx = None
    first_inc_idx = None
    for i, line in enumerate(lines):
        if _RE_INC.search(line):
            last_idx = i
            if first_inc_idx is None:
                first_inc_idx = i
    if last_idx is not None:
        log.last_attempt_message_counts = classify_messages(lines[last_idx:])
    errors = _RE_ERROR_LINE.findall(text)
    if errors:
        # keep the error line plus a short continuation for context
        first = errors[-1].strip()
        log.terminal_error = first
        # Errors before any increment started indicate input/model problems.
        err_pos = text.rfind(errors[-1])
        start_pos = sum(len(x) + 1 for x in lines[:first_inc_idx]) if first_inc_idx is not None else None
        if start_pos is None or err_pos < start_pos:
            log.message_counts["error_before_first_increment"] = 1
    recs: List[IterationRecord] = []
    step, inc, att, it = 1, None, None, None
    cur: Optional[IterationRecord] = None
    for line in lines:
        ms = _RE_STEP.match(line)
        if ms:
            step = int(ms.group(1))
            continue
        mi = _RE_INC.search(line)
        if mi:
            inc, att = int(mi.group(1)), int(mi.group(2))
            continue
        mt = _RE_ITER.match(line)
        if mt and inc is not None:
            it = int(mt.group(1))
            cur = IterationRecord(step=step, increment=inc, attempt=att, iteration=it, residual=None, correction=None)
            recs.append(cur)
            continue
        if cur is None:
            continue
        mc = _RE_CONTACT.search(line)
        if mc:
            cur.contact_elements = int(mc.group(1))
            continue
        mr = _RE_RESID.search(line)
        if mr:
            cur.max_residual_abs = _f(mr.group(1))
            continue
        mcorr = _RE_CORR.search(line)
        if mcorr:
            cur.max_correction_abs = _f(mcorr.group(1))
            continue
        md = _RE_INCDISP.search(line)
        if md:
            cur.max_increment_abs = _f(md.group(1))
    return recs


def parse_deck_steps(deck_text: str) -> Tuple[Dict[int, float], int, Optional[float]]:
    """Step periods from *STATIC cards, number of steps, and a characteristic length.

    The characteristic length is the largest bounding-box extent of *NODE coordinates.
    """
    periods: Dict[int, float] = {}
    nstep = 0
    lines = deck_text.splitlines()
    i = 0
    restart_offset = 0
    xs: List[float] = []
    ys: List[float] = []
    zs: List[float] = []
    in_node = False
    while i < len(lines):
        s = lines[i].strip()
        up = s.upper()
        if up.startswith("*RESTART") and "READ" in up:
            m = re.search(r"STEP\s*=\s*(\d+)", up)
            restart_offset = int(m.group(1)) if m else 1
        if up.startswith("*NODE") and not up.startswith("*NODE PRINT") and not up.startswith("*NODE FILE") \
                and not up.startswith("*NODE OUTPUT"):
            in_node = True
            i += 1
            continue
        if up.startswith("*"):
            in_node = False
        if in_node and s and not s.startswith("**"):
            p = s.split(",")
            if len(p) >= 3:
                x, y = _f(p[1]), _f(p[2])
                z = _f(p[3]) if len(p) > 3 else 0.0
                if x is not None and y is not None:
                    xs.append(x)
                    ys.append(y)
                    zs.append(z or 0.0)
        if up.startswith("*STEP"):
            nstep += 1
        if up.startswith("*STATIC"):
            j = i + 1
            while j < len(lines) and lines[j].strip().startswith("**"):
                j += 1
            period = 1.0
            if j < len(lines) and not lines[j].strip().startswith("*"):
                p = [x.strip() for x in lines[j].split(",")]
                if len(p) > 1 and _f(p[1]) is not None:
                    period = _f(p[1])
            periods[nstep + restart_offset] = period
        i += 1
    char = None
    if xs:
        char = max(max(xs) - min(xs), max(ys) - min(ys), max(zs) - min(zs))
    # After *RESTART,READ,STEP=k CalculiX continues the step numbering at k+1;
    # periods are keyed by the solver's step numbers, steps before k are complete.
    return periods, nstep + restart_offset, char


def parse_run_dir(run_dir: str, job: str, deck_text: Optional[str] = None) -> RunLog:
    """Parse all CalculiX logs of one run directory into a RunLog."""
    log = RunLog(solver="calculix", residual_definition=RESIDUAL_DEFINITION)
    paths = {k: os.path.join(run_dir, f"{job}{ext}") for k, ext in
             (("sta", ".sta"), ("cvg", ".cvg"), ("stdout", ".stdout"), ("dat", ".dat"), ("inp", ".inp"))}
    paths["spooles"] = os.path.join(run_dir, "spooles.out")
    texts = {k: _read(p) for k, p in paths.items()}
    log.files_present = {k: v is not None for k, v in texts.items()}
    if texts["sta"] is not None:
        log.increments = parse_sta(texts["sta"], log.parse_warnings)
    if texts["cvg"] is not None:
        log.iterations = parse_cvg(texts["cvg"], log.parse_warnings)
    std_iters: List[IterationRecord] = []
    if texts["stdout"] is not None:
        std_iters = parse_stdout(texts["stdout"], log)
    if texts["spooles"]:
        n = texts["spooles"].count("matrix found to be singular")
        if n:
            log.message_counts["singular_system"] = log.message_counts.get("singular_system", 0) + n
    # merge absolute values from stdout into cvg iteration records (same keys)
    if std_iters:
        by_key = {(r.step, r.increment, r.attempt, r.iteration): r for r in std_iters}
        if log.iterations:
            for r in log.iterations:
                s = by_key.get((r.step, r.increment, r.attempt, r.iteration))
                if s is not None:
                    r.max_residual_abs = s.max_residual_abs
                    r.max_correction_abs = s.max_correction_abs
                    r.max_increment_abs = s.max_increment_abs
        else:
            log.iterations = std_iters
            log.parse_warnings.append("cvg missing: iteration history taken from stdout (no normalized residual)")
    deck = deck_text if deck_text is not None else texts["inp"]
    if deck:
        log.step_periods, log.n_steps_defined, log.characteristic_length = parse_deck_steps(deck)
    return log


# ----------------------------------------------------------------------------
# .dat results
# ----------------------------------------------------------------------------

_RE_DAT_HDR = re.compile(r"^\s*(total force \(fx,fy,fz\)|displacements \(vx,vy,vz\)|total internal energy)"
                         r" for set (\S+) and time\s+([-+0-9.eE]+)")


def parse_dat(text: str) -> Dict[str, Dict[float, object]]:
    """Return {"<kind>:<SET>": {time: value}} for the blocks used by the benchmark.

    kinds: "rf_total" -> (fx, fy, fz); "u" -> {node: (ux, uy, uz)}; "energy_total" -> float.
    When several increments print the same time (cannot happen for converged
    increments) the last one wins.
    """
    out: Dict[str, Dict[float, object]] = {}
    lines = text.splitlines()
    i = 0
    while i < len(lines):
        m = _RE_DAT_HDR.match(lines[i])
        if not m:
            i += 1
            continue
        kind_txt, setname, t = m.group(1), m.group(2).upper(), float(m.group(3))
        kind = {"total force (fx,fy,fz)": "rf_total", "displacements (vx,vy,vz)": "u",
                "total internal energy": "energy_total"}[kind_txt]
        i += 1
        vals: List[List[float]] = []
        while i < len(lines):
            s = lines[i].strip()
            if not s:
                if vals:
                    break
                i += 1
                continue
            if _RE_DAT_HDR.match(lines[i]) or s.startswith("S T E P") or s.startswith("INCREMENT"):
                break
            nums = [_f(x) for x in s.split()]
            if None in nums:
                break
            vals.append(nums)
            i += 1
        key = f"{kind}:{setname}"
        if kind == "rf_total" and vals:
            out.setdefault(key, {})[t] = tuple(vals[0][:3])
        elif kind == "energy_total" and vals:
            out.setdefault(key, {})[t] = vals[0][0]
        elif kind == "u":
            out.setdefault(key, {})[t] = {int(v[0]): tuple(v[1:4]) for v in vals if len(v) >= 4}
    return out
