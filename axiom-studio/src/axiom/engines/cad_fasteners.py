"""Fasteners library: ISO metric screws, nuts, washers and hex standoffs as real OpenCASCADE solids with mate references, plus clearance and tap-drill sizes. Dimensions are nominal values from the ISO standards named below; threads are not modelled (shown plain)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # hexagon corners

from . import cad_geom as g  # placements and OCP helpers

LIMITS = "Nominal ISO dimensions; threads are not modelled (plain shanks); head shapes simplified (no chamfers or under-head radius). Check the supplier's datasheet before ordering."  # honest limits

SIZES = ["M2", "M2.5", "M3", "M4", "M5", "M6", "M8", "M10", "M12"]  # metric sizes in the library
PITCH = {"M2": 0.4, "M2.5": 0.45, "M3": 0.5, "M4": 0.7, "M5": 0.8, "M6": 1.0, "M8": 1.25, "M10": 1.5, "M12": 1.75}  # ISO 261 coarse pitch (mm)
CLEARANCE = {"M2": (2.2, 2.4), "M2.5": (2.7, 2.9), "M3": (3.2, 3.4), "M4": (4.3, 4.5), "M5": (5.3, 5.5), "M6": (6.4, 6.6), "M8": (8.4, 9.0), "M10": (10.5, 11.0), "M12": (13.0, 13.5)}  # ISO 273 clearance holes (fine, medium)
SHCS = {"M2": (3.8, 2.0, 1.5), "M2.5": (4.5, 2.5, 2.0), "M3": (5.5, 3.0, 2.5), "M4": (7.0, 4.0, 3.0), "M5": (8.5, 5.0, 4.0), "M6": (10.0, 6.0, 5.0), "M8": (13.0, 8.0, 6.0), "M10": (16.0, 10.0, 8.0), "M12": (18.0, 12.0, 10.0)}  # ISO 4762 socket head cap screw: head Ø, head height, hex key
HEX_BOLT = {"M3": (5.5, 2.0), "M4": (7.0, 2.8), "M5": (8.0, 3.5), "M6": (10.0, 4.0), "M8": (13.0, 5.3), "M10": (16.0, 6.4), "M12": (18.0, 7.5)}  # ISO 4017 hex head screw: across flats, head height
CSK = {"M3": (6.72, 1.86, 2.0), "M4": (8.96, 2.48, 2.5), "M5": (11.2, 3.1, 3.0), "M6": (13.44, 3.72, 4.0), "M8": (17.92, 4.96, 5.0), "M10": (22.4, 6.2, 6.0)}  # ISO 10642 countersunk: head Ø, head height, hex key
NUT = {"M2": (4.0, 1.6), "M2.5": (5.0, 2.0), "M3": (5.5, 2.4), "M4": (7.0, 3.2), "M5": (8.0, 4.7), "M6": (10.0, 5.2), "M8": (13.0, 6.8), "M10": (16.0, 8.4), "M12": (18.0, 10.8)}  # ISO 4032 hex nut: across flats, height
WASHER = {"M2": (2.2, 5.0, 0.3), "M2.5": (2.7, 6.0, 0.5), "M3": (3.2, 7.0, 0.5), "M4": (4.3, 9.0, 0.8), "M5": (5.3, 10.0, 1.0), "M6": (6.4, 12.0, 1.6), "M8": (8.4, 16.0, 1.6), "M10": (10.5, 20.0, 2.0), "M12": (13.0, 24.0, 2.5)}  # ISO 7089 plain washer: inner Ø, outer Ø, thickness
STANDOFF_AF = {"M2": 4.0, "M2.5": 5.0, "M3": 5.5, "M4": 7.0}  # common hex standoff across-flats (female-female), maker-dependent
LENGTHS = [3, 4, 5, 6, 8, 10, 12, 16, 20, 25, 30, 35, 40, 45, 50, 60, 70, 80]  # preferred screw lengths (ISO 4762 range, size-limited by the maker)

TYPES = {  # library entries shown in the Fasteners pane: type -> (label, standard, sizes)
    "shcs": ("Socket head cap screw", "ISO 4762", list(SHCS)),  # cap screw
    "hex_bolt": ("Hex head screw", "ISO 4017", list(HEX_BOLT)),  # hex screw
    "csk": ("Countersunk screw", "ISO 10642", list(CSK)),  # flat head
    "nut": ("Hex nut", "ISO 4032", list(NUT)),  # nut
    "washer": ("Plain washer", "ISO 7089", list(WASHER)),  # washer
    "standoff": ("Hex standoff F-F", "maker catalogue", list(STANDOFF_AF)),  # PCB spacer
}  # end of library


def nominal(size: str) -> float:  # thread diameter in mm from "M3"
    return float(size.lstrip("M"))  # number after the M


def tap_drill(size: str) -> float:  # tap drill for a coarse thread (diameter minus pitch, the usual rule)
    return round(nominal(size) - PITCH[size], 2)  # mm


def clearance_hole(size: str, fit: str = "medium") -> float:  # ISO 273 clearance hole
    return CLEARANCE[size][0 if fit == "fine" else 1]  # mm


def describe(kind: str, size: str, length: float = 0.0) -> str:  # BOM description, for example "Socket head cap screw ISO 4762 M3 x 8"
    label, std, _ = TYPES[kind]  # library entry
    return f"{label} {std} {size}" + (f" x {length:g}" if length and kind in ("shcs", "hex_bolt", "csk", "standoff") else "")  # with length when it has one


def part_number(kind: str, size: str, length: float = 0.0) -> str:  # stable BOM part number, for example "ISO4762-M3x8"
    std = TYPES[kind][1].replace(" ", "").replace("makercatalogue", "STANDOFF")  # standard without spaces
    return f"{std}-{size}" + (f"x{length:g}" if length and kind in ("shcs", "hex_bolt", "csk", "standoff") else "")  # with length when it has one


def _hex_prism(across_flats: float, z0: float, height: float):  # hexagonal prism along z
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon  # outline and face
    from OCP.BRepPrimAPI import BRepPrimAPI_MakePrism  # extrude
    from OCP.gp import gp_Pnt, gp_Vec  # geometry
    r = across_flats / math.sqrt(3.0)  # corner radius from across-flats
    poly = BRepBuilderAPI_MakePolygon()  # outline
    for i in range(6):  # six corners
        a = math.radians(60 * i)  # corner angle
        poly.Add(gp_Pnt(r * math.cos(a), r * math.sin(a), z0))  # corner
    poly.Close()  # close the hexagon
    face = BRepBuilderAPI_MakeFace(poly.Wire()).Face()  # flat hexagon
    return BRepPrimAPI_MakePrism(face, gp_Vec(0, 0, height)).Shape()  # extruded


def _cyl(radius: float, z0: float, height: float):  # cylinder along z from z0
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeCylinder  # primitive
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    return BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(0, 0, z0), gp_Dir(0, 0, 1)), radius, height).Shape()  # cylinder


def _fuse(a, b):  # union
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Fuse  # boolean
    return BRepAlgoAPI_Fuse(a, b).Shape()  # joined


def _cut(a, b):  # difference
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # boolean
    return BRepAlgoAPI_Cut(a, b).Shape()  # cut


def make_shape(kind: str, size: str, length: float = 0.0):  # real solid; screws: head underside at z=0, head up, shank down to z=-length
    d = nominal(size)  # thread diameter
    if kind == "shcs":  # socket head cap screw
        dk, k, s = SHCS[size]  # head sizes
        head = _cut(_cyl(dk / 2, 0, k), _hex_prism(s, k - 0.6 * k, 0.6 * k + 0.1))  # head with a hex socket 0.6 k deep
        return _fuse(head, _cyl(d / 2, -length, length))  # head and shank
    if kind == "hex_bolt":  # hex head screw
        s, k = HEX_BOLT[size]  # head sizes
        return _fuse(_hex_prism(s, 0, k), _cyl(d / 2, -length, length))  # head and shank
    if kind == "csk":  # countersunk: the head sits below z=0 (top of the head flush with the surface at z=0)
        from OCP.BRepPrimAPI import BRepPrimAPI_MakeCone  # cone
        from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
        dk, k, s = CSK[size]  # head sizes
        cone = BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(0, 0, -k), gp_Dir(0, 0, 1)), d / 2, dk / 2, k).Shape()  # 90 degree head
        head = _cut(cone, _hex_prism(s, -0.6 * k, 0.6 * k + 0.1))  # hex socket
        return _fuse(head, _cyl(d / 2, -length, length - k))  # head and shank (length includes the head, as the standard measures it)
    if kind == "nut":  # hex nut: bearing face at z=0, rest above
        s, m = NUT[size]  # sizes
        return _cut(_hex_prism(s, 0, m), _cyl(d / 2, -1, m + 2))  # nut with a plain bore (thread not modelled)
    if kind == "washer":  # washer: bearing face at z=0
        d1, d2, h = WASHER[size]  # sizes
        return _cut(_cyl(d2 / 2, 0, h), _cyl(d1 / 2, -1, h + 2))  # ring
    if kind == "standoff":  # hex standoff from z=0 to z=length with tapped (plain) bores at both ends
        af = STANDOFF_AF[size]  # across flats
        bore = tap_drill(size) / 2  # tap-drill radius
        depth = min(length / 2 - 0.5, 2.0 * d)  # thread depth at each end
        body = _hex_prism(af, 0, length)  # body
        body = _cut(body, _cyl(bore, -1, depth + 1))  # bottom bore
        return _cut(body, _cyl(bore, length - depth, depth + 1))  # top bore
    raise ValueError(f"Unknown fastener type {kind}")  # clear error


def make_component(asm, kind: str, size: str, length: float = 0.0, name: str = ""):  # insert a fastener into an assembly with BOM data
    from .cad_assembly import Component  # component record
    if kind not in TYPES or size not in TYPES[kind][2]:  # not in the library
        raise ValueError(f"{size} {kind} is not in the library")  # clear error
    label = TYPES[kind][0].split()[-1].capitalize() if kind != "standoff" else "Standoff"  # short instance name ("Screw", "Nut", ...)
    comp = Component(name or asm.unique_name(label), {"kind": "fastener", "type": kind, "size": size, "length": float(length)},  # source
                     part_no=part_number(kind, size, length), description=describe(kind, size, length), material="Steel 8.8" if kind not in ("standoff",) else "Brass", colour="#9AA3AD")  # BOM data
    return asm.add(comp)  # added (not fixed unless it is the first part)


def fastener_refs(kind: str, size: str, length: float = 0.0) -> dict[str, tuple[str, g.Vec, g.Vec]]:  # named mate references: name -> (kind, origin, direction)
    refs = {"Axis": ("axis", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))}  # every fastener has its axis
    if kind in ("shcs", "hex_bolt"):  # screws with a head on top
        refs["Head underside"] = ("plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0))  # sits on the part
        refs["Tip"] = ("plane", (0.0, 0.0, -length), (0.0, 0.0, -1.0))  # end of the shank
    elif kind == "csk":  # countersunk
        refs["Head top"] = ("plane", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0))  # flush with the surface
    elif kind in ("nut", "washer"):  # bearing face down
        top = NUT[size][1] if kind == "nut" else WASHER[size][2]  # thickness
        refs["Bearing face"] = ("plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0))  # face on the part
        refs["Top face"] = ("plane", (0.0, 0.0, top), (0.0, 0.0, 1.0))  # other face
    elif kind == "standoff":  # spacer
        refs["Bottom face"] = ("plane", (0.0, 0.0, 0.0), (0.0, 0.0, -1.0))  # bottom
        refs["Top face"] = ("plane", (0.0, 0.0, length), (0.0, 0.0, 1.0))  # top
    return refs  # references


def insert_on_hole(asm, kind: str, size: str, length: float, hole_axis, seat_plane) -> object:  # smart fastener: new fastener mated concentric to a hole and seated on a face
    from .cad_assembly import Ref  # reference record
    comp = make_component(asm, kind, size, length)  # new part
    refs = fastener_refs(kind, size, length)  # its references
    seat_name = next(n for n in ("Head underside", "Head top", "Bearing face", "Bottom face") if n in refs)  # the face that sits on the part
    rk, ro, rd = refs[seat_name]  # its geometry
    asm.add_mate("concentric", hole_axis, Ref(comp.name, "Axis", "axis", (0.0, 0.0, 0.0), (0.0, 0.0, 1.0)), name=f"{comp.name} in hole")  # on the hole axis
    if seat_name == "Head top":  # countersunk head is flush with the face
        asm.add_mate("coincident", seat_plane, Ref(comp.name, seat_name, rk, ro, rd), aligned=True, name=f"{comp.name} flush")  # same plane, same sense
    else:  # everything else sits on the face
        asm.add_mate("coincident", seat_plane, Ref(comp.name, seat_name, rk, ro, rd), name=f"{comp.name} seated")  # face to face
    return comp  # the new fastener
