"""Design-rule checker for the Mechanical CAD workspace (OpenCASCADE, no Qt).

Rules are numbers the user edits (cad/rules.json). A value of 0 turns a rule off. Results are
engineering aids, not a manufacturing sign-off.

How each check works, and where it is blind:
- Wall thickness: from sample points on every flat face, a ray goes straight into the part; the distance to the first
  surface it meets is the local thickness. Curved walls are not sampled; thin ribs and gaps between features count as
  walls, so a rule value above the thickness of a plain plate will flag it.
- Hole diameter: concave cylindrical faces that span 170 degrees or more. Tapered and threaded holes are not recognised.
- Fillet radius: cylindrical faces (convex or concave) that span less than 170 degrees. Variable-radius and conic fillets are not seen.
- Hole to edge: from the hole's wall to the nearest edge of the flat face it opens in (outer outline or any other hole on
  that face), measured in that face's plane. Counterbore floors are skipped.
- Drawing checks read cad/drawing.json and the custom properties of the part, not the rendered sheet.
"""  # module purpose

from __future__ import annotations  # modern hints

import json  # saved rules
import math  # geometry
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # paths

from . import features as ftr  # shape helpers

FILE = "cad/rules.json"  # where the rules are saved inside the project
LIMITS = "Engineering aid, not a manufacturing sign-off. Checks flat-wall thickness, round holes and fillets and hole-to-edge distance on the exact solid; curved walls, tapers and threads are not judged. See the module notes."  # shown with results
SPAN_HOLE = math.radians(170.0)  # a concave cylinder wrapping this far is a hole, less is a fillet


@dataclass  # plain record
class Rules:  # the user's numbers (mm); 0 = rule off
    min_wall: float = 1.0  # thinnest wall
    min_hole_d: float = 1.0  # smallest hole diameter
    min_fillet_r: float = 0.5  # smallest fillet radius
    min_hole_edge: float = 1.0  # smallest material between a hole and an edge
    drawing_dimensions: bool = True  # the drawing must have dimensions
    title_fields: list[str] = field(default_factory=lambda: ["Part number", "Description"])  # custom properties that must be filled in

    LABELS = {"min_wall": "Minimum wall thickness (mm)", "min_hole_d": "Minimum hole diameter (mm)", "min_fillet_r": "Minimum fillet radius (mm)", "min_hole_edge": "Minimum hole-to-edge distance (mm)"}  # shown in the editor

    def to_dict(self) -> dict:  # for saving
        return asdict(self)  # plain data

    @classmethod  # alternate constructor
    def from_dict(cls, d: dict) -> "Rules":  # from saved data; unknown keys ignored, bad numbers fall back to defaults
        base = cls()  # defaults
        for key in ("min_wall", "min_hole_d", "min_fillet_r", "min_hole_edge"):  # numbers
            try:  # parse
                value = float(d.get(key, getattr(base, key)))  # number
            except (TypeError, ValueError):  # junk
                continue  # default
            setattr(base, key, max(0.0, value))  # never negative
        base.drawing_dimensions = bool(d.get("drawing_dimensions", base.drawing_dimensions))  # flag
        fields_ = d.get("title_fields", base.title_fields)  # names
        base.title_fields = [str(x) for x in fields_] if isinstance(fields_, list) else base.title_fields  # list
        return base  # rules


def load_rules(project_dir: Path) -> Rules:  # saved rules or defaults
    try:  # tolerate a damaged file
        return Rules.from_dict(json.loads((project_dir / FILE).read_text(encoding="utf-8")))  # saved
    except (OSError, ValueError):  # missing or broken
        return Rules()  # defaults


def save_rules(project_dir: Path, rules: Rules) -> None:  # write cad/rules.json
    path = project_dir / FILE  # file
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text(json.dumps(rules.to_dict(), indent=2), encoding="utf-8")  # save


@dataclass  # plain record
class Violation:  # one finding
    rule: str  # rule key
    message: str  # plain sentence with the numbers
    value: float | None = None  # what was found (mm)
    limit: float | None = None  # what the rule asks (mm)
    where: tuple[float, float, float] | None = None  # a point near it, model mm


