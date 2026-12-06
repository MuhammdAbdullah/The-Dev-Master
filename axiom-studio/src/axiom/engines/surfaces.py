"""Surface modelling on OpenCASCADE (OCP): surface bodies (faces and shells) that live in the feature history next to the solid. Feature kinds start with 'surf_' and are dispatched from features._apply. Tools: extruded, revolved, swept, lofted, ruled, planar and boundary (filling or Coons) surfaces from sketches; offset, knit (sewing, with gap report), trim by plane or surface, extend, fill, delete face (with fill) and thicken to a solid.

Surface bodies are named after the feature that made them. A feature that uses another body (offset, knit, trim, thicken) names it in `source` and, where the result replaces it, removes it from the surface list. When the history is built the surface bodies are returned together with the solid as one compound (see compose / split_bodies)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # angles
from dataclasses import dataclass, field  # records

from .features import EPS, FeatureError, _cast, _faces, _outer_wire, _place, _s, _sketch_of, _unique, bbox, volume  # shared helpers
from .sketch import Sketch  # sketches

LIMITS = ("Exact OpenCASCADE B-rep surfaces. Knit uses the sewing tolerance you give: gaps larger than it stay open and are reported; a knitted solid is checked for closure and a positive volume only. "
          "Boundary surfaces: the four-curve style is a classic bilinear Coons patch built exactly from the curves (rational curves such as arcs are first approximated within 1e-8 mm); the fit style is G0 by default, or G1 (tangent to a chosen neighbour body along the shared edges, measured by tangent_angle, about 0.0007 degrees on a sphere cap in the tests). G2 is not offered: the kernel's filling tool refuses it for edge and face constraints. A G1 fill whose neighbour meets a flat boundary at more than 87 degrees is refused (the kernel crashes at 90). "
          "Trim and extend work on the surface body, not on neighbours it was knitted to. Extend also works on trimmed faces: the kernel extends the underlying surface and the trimmed edges move outwards by the length. "
          "Thicken uses the kernel's offset: very thick walls or tight curvature can fail and then report an error.")  # honest limits
SURFACE_KINDS = ("surf_extrude", "surf_revolve", "surf_sweep", "surf_loft", "surf_ruled", "surf_planar", "surf_boundary", "surf_offset", "surf_knit", "surf_trim", "surf_extend", "surf_fill", "surf_delete", "surf_thicken")  # feature kinds
SOLID = "(solid)"  # source name meaning the part's solid body
ALL = "(all)"  # source name meaning every surface body
REPORTS: dict[str, dict] = {}  # feature name -> report of the last build (knit gaps, areas); reset when a build creates its first surface body


@dataclass  # plain record
class SurfaceState:  # surface bodies made so far in one build
    bodies: dict[str, object] = field(default_factory=dict)  # name -> shape, in creation order


@dataclass  # plain record
class KnitReport:  # what sewing did
    free_edges: int  # edges still open after knitting
    multiple_edges: int  # edges shared by more than two faces
    max_tolerance: float  # largest edge or vertex tolerance in the result, mm (the biggest gap that was closed)
    tolerance: float  # sewing tolerance asked for, mm
    closed: bool  # one shell, no free edges
    solid: bool  # the result is a solid
    free_edge_lengths: list[float] = field(default_factory=list)  # length of each open edge, mm
    faces: int = 0  # faces in the result

    def text(self) -> str:  # one readable line
        if self.solid:  # solid
            return f"Knit: {self.faces} faces sewn into a closed solid (largest gap closed {self.max_tolerance:.4g} mm, sewing tolerance {self.tolerance:g} mm)."  # message
        if self.free_edges == 0:  # closed shell
            return f"Knit: {self.faces} faces sewn into a closed shell (largest gap closed {self.max_tolerance:.4g} mm, sewing tolerance {self.tolerance:g} mm)."  # message
        return f"Knit: {self.faces} faces, {self.free_edges} open edge(s) remain ({sum(self.free_edge_lengths):.3g} mm of boundary); gaps wider than the sewing tolerance {self.tolerance:g} mm stay open."  # message


# ---- shape helpers ---------------------------------------------------------------------
def area(shape) -> float:  # surface area in mm^2
    from OCP.BRepGProp import BRepGProp  # property tools
    from OCP.GProp import GProp_GProps  # container
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(shape, props)  # compute
    return props.Mass()  # area


def _compound(shapes: list):  # shapes in one compound (a single shape stays as it is)
    from OCP.BRep import BRep_Builder  # builder
    from OCP.TopoDS import TopoDS_Compound  # compound
    if len(shapes) == 1:  # nothing to wrap
        return shapes[0]  # same
    comp, bld = TopoDS_Compound(), BRep_Builder()  # container
    bld.MakeCompound(comp)  # empty compound
    for s in shapes:  # each
        bld.Add(comp, s)  # add
    return comp  # compound


def _children(shape) -> list:  # top-level parts of a compound, or the shape itself
    from OCP.TopAbs import TopAbs_COMPOUND  # type
    if shape.ShapeType() != TopAbs_COMPOUND:  # not a compound
        return [shape]  # itself
    from OCP.TopoDS import TopoDS_Iterator  # iterator
    out, it = [], TopoDS_Iterator(shape)  # walk
    while it.More():  # each child
        out.extend(_children(it.Value()))  # flatten nested compounds
        it.Next()  # next
    return out  # parts


def split_bodies(shape) -> tuple[list, list]:  # (solids, surface bodies) of a built part
    from OCP.TopAbs import TopAbs_SOLID  # type
    solids, surfaces = [], []  # results
    for c in _children(shape):  # each part
        (solids if c.ShapeType() == TopAbs_SOLID else surfaces).append(c)  # sort
    return solids, surfaces  # lists


def solids_only(shape):  # the solid part of a built part (None when there is none)
    solids, _surf = split_bodies(shape)  # split
    return _compound(solids) if solids else None  # solids


def compose(solid, state: SurfaceState):  # the built part: the solid and every surface body in one compound
    parts = ([solid] if solid is not None and not solid.IsNull() else []) + list(state.bodies.values())  # everything
    if not parts:  # nothing
        raise FeatureError("The part has no bodies yet")  # clear error
    return _compound(parts)  # compound


def _check(shape, what: str):  # the kernel result must not be empty
    if shape is None or shape.IsNull():  # failed
        raise FeatureError(f"{what} gave no result")  # clear error
    return shape  # fine


def _shape_list(shapes: list):  # kernel list type
    from .features import _shape_list as sl  # shared
    return sl(shapes)  # list


# ---- sketches to wires ---------------------------------------------------------------------
def _open_chains(sketch: Sketch) -> list[tuple[list, tuple[float, float]]]:  # open chains of lines, arcs and splines: (edges as (entity, forward), end point)
    from .sketch_geom import EDGE_KINDS, SNAP_MM, edge_ends, edge_loops  # helpers
    closed_ids = {id(e) for lp in edge_loops(sketch.entities) for e, _f in lp}  # entities in closed loops
    unused = [e for e in sketch.entities if e.kind in EDGE_KINDS and id(e) not in closed_ids]  # the rest
    same = lambda a, b: math.hypot(a[0] - b[0], a[1] - b[1]) <= SNAP_MM  # touching
    chains = []  # results
    while unused:  # start a chain
        first = unused.pop(0)  # first
        chain, end = [(first, True)], edge_ends(first)[1]  # chain and its end
        grown = True  # keep going
        while grown and unused:  # extend at the end
            grown = False  # assume done
            for ed in unused:  # each candidate
                a, b = edge_ends(ed)  # its ends
                if same(a, end):  # continues
                    chain.append((ed, True))  # add
                    end = b  # new end
                elif same(b, end):  # backwards
                    chain.append((ed, False))  # add
                    end = a  # new end
                else:  # apart
                    continue  # next
                unused.remove(ed)  # used
                grown = True  # again
                break  # restart
        chains.append((chain, end))  # keep
    return chains  # open chains


def sketch_wires(sketch: Sketch, z: float = 0.0, closed_only: bool = False) -> list:  # wires for every outline of a sketch: circles, rectangles, closed chains and (unless closed_only) open chains
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire  # builders
    from OCP.gp import gp_Ax2, gp_Circ, gp_Dir, gp_Pnt  # geometry
    from .features import _loop_wire  # chain to wire
    from .sketch_geom import edge_loops  # closed chains
    wires = []  # result
    for e in sketch.entities:  # circles and rectangles
        if e.kind == "circle":  # circle
            wires.append(BRepBuilderAPI_MakeWire(BRepBuilderAPI_MakeEdge(gp_Circ(gp_Ax2(gp_Pnt(e.a, e.b, z), gp_Dir(0, 0, 1)), e.c)).Edge()).Wire())  # circle wire
        elif e.kind == "rect":  # rectangle
            x0, x1 = sorted((e.a, e.a + e.c))  # x range
            y0, y1 = sorted((e.b, e.b + e.d))  # y range
            mp = BRepBuilderAPI_MakePolygon()  # polygon
            for x, y in ((x0, y0), (x1, y0), (x1, y1), (x0, y1)):  # corners
                mp.Add(gp_Pnt(x, y, z))  # add
            mp.Close()  # close
            wires.append(mp.Wire())  # wire
    for lp in edge_loops(sketch.entities):  # closed chains
        w = _loop_wire(lp, z)  # wire
        if w is not None:  # usable
            wires.append(w)  # keep
    if not closed_only:  # open paths too
        for chain, end in _open_chains(sketch):  # each
            w = _loop_wire(chain, z, end)  # wire ending at the chain's end point
            if w is not None:  # usable
                wires.append(w)  # keep
    if not wires:  # nothing drawn
        raise FeatureError("The sketch has nothing to build a surface from. Draw lines, arcs, splines, a rectangle or a circle.")  # clear error
    return wires  # wires


def _first_wire(sketch: Sketch, z: float, what: str):  # the first outline or path of a sketch
    try:  # any message from the sketch
        return sketch_wires(sketch, z)[0]  # first wire
    except FeatureError as exc:  # explain which profile
        raise FeatureError(f"{what}: {exc}") from None  # name it


# ---- surface makers (shape in, shape out) ------------------------------------------------------
def extrude_surface(wires: list, vec: tuple[float, float, float]):  # wires swept along a vector; closed wires give an open tube (no end caps)
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrusion
    from OCP.gp import gp_Vec  # vector
    return _compound([_check(BRepPrimAPI_MakePrism(w, gp_Vec(*vec)).Shape(), "Extruded surface") for w in wires])  # surface


def revolve_surface(wires: list, origin: tuple, axis: tuple, angle_deg: float):  # wires revolved about an axis
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol  # revolution
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt  # geometry
    ax = gp_Ax1(gp_Pnt(*origin), gp_Dir(*axis))  # axis
    return _compound([_check(BRepPrimAPI_MakeRevol(w, ax, math.radians(angle_deg)).Shape(), "Revolved surface") for w in wires])  # surface


def loft_surface(wires: list, ruled: bool = False):  # surface through two or more profiles (smooth through all of them, or ruled = straight between neighbours)
    from OCP.BRepOffsetAPI import BRepOffsetAPI_ThruSections  # lofting
    if len(wires) < 2:  # need two
        raise FeatureError("A loft needs at least two profiles")  # clear error
    loft = BRepOffsetAPI_ThruSections(False, ruled)  # shell, not solid
    for w in wires:  # each profile
        loft.AddWire(w)  # add
    loft.Build()  # run
    if not loft.IsDone():  # failed
        raise FeatureError("The profiles cannot be joined by a surface (try profiles with the same number of corners and the same direction)")  # clear error
    return loft.Shape()  # shell


def sweep_surface(profile, path):  # profile wire moved along a path wire (no end caps)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_RoundCorner  # corner style
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell  # sweep
    shell = BRepOffsetAPI_MakePipeShell(path)  # sweep along the path
    shell.SetTransitionMode(BRepBuilderAPI_RoundCorner)  # round corners
    shell.Add(profile)  # profile at the start
    shell.Build()  # run
    if not shell.IsDone():  # failed
        raise FeatureError("The profile cannot be swept along this path (check that the path has no tight turns)")  # clear error
    return shell.Shape()  # surface


def planar_surface(sketch: Sketch, z: float = 0.0):  # flat faces for every closed outline of a sketch
    from .features import sketch_faces  # faces
    return _compound(sketch_faces(sketch, z))  # faces


def _edges_of(shapes: list) -> list:  # every distinct edge of the wires
    from OCP.TopAbs import TopAbs_EDGE  # type
    out = []  # result
    for w in shapes:  # each wire
        out.extend(_unique(w, TopAbs_EDGE, "Edge"))  # its edges
    return out  # edges


CONTINUITIES = ("G0", "G1")  # how a boundary fill meets its neighbours (G2 is refused by the kernel's filling tool, see LIMITS)
LAST_FILL: dict = {}  # what the last boundary fill matched: {'g1_edges': n, 'g0_edges': n, 'continuity': 'G1'}


def _adjacent_face(edge, faces: list, tol: float = 1e-3):  # the face (of those given) that carries this edge: every sampled point of the edge lies on it within tol; None when no face does
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeVertex  # point as shape
    from OCP.BRepExtrema import BRepExtrema_DistShapeShape  # distance
    from OCP.gp import gp_Pnt  # point
    ad = BRepAdaptor_Curve(edge)  # edge curve
    f, l = ad.FirstParameter(), ad.LastParameter()  # range
    pts = [ad.Value(f + (l - f) * (i + 0.5) / 5) for i in range(5)]  # samples inside the edge
    for face in faces:  # each candidate
        ok = True  # assume on it
        for q in pts:  # each sample
            ds = BRepExtrema_DistShapeShape(BRepBuilderAPI_MakeVertex(gp_Pnt(q.X(), q.Y(), q.Z())).Vertex(), face)  # distance
            if not ds.IsDone() or ds.Value() > tol:  # off the face
                ok = False  # not this one
                break  # next face
        if ok:  # found
            return face  # it
    return None  # no neighbour here


def _normal_at(face, pt):  # unit normal (as a tuple) of a face's surface at the point nearest to pt, and that distance
    from OCP.BRep import BRep_Tool  # surface
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf  # projection
    from OCP.GeomLProp import GeomLProp_SLProps  # normal
    surf = _s(BRep_Tool, "Surface")(face)  # the surface as placed
    pr = GeomAPI_ProjectPointOnSurf(pt, surf)  # nearest point
    if pr.NbPoints() == 0:  # none
        raise FeatureError("Cannot find the surface normal there")  # clear error
    u, v = pr.LowerDistanceParameters()  # parameters
    n = GeomLProp_SLProps(surf, u, v, 1, 1e-9).Normal()  # normal
    return (n.X(), n.Y(), n.Z()), pr.LowerDistance()  # tuple and distance


def tangent_angle(face_a, face_b, edge, samples: int = 24) -> float:  # largest angle in degrees between the surface normals of two faces along an edge they share, ignoring which side each normal points to (0 = tangent continuous G1; a G0 join shows its kink here)
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    ad = BRepAdaptor_Curve(edge)  # edge curve
    f, l = ad.FirstParameter(), ad.LastParameter()  # range
    worst = 0.0  # result
    for i in range(samples):  # each sample inside the edge
        q = ad.Value(f + (l - f) * (i + 0.5) / samples)  # point
        na, _ = _normal_at(face_a, q)  # first normal
        nb, _ = _normal_at(face_b, q)  # second normal
        c = abs(max(-1.0, min(1.0, sum(x * y for x, y in zip(na, nb)))))  # |cos|
        worst = max(worst, math.degrees(math.acos(c)))  # angle
    return worst  # degrees


STEEP_DEG = 87.0  # a tangent fill is refused when the neighbour meets a flat boundary at more than this angle (the kernel's filling tool crashes at 90)


def _check_steepness(wires: list, pairs: list) -> None:  # refuse a tangent fill whose neighbour meets the (flat) boundary plane at nearly a right angle: the filling tool cannot do it and can crash the process
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # curve
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # planarity test
    for w in wires:  # each outline
        mk = BRepBuilderAPI_MakeFace(w, True)  # flat face when the outline is planar
        if not mk.IsDone():  # not planar: no simple test
            continue  # skip
        flat = mk.Face()  # the flat face
        for e, face in pairs:  # each edge with its neighbour
            ad = BRepAdaptor_Curve(e)  # curve
            f, l = ad.FirstParameter(), ad.LastParameter()  # range
            for i in range(8):  # samples
                q = ad.Value(f + (l - f) * (i + 0.5) / 8)  # point
                n0, _ = _normal_at(flat, q)  # boundary plane normal
                nb, _ = _normal_at(face, q)  # neighbour normal
                ang = math.degrees(math.acos(abs(max(-1.0, min(1.0, sum(x * y for x, y in zip(n0, nb)))))))  # between the two tangent planes
                if ang > STEEP_DEG:  # too steep
                    raise FeatureError(f"A tangent (G1) fill is not possible here: the neighbouring surface meets the boundary plane at {ang:.1f} degrees, so the fill would have to leave the edge almost perpendicular to its plane (limit {STEEP_DEG:g} degrees). Use G0, or a boundary the surface does not cross at a right angle")  # clear error


def boundary_surface(wires: list, style: str = "fill", continuity: str = "G0", neighbours: list | None = None):  # surface bounded by closed outlines. 'fill' fits a patch to every edge (any number of edges); 'coons' blends four boundary curves with a Coons patch. continuity G1 makes the fill tangent to the neighbouring faces (given in `neighbours`) along every edge they share
    if continuity not in CONTINUITIES:  # unknown
        raise FeatureError(f"Continuity must be G0 or G1 (G2 is not offered: the kernel's filling tool refuses it for edge and face constraints)")  # clear error
    if style == "coons":  # four curves
        return _coons(_edges_of(wires))  # patch
    from OCP.BRepFill import BRepFill_Filling  # filling
    from OCP.GeomAbs import GeomAbs_C0, GeomAbs_G1  # continuity
    fill = BRepFill_Filling(3, 15, 2, False, 1e-4, 1e-3, 1e-2, 0.1, 8, 9)  # default settings
    edges = _edges_of(wires)  # boundary
    if not edges:  # none
        raise FeatureError("The boundary has no edges")  # clear error
    g1 = g0 = 0  # edges that got a tangent constraint, edges that did not
    matched = [(e, _adjacent_face(e, neighbours)) for e in edges] if continuity == "G1" and neighbours else [(e, None) for e in edges]  # neighbouring face along each edge
    _check_steepness(wires, [(e, f) for e, f in matched if f is not None])  # the kernel crashes on a right-angle tangent fill
    for e, face in matched:  # each boundary edge
        if face is not None:  # tangent to it
            fill.Add(e, face, GeomAbs_G1, True)  # constrain position and tangent plane
            g1 += 1  # counted
        else:  # position only
            fill.Add(e, GeomAbs_C0)  # constrain position
            g0 += 1  # counted
    if continuity == "G1" and g1 == 0:  # nothing to be tangent to
        raise FeatureError("G1 needs a neighbouring face along the boundary: none of the boundary edges lies on the neighbour body. Choose the body the outline was taken from, or use G0")  # clear error
    fill.Build()  # run
    if not fill.IsDone():  # failed
        raise FeatureError("The boundary cannot be filled (the outline must be closed and the edges must meet)")  # clear error
    LAST_FILL.clear()  # forget
    LAST_FILL.update({"g1_edges": g1, "g0_edges": g0, "continuity": continuity, "g1_error": fill.G1Error() if g1 else 0.0})  # record
    return fill.Face()  # face


def _coons(edges: list):  # Coons patch from exactly four edges
    from OCP.BRep import BRep_Tool  # curves
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # parameter range
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # face
    from OCP.Geom import Geom_TrimmedCurve  # trimming
    from OCP.GeomConvert import GeomConvert  # conversion
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    if len(edges) != 4:  # needs four
        raise FeatureError(f"A Coons patch needs exactly four boundary edges (the outline has {len(edges)})")  # clear error
    curves = []  # B-spline curves in the outline order
    for e in edges:  # each edge
        ad = BRepAdaptor_Curve(e)  # edge curve
        a, b = ad.FirstParameter(), ad.LastParameter()  # parameter range
        c = _s(BRep_Tool, "Curve")(e, 0.0, 1.0)  # curve as placed in space (the range arguments are outputs in C++)
        bs = _s(GeomConvert, "CurveToBSplineCurve")(Geom_TrimmedCurve(c, a, b))  # as B-spline
        if e.Orientation() == TopAbs_REVERSED:  # run the other way
            bs.Reverse()  # flip
        curves.append(bs)  # keep
    # order the curves head to tail
    ordered = [curves.pop(0)]  # first
    while curves:  # chain the rest
        end = ordered[-1].EndPoint()  # where we are
        for i, c in enumerate(curves):  # each candidate
            if c.StartPoint().Distance(end) < 1e-4:  # continues
                ordered.append(curves.pop(i))  # take it
                break  # next
            if c.EndPoint().Distance(end) < 1e-4:  # backwards
                c.Reverse()  # flip
                ordered.append(curves.pop(i))  # take it
                break  # next
        else:  # stuck
            raise FeatureError("The four boundary edges do not join end to end")  # clear error
    from OCP.Geom import Geom_BSplineCurve  # copies
    # head to tail: bottom P00->P10, right P10->P11, top P11->P01, left P01->P00. The blend wants all four running with u (bottom, top) and v (left, right).
    bottom, right, top, left = (Geom_BSplineCurve(c) for c in ordered)  # private copies
    top.Reverse()  # P01 -> P11
    left.Reverse()  # P00 -> P01
    surf = bilinear_coons_surface(bottom, right, top, left)  # exact bilinearly blended patch
    face = BRepBuilderAPI_MakeFace(surf, 1e-6).Face()  # face
    return _check(face, "Coons patch")  # face


def _unit_curve(c):  # a non-rational B-spline copy of a curve with its parameter range mapped to 0..1 (a rational curve such as an arc is approximated within 1e-8 mm)
    from OCP.collections import Array1_double  # array
    from OCP.GeomAbs import GeomAbs_C2  # continuity
    from OCP.GeomConvert import GeomConvert_ApproxCurve  # approximation
    if c.IsRational():  # blends of rational curves are not a B-spline: approximate it first
        ap = GeomConvert_ApproxCurve(c, 1e-8, GeomAbs_C2, 200, 9)  # fit
        if not ap.IsDone():  # failed
            raise FeatureError("A boundary curve could not be converted for the Coons patch")  # clear error
        c = ap.Curve()  # polynomial B-spline
    k = c.Knots()  # knots
    k0, k1 = k.Value(k.Lower()), k.Value(k.Upper())  # range
    nk = Array1_double(k.Lower(), k.Upper())  # new knots
    for i in range(k.Lower(), k.Upper() + 1):  # each
        nk.SetValue(i, (k.Value(i) - k0) / (k1 - k0))  # mapped
    c.SetKnots(nk)  # apply
    return c  # curve


def _make_compatible(c1, c2) -> None:  # give two B-spline curves the same degree and the same knots (exact: only poles are added)
    from OCP.collections import Array1_double, Array1_int  # arrays
    p = max(c1.Degree(), c2.Degree(), 1)  # common degree
    for c in (c1, c2):  # raise
        if c.Degree() < p:  # lower
            c.IncreaseDegree(p)  # same curve
    mult: dict[float, int] = {}  # knot -> largest multiplicity
    for c in (c1, c2):  # gather
        ks, ms = c.Knots(), c.Multiplicities()  # data
        for i in range(ks.Lower(), ks.Upper() + 1):  # each knot
            key = round(ks.Value(i), 12)  # key
            mult[key] = max(mult.get(key, 0), ms.Value(i))  # keep the larger
    keys = sorted(mult)  # increasing
    ka, ma = Array1_double(1, len(keys)), Array1_int(1, len(keys))  # arrays
    for i, kv in enumerate(keys, start=1):  # fill
        ka.SetValue(i, kv)  # knot
        ma.SetValue(i, mult[kv])  # multiplicity
    for c in (c1, c2):  # insert what is missing (Add = False: raise multiplicities to the targets)
        c.InsertKnots(ka, ma, 1e-10, False)  # same curve, more poles


def _greville(c) -> list[float]:  # Greville abscissae: the parameter at which each pole of a curve has most influence; a linear function of the parameter has exactly these values as its pole coefficients
    seq, p = c.KnotSequence(), c.Degree()  # knot sequence
    lo = seq.Lower()  # first index
    return [sum(seq.Value(lo + j + m) for m in range(1, p + 1)) / p if p else seq.Value(lo + j) for j in range(c.NbPoles())]  # abscissae


def bilinear_coons_surface(bottom, right, top, left):  # classic bilinearly blended Coons patch S(u,v) = (1-v) bottom(u) + v top(u) + (1-u) left(v) + u right(v) - bilinear corner term, as an exact B-spline surface. All four curves run with the parameter (bottom and top along u from v = 0 to 1, left and right along v) and have the parameter range 0..1 after this call
    from OCP.collections import Array2_gp_Pnt  # poles
    from OCP.Geom import Geom_BSplineSurface  # surface
    from OCP.gp import gp_Pnt  # point
    cu = [_unit_curve(bottom), _unit_curve(top)]  # u curves
    cv = [_unit_curve(left), _unit_curve(right)]  # v curves
    _make_compatible(cu[0], cu[1])  # same knots in u
    _make_compatible(cv[0], cv[1])  # same knots in v
    nu, nv = cu[0].NbPoles(), cv[0].NbPoles()  # pole counts
    h, g = _greville(cu[0]), _greville(cv[0])  # linear functions in u and v as pole coefficients
    pb = [cu[0].Pole(i + 1) for i in range(nu)]  # bottom poles
    pt = [cu[1].Pole(i + 1) for i in range(nu)]  # top poles
    pl = [cv[0].Pole(j + 1) for j in range(nv)]  # left poles
    pr = [cv[1].Pole(j + 1) for j in range(nv)]  # right poles
    c00, c10, c01, c11 = pb[0], pb[-1], pt[0], pt[-1]  # corners from the u curves
    for corner, other in ((c00, pl[0]), (c10, pr[0]), (c01, pl[-1]), (c11, pr[-1])):  # the v curves must meet them
        if corner.Distance(other) > 1e-4:  # gap
            raise FeatureError(f"The four boundary curves do not meet at a corner (gap {corner.Distance(other):.3g} mm)")  # clear error
    poles = Array2_gp_Pnt(1, nu, 1, nv)  # surface poles
    for i in range(nu):  # each column
        for j in range(nv):  # each row
            xyz = []  # coordinates
            for k in range(3):  # x, y, z
                co = lambda q: (q.X(), q.Y(), q.Z())[k]  # coordinate
                a = (1 - g[j]) * co(pb[i]) + g[j] * co(pt[i])  # ruled between bottom and top
                b = (1 - h[i]) * co(pl[j]) + h[i] * co(pr[j])  # ruled between left and right
                tt = (1 - h[i]) * (1 - g[j]) * co(c00) + h[i] * (1 - g[j]) * co(c10) + h[i] * g[j] * co(c11) + (1 - h[i]) * g[j] * co(c01)  # bilinear through the corners
                xyz.append(a + b - tt)  # Coons
            poles.SetValue(i + 1, j + 1, gp_Pnt(*xyz))  # pole
    return Geom_BSplineSurface(poles, cu[0].Knots(), cv[0].Knots(), cu[0].Multiplicities(), cv[0].Multiplicities(), cu[0].Degree(), cv[0].Degree())  # surface


def offset_surface(shape, distance: float, tol: float = 1e-4):  # parallel copy of a surface body at a distance along its normals (negative = against them)
    from OCP.BRepOffset import BRepOffset_Skin  # mode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape  # offsetting
    from OCP.GeomAbs import GeomAbs_Arc  # corner join
    if abs(distance) < EPS:  # nothing to do
        raise FeatureError("The offset distance must not be zero")  # clear error
    mk = BRepOffsetAPI_MakeOffsetShape()  # builder
    mk.PerformByJoin(shape, distance, tol, BRepOffset_Skin, False, False, GeomAbs_Arc)  # offset
    if not mk.IsDone():  # failed
        raise FeatureError(f"The surface cannot be offset by {distance:g} mm (too large for its curvature?)")  # clear error
    return _check(mk.Shape(), "Offset surface")  # result


# ---- knit ------------------------------------------------------------------------------------
def _max_tolerance(shape) -> float:  # largest tolerance on edges and vertices
    from OCP.ShapeAnalysis import ShapeAnalysis_ShapeTolerance  # tolerance tool
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_VERTEX  # types
    t = ShapeAnalysis_ShapeTolerance()  # tool
    return max(t.Tolerance(shape, 1, TopAbs_EDGE), t.Tolerance(shape, 1, TopAbs_VERTEX))  # worst case


def _free_edges(shape) -> list:  # edges that belong to one face only
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE  # types
    from OCP.TopExp import TopExp  # topology tools
    try:  # OCP 7.x
        from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape as Map  # map
    except ImportError:  # OCP 8.x
        from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as Map  # map
    m = Map()  # map
    _s(TopExp, "MapShapesAndAncestors")(shape, TopAbs_EDGE, TopAbs_FACE, m)  # edge -> faces
    out = []  # result
    for i in range(1, m.Extent() + 1):  # each edge
        if m.FindFromIndex(i).Size() == 1:  # one face only
            out.append(_cast("Edge", m.FindKey(i)))  # free
    return out  # edges


def _edge_length(edge) -> float:  # mm
    from OCP.BRepGProp import BRepGProp  # property tools
    from OCP.GProp import GProp_GProps  # container
    p = GProp_GProps()  # container
    _s(BRepGProp, "LinearProperties")(edge, p)  # length
    return p.Mass()  # mm


def knit(shapes: list, tolerance: float = 0.01, make_solid: bool = False) -> tuple[object, KnitReport]:  # sew surface bodies into one shell; optionally make a solid when it is closed
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing  # builders
    from OCP.BRepLib import BRepLib  # orientation
    from OCP.TopAbs import TopAbs_SHELL  # type
    from OCP.TopoDS import TopoDS  # casts
    if tolerance <= 0:  # nonsense
        raise FeatureError("The sewing tolerance must be greater than zero")  # clear error
    sew = BRepBuilderAPI_Sewing(tolerance)  # sewing
    for s in shapes:  # each body
        sew.Add(s)  # add
    sew.Perform()  # run
    result = sew.SewedShape()  # shell, compound or face
    if result is None or result.IsNull():  # failed
        raise FeatureError("Knit produced nothing (the surfaces do not touch within the sewing tolerance)")  # clear error
    free = _free_edges(result)  # open edges
    shells = _unique(result, TopAbs_SHELL, "Shell")  # shells
    closed = not free and len(shells) == 1  # one closed shell
    solid = False  # not yet
    if make_solid:  # asked for a solid
        if not closed:  # cannot
            raise FeatureError(f"Knit to solid needs a closed shell, but {len(free)} edge(s) are still open (increase the sewing tolerance, or fill the holes)")  # clear error
        sol = BRepBuilderAPI_MakeSolid(shells[0]).Solid()  # solid
        _s(BRepLib, "OrientClosedSolid")(sol)  # outward normals
        if volume(sol) <= EPS:  # inside out or flat
            raise FeatureError("Knit to solid failed: the closed shell has no volume")  # clear error
        result, solid = sol, True  # keep
    rep = KnitReport(len(free), int(sew.NbMultipleEdges()), _max_tolerance(result), tolerance, closed, solid, [_edge_length(e) for e in free], len(_faces(result)))  # report
    return result, rep  # shape and report


# ---- trim, extend, fill, delete ------------------------------------------------------------
def trim_by_plane(shape, origin: tuple, normal: tuple, keep: str = "positive"):  # keep the part of a surface on the +normal side ('positive') or the other ('negative') of a plane
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # boolean
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # face
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeHalfSpace  # half space
    from OCP.gp import gp_Dir, gp_Pln, gp_Pnt  # geometry
    n = gp_Dir(*normal)  # plane normal
    big = 4 * max(bbox(shape)[3] - bbox(shape)[0], bbox(shape)[4] - bbox(shape)[1], bbox(shape)[5] - bbox(shape)[2], 1.0) + 10 * (abs(origin[0]) + abs(origin[1]) + abs(origin[2])) + 100  # larger than everything
    face = BRepBuilderAPI_MakeFace(gp_Pln(gp_Pnt(*origin), n), -big, big, -big, big).Face()  # plane patch
    sign = 1.0 if keep == "positive" else -1.0  # side
    ref = gp_Pnt(origin[0] + sign * normal[0], origin[1] + sign * normal[1], origin[2] + sign * normal[2])  # a point on the kept side
    half = BRepPrimAPI_MakeHalfSpace(face, ref).Solid()  # the kept side as a solid
    op = BRepAlgoAPI_Common(shape, half)  # intersect
    out = op.Shape()  # result
    if not _faces(out):  # nothing left
        raise FeatureError("Trim left nothing: the plane is beyond the surface on the side you keep")  # clear error
    return out  # trimmed


def _side_of(face, tool_face) -> float:  # signed distance of a face's centre from a tool face (along the tool's normal)
    from OCP.BRep import BRep_Tool  # surface
    from OCP.BRepGProp import BRepGProp  # centre
    from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf  # projection
    from OCP.GeomLProp import GeomLProp_SLProps  # normal
    from OCP.GProp import GProp_GProps  # container
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(face, props)  # centre
    c = props.CentreOfMass()  # point
    surf = _s(BRep_Tool, "Surface")(tool_face)  # tool surface
    proj = GeomAPI_ProjectPointOnSurf(c, surf)  # nearest point on it
    if proj.NbPoints() == 0:  # no projection
        return 0.0  # unknown
    u, v = proj.LowerDistanceParameters()  # parameters
    sl = GeomLProp_SLProps(surf, u, v, 1, 1e-9)  # local properties
    nrm = sl.Normal()  # normal
    if tool_face.Orientation() == TopAbs_REVERSED:  # flip
        nrm.Reverse()  # reversed face
    p = proj.NearestPoint()  # nearest point
    return (c.X() - p.X()) * nrm.X() + (c.Y() - p.Y()) * nrm.Y() + (c.Z() - p.Z()) * nrm.Z()  # signed distance


def trim_by_surface(shape, tool, keep: str = "positive"):  # cut a surface body with another one and keep the pieces on the tool's +normal side ('positive'), the other side ('negative'), or the 'largest' / 'smallest' piece
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Splitter  # splitting
    tool_faces = _faces(tool)  # the cutter
    if not tool_faces:  # empty
        raise FeatureError("The trimming surface has no faces")  # clear error
    sp = BRepAlgoAPI_Splitter()  # splitter
    sp.SetArguments(_shape_list([shape]))  # what is cut
    sp.SetTools(_shape_list([tool]))  # what cuts
    sp.Build()  # run
    pieces = _faces(sp.Shape())  # pieces
    if len(pieces) < 2:  # nothing cut
        raise FeatureError("The two surfaces do not cross, so nothing is trimmed")  # clear error
    if keep in ("largest", "smallest"):  # by size
        areas = [area(f) for f in pieces]  # sizes
        pick = areas.index(max(areas) if keep == "largest" else min(areas))  # index
        kept = [pieces[pick]]  # one piece
    else:  # by side
        want = 1.0 if keep == "positive" else -1.0  # sign
        kept = [f for f in pieces if want * _side_of(f, tool_faces[0]) > 1e-7]  # the pieces on that side
    if not kept:  # none on that side
        raise FeatureError("No piece of the surface lies on the side you keep")  # clear error
    return knit(kept, 1e-4)[0] if len(kept) > 1 else kept[0]  # one body


def _extend_trimmed(face, base, length: float, side: str):  # extend a trimmed face by `length` mm on the given sides: the kernel extends the underlying surface and rebuilds the boundary (trimmed edges move outwards, the face keeps its trim shape elsewhere)
    from OCP.BRepLib import BRepLib  # face extension
    from OCP.BRepTools import BRepTools  # parameter range
    from OCP.GeomLProp import GeomLProp_SLProps  # derivatives
    from OCP.TopoDS import TopoDS_Face  # result type
    u0, u1, v0, v1 = _s(BRepTools, "UVBounds")(face)  # range of the face
    sl = GeomLProp_SLProps(base, 0.5 * (u0 + u1), 0.5 * (v0 + v1), 1, 1e-9)  # properties at the middle
    step = {"u": length / max(sl.D1U().Magnitude(), 1e-12), "v": length / max(sl.D1V().Magnitude(), 1e-12)}  # parameter step for `length` mm along each direction
    cur = face  # grows side by side
    for key in (("u0", "u1", "v0", "v1") if side == "all" else (side,)):  # each side
        out = TopoDS_Face()  # result
        flags = (key == "u0", key == "u1", key == "v0", key == "v1")  # which side
        try:  # the kernel may refuse
            _s(BRepLib, "ExtendFace")(cur, step[key[0]], *flags, out)  # extend
        except Exception as exc:  # refused
            raise FeatureError(f"The trimmed surface cannot be extended on side {key} ({exc})") from None  # clear error
        if out.IsNull() or area(out) <= area(cur) * (1 + 1e-9):  # nothing grew
            raise FeatureError(f"The kernel did not extend this trimmed surface on side {key}")  # clear error
        cur = out  # next side
    return cur  # extended face


def extend_surface(shape, length: float, side: str = "all"):  # lengthen a single untrimmed rectangular patch past its edges; side is u0, u1, v0, v1 or all
    from OCP.BRep import BRep_Tool  # surface
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # face
    from OCP.BRepTools import BRepTools  # parameter range
    from OCP.Geom import Geom_RectangularTrimmedSurface  # trimming
    from OCP.GeomConvert import GeomConvert  # conversion
    from OCP.GeomLib import GeomLib  # extension
    faces = _faces(shape)  # patches
    if len(faces) != 1:  # one only
        raise FeatureError("Extend works on a single surface patch (it has %d faces)" % len(faces))  # clear error
    if length <= 0:  # nonsense
        raise FeatureError("The extension length must be greater than zero")  # clear error
    face = faces[0]  # patch
    if length <= 0:  # nonsense
        raise FeatureError("The extension length must be greater than zero")  # clear error
    if side != "all" and side not in ("u0", "u1", "v0", "v1"):  # unknown
        raise FeatureError("Side must be all, u0, u1, v0 or v1")  # clear error
    u0, u1, v0, v1 = _s(BRepTools, "UVBounds")(face)  # parameter range
    base = _s(BRep_Tool, "Surface")(face)  # the surface as placed in space
    if abs(area(BRepBuilderAPI_MakeFace(Geom_RectangularTrimmedSurface(base, u0, u1, v0, v1), 1e-6).Face()) - area(face)) > 1e-3 * max(area(face), 1.0):  # the face is trimmed inside its patch
        return _extend_trimmed(face, base, length, side)  # trimmed face: extend the underlying surface and re-trim
    if base.DynamicType().Name() in ("Geom_BSplineSurface", "Geom_BezierSurface", "Geom_RectangularTrimmedSurface"):  # free-form: no natural continuation, ask the kernel
        bs = _s(GeomConvert, "SurfaceToBSplineSurface")(Geom_RectangularTrimmedSurface(base, u0, u1, v0, v1))  # as B-spline
        for key in (("u0", "u1", "v0", "v1") if side == "all" else (side,)):  # each side
            try:  # extends the B-spline
                _s(GeomLib, "ExtendSurfByLength")(bs, length, 1, key[0] == "u", key[1] == "1")  # extend
            except Exception as exc:  # kernel refused
                raise FeatureError(f"The surface cannot be extended by {length:g} mm ({exc})") from None  # clear error
        out = BRepBuilderAPI_MakeFace(bs, 1e-6).Face()  # patch
        if area(out) <= area(face) * (1 + 1e-6):  # nothing grew
            raise FeatureError("The kernel did not extend this free-form surface (the extension is not supported for it)")  # clear error
        return out  # extended
    # planes, cylinders, cones, spheres, tori, extrusions and revolutions continue naturally: widen the parameter range by `length` mm measured on the surface
    from OCP.GeomLProp import GeomLProp_SLProps  # derivatives
    sl = GeomLProp_SLProps(base, 0.5 * (u0 + u1), 0.5 * (v0 + v1), 1, 1e-9)  # properties at the middle
    du = length / max(sl.D1U().Magnitude(), 1e-12)  # parameter step for `length` mm along u
    dv = length / max(sl.D1V().Magnitude(), 1e-12)  # along v
    if side in ("all", "u0"):  # start of u
        u0 -= du  # move
    if side in ("all", "u1"):  # end of u
        u1 += du  # move
    if side in ("all", "v0"):  # start of v
        v0 -= dv  # move
    if side in ("all", "v1"):  # end of v
        v1 += dv  # move
    return BRepBuilderAPI_MakeFace(base, u0, u1, v0, v1, 1e-6).Face()  # widened patch


def free_wires(shape) -> list:  # closed wires made of the free edges of a surface body (its holes and outer boundary)
    from OCP.ShapeAnalysis import ShapeAnalysis_FreeBounds  # free boundaries
    from OCP.TopAbs import TopAbs_WIRE  # type
    fb = ShapeAnalysis_FreeBounds(shape, False, True)  # free edges chained into wires (the sewing variant of the constructor finds nothing on faces that are already one piece)
    closed = fb.GetClosedWires()  # compound of wires
    return _unique(closed, TopAbs_WIRE, "Wire") if closed is not None and not closed.IsNull() else []  # wires


def _fill_wire(wire, style: str = "auto", continuity: str = "G0", neighbours: list | None = None):  # a face closing a wire: flat when the wire is planar (G0 only: a flat face cannot be tangent to curved neighbours), else a fitted patch
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # face
    if style in ("auto", "planar") and not (continuity == "G1" and style == "auto"):  # try flat first
        mk = BRepBuilderAPI_MakeFace(wire, True)  # only a plane
        if mk.IsDone():  # planar wire
            return mk.Face()  # flat face
        if style == "planar":  # insisted
            raise FeatureError("The hole is not flat, so it cannot be filled with a planar face")  # clear error
    return boundary_surface([wire], "fill", continuity, neighbours)  # curved fit


def fill_holes(shape, style: str = "auto", tolerance: float = 0.01, continuity: str = "G0"):  # close every hole (free boundary loop) of a surface body and knit the patches in; with continuity G1 each patch is tangent to the faces of the body along the hole
    wires = free_wires(shape)  # holes
    if not wires:  # none
        raise FeatureError("The surface has no closed hole to fill")  # clear error
    patches = [_fill_wire(w, style, continuity, _faces(shape)) for w in wires]  # one per hole
    return knit([shape] + patches, tolerance)[0]  # joined


def picked_faces_of(descs, body_name: str) -> list[dict]:  # the stored click descriptors that belong to one body (descriptors without a body name belong to the solid)
    return [d for d in (descs or []) if d.get("body", SOLID) == body_name]  # those


def faces_from_picks(state: SurfaceState, solid, descs, source: str, what: str):  # the clicked faces (stored descriptors with their body) as one trimming tool, matched again in the rebuilt bodies
    from .picking import Topology  # numbering and matching
    if not descs:  # nothing clicked
        raise FeatureError(f"{what}: no faces are picked. Click the faces to trim with in the 3D view first")  # clear error
    faces = []  # tool faces
    for d in descs:  # each click
        body_name = d.get("body", SOLID)  # which body it was on
        if body_name == source:  # a body cannot trim itself
            raise FeatureError(f"{what}: a picked face belongs to the body being trimmed ('{source}'); pick faces of another body")  # clear error
        topo = Topology(_source(state, solid, body_name, what))  # that body now
        faces.append(topo.face_shapes[topo.resolve(d)])  # the face
    return _compound(faces)  # one tool


def pick_faces(shape, spec: str, picked=None, body_name: str = SOLID) -> list[int]:  # 0-based face indices from clicked faces ('picked'), a rule ('top', 'bottom', 'largest', 'smallest') or a list of 1-based numbers like '1,3'
    from .picking import Topology  # numbering
    topo = Topology(shape)  # faces in order
    n = len(topo.faces)  # count
    spec = str(spec).strip().lower()  # clean
    if spec == "picked":  # faces clicked in the 3D view, matched again by position, type and size
        mine = picked_faces_of(picked, body_name)  # clicks on this body
        if not mine:  # none
            raise FeatureError(f"No clicked faces belong to '{body_name}'. Click faces of that body in the 3D view first")  # clear error
        return topo.resolve_all(mine, "face")  # indices
    if spec in ("top", "bottom"):  # by height
        z = [f.centre[2] for f in topo.faces]  # heights
        return [z.index(max(z) if spec == "top" else min(z))]  # one
    if spec in ("largest", "smallest"):  # by area
        a = [f.area for f in topo.faces]  # areas
        return [a.index(max(a) if spec == "largest" else min(a))]  # one
    try:  # numbers
        idx = [int(t) - 1 for t in spec.replace(";", ",").split(",") if t.strip()]  # indices
    except ValueError:  # junk
        raise FeatureError("Faces must be numbers like '1,3' or one of top, bottom, largest, smallest") from None  # clear error
    if not idx or any(not 0 <= i < n for i in idx):  # out of range
        raise FeatureError(f"Face numbers must be between 1 and {n}")  # clear error
    return idx  # indices


def delete_faces(shape, idx: list[int], fill: bool = False, tolerance: float = 0.01, continuity: str = "G0"):  # remove faces from a body; with fill the hole is closed again with a flat or fitted patch (a solid comes back as a solid)
    from OCP.TopAbs import TopAbs_SOLID  # type
    from .picking import Topology  # numbering
    topo = Topology(shape)  # faces in order
    keep = [f for i, f in enumerate(topo.face_shapes) if i not in set(idx)]  # remaining faces
    if not keep:  # nothing left
        raise FeatureError("Deleting those faces leaves nothing")  # clear error
    was_solid = bool(_unique(shape, TopAbs_SOLID, "Solid"))  # input was a solid
    body = knit(keep, tolerance)[0]  # joined remainder
    if fill:  # close the holes
        body = fill_holes(body, "auto", tolerance, continuity)  # patch them
        if was_solid:  # back to a solid when closed
            try:  # may stay open
                body = knit([body], tolerance, make_solid=True)[0]  # solid
            except FeatureError:  # keep as a surface
                pass  # open shell
    return body  # result


# ---- thicken ---------------------------------------------------------------------------------
def thicken(shape, thickness: float, side: str = "outward", tol: float = 1e-4):  # solid made by giving a surface body thickness. outward = along its normals, inward = against them, symmetric = half each way
    from OCP.BRepOffset import BRepOffset_MakeOffset, BRepOffset_Skin  # offsetting
    from OCP.GeomAbs import GeomAbs_Arc  # join
    if thickness <= 0:  # nonsense
        raise FeatureError("Thickness must be greater than zero")  # clear error
    if side not in ("outward", "inward", "symmetric"):  # unknown
        raise FeatureError("Side must be outward, inward or symmetric")  # clear error
    base, off = shape, thickness if side == "outward" else -thickness  # start surface and offset
    if side == "symmetric":  # move half way back first
        base, off = offset_surface(shape, -thickness / 2, tol), thickness  # shifted copy
    mk = BRepOffset_MakeOffset()  # builder
    mk.Initialize(base, off, tol, BRepOffset_Skin, True, False, GeomAbs_Arc, True)  # thickening mode
    mk.MakeOffsetShape()  # run
    if not mk.IsDone():  # failed
        raise FeatureError(f"Thicken by {thickness:g} mm does not fit (too thick for the curvature, or the surface has sharp folds)")  # clear error
    out = mk.Shape()  # solid
    from OCP.BRepLib import BRepLib  # orientation
    from OCP.TopAbs import TopAbs_SOLID  # type
    solids = _unique(out, TopAbs_SOLID, "Solid")  # solids
    if not solids:  # not closed
        raise FeatureError("Thicken did not give a closed solid")  # clear error
    for s in solids:  # outward normals
        _s(BRepLib, "OrientClosedSolid")(s)  # fix
    return solids[0] if len(solids) == 1 else _compound(solids)  # solid


# ---- feature dispatch ----------------------------------------------------------------------------
def _source(state: SurfaceState, solid, name: str, what: str):  # the body a feature works on
    if name == SOLID:  # the part's solid
        if solid is None:  # none yet
            raise FeatureError(f"{what}: the part has no solid body")  # clear error
        return solid  # solid
    if name not in state.bodies:  # unknown
        raise FeatureError(f"{what}: surface '{name}' not found (it must come earlier in the history and not be suppressed)")  # clear error
    return state.bodies[name]  # body


def _z(p: dict, key: str = "z0") -> float:  # a height
    return float(p.get(key, 0.0))  # mm


def apply(ft, shape, tools: dict):  # apply one surface feature; returns the part's solid (surface bodies are kept in the build's state)
    p, kind = ft.p, ft.kind  # shorthand
    if "__surf__" not in tools:  # first surface feature of this build
        REPORTS.clear()  # forget the last build
        tools["__surf__"] = ("surf", SurfaceState())  # state
    state: SurfaceState = tools["__surf__"][1]  # surface bodies so far
    name = ft.name  # body name
    body = None  # new surface body
    if kind in ("surf_extrude", "surf_revolve", "surf_sweep", "surf_loft", "surf_ruled", "surf_planar", "surf_boundary"):  # from sketches
        sk = _sketch_of(p)  # first sketch
        z0 = _z(p)  # height
        if kind == "surf_planar":  # flat faces
            body = _place(planar_surface(sk, z0), sk)  # on the sketch plane
        elif kind == "surf_extrude":  # tube or wall
            depth = float(p["depth"])  # distance
            if depth <= 0:  # nonsense
                raise FeatureError("Extrude depth must be greater than zero")  # clear error
            body = _place(extrude_surface(sketch_wires(sk, z0), (0, 0, depth)), sk)  # surface
        elif kind == "surf_revolve":  # turned
            angle = float(p.get("angle", 360.0))  # sweep
            if not 0 < angle <= 360:  # sensible
                raise FeatureError("Revolve angle must be between 0 and 360 degrees")  # clear error
            axis = {"x": (1, 0, 0), "y": (0, 1, 0)}[p.get("axis", "y")]  # direction
            body = _place(revolve_surface(sketch_wires(sk, z0), (0, 0, z0), axis, angle), sk)  # surface
        elif kind in ("surf_loft", "surf_ruled"):  # through two profiles
            height = float(p["height"])  # distance
            if height <= 0:  # nonsense
                raise FeatureError("Loft height must be greater than zero")  # clear error
            skb = Sketch.from_dict(p["sketch_b"])  # second profile
            wires = [_first_wire(sk, z0, "First profile"), _first_wire(skb, z0 + height, "Second profile")]  # profiles
            body = _place(loft_surface(wires, kind == "surf_ruled" or p.get("style") in ("ruled", "straight")), sk)  # surface
        elif kind == "surf_sweep":  # along a path
            from .features import _open_chain  # path lines
            from OCP.BRepBuilderAPI import BRepBuilderAPI_MakePolygon, BRepBuilderAPI_Transform  # builders
            from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf  # geometry
            pts = _open_chain(Sketch.from_dict(p["sketch_b"]))  # path points
            mp = BRepBuilderAPI_MakePolygon()  # path
            for x, y in pts:  # each
                mp.Add(gp_Pnt(x, y, z0))  # add
            (x0, y0), (x1, y1) = pts[0], pts[1]  # first segment
            ln = math.hypot(x1 - x0, y1 - y0)  # its length
            tx, ty = (x1 - x0) / ln, (y1 - y0) / ln  # direction
            tr = gp_Trsf()  # profile plane -> world
            tr.SetTransformation(gp_Ax3(gp_Pnt(x0, y0, z0), gp_Dir(tx, ty, 0), gp_Dir(-ty, tx, 0)))  # world -> profile
            tr = tr.Inverted()  # profile -> world
            prof = BRepBuilderAPI_Transform(sketch_wires(sk, 0.0)[0], tr, True).Shape()  # profile at the path start
            body = sweep_surface(prof, mp.Wire())  # surface (the path is in world coordinates already)
        else:  # boundary
            wires = sketch_wires(sk, z0, closed_only=not p.get("sketch_b_name") or p.get("sketch_b_name") == "(none)")  # outline
            if p.get("sketch_b") and p.get("sketch_b_name") not in ("", "(none)", None):  # a second set of boundary curves
                wires += sketch_wires(Sketch.from_dict(p["sketch_b"]), _z(p, "zb"))  # more
            nb_name = p.get("neighbour", "(none)")  # body to be tangent to
            cont = p.get("continuity", "G0")  # G0 or G1
            if cont != "G0" and nb_name not in ("", "(none)", None):  # tangent fill: work in world coordinates, because the neighbour is there
                nb = _faces(_source(state, shape, nb_name, name))  # its faces
                body = boundary_surface([_place(w, sk) for w in wires], p.get("style", "fill"), cont, nb)  # fitted to the neighbour
                REPORTS[name] = {"text": f"{name}: area {area(body):.4g} mm², {LAST_FILL.get('continuity', cont)} fill, {LAST_FILL.get('g1_edges', 0)} edge(s) tangent to '{nb_name}', {LAST_FILL.get('g0_edges', 0)} position only."}  # info
            else:  # position only
                if cont != "G0":  # asked for tangent but named no body
                    raise FeatureError(f"{name}: G1 needs the body to be tangent to (Match tangent to)")  # clear error
                body = _place(boundary_surface(wires, p.get("style", "fill")), sk)  # surface
    elif kind == "surf_offset":  # parallel copy
        body = offset_surface(_source(state, shape, p["source"], name), float(p["distance"]))  # offset
    elif kind == "surf_knit":  # sew bodies together
        names = [n.strip() for n in str(p.get("sources", ALL)).split(",") if n.strip()]  # chosen bodies
        if not names or names == [ALL]:  # all of them
            names = list(state.bodies)  # every body
        if len(names) < 1 or any(n not in state.bodies for n in names):  # unknown
            raise FeatureError(f"{name}: knit needs surface bodies that exist (have {', '.join(state.bodies) or 'none'})")  # clear error
        result, rep = knit([state.bodies[n] for n in names], float(p.get("tolerance", 0.01)), p.get("solid", "no") != "no")  # sew
        REPORTS[name] = {"report": rep, "text": rep.text()}  # keep the gap report
        for n in names:  # consumed
            state.bodies.pop(n)  # gone
        if rep.solid:  # a solid: joins the part
            return result if shape is None else _fuse_solid(shape, result)  # add material
        body = result  # shell
    elif kind == "surf_trim":  # cut with a plane or a surface
        src = _source(state, shape, p["source"], name)  # what to cut
        by = p.get("by", "z plane")  # tool
        if by.endswith("plane"):  # plane x, y, z
            axis = by.split()[0]  # axis
            n = {"x": (1, 0, 0), "y": (0, 1, 0), "z": (0, 0, 1)}[axis]  # normal
            at = float(p.get("at", 0.0))  # position
            body = trim_by_plane(src, tuple(a * at for a in n), n, "positive" if p.get("keep", "above") in ("above", "positive") else "negative")  # trimmed
        elif by == "picked":  # faces clicked in the 3D view are the cutter
            tool = faces_from_picks(state, shape, p.get("picked"), p["source"], name)  # clicked faces as one tool
            body = trim_by_surface(src, tool, {"above": "positive", "below": "negative"}.get(p.get("keep", "above"), p.get("keep", "above")))  # trimmed
        else:  # by another body
            tool = _source(state, shape, p["tool"], name)  # cutter
            body = trim_by_surface(src, tool, {"above": "positive", "below": "negative"}.get(p.get("keep", "above"), p.get("keep", "above")))  # trimmed
    elif kind == "surf_extend":  # longer patch
        body = extend_surface(_source(state, shape, p["source"], name), float(p["length"]), p.get("side", "all"))  # extended
    elif kind == "surf_fill":  # close holes
        body = fill_holes(_source(state, shape, p["source"], name), p.get("style", "auto"), float(p.get("tolerance", 0.01)), p.get("continuity", "G0"))  # filled
    elif kind == "surf_delete":  # remove faces
        src = _source(state, shape, p["source"], name)  # body
        out = delete_faces(src, pick_faces(src, "picked" if p.get("faces_from") == "picked" else p.get("faces", "1"), p.get("picked"), p["source"]), p.get("fill", "yes") == "yes", 0.01, p.get("continuity", "G0"))  # result
        if p["source"] == SOLID:  # the solid itself
            from OCP.TopAbs import TopAbs_SOLID  # type
            if _unique(out, TopAbs_SOLID, "Solid"):  # still a solid
                return out  # replaces the part
            state.bodies[name] = out  # became a surface
            return None  # no solid any more
        state.bodies.pop(p["source"])  # replaced
        body = out  # result
    elif kind == "surf_thicken":  # surface to solid
        src = _source(state, shape, p["source"], name)  # body
        solid = thicken(src, float(p["thickness"]), p.get("side", "outward"))  # solid
        REPORTS[name] = {"text": f"Thicken: {area(src):.4g} mm² surface, {p['thickness']:g} mm, volume {volume(solid):.4g} mm³"}  # info
        if p["source"] != SOLID:  # consume the surface
            state.bodies.pop(p["source"])  # gone
        return solid if shape is None else _fuse_solid(shape, solid)  # add material
    else:  # unknown
        raise FeatureError(f"Unknown surface feature kind '{kind}'")  # clear error
    if kind in ("surf_trim", "surf_extend") and p.get("source") in state.bodies:  # these replace their source (an offset keeps it)
        state.bodies.pop(p["source"])  # replaced
    state.bodies[name] = _check(body, name)  # keep the new body
    REPORTS.setdefault(name, {"text": f"{name}: area {area(body):.4g} mm²"})  # default note
    return shape  # solid unchanged


def _fuse_solid(a, b):  # union of two solids
    from .features import _fuse  # boolean
    return _fuse(a, b)  # fused


def body_names(features: list, upto: int | None = None) -> list[str]:  # names of the surface bodies that exist after the first 'upto' features (None = all), worked out from the feature records alone, without building
    names: list[str] = []  # bodies in creation order
    for ft in (features if upto is None else features[:upto]):  # each earlier feature
        if ft.suppressed or not ft.kind.startswith("surf_"):  # not a surface feature
            continue  # next
        p = ft.p  # parameters
        if ft.kind == "surf_knit":  # joins bodies
            used = [n.strip() for n in str(p.get("sources", ALL)).split(",") if n.strip()]  # chosen
            names = [] if not used or used == [ALL] else [n for n in names if n not in used]  # consumed
            if p.get("solid", "no") == "no":  # a shell comes back
                names.append(ft.name)  # new body
        elif ft.kind == "surf_thicken":  # surface to solid
            if p.get("source") in names:  # consumed
                names.remove(p["source"])  # gone
        else:  # makers and editors
            if ft.kind in ("surf_trim", "surf_extend", "surf_fill", "surf_delete") and p.get("source") in names:  # these replace their source
                names.remove(p["source"])  # replaced
            names.append(ft.name)  # new body
    return names  # names


def label(ft) -> str:  # the key number of a surface feature, for the feature tree
    p = ft.p  # parameters
    return {"surf_extrude": f"{p.get('depth', 0):g} mm", "surf_revolve": f"{p.get('angle', 360):g} deg", "surf_sweep": f"{p.get('sketch_b_name', '')}", "surf_loft": f"{p.get('height', 0):g} mm",
            "surf_ruled": f"{p.get('height', 0):g} mm", "surf_planar": "flat", "surf_boundary": f"{p.get('style', 'fill')}", "surf_offset": f"{p.get('distance', 0):g} mm", "surf_knit": f"tol {p.get('tolerance', 0.01):g} mm",
            "surf_trim": f"{p.get('by', '')}", "surf_extend": f"{p.get('length', 0):g} mm", "surf_fill": f"{p.get('style', 'auto')}", "surf_delete": f"face {p.get('faces', '')}", "surf_thicken": f"{p.get('thickness', 0):g} mm"}.get(ft.kind, "")  # text
