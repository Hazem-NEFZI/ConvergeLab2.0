"""Generic features of a CalculiX input deck (no run needed).

Only keyword cards that any CalculiX deck may contain are read.  Comment lines
(``**``) are ignored, so metadata that a generator writes into comments (the
ConvergeLab benchmark decks contain their full specification in a comment) can
never leak into a prediction.

Every feature is dimensionless or a count, so the same feature means the same
thing whatever the unit system of the deck.  Defaults are CalculiX 2.21
defaults: ``INC`` = 100 (checked with a real run), step period 1, maximum
increment = the step period, ``*CONTROLS,PARAMETERS=TIME INCREMENTATION``
I0 = 4, IR = 8, IC = 16 (iterations before a cut-back) and IA = 5 (cut-backs
per increment); the other entries of that card are not used as features.
The default minimum increment (CalculiX manual: the smaller of the initial
increment and 1e-5 of the step period) is used for features only; pre-flight
rules fire on explicit minimum increments only.
"""
from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

from ..adapters.calculix.deck import Deck

DEFAULT_INC = 100
TI_NAMES = ("I0", "IR", "IP", "IC", "IL", "IG", "IS", "IA", "IJ", "IT")
TI_DEFAULTS = (4, 8, 9, 16, 10, 4, 0, 5, 0, 0)  # only I0, IR, IC and IA are used

# feature name -> (description, kind) ; kind "model" (whole deck) or "step" (one *STATIC step)
DECK_FEATURES: Dict[str, Tuple[str, str]] = {
    "log10_nodes": ("log10 of the number of nodes", "model"),
    "log10_elements": ("log10 of the number of elements", "model"),
    "frac_elem_c3d8i": ("share of 8-node bricks with incompatible modes (C3D8I)", "model"),
    "frac_elem_c3d8r": ("share of reduced-integration 8-node bricks (C3D8R)", "model"),
    "frac_elem_quadratic": ("share of quadratic elements (20/15/10/8/6-node families)", "model"),
    "frac_elem_tet": ("share of tetrahedra", "model"),
    "frac_elem_2d": ("share of plane/axisymmetric elements (CPE, CPS, CAX)", "model"),
    "frac_elem_shell_beam": ("share of shell and beam elements", "model"),
    "n_materials": ("number of *MATERIAL definitions", "model"),
    "has_hyperelastic": ("1 if a *HYPERELASTIC material is defined", "model"),
    "has_plastic": ("1 if a *PLASTIC material is defined", "model"),
    "log10_stiffness_contrast": ("log10 of largest / smallest small-strain Young's modulus among materials", "model"),
    "log10_bulk_shear_soft": ("log10 of bulk / shear modulus of the softest material (compressibility)", "model"),
    "n_contact_pairs": ("number of *CONTACT PAIR cards", "model"),
    "frac_contact_s2s": ("share of contact pairs of TYPE=SURFACE TO SURFACE", "model"),
    "has_friction": ("1 if a *FRICTION card is defined", "model"),
    "friction_coefficient": ("largest Coulomb friction coefficient", "model"),
    "log10_penalty_rel": ("log10 of linear contact penalty x model extent / softest Young's modulus", "model"),
    "log10_stick_over_penalty": ("log10 of friction stick slope / normal penalty", "model"),
    "n_static_steps": ("number of *STATIC steps", "model"),
    "nlgeom": ("1 if NLGEOM is active in the step", "step"),
    "direct": ("1 if *STATIC,DIRECT (fixed increments, no automatic cut-back)", "step"),
    "init_inc_frac": ("initial increment / step period", "step"),
    "log10_init_inc_frac": ("log10 of initial increment / step period", "step"),
    "min_inc_explicit": ("1 if the minimum increment is given explicitly", "step"),
    "log10_min_inc_frac": ("log10 of minimum increment / step period", "step"),
    "log10_max_inc_frac": ("log10 of maximum increment / step period", "step"),
    "log10_inc_limit": ("log10 of INC (maximum number of increments)", "step"),
    "log10_inc_capacity": ("log10 of INC x largest allowed increment / period (< 0: the step cannot finish)", "step"),
    "cutback_room": ("number of factor-4 cut-backs from the initial to the minimum increment (0 if DIRECT)", "step"),
    "ti_max_iterations": ("*CONTROLS TIME INCREMENTATION IC (iterations before a cut-back)", "step"),
    "ti_max_cutbacks": ("*CONTROLS TIME INCREMENTATION IA (cut-backs per increment)", "step"),
    "ti_I0": ("*CONTROLS TIME INCREMENTATION I0", "step"),
    "ti_IR": ("*CONTROLS TIME INCREMENTATION IR", "step"),
    "line_search_controls": ("1 if *CONTROLS,PARAMETERS=LINE SEARCH is given", "step"),
    "solver_iterative": ("1 if SOLVER=ITERATIVE ...", "step"),
    "max_disp_rel": ("largest prescribed displacement / model extent in that direction", "step"),
    "n_disp_bc": ("number of non-zero prescribed displacement entries in the step", "step"),
    "has_force_load": ("1 if *CLOAD or *DLOAD in the step (load control)", "step"),
}
FEATURE_ORDER: Tuple[str, ...] = tuple(DECK_FEATURES)
SETTINGS_FEATURES: Tuple[str, ...] = ("direct", "init_inc_frac", "log10_init_inc_frac", "min_inc_explicit",
                                      "log10_min_inc_frac", "log10_max_inc_frac", "log10_inc_limit",
                                      "log10_inc_capacity", "cutback_room", "ti_max_iterations", "ti_max_cutbacks",
                                      "ti_I0", "ti_IR", "line_search_controls", "solver_iterative")

