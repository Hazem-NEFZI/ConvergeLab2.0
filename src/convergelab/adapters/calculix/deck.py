"""Minimal CalculiX/Abaqus-style input-deck model with a physics-freeze guard.

A deck is a list of keyword blocks (keyword line + data lines).  Recovery
actions may only change *numerical* step-level settings:

* ``*STEP`` parameter ``INC`` (maximum number of increments),
* ``*STATIC`` parameters ``SOLVER`` / ``DIRECT`` and data fields
  1 (initial increment), 3 (minimum increment), 4 (maximum increment),
* ``*CONTROLS, PARAMETERS=TIME INCREMENTATION`` and ``PARAMETERS=LINE SEARCH``.

Everything else -- geometry, mesh, materials, contact definitions, friction,
boundary conditions, loads, amplitudes, outputs, the step period (field 2 of
``*STATIC``) and the convergence acceptance criteria (``*CONTROLS,
PARAMETERS=FIELD``) -- is frozen.  :func:`frozen_fingerprint` hashes the frozen
part; :func:`assert_physics_frozen` raises if an edited deck differs.
"""
from __future__ import annotations

import difflib
import hashlib
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional


class PhysicsChangeError(RuntimeError):
    """Raised when an edit would change the frozen physical model or acceptance criteria."""


@dataclass
class Block:
    keyword: str  # upper-case keyword without '*', e.g. "STATIC"
    params: Dict[str, Optional[str]]  # upper-case names; value None for flags (e.g. NLGEOM)
    header: str  # original keyword line
    data: List[str] = field(default_factory=list)
    step_index: Optional[int] = None  # 1-based step the block belongs to (None = model definition)

    def render(self) -> List[str]:
        return [self.header] + self.data


def _parse_header(line: str):
    body = line.strip()[1:]
    parts = [p.strip() for p in body.split(",")]
    kw = parts[0].upper()
    params: Dict[str, Optional[str]] = {}
    for p in parts[1:]:
        if not p:
            continue
        if "=" in p:
            k, v = p.split("=", 1)
            params[k.strip().upper()] = v.strip()
        else:
            params[p.strip().upper()] = None
    return kw, params


def _render_header(kw: str, params: Dict[str, Optional[str]]) -> str:
    items = [f"*{kw}"]
    for k, v in params.items():
        items.append(k if v is None else f"{k}={v}")
    return ",".join(items)


