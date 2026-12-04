"""Parametric CalculiX input decks for the compression/contact benchmark families.

Two families are generated, both 2D plane strain, quarter models with two
symmetry planes (x = 0 and y = 0), compressed by a stiff steel platen under
displacement control:

``block``
    Rubber-like rectangular block (half-width ``a``, half-height ``b``)
    squeezed between two identical platens.  Frictionless platens give a
    homogeneous plane-strain compression state with a closed-form
    solution (stage 1); frictional platens give barrelling (stage 2).

``ring``
    Rubber-like thick ring (outer radius ``r_out``, wall thickness ``t``)
    crushed between two identical flat platens (stage 3; a generic
    hollow-ring topology, not a model of any industrial product).

Units: millimetre, newton, megapascal (N/mm^2).  Forces reported by the
solver are per unit out-of-plane thickness of the quarter model (the
section thickness is 1 mm).

The material parameters are illustrative values chosen for numerical
benchmarking.  They are not calibrated to any real compound and are not
industrial data.

Everything a policy may change lives on the step-level cards ``*STEP``
(``INC``), ``*STATIC`` and ``*CONTROLS``.  Everything else is the frozen
physical model and is checked by :mod:`convergelab.adapters.calculix.deck`.
"""
from __future__ import annotations

import hashlib
import json
import math
from dataclasses import asdict, dataclass, field
from typing import Dict, List, Tuple

# ----------------------------------------------------------------------------
# Parameters
# ----------------------------------------------------------------------------

STEEL_E = 210000.0  # MPa, generic structural steel
STEEL_NU = 0.3


@dataclass(frozen=True)
class Material:
    """Compressible Neo-Hooke as implemented in CalculiX (*HYPERELASTIC, NEO HOOKE).

    W = C10 (I1_bar - 3) + (J - 1)^2 / D1, shear modulus mu = 2 C10,
    bulk modulus K = 2 / D1.
    """

    c10: float = 0.4  # MPa
    d1: float = 0.025  # 1/MPa

    @property
    def mu(self) -> float:
        return 2.0 * self.c10

    @property
    def bulk(self) -> float:
        return 2.0 / self.d1

    @property
    def youngs(self) -> float:
        k, g = self.bulk, self.mu
        return 9.0 * k * g / (3.0 * k + g)

    @property
    def poisson(self) -> float:
        k, g = self.bulk, self.mu
        return (3.0 * k - 2.0 * g) / (2.0 * (3.0 * k + g))


@dataclass(frozen=True)
class Contact:
    """Face-to-face penalty contact with Coulomb friction (CalculiX)."""

    penalty: float = 50.0  # MPa/mm, slope of the linear pressure-overclosure law
    friction: float = 0.0  # Coulomb coefficient (0 => frictionless, no *FRICTION card)
    stick_slope_ratio: float = 100.0  # stick slope = penalty / ratio (manual: ~100x smaller)
    ctype: str = "SURFACE TO SURFACE"


@dataclass(frozen=True)
class NumericalSettings:
    """The *as-submitted* numerical settings of a case (what a user wrote)."""

    initial_increment: float = 1.0  # fraction of the step period
    min_increment: float | None = None  # None: CalculiX default
    max_increment: float | None = None  # None: CalculiX default
    max_increments: int = 100  # *STEP INC= (CalculiX default 100)
    direct: bool = False  # *STATIC,DIRECT: fixed increments, no automatic cutbacks
    controls_time_incrementation: str | None = None  # data line of *CONTROLS,PARAMETERS=TIME INCREMENTATION
    label: str | None = None  # name of the as-submitted setting (bookkeeping only; not written to the deck)


@dataclass(frozen=True)
class Reinforcement:
    """Optional stiff band (ring family only): one radial element row, isotropic linear elastic.

    An isotropic stand-in for a reinforced layer, used only to create a stiffness
    contrast; it is NOT a model of a cord/belt package.
    """

    row_from_outside: int = 1  # 1 = outermost element row
    youngs: float = 0.0  # MPa; 0 => no reinforcement
    poisson: float = 0.3


