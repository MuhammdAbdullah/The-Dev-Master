"""Fastener library: metric socket head cap screws (ISO 4762), hex nuts (ISO 4032), plain washers (ISO 7089) and hex standoffs, built as exact OpenCASCADE solids from the standard dimension tables. Threads are not modelled (the shank is a plain cylinder at the nominal diameter)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from .features import FeatureError, _cut, _fuse  # shared helpers

LIMITS = "Plain cylinders at the nominal diameter: no threads, no head or nut chamfers, hex socket is a fixed depth of half the head height. Dimensions follow the ISO tables listed here; check the standard for the exact grade you buy."  # honest limits

# size -> (head diameter dk, head height k, socket across-flats s) for ISO 4762
SCREW = {"M2": (3.8, 2.0, 1.5), "M3": (5.5, 3.0, 2.5), "M4": (7.0, 4.0, 3.0), "M5": (8.5, 5.0, 4.0), "M6": (10.0, 6.0, 5.0), "M8": (13.0, 8.0, 6.0), "M10": (16.0, 10.0, 8.0), "M12": (18.0, 12.0, 10.0)}  # mm
# size -> (across flats s, height m) for ISO 4032
NUT = {"M2": (4.0, 1.6), "M3": (5.5, 2.4), "M4": (7.0, 3.2), "M5": (8.0, 4.7), "M6": (10.0, 5.2), "M8": (13.0, 6.8), "M10": (16.0, 8.4), "M12": (18.0, 10.8)}  # mm
# size -> (inner diameter d1, outer diameter d2, thickness h) for ISO 7089
WASHER = {"M2": (2.2, 5.0, 0.3), "M3": (3.2, 7.0, 0.5), "M4": (4.3, 9.0, 0.8), "M5": (5.3, 10.0, 1.0), "M6": (6.4, 12.0, 1.6), "M8": (8.4, 16.0, 1.6), "M10": (10.5, 20.0, 2.0), "M12": (13.0, 24.0, 2.5)}  # mm
# hex standoff across flats follows the nut table
KINDS = ("screw", "nut", "washer", "standoff")  # what the library makes
SIZES = tuple(SCREW)  # M2 to M12


def thread_diameter(size: str) -> float:  # nominal diameter from the name ("M3" -> 3.0)
    if size not in SCREW:  # unknown
        raise FeatureError(f"Size must be one of {', '.join(SIZES)}")  # clear error
    return float(size[1:])  # number


def _cylinder(d: float, z0: float, h: float):  # cylinder on the z axis from z0 up by h
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder  # primitive
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, z0), gp_Dir(0, 0, 1)), d / 2, h).Shape()  # solid


def _hex(across_flats: float, z0: float, h: float):  # hexagonal prism on the z axis, flats at x = +-s/2
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # builders
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrusion
    from OCP.gp import gp_Pnt, gp_Vec  # geometry
    r = across_flats / math.sqrt(3)  # corner radius
    mp = BRepBuilderAPI_MakePolygon()  # outline
    for i in range(6):  # six corners, first corner on the y axis so two flats face x
        a = math.radians(90 + 60 * i)  # angle
        mp.Add(gp_Pnt(r * math.cos(a), r * math.sin(a), z0))  # corner
    mp.Close()  # close it
    return BRepPrimAPI_MakePrism(BRepBuilderAPI_MakeFace(mp.Wire(), True).Face(), gp_Vec(0, 0, h)).Shape()  # prism


def hex_area(across_flats: float) -> float:  # area of a regular hexagon from its across-flats width
    return math.sqrt(3) / 2 * across_flats ** 2  # (sqrt 3 / 2) s^2


def screw(size: str, length: float):  # socket head cap screw: head underside at z = 0, shank down to z = -length
    d = thread_diameter(size)  # nominal diameter
    dk, k, s = SCREW[size]  # head table
    if length <= 0:  # nonsense
        raise FeatureError("Screw length must be greater than zero")  # clear error
    body = _fuse(_cylinder(d, -length, length), _cylinder(dk, 0.0, k))  # shank and head
    return _cut(body, _hex(s, k / 2, k / 2 + 1))  # hex socket, half the head deep, sticking out of the top so the cut is clean


def nut(size: str):  # hex nut: from z = 0 up by its height, hole at the nominal diameter
    d = thread_diameter(size)  # nominal diameter
    s, m = NUT[size]  # table
    return _cut(_hex(s, 0.0, m), _cylinder(d, -1.0, m + 2))  # prism minus the hole


def washer(size: str):  # plain washer: from z = 0 up by its thickness
    thread_diameter(size)  # validates the size
    d1, d2, h = WASHER[size]  # table
    return _cut(_cylinder(d2, 0.0, h), _cylinder(d1, -1.0, h + 2))  # disc minus the hole


def standoff(size: str, length: float):  # hex standoff with a through hole at the nominal diameter: from z = 0 up by its length
    d = thread_diameter(size)  # nominal diameter
    s, _m = NUT[size]  # same width across flats as the nut
    if length <= 0:  # nonsense
        raise FeatureError("Standoff length must be greater than zero")  # clear error
    return _cut(_hex(s, 0.0, length), _cylinder(d, -1.0, length + 2))  # prism minus the hole


def make(kind: str, size: str, length: float = 10.0):  # any fastener by name
    if kind == "screw":  # cap screw
        return screw(size, length)  # solid
    if kind == "nut":  # hex nut
        return nut(size)  # solid
    if kind == "washer":  # washer
        return washer(size)  # solid
    if kind == "standoff":  # hex standoff
        return standoff(size, length)  # solid
    raise FeatureError(f"Fastener kind must be one of {', '.join(KINDS)}")  # clear error


def designation(kind: str, size: str, length: float = 10.0) -> str:  # a name for the BOM and the tree
    return {"screw": f"Socket head cap screw ISO 4762 {size}x{length:g}", "nut": f"Hex nut ISO 4032 {size}", "washer": f"Plain washer ISO 7089 {size}",  # standards
            "standoff": f"Hex standoff {size}x{length:g}"}.get(kind, kind)  # name


def source_key(kind: str, size: str, length: float = 10.0) -> str:  # how an assembly component remembers what it is
    return f"fastener:{kind}:{size}:{length:g}"  # e.g. fastener:screw:M3:10


def from_source_key(key: str):  # shape from a source key
    try:  # parse
        _tag, kind, size, length = key.split(":")  # parts
        return make(kind, size, float(length))  # solid
    except ValueError as exc:  # malformed
        raise FeatureError(f"Not a fastener source: {key}") from exc  # clear error