# ---- geometry helpers --------------------------------------------------------------
def _adaptor(face):  # surface of a face limited to the face
    from OCP.BRepAdaptor import BRepAdaptor_Surface  # surface
    return BRepAdaptor_Surface(face, True)  # restricted to the face's bounds


def _reversed(face) -> bool:  # does the face point against its surface normal
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    return face.Orientation() == TopAbs_REVERSED  # flag


def _outward_normal(face, u: float, v: float):  # unit outward normal and the point, at (u, v)
    from OCP.gp import gp_Pnt, gp_Vec  # geometry
    s = _adaptor(face)  # surface
    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()  # outputs
    s.D1(u, v, p, du, dv)  # point and tangents
    n = du.Crossed(dv)  # surface normal
    if n.Magnitude() < 1e-12:  # degenerate
        return None, p  # no normal
    n.Normalize()  # unit
    if _reversed(face):  # face flipped against the surface
        n.Reverse()  # flip
    return (n.X(), n.Y(), n.Z()), p  # normal and point


def _cylinders(shape) -> list[dict]:  # every cylindrical face: radius, span, concave, axis
    from OCP.GeomAbs import GeomAbs_Cylinder  # type
    out = []  # result
    for f in ftr._faces(shape):  # each face
        s = _adaptor(f)  # surface
        if s.GetType() != GeomAbs_Cylinder:  # not round
            continue  # skip
        cyl = s.Cylinder()  # geometry
        r = cyl.Radius()  # radius
        u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()  # bounds
        um, vm = (u0 + u1) / 2, (v0 + v1) / 2  # middle
        n, p = _outward_normal(f, um, vm)  # normal at the middle
        if n is None:  # degenerate
            continue  # skip
        ax, d = cyl.Location(), cyl.Axis().Direction()  # axis point and direction
        t = (p.X() - ax.X()) * d.X() + (p.Y() - ax.Y()) * d.Y() + (p.Z() - ax.Z()) * d.Z()  # position along the axis
        c = (ax.X() + d.X() * t, ax.Y() + d.Y() * t, ax.Z() + d.Z() * t)  # centre of the circle at the middle of the face
        radial = (p.X() - c[0], p.Y() - c[1], p.Z() - c[2])  # centre -> surface
        concave = n[0] * radial[0] + n[1] * radial[1] + n[2] * radial[2] < 0  # normal points at the axis: material is outside
        out.append({"face": f, "r": r, "span": abs(u1 - u0), "concave": concave, "centre": c, "dir": (d.X(), d.Y(), d.Z()), "len": abs(v1 - v0)})  # record
    return out  # list


def _shares_edge(a, b) -> bool:  # do two faces share an edge
    eb = ftr._edges(b)  # edges of b
    return any(e.IsSame(x) for e in ftr._edges(a) for x in eb)  # any common edge