@dataclass(frozen=True)
class CaseSpec:
    family: str  # "block" | "ring"
    geometry: Dict[str, float]
    mesh: Dict[str, int]
    compression: float  # block: delta/b ; ring: delta/r_out (platen travel / reference length)
    material: Material = Material()
    contact: Contact = Contact()
    numerics: NumericalSettings = NumericalSettings()
    element: str = "C3D8I"  # "C3D8I" (one extruded layer, uz = 0) or "CPE4" (locks; stage-1 comparison only)
    gap: float = 0.0  # initial platen clearance (mm)
    reinforcement: Reinforcement = Reinforcement()

    def to_dict(self) -> dict:
        d = asdict(self)
        # fields added for experiment 2 are omitted at their defaults, so that earlier decks and
        # specifications stay byte-identical
        for k, default in (("direct", False), ("controls_time_incrementation", None), ("label", None)):
            if d["numerics"].get(k) == default:
                d["numerics"].pop(k)
        return d

    @staticmethod
    def from_dict(d: dict) -> "CaseSpec":
        return CaseSpec(
            family=d["family"],
            geometry=dict(d["geometry"]),
            mesh={k: int(v) for k, v in d["mesh"].items()},
            compression=float(d["compression"]),
            material=Material(**d.get("material", {})),
            contact=Contact(**d.get("contact", {})),
            numerics=NumericalSettings(**d.get("numerics", {})),
            element=d.get("element", "C3D8I"),
            gap=float(d.get("gap", 0.0)),
            reinforcement=Reinforcement(**d.get("reinforcement", {})),
        )

    def physics_hash(self) -> str:
        """Hash of everything except the as-submitted numerical settings."""
        d = self.to_dict()
        d.pop("numerics")
        return hashlib.sha256(json.dumps(d, sort_keys=True).encode()).hexdigest()[:16]

    @property
    def reference_length(self) -> float:
        return self.geometry["b"] if self.family == "block" else self.geometry["r_out"]

    @property
    def platen_travel(self) -> float:
        return self.gap + self.compression * self.reference_length


# ----------------------------------------------------------------------------
# Meshing (structured quads, counter-clockwise corner order)
# ----------------------------------------------------------------------------

Grid = Dict[Tuple[int, int], int]


def _rect_grid(x0, y0, lx, ly, nx, ny, nid0, eid0):
    nodes: Dict[int, Tuple[float, float]] = {}
    idx: Grid = {}
    nid = nid0
    for j in range(ny + 1):
        for i in range(nx + 1):
            nid += 1
            idx[(i, j)] = nid
            nodes[nid] = (x0 + lx * i / nx, y0 + ly * j / ny)
    elems: Dict[int, List[int]] = {}
    eid = eid0
    for j in range(ny):
        for i in range(nx):
            eid += 1
            elems[eid] = [idx[(i, j)], idx[(i + 1, j)], idx[(i + 1, j + 1)], idx[(i, j + 1)]]
    return nodes, elems, idx


def _ring_grid(r_in, r_out, nr, nt, nid0, eid0):
    """Quarter annulus. i: radial index (0 = inner), j: angular (0 = x axis)."""
    nodes: Dict[int, Tuple[float, float]] = {}
    idx: Grid = {}
    nid = nid0
    for j in range(nt + 1):
        th = 0.5 * math.pi * j / nt
        for i in range(nr + 1):
            r = r_in + (r_out - r_in) * i / nr
            nid += 1
            idx[(i, j)] = nid
            x, y = r * math.cos(th), r * math.sin(th)
            # snap symmetry-plane nodes exactly
            if j == 0:
                y = 0.0
            if j == nt:
                x = 0.0
            nodes[nid] = (x, y)
    elems: Dict[int, List[int]] = {}
    eid = eid0
    for j in range(nt):
        for i in range(nr):
            eid += 1
            elems[eid] = [idx[(i, j)], idx[(i + 1, j)], idx[(i + 1, j + 1)], idx[(i, j + 1)]]
    return nodes, elems, idx


@dataclass
class Mesh2D:
    nodes: Dict[int, Tuple[float, float]] = field(default_factory=dict)
    elems: Dict[str, Dict[int, List[int]]] = field(default_factory=dict)  # elset -> elems
    nsets: Dict[str, List[int]] = field(default_factory=dict)
    # surfaces: name -> list of (element id, 2D edge number 1..4)
    surfaces: Dict[str, List[Tuple[int, int]]] = field(default_factory=dict)
    meta: Dict[str, float] = field(default_factory=dict)