_INCLUDE = re.compile(r"^\s*\*INCLUDE\s*,\s*INPUT\s*=\s*(.+?)\s*$", re.I)


def resolve_includes(text: str, base_dir: Optional[str], warnings: List[str], depth: int = 0) -> str:
    """Inline ``*INCLUDE,INPUT=...`` files found next to the deck (read-only)."""
    if depth > 5:
        warnings.append("include depth > 5: not followed further")
        return text
    out = []
    for line in text.splitlines():
        m = _INCLUDE.match(line)
        if m:
            name = m.group(1).strip().strip('"')
            path = name if os.path.isabs(name) else os.path.join(base_dir or ".", name)
            if base_dir is not None and os.path.isfile(path):
                with open(path, encoding="latin-1", errors="replace") as fh:
                    out.append(resolve_includes(fh.read(), os.path.dirname(path), warnings, depth + 1))
                continue
            warnings.append(f"*INCLUDE {name!r} not found: its content is not in the features")
        out.append(line)
    return "\n".join(out)


def _num(s: str) -> Optional[float]:
    try:
        v = float(s.strip().replace("D", "E").replace("d", "e"))
        return v if math.isfinite(v) else None
    except (ValueError, AttributeError):
        return None


def _data(block) -> List[List[str]]:
    return [[x.strip() for x in d.split(",")] for d in block.data if d.strip() and not d.strip().startswith("**")]


def _elem_class(t: str) -> str:
    t = t.upper()
    if t.startswith("C3D8I"):
        return "c3d8i"
    if t.startswith("C3D8R"):
        return "c3d8r"
    if t.startswith(("C3D20", "C3D15", "C3D10", "CPE8", "CPS8", "CAX8", "CPE6", "CPS6", "CAX6", "S8", "S6", "B32")):
        return "quadratic_tet" if t.startswith("C3D10") else "quadratic"
    if t.startswith("C3D4"):
        return "tet"
    if t.startswith(("CPE", "CPS", "CAX")):
        return "2d"
    if t.startswith(("S", "B", "M3D", "T3D")):
        return "shell_beam"
    return "other"