class Deck:
    def __init__(self, text: str):
        self.preamble: List[str] = []
        self.blocks: List[Block] = []
        step = 0
        in_step = False
        cur: Optional[Block] = None
        for line in text.splitlines():
            s = line.strip()
            if s.startswith("*") and not s.startswith("**"):
                kw, params = _parse_header(s)
                if kw == "STEP":
                    step += 1
                    in_step = True
                cur = Block(kw, params, line.rstrip(), [], step if in_step else None)
                self.blocks.append(cur)
                if kw == "END STEP":
                    in_step = False
            elif cur is None:
                self.preamble.append(line.rstrip())
            else:
                cur.data.append(line.rstrip())

    # ------------------------------------------------------------------ queries
    def text(self) -> str:
        out = list(self.preamble)
        for b in self.blocks:
            out.extend(b.render())
        return "\n".join(out) + "\n"

    def find(self, keyword: str, step: Optional[int] = None) -> List[Block]:
        kw = keyword.upper()
        return [b for b in self.blocks if b.keyword == kw and (step is None or b.step_index == step)]

    @property
    def n_steps(self) -> int:
        return len(self.find("STEP"))

    def contact_types(self) -> List[str]:
        return [(b.params.get("TYPE") or "NODE TO SURFACE").upper() for b in self.find("CONTACT PAIR")]

    def has_friction(self) -> bool:
        return bool(self.find("FRICTION"))

    def is_restart_read(self) -> bool:
        return any(b.keyword == "RESTART" and "READ" in b.params for b in self.blocks)

    def static_fields(self, step: int) -> List[str]:
        st = self.find("STATIC", step)
        if not st:
            raise ValueError(f"step {step} has no *STATIC card")
        data = [d for d in st[0].data if d.strip() and not d.strip().startswith("**")]
        return [x.strip() for x in data[0].split(",")] if data else []

    # ------------------------------------------------------------------ edits
    def set_step_inc(self, step: int, inc: int) -> None:
        b = self.find("STEP", step)[0]
        b.params["INC"] = str(int(inc))
        b.header = _render_header(b.keyword, b.params)

    def set_static(self, step: int, initial: Optional[float] = None, minimum: Optional[float] = None,
                   maximum: Optional[float] = None, direct: Optional[bool] = None,
                   solver: Optional[str] = None) -> None:
        b = self.find("STATIC", step)[0]
        fields = self.static_fields(step)
        while len(fields) < 4:
            fields.append("")
        if not fields[1]:
            fields[1] = "1."  # CalculiX default period, made explicit (value unchanged)
        if initial is not None:
            fields[0] = f"{initial:.10g}"
        if minimum is not None:
            fields[2] = f"{minimum:.10g}"
        if maximum is not None:
            fields[3] = f"{maximum:.10g}"
        while fields and fields[-1] == "":
            fields.pop()
        idx = [i for i, d in enumerate(b.data) if d.strip() and not d.strip().startswith("**")]
        if idx:
            b.data[idx[0]] = ",".join(fields)
        else:
            b.data.insert(0, ",".join(fields))
        if direct is True:
            b.params["DIRECT"] = None
        elif direct is False:
            b.params.pop("DIRECT", None)
        if solver is not None:
            b.params["SOLVER"] = solver
        b.header = _render_header(b.keyword, b.params)

    def set_controls(self, step: int, parameters: str, lines: List[str]) -> None:
        parameters = parameters.upper()
        if parameters not in ("TIME INCREMENTATION", "LINE SEARCH"):
            raise PhysicsChangeError(f"*CONTROLS,PARAMETERS={parameters} is not a permitted numerical edit")
        existing = [b for b in self.find("CONTROLS", step) if (b.params.get("PARAMETERS") or "").upper() == parameters]
        if existing:
            existing[0].data = list(lines)
            return
        st = self.find("STATIC", step)[0]
        pos = self.blocks.index(st) + 1
        self.blocks.insert(pos, Block("CONTROLS", {"PARAMETERS": parameters},
                                      f"*CONTROLS,PARAMETERS={parameters}", list(lines), step))


# ---------------------------------------------------------------------- guard

_NUMERIC_STATIC_PARAMS = {"SOLVER", "DIRECT"}


def frozen_fingerprint(deck: Deck) -> str:
    """Hash of everything recovery actions must not change."""
    h = hashlib.sha256()
    for line in deck.preamble:
        if line.strip() and not line.strip().startswith("**"):
            h.update(line.strip().upper().encode())
    for b in deck.blocks:
        if b.keyword == "CONTROLS":
            p = (b.params.get("PARAMETERS") or "").upper()
            if p in ("TIME INCREMENTATION", "LINE SEARCH"):
                continue  # numerical controls: editable
            # FIELD (acceptance criteria), RESET, NETWORK ... are frozen
        params = dict(b.params)
        data = [d.strip() for d in b.data if d.strip() and not d.strip().startswith("**")]
        if b.keyword == "STEP":
            params.pop("INC", None)
        if b.keyword == "STATIC":
            for k in _NUMERIC_STATIC_PARAMS:
                params.pop(k, None)
            if data:
                f = [x.strip() for x in data[0].split(",")]
                period = f[1] if len(f) > 1 and f[1] else "1."
                data = [f"PERIOD={float(period):.12g}"] + data[1:]
            else:
                data = ["PERIOD=1"]
        h.update(("*" + b.keyword + "|" + repr(sorted(params.items())) + "|" + str(b.step_index)).encode())
        for d in data:
            h.update(re.sub(r"\s+", "", d.upper()).encode())
    return h.hexdigest()


def assert_physics_frozen(original_text: str, edited_text: str) -> None:
    a, b = frozen_fingerprint(Deck(original_text)), frozen_fingerprint(Deck(edited_text))
    if a != b:
        raise PhysicsChangeError("edited deck changes the frozen physical model or acceptance criteria")


def unified_diff(original_text: str, edited_text: str, name: str = "deck.inp") -> str:
    return "".join(difflib.unified_diff(original_text.splitlines(True), edited_text.splitlines(True),
                                        fromfile=f"a/{name}", tofile=f"b/{name}", n=1))
