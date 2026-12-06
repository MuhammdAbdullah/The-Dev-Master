"""More part-modelling features on top of engines/features.py (OpenCASCADE): hole wizard with ISO tables, real helical threads, variable and face and full-round fillets, two-distance and distance-angle chamfers, a shell that also works on parts with pockets, scale, move/copy, split, combine, dome, thicken, wrap, and revolve about a reference axis. features.py dispatches to this module; nothing here is imported at module load by features.py, so the base engine stays small."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # angles and formulas

from .features import (EPS, FeatureError, _cast, _cut, _edges, _faces, _face_at, _fuse, _place, _s, _shape_list, _sketch_of, _tool_hole, _translate, bbox,
                       picked_indices, select_edges, sketch_faces, volume)  # shared helpers of the base engine
from .sketch import Sketch  # sketches

LIMITS = "Hole tables are the ISO 261 coarse series, ISO 273 clearance (fine, medium, coarse series called close, normal, loose here), ISO 4762 counterbores after DIN 974-1 and ISO 10642 countersinks, M2 to M12 (M2.5 and the M2 counterbore are derived from head size, see the notes in the tables). Tapped holes carry cosmetic thread data; real helical threads are optional, slow to rebuild and cross-checked against a hand formula because the kernel is unreliable on helical sweeps. Shell with pockets uses a wall-around-the-tool method, see shell_apply. Wrap works on cylinders whose axis is world z and samples curved outlines as polygons. Results are engineering estimates of geometry, not manufacturing or standards-compliance checks."  # honest limits

# ---- ISO tables (millimetres) -------------------------------------------------------
SIZES = ("M2", "M2.5", "M3", "M4", "M5", "M6", "M8", "M10", "M12")  # supported nominal sizes
PITCH = {"M2": 0.4, "M2.5": 0.45, "M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1.0, "M8": 1.25, "M10": 1.5, "M12": 1.75}  # ISO 261 coarse pitch
TAP_DRILL = {"M2": 1.6, "M2.5": 2.05, "M3": 2.5, "M4": 3.3, "M5": 4.2, "M6": 5.0, "M8": 6.8, "M10": 8.5, "M12": 10.2}  # tap drill (major minus pitch, rounded to the usual drill sizes)
CLEARANCE = {"M2": (2.2, 2.4, 2.6), "M2.5": (2.7, 2.9, 3.1), "M3": (3.2, 3.4, 3.6), "M4": (4.3, 4.5, 4.8), "M5": (5.3, 5.5, 5.8), "M6": (6.4, 6.6, 7.0), "M8": (8.4, 9.0, 10.0), "M10": (10.5, 11.0, 12.0), "M12": (13.0, 13.5, 14.5)}  # ISO 273: fine, medium, coarse
FITS = ("close", "normal", "loose")  # index into CLEARANCE
CBORE_4762 = {"M2": (4.4, 2.4), "M2.5": (5.4, 3.0), "M3": (6.5, 3.4), "M4": (8.0, 4.4), "M5": (10.0, 5.4), "M6": (11.0, 6.5), "M8": (15.0, 8.6), "M10": (18.0, 10.8), "M12": (20.0, 13.0)}  # counterbore diameter and depth for a socket head cap screw (DIN 974-1; M2 and M2.5 derived as head diameter + 0.6 or 0.9, head height + 0.4 or 0.5)
CSINK_10642 = {"M3": 6.72, "M4": 8.96, "M5": 11.2, "M6": 13.44, "M8": 17.92, "M10": 22.4, "M12": 26.88}  # countersink diameter at the surface = theoretical head diameter 2.24 D of an ISO 10642 screw, 90 degrees included
HOLE_STANDARDS = ("tapped", "clearance", "counterbore_4762", "countersink_10642")  # what the wizard drills


def internal_minor(size: str) -> float:  # basic minor diameter of an internal thread, D1 = D - 1.0825 P (ISO 724)
    return float(size[1:]) - 1.0825 * PITCH[size]  # mm


def external_minor(d: float, pitch: float) -> float:  # basic minor diameter of an external thread, d3 = d - 1.2268 P (ISO 724, rounded root ignored)
    return d - 1.2268 * pitch  # mm


def resolve_hole(p: dict) -> tuple[dict, dict | None]:  # wizard parameters -> (plain hole parameters for the base engine, cosmetic thread record or None)
    std, size = p.get("standard", "clearance"), p.get("size", "M5")  # choices
    if std not in HOLE_STANDARDS:  # unknown
        raise FeatureError(f"Hole standard must be one of {', '.join(HOLE_STANDARDS)}")  # clear error
    if size not in PITCH:  # unknown
        raise FeatureError(f"Hole size must be one of {', '.join(SIZES)}")  # clear error
    fit = p.get("fit", "normal")  # fit class
    if fit not in FITS:  # unknown
        raise FeatureError(f"Hole fit must be one of {', '.join(FITS)}")  # clear error
    depth = float(p.get("depth", 0.0) or 0.0)  # 0 = through
    hole = {k: p[k] for k in ("x", "y", "face", "picked", "top_z", "sketch", "sketch_name") if k in p}  # placement passes through
    hole.setdefault("x", 0.0)  # default position
    hole.setdefault("y", 0.0)  # default position
    cosmetic = None  # thread record
    D, P = float(size[1:]), PITCH[size]  # nominal and pitch
    if std == "tapped":  # drilled at tap drill size
        tdepth = float(p.get("thread_depth", 0.0) or 0.0)  # 0 = whole hole
        drill = TAP_DRILL[size]  # tap drill
        if tdepth > 0:  # blind: threaded part plus two pitches of unthreaded drill point
            depth = tdepth + 2 * P  # hole depth
        elif depth > 0:  # blind with the user's depth: thread over the depth minus the run-out
            tdepth = max(depth - 2 * P, 0.0)  # threaded part
            if tdepth <= 0:  # nothing left
                raise FeatureError(f"A blind tapped {size} hole needs more than {2 * P:g} mm depth (two pitches of drill run-out)")  # clear error
        hole.update({"d": drill, "type": "plain"})  # plain drill
        if depth > 0:  # blind
            hole["depth"] = depth  # drill depth
        cosmetic = {"designation": f"{size}x{P:g}", "standard": "ISO 261 coarse, ISO 724 basic profile", "class": "6H", "major": D, "minor": round(internal_minor(size), 4), "pitch": P, "tap_drill": drill,  # cosmetic thread record
                    "thread_depth": tdepth if tdepth > 0 else None, "drill_depth": depth if depth > 0 else None, "through": depth <= 0, "modelled": False}  # None = through
    else:  # clearance family
        d = CLEARANCE[size][FITS.index(fit)]  # ISO 273 diameter
        hole.update({"d": d, "type": "plain"})  # start plain
        if depth > 0:  # blind
            hole["depth"] = depth  # depth
        if std == "counterbore_4762":  # socket head cap screw
            cd, cdepth = CBORE_4762[size]  # recess
            hole.update({"type": "counterbore", "cbore_d": cd, "cbore_depth": cdepth})  # recess
        elif std == "countersink_10642":  # flat countersunk screw
            if size not in CSINK_10642:  # M2 and M2.5 are not in the standard
                raise FeatureError(f"ISO 10642 countersunk screws start at M3, so no countersink for {size}")  # clear error
            hole.update({"type": "countersink", "csink_d": CSINK_10642[size]})  # cone
    return hole, cosmetic  # both


def _face_trsf(p: dict, shape):  # gp_Trsf from hole coordinates (z = out of the part, hole goes along -z) to world; for the top face this is a lift to the part's top
    from OCP.gp import gp_Ax3, gp_Dir, gp_Pnt, gp_Trsf, gp_Vec  # geometry
    t = gp_Trsf()  # transform
    if isinstance(p.get("sketch"), dict):  # drilled from the plane of a sketch (plane origin, normal out of the part)
        plane = Sketch.from_dict(p["sketch"]).placement()  # frame
        t.SetTransformation(gp_Ax3(gp_Pnt(*plane.origin), gp_Dir(*plane.normal), gp_Dir(*plane.x)))  # world -> plane
        return t.Inverted()  # plane -> world
    if p.get("face") == "picked":  # a clicked flat face
        from .picking import Topology  # numbering
        topo = Topology(shape)  # explore
        info = topo.faces[picked_indices(shape, p.get("picked"), "face")[0]]  # the face
        if info.normal is None:  # curved
            raise FeatureError("A hole can only be placed on a flat face")  # clear error
        n, c = info.normal, info.centre  # outward normal, a point on the plane
        off = n[0] * c[0] + n[1] * c[1] + n[2] * c[2]  # plane offset
        ref = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)  # a direction not parallel to the normal
        d = ref[0] * n[0] + ref[1] * n[1] + ref[2] * n[2]  # component along the normal
        xd = (ref[0] - d * n[0], ref[1] - d * n[1], ref[2] - d * n[2])  # in-plane x
        t.SetTransformation(gp_Ax3(gp_Pnt(n[0] * off, n[1] * off, n[2] * off), gp_Dir(*n), gp_Dir(*xd)))  # world -> face
        return t.Inverted()  # face -> world
    t.SetTranslation(gp_Vec(0, 0, float(p.get("top_z", bbox(shape)[5]))))  # lift to the top of the part
    return t  # local -> world


def _transformed(shape, t):  # copy moved by a transform
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    return BRepBuilderAPI_Transform(shape, t, True).Shape()  # copy


def hole_tool(p: dict, shape):  # cutter of a plain hole (any style), honouring the face or the sketch plane it is drilled from
    return _transformed(_tool_hole(p, 0.0, 0.0 if isinstance(p.get("sketch"), dict) else 1.0), _face_trsf(p, shape))  # built from z = 0 down (flush with a sketch plane, which may lie inside the part), then placed


def wizard_tool(ft_p: dict, shape):  # cutter of a wizard hole; also stores the cosmetic thread record in the feature
    hole, cosmetic = resolve_hole(ft_p)  # plain parameters
    tool = hole_tool(hole, shape)  # drill, counterbore or countersink
    if cosmetic is not None and ft_p.get("thread", "cosmetic") == "modelled":  # real helical thread on top of the tap drill
        td = cosmetic["thread_depth"] or float(ft_p.get("thread_length", 0.0) or 0.0)  # length of thread
        if not td:  # through hole with no length given
            raise FeatureError("A modelled thread in a through hole needs a thread length (set 'Thread depth' to the length to thread)")  # clear error
        thr = thread_tool({"type": "internal", "d": cosmetic["major"], "pitch": cosmetic["pitch"], "length": td, "x": hole["x"], "y": hole["y"], "z0": -td, "hand": "right", "run_out": False})  # groove tool, local frame
        tool = _fuse(tool, _transformed(thr, _face_trsf(hole, shape)))  # cutter = drill + thread grooves
        cosmetic["modelled"] = True  # say so
    ft_p["cosmetic"] = cosmetic  # kept with the feature
    return tool  # cutter


# ---- real helical threads -----------------------------------------------------------
THREAD_TOLERANCE = 0.03  # the cut volume may exceed the hand formula by this much (3 percent) before it is rejected


def thread_profile(kind: str, d: float, pitch: float, overshoot: float = 0.05) -> list[tuple[float, float]]:  # groove cross-section (radius, axial offset) polygon of the cutter, ISO 60 degree thread; counter-clockwise
    slope = math.tan(math.radians(30.0))  # flank 30 degrees from radial
    e = overshoot * pitch  # the cutter reaches this far into the empty side so the boolean does not graze the surface
    if kind == "external":  # groove cut into a shaft of the major diameter
        r_major, r_root = d / 2, external_minor(d, pitch) / 2  # radii
        w_major = 0.875 * pitch  # groove width at the major radius (crest flat P/8)
        w_root = w_major - 2 * (r_major - r_root) * slope  # at the root
        w_out = w_major + 2 * e * slope  # at the overshoot
        return [(r_root, -w_root / 2), (r_major + e, -w_out / 2), (r_major + e, w_out / 2), (r_root, w_root / 2)]  # polygon
    r_minor, r_major = (d - 1.0825 * pitch) / 2, d / 2  # internal thread radii
    w_minor = 0.75 * pitch  # space between the nut's crest flats (P/4) at the minor radius
    w_root = w_minor - 2 * (r_major - r_minor) * slope  # at the root (P/8)
    w_in = w_minor + 2 * e * slope  # at the overshoot into the bore
    return [(r_minor - e, -w_in / 2), (r_major, -w_root / 2), (r_major, w_root / 2), (r_minor - e, w_in / 2)]  # polygon


def thread_volume_inside(kind: str, d: float, pitch: float, turns: float, r_bore: float | None = None) -> float:  # hand formula: groove cross-section inside the stock times the path of its centroid (Pappus) times the turns
    poly = thread_profile(kind, d, pitch)  # cutter polygon
    r_lo, r_hi = (poly[0][0], d / 2) if kind == "external" else (d / 2 - 0.5413 * pitch + 0.0, d / 2)  # stock radii touched by the groove
    if kind == "internal":  # from the minor radius outwards
        r_lo = max((d - 1.0825 * pitch) / 2, r_bore or 0.0)  # D1 / 2, or the radius of the drilled hole when that is larger (a tap drill is a little over D1)
    n, a, m = 400, 0.0, 0.0  # integral steps, area, first moment
    for i in range(n):  # midpoint rule on w(r)
        r = r_lo + (r_hi - r_lo) * (i + 0.5) / n  # radius
        w = _width_at(poly, r)  # groove width there
        a += w * (r_hi - r_lo) / n  # area
        m += w * r * (r_hi - r_lo) / n  # moment
    return a * 2 * math.pi * (m / a) * turns  # Pappus volume of the groove inside the stock


def _width_at(poly, r: float) -> float:  # groove width at radius r (linear between the two parallel sides of the trapezoid)
    pts = sorted(poly, key=lambda q: q[0])  # by radius
    lo, hi = pts[:2], pts[2:]  # the narrow end and the wide end (equal radius pairs)
    r0, r1 = lo[0][0], hi[0][0]  # their radii
    w0, w1 = abs(lo[1][1] - lo[0][1]), abs(hi[1][1] - hi[0][1])  # their widths
    return w0 + (w1 - w0) * (r - r0) / (r1 - r0)  # linear


def thread_tool(p: dict):  # helical groove cutter in local coordinates: axis z through (x, y), starting at z0 and running 'length' upwards (plus one pitch of run-out each side when run_out)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeEdge, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeWire  # builders
    from OCP.BRepLib import BRepLib  # 3D curve from the pcurve
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakePipeShell  # sweep
    from OCP.Geom import Geom_CylindricalSurface  # helix carrier
    from OCP.Geom2d import Geom2d_Line  # helix in surface parameters
    from OCP.GeomAbs import GeomAbs_C1  # continuity
    from OCP.gp import gp_Ax3, gp_Dir, gp_Dir2d, gp_Pnt, gp_Pnt2d  # geometry
    kind = p.get("type", "external")  # external or internal
    if kind not in ("external", "internal"):  # unknown
        raise FeatureError("Thread type must be external or internal")  # clear error
    d, pitch, length = float(p["d"]), float(p["pitch"]), float(p["length"])  # size
    if d <= 0 or pitch <= 0 or length <= 0 or pitch > d / 3:  # nonsense
        raise FeatureError("Thread diameter, pitch and length must be positive and the pitch smaller than a third of the diameter")  # clear error
    x, y, z0 = float(p.get("x", 0.0)), float(p.get("y", 0.0)), float(p.get("z0", 0.0))  # position
    run = pitch if p.get("run_out", True) else 0.0  # extra length at each end
    turns = (length + 2 * run) / pitch  # whole path
    left = p.get("hand", "right") == "left"  # hand
    r_h = d / 2  # helix radius (any radius works, the profile carries the shape)
    surf = Geom_CylindricalSurface(gp_Ax3(gp_Pnt(x, y, 0), gp_Dir(0, 0, 1)), r_h)  # carrier cylinder
    zs = z0 - run  # start height of the groove centre line
    line = Geom2d_Line(gp_Pnt2d(0, zs), gp_Dir2d(-2 * math.pi if left else 2 * math.pi, pitch))  # one turn per pitch
    edge = BRepBuilderAPI_MakeEdge(line, surf, 0.0, turns * math.hypot(2 * math.pi, pitch)).Edge()  # helix edge
    BRepLib.BuildCurves3d_s(edge, 1e-6, GeomAbs_C1, 14, 0)  # 3D curve
    mp = BRepBuilderAPI_MakePolygon()  # profile at the start of the helix, in the plane through the axis
    for r, dz in thread_profile(kind, d, pitch):  # corners
        mp.Add(gp_Pnt(x + r, y, zs + dz))  # point
    mp.Close()  # close it
    sweep = BRepOffsetAPI_MakePipeShell(BRepBuilderAPI_MakeWire(edge).Wire())  # sweep along the helix
    sweep.SetMode(True)  # Frenet frame: the profile keeps its place relative to the helix
    sweep.Add(mp.Wire())  # profile
    sweep.Build()  # run
    if not sweep.IsDone() or not sweep.MakeSolid():  # failed
        raise FeatureError("The thread groove could not be swept (try a larger pitch or a shorter length)")  # clear error
    return sweep.Shape()  # groove solid


_THREAD_CACHE: dict = {}  # last few thread cuts, keyed by input: a rebuild of an unchanged history does not redo the slow boolean


def _rotate_about_axis(shape, x: float, y: float, angle: float):  # tool turned about the thread axis
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt, gp_Trsf  # geometry
    t = gp_Trsf()  # transform
    t.SetRotation(gp_Ax1(gp_Pnt(x, y, 0), gp_Dir(0, 0, 1)), angle)  # turn
    return _transformed(shape, t)  # copy


def _solid_count(shape) -> int:  # number of solids in a shape
    from OCP.TopAbs import TopAbs_SOLID  # type
    from .features import _unique  # walker
    return len(_unique(shape, TopAbs_SOLID, "Solid"))  # count


def _valid(shape) -> bool:  # passes the kernel's own check
    from OCP.BRepCheck import BRepCheck_Analyzer  # checker
    return bool(BRepCheck_Analyzer(shape).IsValid())  # yes or no


def thread_cut(shape, p: dict):  # cut the groove tool from the shape, cross-checked: the kernel's booleans on helical sweeps sometimes return nothing, everything or a part, depending on where the start of the helix falls on the stock's seam
    kind = p.get("type", "external")  # type
    tool = thread_tool(p)  # local groove
    x, y = float(p.get("x", 0.0)), float(p.get("y", 0.0))  # axis position
    turns = (float(p["length"]) + (2 * float(p["pitch"]) if p.get("run_out", True) else 0.0)) / float(p["pitch"])  # path length in turns
    cap = thread_volume_inside(kind, float(p["d"]), float(p["pitch"]), turns) * (1 + THREAD_TOLERANCE)  # largest volume the groove can remove
    v0 = volume(shape)  # before
    found: list[tuple[float, object]] = []  # (removed volume, result) of accepted attempts
    for ang in (0.0, 0.3, 1.0, 2.0, 0.15, 0.55, 1.6, 2.5, 0.9):  # start angles to try
        t = _rotate_about_axis(tool, x, y, ang) if ang else tool  # turned groove
        for fuzzy in (0.0, 1e-5):  # plain, then with a small tolerance
            res = _cut_fuzzy(shape, t, fuzzy)  # boolean
            removed = v0 - volume(res)  # volume taken away
            if 0.002 * cap < removed <= cap and _valid(res) and _solid_count(res) == 1:  # plausible: something removed, not more than the groove can hold, one solid
                found.append((removed, res))  # keep it
                break  # next angle
        for i, (rv, rs) in enumerate(found[:-1]):  # two attempts that agree
            if abs(rv - found[-1][0]) <= 0.005 * max(rv, 1e-9):  # within half a percent
                return found[-1][1]  # confirmed
    if not found:  # nothing plausible
        raise FeatureError(f"No thread could be cut: nothing was removed. Is there a {'shaft' if kind == 'external' else 'hole'} of the right size at x = {x:g}, y = {y:g} over z = {float(p.get('z0', 0)):g} to {float(p.get('z0', 0)) + float(p['length']):g} mm?")  # clear error
    found.sort(key=lambda a: a[0])  # none agreed: take the median attempt and say nothing more than the limits already say
    raise FeatureError("The CAD kernel gave inconsistent results for this thread (the cut volume changed with the start angle). Try a slightly different length or position, or use a cosmetic thread.")  # clear error


def _cut_fuzzy(a, b, fuzzy: float):  # boolean cut with an optional fuzzy tolerance
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # boolean
    op = BRepAlgoAPI_Cut()  # empty operation
    op.SetArguments(_shape_list([a]))  # from
    op.SetTools(_shape_list([b]))  # what to take away
    if fuzzy:  # tolerance
        op.SetFuzzyValue(fuzzy)  # fuzzy
    op.Build()  # run
    return op.Shape()  # result


def thread_apply(ft, shape):  # the 'thread' feature: a real helical thread on a shaft or in a bore, in the sketch plane's frame when a sketch is given
    p = ft.p  # parameters
    pp = dict(p)  # local copy in feature coordinates
    if p.get("size") in PITCH and not p.get("pitch"):  # ISO size picks pitch
        pp["pitch"] = PITCH[p["size"]]  # coarse
    if not pp.get("pitch"):  # none
        raise FeatureError("Give the thread a pitch (or an ISO size)")  # clear error
    if p.get("size") in PITCH and not p.get("d"):  # ISO size picks diameter
        pp["d"] = float(p["size"][1:])  # nominal
    key = (repr(sorted((k, repr(v)) for k, v in pp.items() if k not in ("cosmetic",))), round(volume(shape), 6), tuple(round(v, 6) for v in bbox(shape)))  # same input as last time
    if key in _THREAD_CACHE:  # unchanged rebuild
        return _THREAD_CACHE[key]  # reuse
    if isinstance(p.get("sketch"), dict):  # in a plane's frame: build and cut in local coordinates, so move the shape in, cut, move it back
        t = _face_trsf(p, shape)  # local -> world
        inv = t.Inverted()  # world -> local
        local = _cut_thread_local(_transformed(shape, inv), pp)  # cut in the plane frame
        res = _transformed(local, t)  # back
    else:  # world frame
        res = thread_cut(shape, pp)  # cut
    if len(_THREAD_CACHE) > 6:  # keep it small
        _THREAD_CACHE.pop(next(iter(_THREAD_CACHE)))  # oldest
    _THREAD_CACHE[key] = res  # remember
    return res  # result


def _cut_thread_local(shape, pp):  # thread cut helper for plane-frame parts
    return thread_cut(shape, pp)  # same cut in the local frame


# ---- fillets and chamfers -----------------------------------------------------------
def _face_edges(faces) -> list[list]:  # edges of every face
    return [_edges(f) for f in faces]  # list per face


def _shares(edge, edge_list) -> bool:  # edge is one of these
    return any(edge.IsSame(o) for o in edge_list)  # same topological edge


def fillet_variant(shape, p: dict):  # variable radius, between two faces, or full round
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet  # builder
    variant = p["variant"]  # which
    maker = BRepFilletAPI_MakeFillet(shape)  # builder
    if variant == "variable":  # radius changes linearly from the start to the end of each edge
        r1, r2 = float(p["size"]), float(p.get("size_end", p["size"]))  # radii
        if r1 <= 0 or r2 <= 0:  # nonsense
            raise FeatureError("Fillet radii must be greater than zero")  # clear error
        for e in select_edges(shape, p.get("edges", "vertical"), p.get("picked")):  # chosen edges
            maker.Add(r1, r2, e)  # varying radius
        label = f"variable fillet {r1:g} to {r2:g} mm"  # for the error text
    elif variant == "face":  # edges between picked faces (two faces: their shared edges; one face: its whole boundary)
        r = float(p["size"])  # radius
        if r <= 0:  # nonsense
            raise FeatureError("Fillet radius must be greater than zero")  # clear error
        from .picking import Topology  # numbering
        topo = Topology(shape)  # explore
        picked = [topo.face_shapes[i] for i in picked_indices(shape, p.get("picked"), "face")]  # faces
        edges = _face_boundary_edges(picked, topo.face_shapes)  # edges to round
        if not edges:  # none
            raise FeatureError("The picked faces share no edge (pick two faces that meet, or one face to round its whole outline)")  # clear error
        for e in edges:  # each
            maker.Add(r, e)  # constant radius
        label = f"face fillet {r:g} mm"  # text
    elif variant == "full_round":  # three faces: side, middle, side; the middle face is replaced by a half-round
        from .picking import Topology  # numbering
        topo = Topology(shape)  # explore
        idx = picked_indices(shape, p.get("picked"), "face")  # picked faces
        if len(idx) != 3:  # needs exactly three
            raise FeatureError("A full round fillet needs three picked faces: side face, middle face, side face (select the middle face first, then both sides, or any order)")  # clear error
        infos = [topo.faces[i] for i in idx]  # facts
        pf = [topo.face_shapes[i] for i in idx]  # shapes
        fe = _face_edges(pf)  # their edges
        mid = next((k for k in range(3) if all(any(_shares(e, fe[o]) for e in fe[k]) for o in range(3) if o != k)), None)  # the face that touches both others
        if mid is None:  # no middle
            raise FeatureError("The three faces must be in a row: the middle face has to touch both side faces")  # clear error
        a, b = [k for k in range(3) if k != mid]  # side faces
        if infos[a].normal is None or infos[b].normal is None:  # curved side
            raise FeatureError("A full round fillet needs flat side faces")  # clear error
        na, ca, cb = infos[a].normal, infos[a].centre, infos[b].centre  # plane of side a
        dot = na[0] * infos[b].normal[0] + na[1] * infos[b].normal[1] + na[2] * infos[b].normal[2]  # parallel check
        if dot > -0.999:  # the sides must face away from each other
            raise FeatureError("The two side faces must be parallel (a rib or a plate edge) for a full round fillet")  # clear error
        width = abs(na[0] * (cb[0] - ca[0]) + na[1] * (cb[1] - ca[1]) + na[2] * (cb[2] - ca[2]))  # distance between them
        r = width / 2  # half-round
        edges = [e for e in fe[mid] if _shares(e, fe[a]) or _shares(e, fe[b])]  # the two long edges
        for shrink in (1.0, 0.9995, 0.998):  # the kernel often fails on the exact half-round, where the two fillets touch tangentially; a hair less leaves a flat of at most 0.4 percent of the wall
            m = BRepFilletAPI_MakeFillet(shape)  # fresh builder
            for e in edges:  # each
                m.Add(r * shrink, e)  # radius = half the wall
            m.Build()  # run
            if m.IsDone():  # worked
                return m.Shape()  # result
        label = f"full round fillet ({r:g} mm radius over a {width:g} mm wall)"  # text
    else:  # unknown
        raise FeatureError(f"Unknown fillet variant '{variant}'")  # clear error
    maker.Build()  # run
    if not maker.IsDone():  # failed
        raise FeatureError(f"{label} does not fit these edges (too large for the geometry?)")  # clear error
    return maker.Shape()  # result


def _face_boundary_edges(picked, all_faces) -> list:  # edges shared by two picked faces, or the whole outline of a single face (edges shared with a neighbour face only)
    fe = _face_edges(picked)  # edges of picked faces
    out = []  # result
    if len(picked) == 1:  # all edges of the face
        return list(fe[0])  # outline
    for i in range(len(picked)):  # pairs
        for j in range(i + 1, len(picked)):  # pairs
            out += [e for e in fe[i] if _shares(e, fe[j]) and not _shares(e, out)]  # shared and new
    return out  # edges


def _reference_face(shape, edge, flip: bool):  # the face a two-distance chamfer measures its first distance on: of the two faces at the edge, the one facing most upward (then +y, then +x); flip takes the other
    from .picking import Topology  # facts
    adj = [f for f in _faces(shape) if _shares(edge, _edges(f))]  # faces at the edge
    if not adj:  # lonely edge
        raise FeatureError("A chamfer edge belongs to no face")  # clear error

    def key(f):  # sort key: normal components, curved faces last
        n = Topology._face_info(0, f).normal  # outward normal
        return (n[2], n[1], n[0]) if n is not None else (-2.0, -2.0, -2.0)  # tuple
    adj.sort(key=key, reverse=True)  # most upward first
    if flip and len(adj) > 1:  # other side
        return adj[1]  # second
    return adj[0]  # first


def chamfer_variant(shape, p: dict):  # two distances, or distance and angle, measured on a reference face
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeChamfer  # builder
    variant = p["variant"]  # which
    d1 = float(p["size"])  # first distance (on the reference face)
    if d1 <= 0:  # nonsense
        raise FeatureError("Chamfer distance must be greater than zero")  # clear error
    flip = str(p.get("flip", "no")) in ("yes", "True", "true", "1")  # other face
    maker = BRepFilletAPI_MakeChamfer(shape)  # builder
    for e in select_edges(shape, p.get("edges", "top"), p.get("picked")):  # chosen edges
        face = _reference_face(shape, e, flip)  # where d1 is measured
        if variant == "two_distance":  # d1 on the reference face, d2 on the other
            d2 = float(p["size2"])  # second distance
            if d2 <= 0:  # nonsense
                raise FeatureError("Second chamfer distance must be greater than zero")  # clear error
            maker.Add(d1, d2, e, face)  # asymmetric
        elif variant == "distance_angle":  # distance on the reference face and the angle the bevel makes with it
            ang = float(p["angle"])  # degrees
            if not 0 < ang < 90:  # sensible
                raise FeatureError("Chamfer angle must be between 0 and 90 degrees")  # clear error
            maker.AddDA(d1, math.radians(ang), e, face)  # distance and angle
        else:  # unknown
            raise FeatureError(f"Unknown chamfer variant '{variant}'")  # clear error
    maker.Build()  # run
    if not maker.IsDone():  # failed
        raise FeatureError("the chamfer does not fit these edges (too large for the geometry?)")  # clear error
    return maker.Shape()  # result


# ---- shell that works with pockets and blind holes ----------------------------------
def _open_faces(shape, p: dict) -> list:  # faces left open by the shell
    if p.get("open") == "picked":  # clicked faces
        from .picking import Topology  # numbering
        topo = Topology(shape)  # explore
        return [topo.face_shapes[i] for i in picked_indices(shape, p.get("picked"), "face")]  # picked
    return [_face_at(shape, p.get("open", "top"))]  # highest or lowest flat face


def _thick_solid(shape, faces, t: float):  # the kernel's own hollowing; None when it fails
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeThickSolid  # hollowing
    try:  # the kernel may throw
        maker = BRepOffsetAPI_MakeThickSolid()  # builder
        maker.MakeThickSolidByJoin(shape, _shape_list(faces), -t, 1e-3)  # walls grow inward
        maker.Build()  # run
        if maker.IsDone() and volume(maker.Shape()) > EPS:  # worked
            return maker.Shape()  # result
    except Exception:  # noqa: BLE001  the kernel failed
        return None  # no result
    return None  # no result


def _offset_solid(tool, t: float, join: str):  # the tool grown by t in every direction (arc corners or sharp)
    from OCP.BRepOffset import BRepOffset_Skin  # mode
    from OCP.BRepOffsetAPI import BRepOffsetAPI_MakeOffsetShape  # offset
    from OCP.GeomAbs import GeomAbs_Arc, GeomAbs_Intersection  # joins
    maker = BRepOffsetAPI_MakeOffsetShape()  # builder
    maker.PerformByJoin(tool, t, 1e-4, BRepOffset_Skin, False, False, GeomAbs_Intersection if join == "sharp" else GeomAbs_Arc)  # grow
    maker.Build()  # run
    if not maker.IsDone():  # failed
        raise FeatureError("The wall around a pocket or hole could not be offset")  # clear error
    return maker.Shape()  # grown tool


def _drop_cut_features(history: list) -> list:  # the history without the features that remove material (and patterns of them)
    kept, names = [], set()  # result, names of kept features
    for f in history:  # in order
        if f.suppressed:  # skipped anyway
            continue  # next
        if f.p.get("mode") == "cut" or f.kind in ("hole", "hole_wizard", "thread"):  # removes material
            continue  # drop
        if f.kind in ("linear_pattern", "circular_pattern", "mirror") and f.p.get("source") not in names:  # repeats a dropped feature
            continue  # drop
        kept.append(f)  # keep
        names.add(f.name)  # remember
    return kept  # features of the outer solid


def estimated_wall(shell_shape, open_area: float = 0.0) -> float:  # mean wall thickness estimate from volume and surface area: two skins of area A/2 each, so t ~ 2 V / A_total (rim area ignored when given)
    from OCP.BRepGProp import BRepGProp  # properties
    from OCP.GProp import GProp_GProps  # container
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(shell_shape, props)  # area
    return 2.0 * volume(shell_shape) / max(props.Mass() - open_area, EPS)  # mm


def shell_apply(ft, shape, tools: dict):  # hollow out; when the kernel cannot hollow a part with pockets and blind holes, shell the outer solid and put the pockets back with walls around them
    p = ft.p  # parameters
    t = float(p["thickness"])  # wall
    if t <= 0:  # nonsense
        raise FeatureError("Wall thickness must be greater than zero")  # clear error
    method = p.get("method", "auto")  # auto, direct or pockets
    faces = _open_faces(shape, p)  # open faces
    blind = any(mode == "cut" for mode, _tool in tools.values() if mode in ("cut", "add"))  # something was cut before
    if method in ("auto", "direct"):  # the kernel's own hollowing first
        res = _thick_solid(shape, faces, t)  # try
        if res is not None:  # it produced something: but on parts with pockets the kernel sometimes returns a wrong solid without an error, so the mean wall is checked against the request
            est = estimated_wall(res)  # volume / surface estimate
            if method == "direct" or not blind or 0.75 * t <= est <= 1.25 * t:  # plausible
                ft.p["method_used"] = "direct"  # remember
                ft.p["wall_estimate"] = round(est, 4)  # a number to compare with the requested wall
                return res  # result
        if method == "direct" or not blind:  # nothing else to try
            raise FeatureError(f"shell of {t:g} mm does not fit (walls too thick for the geometry?)")  # clear error
    hist = tools.get("\0hist", ("hist", []))[1]  # features applied so far
    from . import features as base  # build
    try:  # the outer solid: the same history without the cuts
        outer = base.build(_drop_cut_features(hist))  # rebuild
    except FeatureError as exc:  # a later feature depended on a dropped one
        raise FeatureError(f"shell: the outer solid could not be rebuilt without the pockets ({exc})") from None  # clear error
    outer_faces = _open_faces(outer, p)  # the same opening on the outer solid
    hollow = _thick_solid(outer, outer_faces, t)  # hollow outer solid
    if hollow is None:  # fails too
        raise FeatureError(f"shell of {t:g} mm does not fit the outer solid (walls too thick for the geometry?)")  # clear error
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox  # box
    from OCP.gp import gp_Pnt  # point
    x0, y0, z0, x1, y1, z1 = bbox(outer)  # extent of the outer solid
    m = t + 1.0  # margin: tools are clipped to the outer solid grown by this much, so a drill that is 10 metres long does not have to be offset
    clip = BRepPrimAPI_MakeBox(gp_Pnt(x0 - m, y0 - m, z0 - m), gp_Pnt(x1 + m, y1 + m, z1 + m)).Shape()  # clipping box
    cuts = [_as_solid(_common(tool, clip)) for name, (mode, tool) in tools.items() if mode == "cut" and not name.startswith("\0")]  # every pocket, hole and cut tool so far, in order
    joins = ("arc", "sharp") if p.get("join", "auto") == "auto" else (p["join"],)  # corners around pockets: round like the kernel's own shell, else sharp
    for join in joins:  # first that gives one valid solid
        res = hollow  # growing result
        try:  # the kernel can fail on an offset
            for tool in cuts:  # each pocket
                wall = base._cut(_common(_offset_solid(tool, t, join), outer), tool)  # material that must surround it, clipped to the outer solid
                res = _cut(_fuse(res, wall), tool)  # walls added, pocket cut
        except FeatureError:  # offset failed
            continue  # next join
        if _solid_count(res) == 1 and _valid(res):  # good
            ft.p["method_used"], ft.p["join_used"] = "pockets", join  # remember
            ft.p["wall_estimate"] = round(estimated_wall(res), 4)  # a number to compare with the requested wall
            return res  # result
    raise FeatureError("shell: a pocket or hole does not touch the part's walls (its wall would float free) or the kernel could not offset it. Move it, or put the Shell before it.")  # clear error


def _as_solid(shape):  # a boolean returns a compound; offsets need the bare solid
    from OCP.TopAbs import TopAbs_SOLID  # type
    from .features import _unique, _union  # helpers
    solids = _unique(shape, TopAbs_SOLID, "Solid")  # solids in it
    if not solids:  # nothing
        raise FeatureError("A cut tool lies outside the part")  # clear error
    return _union(solids) if len(solids) > 1 else solids[0]  # one solid


def _common(a, b):  # intersection
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Common  # boolean
    return BRepAlgoAPI_Common(a, b).Shape()  # result


# ---- revolve about a reference axis -------------------------------------------------
def revolve_about_axis(p: dict):  # revolve the sketch about a reference axis (world coordinates in p['ref_axis']); the tool is already in world coordinates
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeRevol  # revolution
    from OCP.gp import gp_Ax1, gp_Dir, gp_Pnt  # geometry
    angle = float(p.get("angle", 360.0))  # sweep
    if not 0 < angle <= 360:  # sensible
        raise FeatureError("Revolve angle must be between 0 and 360 degrees")  # clear error
    ax = p["ref_axis"]  # {'origin': [...], 'direction': [...]}
    o, d = tuple(ax["origin"]), tuple(ax["direction"])  # axis
    sk = _sketch_of(p)  # profile
    plane = sk.placement()  # its frame
    from .features import _unique  # walker
    solids = []  # one per outline
    for f in sketch_faces(sk, float(p.get("z0", 0.0))):  # each outline in sketch coordinates
        face = _place(f, sk)  # on its plane in the world
        nrm = _cross(d, plane.normal)  # in-plane direction square to the axis when the axis lies in the plane
        if abs(_dot(d, plane.normal)) < 1e-9 and abs(_dot(_sub(o, plane.origin), plane.normal)) < 1e-6:  # axis in the sketch plane
            from OCP.TopAbs import TopAbs_VERTEX  # type
            from OCP.BRep import BRep_Tool  # point of a vertex
            sides = []  # signed distances of the corners
            for v in _unique(face, TopAbs_VERTEX, "Vertex"):  # corners
                q = BRep_Tool.Pnt_s(v) if hasattr(BRep_Tool, "Pnt_s") else BRep_Tool.Pnt(v)  # point
                sides.append(_dot(_sub((q.X(), q.Y(), q.Z()), o), nrm) / (math.sqrt(_dot(nrm, nrm)) or 1.0))  # side
            if sides and min(sides) < -1e-4 and max(sides) > 1e-4:  # both sides of the axis
                raise FeatureError("The profile crosses the reference axis. Draw it on one side of the axis only.")  # clear error
        solids.append(BRepPrimAPI_MakeRevol(face, gp_Ax1(gp_Pnt(*o), gp_Dir(*d)), math.radians(angle)).Shape())  # revolved
    from .features import _union  # fuse
    return _union(solids)  # tool


def _dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # dot
def _sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # difference
def _cross(a, b): return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # cross product


# ---- dispatcher used by features._apply ---------------------------------------------
NEW_KINDS = ("hole_wizard", "thread", "scale", "move_body", "split", "combine", "dome", "thicken", "wrap")  # feature kinds handled here


def apply(ft, shape, tools: dict):  # one feature of the new kinds
    from . import features_bodies as fb  # body and face tools
    p, kind = ft.p, ft.kind  # shorthand
    if kind == "hole_wizard":  # standards-based hole
        tool = wizard_tool(p, shape)  # cutter (also stores the cosmetic thread data)
        tools[ft.name] = ("cut", tool)  # patterns can repeat it
        return _cut(shape, tool)  # drill
    if kind == "thread":  # helical thread
        return thread_apply(ft, shape)  # cut
    simple = {"scale": fb.scale_apply, "move_body": fb.move_apply, "split": fb.split_apply, "dome": fb.dome_apply, "thicken": fb.thicken_apply, "wrap": fb.wrap_apply}  # one-argument tools
    if kind in simple:  # most of them
        return simple[kind](p, shape)  # result
    if kind == "combine":  # boolean with an earlier tool
        return fb.combine_apply(p, shape, tools)  # result
    raise FeatureError(f"Unknown feature kind '{kind}'")  # clear error