@dataclass
class DeckFeatures:
    model: Dict[str, Optional[float]] = field(default_factory=dict)
    steps: List[Dict[str, Optional[float]]] = field(default_factory=list)  # one per *STATIC step, in order
    step_numbers: List[int] = field(default_factory=list)
    warnings: List[str] = field(default_factory=list)
    details: Dict[str, object] = field(default_factory=dict)  # human-readable values used by pre-flight rules

    def vector(self, step_pos: int = 0) -> Dict[str, Optional[float]]:
        """Model features merged with the features of the ``step_pos``-th *STATIC step (0 = first)."""
        out = dict(self.model)
        if self.steps:
            out.update(self.steps[step_pos])
        else:
            out.update({k: None for k, (_d, kind) in DECK_FEATURES.items() if kind == "step"})
        return {k: out.get(k) for k in FEATURE_ORDER}


def _material_moduli(deck: Deck) -> List[Dict[str, object]]:
    """Small-strain Young's modulus, shear and bulk modulus per material (None where not derivable)."""
    mats: List[Dict[str, object]] = []
    cur: Optional[Dict[str, object]] = None
    for b in deck.blocks:
        if b.keyword == "MATERIAL":
            cur = {"name": b.params.get("NAME"), "E": None, "G": None, "K": None, "kind": None}
            mats.append(cur)
            continue
        if cur is None:
            continue
        if b.keyword in ("ELASTIC",) and cur["E"] is None:
            typ = (b.params.get("TYPE") or "ISO").upper()
            rows = _data(b)
            if typ.startswith("ISO") and rows and len(rows[0]) >= 2:
                e, nu = _num(rows[0][0]), _num(rows[0][1])
                if e and e > 0 and nu is not None and -1 < nu < 0.5:
                    cur.update(E=e, G=e / (2 * (1 + nu)), K=e / (3 * (1 - 2 * nu)), kind="elastic")
                elif e and e > 0 and nu is not None and nu >= 0.5:
                    cur.update(E=e, G=e / 3.0, K=math.inf, kind="elastic")
            elif rows:
                cur["kind"] = "elastic_anisotropic"
        elif b.keyword == "HYPERELASTIC" and cur["E"] is None:
            flags = {k.upper() for k in b.params}
            rows = _data(b)
            vals = [_num(x) for r in rows for x in r if x != ""]
            mu = k = None
            if "NEO HOOKE" in flags and len(vals) >= 2 and vals[0] is not None and vals[1] is not None:
                mu, d1 = 2 * vals[0], vals[1]
                k = 2 / d1 if d1 > 0 else math.inf
            elif "MOONEY-RIVLIN" in flags and len(vals) >= 3 and None not in vals[:3]:
                mu, d1 = 2 * (vals[0] + vals[1]), vals[2]
                k = 2 / d1 if d1 > 0 else math.inf
            if mu and mu > 0:
                e = 9 * k * mu / (3 * k + mu) if math.isfinite(k) else 3 * mu
                cur.update(E=e, G=mu, K=k, kind="hyperelastic")
            else:
                cur["kind"] = "hyperelastic_other"
        elif b.keyword == "PLASTIC":
            cur["plastic"] = True
        elif b.keyword in ("SOLID SECTION", "SHELL SECTION", "BEAM SECTION", "STEP"):
            cur = None
    return mats


