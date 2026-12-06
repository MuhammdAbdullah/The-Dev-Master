"""Surface modelling on OpenCASCADE (OCP): surface bodies (faces and shells) that live in the feature history next to the solid. Feature kinds start with 'surf_' and are dispatched from features._apply. Tools: extruded, revolved, swept, lofted, ruled, planar and boundary (filling or Coons) surfaces from sketches; offset, knit (sewing, with gap report), trim by plane or surface, extend, fill, delete face (with fill) and thicken to a solid.

Surface bodies are named after the feature that made them. A feature that uses another body (offset, knit, trim, thicken) names it in `source` and, where the result replaces it, removes it from the surface list. When the history is built the surface bodies are returned together with the solid as one compound (see compose / split_bodies)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # angles
from dataclasses import dataclass, field  # records

from .features import EPS, FeatureError, _cast, _faces, _outer_wire, _place, _s, _sketch_of, _unique, bbox, volume  # shared helpers
from .sketch import Sketch  # sketches

LIMITS = ("Exact OpenCASCADE B-rep surfaces. Knit uses the sewing tolerance you give: gaps larger than it stay open and are reported; a knitted solid is checked for closure and a positive volume only. "
          "Boundary surfaces are filled with a G0 (edge-touching) fit, not a guaranteed-smooth patch. Trim and extend work on the surface body, not on neighbours it was knitted to. "
          "Extend works on untrimmed rectangular patches only. Thicken uses the kernel's offset: very thick walls or tight curvature can fail and then report an error.")  # honest limits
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


def boundary_surface(wires: list, style: str = "fill"):  # surface bounded by closed outlines. 'fill' fits a G0 patch to every edge (any number of edges); 'coons' blends four boundary curves with a Coons patch
    if style == "coons":  # four curves
        return _coons(_edges_of(wires))  # patch
    from OCP.BRepFill import BRepFill_Filling  # filling
    from OCP.GeomAbs import GeomAbs_C0  # continuity
    fill = BRepFill_Filling(3, 15, 2, False, 1e-4, 1e-3, 1e-2, 0.1, 8, 9)  # default settings, G0 on the edges
    edges = _edges_of(wires)  # boundary
    if not edges:  # none
        raise FeatureError("The boundary has no edges")  # clear error
    for e in edges:  # each boundary edge
        fill.Add(e, GeomAbs_C0)  # constrain
    fill.Build()  # run
    if not fill.IsDone():  # failed
        raise FeatureError("The boundary cannot be filled (the outline must be closed and the edges must meet)")  # clear error
    return fill.Face()  # face


def _coons(edges: list):  # Coons patch from exactly four edges
    from OCP.BRep import BRep_Tool  # curves
    from OCP.BRepAdaptor import BRepAdaptor_Curve  # parameter range
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # face
    from OCP.Geom import Geom_TrimmedCurve  # trimming
    from OCP.GeomConvert import GeomConvert  # conversion
    from OCP.GeomFill import GeomFill_CoonsStyle  # style
    from OCP.GeomFill import GeomFill_BSplineCurves  # patch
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
    try:  # the kernel accepts the Coons style only for some curve sets
        patch = GeomFill_BSplineCurves(ordered[0], ordered[1], ordered[2], ordered[3], GeomFill_CoonsStyle)  # patch
    except Exception:  # fall back to the curved (bicubic) four-edge blend
        from OCP.GeomFill import GeomFill_CurvedStyle  # style
        patch = GeomFill_BSplineCurves(ordered[0], ordered[1], ordered[2], ordered[3], GeomFill_CurvedStyle)  # patch
    face = BRepBuilderAPI_MakeFace(patch.Surface(), 1e-6).Face()  # face
    return _check(face, "Coons patch")  # face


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
        raise FeatureError("Extend works on untrimmed rectangular patches only; this surface has trimmed edges")  # clear error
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


def _fill_wire(wire, style: str = "auto"):  # a face closing a wire: flat when the wire is planar, else a G0 fit
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace  # face
    if style in ("auto", "planar"):  # try flat first
        mk = BRepBuilderAPI_MakeFace(wire, True)  # only a plane
        if mk.IsDone():  # planar wire
            return mk.Face()  # flat face
        if style == "planar":  # insisted
            raise FeatureError("The hole is not flat, so it cannot be filled with a planar face")  # clear error
    return boundary_surface([wire], "fill")  # curved fit


def fill_holes(shape, style: str = "auto", tolerance: float = 0.01):  # close every hole (free boundary loop) of a surface body and knit the patches in
    wires = free_wires(shape)  # holes
    if not wires:  # none
        raise FeatureError("The surface has no closed hole to fill")  # clear error
    patches = [_fill_wire(w, style) for w in wires]  # one per hole
    return knit([shape] + patches, tolerance)[0]  # joined


def pick_faces(shape, spec: str) -> list[int]:  # 0-based face indices from a rule ('top', 'bottom', 'largest', 'smallest') or a list of 1-based numbers like '1,3'
    from .picking import Topology  # numbering
    topo = Topology(shape)  # faces in order
    n = len(topo.faces)  # count
    spec = str(spec).strip().lower()  # clean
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


def delete_faces(shape, idx: list[int], fill: bool = False, tolerance: float = 0.01):  # remove faces from a body; with fill the hole is closed again with a flat or fitted patch (a solid comes back as a solid)
    from OCP.TopAbs import TopAbs_SOLID  # type
    from .picking import Topology  # numbering
    topo = Topology(shape)  # faces in order
    keep = [f for i, f in enumerate(topo.face_shapes) if i not in set(idx)]  # remaining faces
    if not keep:  # nothing left
        raise FeatureError("Deleting those faces leaves nothing")  # clear error
    was_solid = bool(_unique(shape, TopAbs_SOLID, "Solid"))  # input was a solid
    body = knit(keep, tolerance)[0]  # joined remainder
    if fill:  # close the holes
        body = fill_holes(body, "auto", tolerance)  # patch them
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
        else:  # by another body
            tool = _source(state, shape, p["tool"], name)  # cutter
            body = trim_by_surface(src, tool, {"above": "positive", "below": "negative"}.get(p.get("keep", "above"), p.get("keep", "above")))  # trimmed
    elif kind == "surf_extend":  # longer patch
        body = extend_surface(_source(state, shape, p["source"], name), float(p["length"]), p.get("side", "all"))  # extended
    elif kind == "surf_fill":  # close holes
        body = fill_holes(_source(state, shape, p["source"], name), p.get("style", "auto"), float(p.get("tolerance", 0.01)))  # filled
    elif kind == "surf_delete":  # remove faces
        src = _source(state, shape, p["source"], name)  # body
        out = delete_faces(src, pick_faces(src, p.get("faces", "1")), p.get("fill", "yes") == "yes")  # result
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