def build_mesh(spec: CaseSpec) -> Mesh2D:
    m = Mesh2D()
    if spec.family == "block":
        a, b = spec.geometry["a"], spec.geometry["b"]
        nx, ny = spec.mesh["nx"], spec.mesh["ny"]
        rn, re, ridx = _rect_grid(0.0, 0.0, a, b, nx, ny, 0, 0)
        m.nsets["RSYMX"] = [n for (i, j), n in ridx.items() if i == 0]
        m.nsets["RSYMY"] = [n for (i, j), n in ridx.items() if j == 0]
        top = [e for e in re if (e - 1) // nx == ny - 1]
        side = [e for e in re if (e - 1) % nx == nx - 1]
        m.surfaces["SSLAVE"] = [(e, 3) for e in top] + [(e, 2) for e in side]
        m.nsets["RSLAVE"] = sorted({n for (i, j), n in ridx.items() if j == ny or i == nx})
        h = min(a / nx, b / ny)
        platen_y0, platen_w = b + spec.gap, 3.0 * a
        m.meta.update(char_length=b, elem_size=h, ref_y=b)
    elif spec.family == "ring":
        r_out, t = spec.geometry["r_out"], spec.geometry["t"]
        r_in = r_out - t
        nr, nt = spec.mesh["nr"], spec.mesh["nt"]
        rn, re, ridx = _ring_grid(r_in, r_out, nr, nt, 0, 0)
        m.nsets["RSYMX"] = [n for (i, j), n in ridx.items() if j == nt]
        m.nsets["RSYMY"] = [n for (i, j), n in ridx.items() if j == 0]
        outer = [e for e in re if (e - 1) % nr == nr - 1]
        m.surfaces["SSLAVE"] = [(e, 2) for e in outer]
        m.nsets["RSLAVE"] = sorted(n for (i, j), n in ridx.items() if i == nr)
        m.nsets["RINNER"] = sorted(n for (i, j), n in ridx.items() if i == 0)
        rf = spec.reinforcement
        if rf.youngs > 0:
            row = nr - rf.row_from_outside
            if not 0 <= row < nr:
                raise ValueError("reinforcement row outside the ring wall")
            m.meta["reinf_row"] = row
        h = min(t / nr, 0.5 * math.pi * r_out / nt)
        platen_y0, platen_w = r_out + spec.gap, 1.6 * r_out
        m.meta.update(char_length=r_out, elem_size=h, ref_y=r_out, r_in=r_in)
    else:
        raise ValueError(f"unknown family {spec.family!r}")
    m.nodes.update(rn)
    m.elems["BODY"] = re
    m.nsets["RNODES"] = sorted(rn)
    # Stiff platen: coarse single row of elements, 2 mm thick.
    npx = max(4, int(round(platen_w / (2.0 * h))))
    npx = min(npx, 60)
    nid0 = 10 ** int(math.ceil(math.log10(max(rn) + 2)))
    eid0 = 10 ** int(math.ceil(math.log10(max(re) + 2)))
    pn, pe, pidx = _rect_grid(0.0, platen_y0, platen_w, 2.0, npx, 1, nid0, eid0)
    m.nodes.update(pn)
    m.elems["PLATEN"] = pe
    m.nsets["PSYMX"] = [n for (i, j), n in pidx.items() if i == 0]
    m.nsets["PTOP"] = [n for (i, j), n in pidx.items() if j == 1]
    m.nsets["PBOT"] = [n for (i, j), n in pidx.items() if j == 0]
    m.nsets["PREF"] = [pidx[(0, 1)]]
    m.surfaces["SMASTER"] = [(e, 1) for e in pe]
    m.meta.update(platen_y0=platen_y0, platen_w=platen_w)
    return m


# ----------------------------------------------------------------------------
# Deck writing
# ----------------------------------------------------------------------------

def _chunks(ids, n=8):
    ids = list(ids)
    for k in range(0, len(ids), n):
        yield ",".join(str(i) for i in ids[k : k + n]) + ","


def write_deck(spec: CaseSpec, title: str = "") -> str:
    """Return the CalculiX input deck (text) for a case."""
    m = build_mesh(spec)
    three_d = spec.element.upper() == "C3D8I"
    L: List[str] = []
    L.append("** ConvergeLab benchmark deck (generated; do not edit by hand)")
    L.append(f"** family={spec.family} title={title}")
    L.append(f"** spec={json.dumps(spec.to_dict(), sort_keys=True)}")
    L.append("** units: mm, N, MPa. Illustrative material data, NOT a real compound.")
    L.append("*NODE, NSET=NALL")
    zoff = 10 ** int(math.ceil(math.log10(max(m.nodes) + 2)))
    for n, (x, y) in sorted(m.nodes.items()):
        L.append(f"{n},{x:.10g},{y:.10g},0")
    if three_d:
        for n, (x, y) in sorted(m.nodes.items()):
            L.append(f"{n + zoff},{x:.10g},{y:.10g},1")
    for elset, elems in m.elems.items():
        etype = "C3D8I" if three_d else spec.element.upper()
        L.append(f"*ELEMENT, TYPE={etype}, ELSET={elset}")
        for e, c in elems.items():
            conn = c + [n + zoff for n in c] if three_d else c
            L.append(f"{e}," + ",".join(str(n) for n in conn))
    for name, ids in m.nsets.items():
        L.append(f"*NSET,NSET={name}")
        L.extend(_chunks(ids))
        if three_d and name in ("RSYMX", "RSYMY", "PSYMX", "PTOP"):
            L.extend(_chunks([n + zoff for n in ids]))
    if three_d:
        L.append("*NSET,NSET=NZ")
        L.extend(_chunks(sorted(m.nodes)))
        L.extend(_chunks([n + zoff for n in sorted(m.nodes)]))
    for sname, faces in m.surfaces.items():
        L.append(f"*SURFACE,NAME={sname}")
        for e, edge in faces:
            face = edge + 2 if three_d else edge
            L.append(f"{e},S{face}")
    body = m.elems["BODY"]
    reinf_row = m.meta.get("reinf_row")
    if reinf_row is not None:
        nr = spec.mesh["nr"]
        reinf = [e for e in body if (e - 1) % nr == reinf_row]
    else:
        reinf = []
    rmat = [e for e in body if e not in set(reinf)]
    L.append("*ELSET,ELSET=RMAT")
    L.extend(_chunks(rmat))
    if reinf:
        L.append("*ELSET,ELSET=REINF")
        L.extend(_chunks(reinf))
    mat, con = spec.material, spec.contact
    L.append("*MATERIAL,NAME=RUBBER")
    L.append("*HYPERELASTIC,NEO HOOKE")
    L.append(f"{mat.c10:.10g},{mat.d1:.10g}")
    L.append("*MATERIAL,NAME=STEEL")
    L.append("*ELASTIC")
    L.append(f"{STEEL_E:.10g},{STEEL_NU:.10g}")
    sec = "" if three_d else "\n1."
    if reinf:
        L.append("*MATERIAL,NAME=REINFMAT")
        L.append("*ELASTIC")
        L.append(f"{spec.reinforcement.youngs:.10g},{spec.reinforcement.poisson:.10g}")
        L.append(f"*SOLID SECTION,ELSET=REINF,MATERIAL=REINFMAT{sec}")
    L.append(f"*SOLID SECTION,ELSET=RMAT,MATERIAL=RUBBER{sec}")
    L.append(f"*SOLID SECTION,ELSET=PLATEN,MATERIAL=STEEL{sec}")
    L.append(f"*CONTACT PAIR,INTERACTION=SI1,TYPE={con.ctype}")
    L.append("SSLAVE,SMASTER")
    L.append("*SURFACE INTERACTION,NAME=SI1")
    L.append("*SURFACE BEHAVIOR,PRESSURE-OVERCLOSURE=LINEAR")
    if con.ctype.upper() == "SURFACE TO SURFACE":
        L.append(f"{con.penalty:.10g}")
    else:
        L.append(f"{con.penalty:.10g},1.e-3")
    if con.friction > 0:
        L.append("*FRICTION")
        L.append(f"{con.friction:.10g},{con.penalty / con.stick_slope_ratio:.10g}")
    L.append("*BOUNDARY")
    L.append("RSYMX,1,1")
    L.append("RSYMY,2,2")
    L.append("PSYMX,1,1")
    L.append("PTOP,1,1")
    if three_d:
        L.append("NZ,3,3")
    # ---- step (only INC / *STATIC / *CONTROLS may be changed by recovery actions)
    num = spec.numerics
    static = [f"{num.initial_increment:.10g}", "1.0"]
    if num.min_increment is not None or num.max_increment is not None:
        static.append("" if num.min_increment is None else f"{num.min_increment:.10g}")
        static.append("" if num.max_increment is None else f"{num.max_increment:.10g}")
    L.append(f"*STEP,NLGEOM,INC={num.max_increments}")
    L.append("*STATIC,DIRECT" if num.direct else "*STATIC")
    L.append(",".join(static))
    if num.controls_time_incrementation:
        L.append("*CONTROLS,PARAMETERS=TIME INCREMENTATION")
        L.append(num.controls_time_incrementation)
    L.append("*BOUNDARY")
    L.append(f"PTOP,2,2,{-spec.platen_travel:.10g}")
    L.append("*NODE PRINT,NSET=PTOP,TOTALS=ONLY")
    L.append("RF")
    L.append("*NODE PRINT,NSET=RSYMY,TOTALS=ONLY")
    L.append("RF")
    L.append("*NODE PRINT,NSET=PREF")
    L.append("U")
    L.append("*NODE PRINT,NSET=PBOT")
    L.append("U")
    L.append("*NODE PRINT,NSET=RNODES")
    L.append("U")
    L.append("*EL PRINT,ELSET=BODY,TOTALS=ONLY")
    L.append("ELSE")
    L.append("*END STEP")
    return "\n".join(L) + "\n"


def mesh_for_verification(spec: CaseSpec) -> dict:
    """Undeformed rubber mesh + sets used by benchmark verification checks."""
    m = build_mesh(spec)
    return {
        "nodes": {int(k): v for k, v in m.nodes.items()},
        "body_elems": {int(k): v for k, v in m.elems["BODY"].items()},
        "slave_nodes": m.nsets["RSLAVE"],
        "inner_nodes": m.nsets.get("RINNER", []),
        "pbot_nodes": m.nsets["PBOT"],
        "meta": dict(m.meta),
    }