def extract(text: str, deck_dir: Optional[str] = None) -> DeckFeatures:
    """Features of a CalculiX deck.  ``deck_dir`` (the deck's folder) is used to follow *INCLUDE files."""
    out = DeckFeatures()
    text = resolve_includes(text, deck_dir, out.warnings)
    deck = Deck(text)
    m = out.model
    # ---- nodes and model extent
    lo, hi = [math.inf] * 3, [-math.inf] * 3
    n_nodes = 0
    for b in deck.find("NODE"):
        for r in _data(b):
            if len(r) >= 2 and r[0].lstrip("-").isdigit():
                n_nodes += 1
                for i in range(3):
                    v = _num(r[i + 1]) if len(r) > i + 1 else 0.0
                    if v is not None:
                        lo[i], hi[i] = min(lo[i], v), max(hi[i], v)
    extent = [hi[i] - lo[i] if hi[i] >= lo[i] else 0.0 for i in range(3)]
    model_extent = max(extent) if n_nodes else None
    # ---- elements (continuation lines end with a comma)
    counts: Dict[str, int] = {}
    n_el = 0
    for b in deck.find("ELEMENT"):
        cls = _elem_class(b.params.get("TYPE") or "")
        cont = False
        for d in b.data:
            s = d.strip()
            if not s or s.startswith("**"):
                continue
            if not cont:
                n_el += 1
                counts[cls] = counts.get(cls, 0) + 1
            cont = s.endswith(",")
    m["log10_nodes"] = math.log10(n_nodes) if n_nodes else None
    m["log10_elements"] = math.log10(n_el) if n_el else None
    for key, cls in (("frac_elem_c3d8i", ("c3d8i",)), ("frac_elem_c3d8r", ("c3d8r",)),
                     ("frac_elem_quadratic", ("quadratic", "quadratic_tet")), ("frac_elem_tet", ("tet", "quadratic_tet")),
                     ("frac_elem_2d", ("2d",)), ("frac_elem_shell_beam", ("shell_beam",))):
        m[key] = sum(counts.get(c, 0) for c in cls) / n_el if n_el else None
    # ---- materials
    mats = _material_moduli(deck)
    m["n_materials"] = float(len(mats))
    m["has_hyperelastic"] = float(any(str(x.get("kind", "")).startswith("hyperelastic") for x in mats))
    m["has_plastic"] = float(any(x.get("plastic") for x in mats))
    es = [x for x in mats if x.get("E")]
    soft = min(es, key=lambda x: x["E"]) if es else None
    m["log10_stiffness_contrast"] = math.log10(max(x["E"] for x in es) / soft["E"]) if es else None
    if soft and soft.get("K") is not None and soft.get("G"):
        m["log10_bulk_shear_soft"] = math.log10(min(soft["K"] / soft["G"], 1e6)) if soft["K"] > 0 else None
    else:
        m["log10_bulk_shear_soft"] = None
    out.details["materials"] = [{k: (round(v, 6) if isinstance(v, float) and math.isfinite(v) else v)
                                 for k, v in x.items()} for x in mats]
    # ---- contact
    pairs = deck.find("CONTACT PAIR")
    m["n_contact_pairs"] = float(len(pairs))
    m["frac_contact_s2s"] = (sum("SURFACE TO SURFACE" in (p.params.get("TYPE") or "NODE TO SURFACE").upper()
                                 for p in pairs) / len(pairs)) if pairs else None
    fr = deck.find("FRICTION")
    m["has_friction"] = float(bool(fr))
    mus, sticks = [], []
    for b in fr:
        rows = _data(b)
        if rows:
            mu = _num(rows[0][0])
            if mu is not None:
                mus.append(mu)
            if len(rows[0]) > 1 and _num(rows[0][1]) is not None:
                sticks.append(_num(rows[0][1]))
    m["friction_coefficient"] = max(mus) if mus else (0.0 if not fr else None)
    penalties = []
    for b in deck.find("SURFACE BEHAVIOR"):
        if (b.params.get("PRESSURE-OVERCLOSURE") or "").upper() == "LINEAR":
            rows = _data(b)
            if rows and _num(rows[0][0]):
                penalties.append(_num(rows[0][0]))
    k_pen = max(penalties) if penalties else None
    m["log10_penalty_rel"] = math.log10(k_pen * model_extent / soft["E"]) \
        if (k_pen and model_extent and soft and k_pen > 0 and model_extent > 0) else None
    m["log10_stick_over_penalty"] = math.log10(max(sticks) / k_pen) if (sticks and k_pen and max(sticks) > 0) else None
    out.details.update(contact_penalty=k_pen, stick_slopes=sticks, friction=mus, model_extent=model_extent,
                       extent_xyz=extent, n_nodes=n_nodes, n_elements=n_el, element_classes=counts,
                       softest_material=soft.get("name") if soft else None)
    # ---- steps
    nlgeom_on = False
    statics = 0
    for st in deck.find("STEP"):
        sn = st.step_index
        if "NLGEOM" in st.params:  # a flag (value None) or NLGEOM=YES/NO
            nlgeom_on = (st.params["NLGEOM"] or "YES").upper() != "NO"
        stat = deck.find("STATIC", sn)
        if not stat:
            continue
        statics += 1
        sb = stat[0]
        rows = _data(sb)
        f = rows[0] if rows else []
        direct = "DIRECT" in sb.params and (sb.params.get("DIRECT") or "YES").upper() != "NO"
        period = _num(f[1]) if len(f) > 1 and f[1] else 1.0
        period = period if period and period > 0 else 1.0
        init = _num(f[0]) if len(f) > 0 and f[0] else None
        init = init if init and init > 0 else period
        mn = _num(f[2]) if len(f) > 2 and f[2] else None
        mn_explicit = mn is not None and mn > 0
        mn = mn if mn_explicit else min(init, 1e-5 * period)
        mx = _num(f[3]) if len(f) > 3 and f[3] else None
        mx = min(mx, period) if mx and mx > 0 else period
        inc = st.params.get("INC")
        inc = int(float(inc)) if inc and _num(inc) else DEFAULT_INC
        largest = min(init, period) if direct else mx
        ti = list(TI_DEFAULTS)
        ls = False
        for cb in deck.find("CONTROLS", sn):
            p = (cb.params.get("PARAMETERS") or "").upper()
            if p == "TIME INCREMENTATION":
                rws = _data(cb)
                if rws:
                    for i, v in enumerate(rws[0][:10]):
                        x = _num(v)
                        if x is not None:
                            ti[i] = int(x)
            elif p == "LINE SEARCH":
                ls = True
        disp = []
        for bb in deck.find("BOUNDARY", sn):
            for r in _data(bb):
                if len(r) >= 4 and _num(r[3]) not in (None, 0.0):
                    d0 = _num(r[1])
                    d1 = _num(r[2]) if r[2] else d0
                    if d0 is None:
                        continue
                    for dof in range(int(d0), int(d1 or d0) + 1):
                        if 1 <= dof <= 3:
                            e = extent[dof - 1] or model_extent
                            disp.append(abs(_num(r[3])) / e if e else None)
        s: Dict[str, Optional[float]] = {
            "nlgeom": float(nlgeom_on), "direct": float(direct),
            "init_inc_frac": init / period, "log10_init_inc_frac": math.log10(init / period),
            "min_inc_explicit": float(mn_explicit), "log10_min_inc_frac": math.log10(mn / period),
            "log10_max_inc_frac": math.log10(mx / period), "log10_inc_limit": math.log10(max(inc, 1)),
            "log10_inc_capacity": math.log10(max(inc * largest / period, 1e-12)),
            "cutback_room": 0.0 if direct else max(0.0, math.log(init / mn) / math.log(4.0)),
            "ti_max_iterations": float(ti[3]), "ti_max_cutbacks": float(ti[7]), "ti_I0": float(ti[0]),
            "ti_IR": float(ti[1]), "line_search_controls": float(ls),
            "solver_iterative": float("ITERATIVE" in (sb.params.get("SOLVER") or "").upper()),
            "max_disp_rel": max([d for d in disp if d is not None], default=0.0),
            "n_disp_bc": float(len(disp)),
            "has_force_load": float(bool(deck.find("CLOAD", sn) or deck.find("DLOAD", sn))),
        }
        out.steps.append(s)
        out.step_numbers.append(sn)
        out.details.setdefault("steps", []).append({
            "step": sn, "period": period, "initial": init, "minimum": mn, "minimum_explicit": mn_explicit,
            "maximum": mx, "inc": inc, "direct": direct, "time_incrementation": dict(zip(TI_NAMES, ti)),
            "nlgeom": nlgeom_on})
    m["n_static_steps"] = float(statics)
    if not statics:
        out.warnings.append("no *STATIC step: the pre-flight model was trained on static steps only")
    return out


def extract_file(path: str) -> DeckFeatures:
    with open(path, encoding="latin-1", errors="replace") as fh:
        return extract(fh.read(), os.path.dirname(os.path.abspath(path)))