def _min_wall(shape, limit: float) -> list[tuple[float, tuple]]:  # (thickness, point) per flat face that has a wall thinner than limit
    from OCP.BRepClass import BRepClass_FaceClassifier  # inside test
    from OCP.GeomAbs import GeomAbs_Plane  # flat
    from OCP.gp import gp_Dir, gp_Lin, gp_Pnt, gp_Pnt2d  # geometry
    from OCP.IntCurvesFace import IntCurvesFace_ShapeIntersector  # ray against a solid
    from OCP.TopAbs import TopAbs_IN  # state
    inter = IntCurvesFace_ShapeIntersector()  # ray caster
    inter.Load(shape, 1e-6)  # the solid
    found = []  # result
    for f in ftr._faces(shape):  # each flat face
        s = _adaptor(f)  # surface
        if s.GetType() != GeomAbs_Plane:  # curved
            continue  # skip
        u0, u1, v0, v1 = s.FirstUParameter(), s.LastUParameter(), s.FirstVParameter(), s.LastVParameter()  # bounds
        best = None  # thinnest on this face
        for iu in (0.2, 0.5, 0.8):  # grid
            for iv in (0.2, 0.5, 0.8):  # grid
                u, v = u0 + (u1 - u0) * iu, v0 + (v1 - v0) * iv  # parameters
                if BRepClass_FaceClassifier(f, gp_Pnt2d(u, v), 1e-7).State() != TopAbs_IN:  # not on the face (hole or outside)
                    continue  # skip
                n, p = _outward_normal(f, u, v)  # outward normal
                if n is None:  # degenerate
                    continue  # skip
                eps = 1e-5  # step off the face
                start = gp_Pnt(p.X() - n[0] * eps, p.Y() - n[1] * eps, p.Z() - n[2] * eps)  # just inside
                inter.Perform(gp_Lin(start, gp_Dir(-n[0], -n[1], -n[2])), 0.0, 1e9)  # shoot inward
                if inter.NbPnt() == 0:  # no far side (open shell)
                    continue  # skip
                w = min(inter.WParameter(i) for i in range(1, inter.NbPnt() + 1)) + eps  # nearest hit
                if best is None or w < best[0]:  # thinner
                    best = (w, (p.X(), p.Y(), p.Z()))  # keep
        if best is not None and best[0] < limit - 1e-6:  # too thin
            found.append(best)  # report
    return found  # list


def _hole_edge_distances(shape, holes: list[dict]) -> list[tuple[float, float, tuple]]:  # (distance from hole wall to nearest edge, diameter, centre) per hole that opens in a flat face
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # distances
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex  # point as a shape
    from OCP.BRepTools import BRepTools  # outer wire
    from OCP.GeomAbs import GeomAbs_Plane  # flat
    from OCP.gp import gp_Pnt  # point
    out = []  # result
    flats = [f for f in ftr._faces(shape) if _adaptor(f).GetType() == GeomAbs_Plane]  # flat faces
    for h in holes:  # each hole
        d = h["dir"]  # axis direction
        for f in flats:  # faces the hole could open in
            if not _shares_edge(h["face"], f):  # not adjacent
                continue  # skip
            s = _adaptor(f)  # plane
            n, p0 = _outward_normal(f, (s.FirstUParameter() + s.LastUParameter()) / 2, (s.FirstVParameter() + s.LastVParameter()) / 2)  # plane normal and a point on it
            if n is None or abs(n[0] * d[0] + n[1] * d[1] + n[2] * d[2]) < 0.999:  # hole not square to the face
                continue  # skip
            c = h["centre"]  # centre
            off = (c[0] - p0.X()) * n[0] + (c[1] - p0.Y()) * n[1] + (c[2] - p0.Z()) * n[2]  # distance of the centre from the plane
            cp = gp_Pnt(c[0] - n[0] * off, c[1] - n[1] * off, c[2] - n[2] * off)  # centre in the face plane
            best = None  # nearest other edge
            for wire in ftr._unique(f, _wire_enum(), "Wire"):  # outer outline and all hole outlines of this face
                wedges = ftr._edges(wire)  # its edges
                if len(wedges) == 1 and abs(_circle_radius(wedges[0]) - h["r"]) < 1e-6 and _centre_distance(wedges[0], cp) < 1e-6:  # the hole's own rim
                    continue  # not an obstacle
                if wire.IsSame(BRepTools.OuterWire_s(f)) and len(wedges) == 1 and _circle_radius(wedges[0]) > 0:  # a round outer outline (counterbore floor or boss top)
                    continue  # skip
                dist = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(cp).Vertex(), wire)  # distance to it
                if dist.IsDone() and (best is None or dist.Value() < best):  # nearer
                    best = dist.Value()  # keep
            if best is not None:  # measured
                out.append((best - h["r"], 2 * h["r"], c))  # ligament = centre distance minus hole radius
            break  # one entry face is enough
    return out  # list


def _wire_enum():  # the wire shape type
    from OCP.TopAbs import TopAbs_WIRE  # type
    return TopAbs_WIRE  # enum


def _circle_radius(edge) -> float:  # radius of a circular edge, 0 when not a circle
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.GeomAbs import GeomAbs_Circle  # type
    c = BRepAdaptor_Curve(edge)  # curve
    return c.Circle().Radius() if c.GetType() == GeomAbs_Circle else 0.0  # radius


def _centre_distance(edge, pnt) -> float:  # distance of a circular edge's centre from a point
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    loc = BRepAdaptor_Curve(edge).Circle().Location()  # centre
    return math.dist((loc.X(), loc.Y(), loc.Z()), (pnt.X(), pnt.Y(), pnt.Z()))  # distance


# ---- the checks --------------------------------------------------------------------
def check_shape(shape, rules: Rules) -> list[Violation]:  # rule violations of a solid
    out: list[Violation] = []  # findings
    cyls = _cylinders(shape)  # round faces
    holes = [c for c in cyls if c["concave"] and c["span"] >= SPAN_HOLE]  # holes
    fillets = [c for c in cyls if c["span"] < SPAN_HOLE]  # fillets and rounded corners
    seen: set = set()  # report each size once per place
    if rules.min_hole_d > 0:  # rule on
        for h in holes:  # each hole
            dia = 2 * h["r"]  # diameter
            key = ("d", round(dia, 3), tuple(round(x, 2) for x in h["centre"]))  # place
            if dia < rules.min_hole_d - 1e-6 and key not in seen:  # too small
                seen.add(key)  # once
                out.append(Violation("min_hole_d", f"Hole diameter {dia:.3g} mm is below the minimum {rules.min_hole_d:g} mm.", dia, rules.min_hole_d, h["centre"]))  # finding
    if rules.min_fillet_r > 0:  # rule on
        for f in fillets:  # each fillet
            key = ("r", round(f["r"], 3), tuple(round(x, 2) for x in f["centre"]))  # place
            if f["r"] < rules.min_fillet_r - 1e-6 and key not in seen:  # too tight
                seen.add(key)  # once
                out.append(Violation("min_fillet_r", f"Fillet radius {f['r']:.3g} mm is below the minimum {rules.min_fillet_r:g} mm.", f["r"], rules.min_fillet_r, f["centre"]))  # finding
    if rules.min_hole_edge > 0 and holes:  # rule on
        for dist, dia, c in _hole_edge_distances(shape, holes):  # each hole
            key = ("e", round(dist, 3), tuple(round(x, 2) for x in c))  # place
            if dist < rules.min_hole_edge - 1e-6 and key not in seen:  # too close
                seen.add(key)  # once
                out.append(Violation("min_hole_edge", f"A hole of {dia:.3g} mm leaves {dist:.3g} mm of material to the nearest edge (minimum {rules.min_hole_edge:g} mm).", dist, rules.min_hole_edge, c))  # finding
    if rules.min_wall > 0:  # rule on
        by_value: dict[float, list] = {}  # thickness -> places
        for w, pt in _min_wall(shape, rules.min_wall):  # each thin face
            by_value.setdefault(round(w, 3), []).append(pt)  # group
        for w, pts in sorted(by_value.items()):  # one finding per thickness
            out.append(Violation("min_wall", f"Wall thickness {w:.3g} mm is below the minimum {rules.min_wall:g} mm (seen from {len(pts)} face(s)).", w, rules.min_wall, pts[0]))  # finding
    return out  # all


def check_drawing(options: dict | None, part_props: dict[str, str], rules: Rules) -> list[Violation]:  # drawing checks from the saved drawing options and the part's custom properties
    out: list[Violation] = []  # findings
    if rules.drawing_dimensions:  # rule on
        if options is None or not options:  # nothing saved
            out.append(Violation("drawing_dimensions", "The drawing has only the default views: turn on Auto dimensions (Drawing tab) so sizes are shown."))  # finding
        elif not options.get("dims", True):  # explicitly off
            out.append(Violation("drawing_dimensions", "Automatic dimensions are off for the drawing: sizes are not shown."))  # finding
    for name in rules.title_fields:  # each required field
        if not (part_props or {}).get(name, "").strip():  # empty
            out.append(Violation("title_fields", f"Title block field '{name}' is empty (fill it in under Custom properties, target Part)."))  # finding
    return out  # all
