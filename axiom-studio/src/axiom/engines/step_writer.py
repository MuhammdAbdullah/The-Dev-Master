"""Write simple solids (boxes and prisms) as an ISO 10303-21 STEP file (AP214, planar B-rep), no CAD kernel needed."""  # module purpose

from __future__ import annotations  # allow modern type hints

import datetime  # file header timestamp
import math  # circle points
from dataclasses import dataclass  # simple records
from pathlib import Path  # file paths

Point = tuple[float, float, float]  # x, y, z in millimetres


@dataclass  # plain record
class Solid:  # one closed solid made of flat faces
    name: str  # name shown in CAD trees
    faces: list[list[Point]]  # each face is a loop of points, counter-clockwise seen from outside


def prism(name: str, outline: list[tuple[float, float]], z0: float, z1: float, offset: Point = (0.0, 0.0, 0.0)) -> Solid:  # extrude a 2D outline
    ox, oy, oz = offset  # placement
    pts = list(outline)  # copy
    area = sum(pts[i][0] * pts[(i + 1) % len(pts)][1] - pts[(i + 1) % len(pts)][0] * pts[i][1] for i in range(len(pts)))  # signed area
    if area < 0:  # clockwise outline
        pts.reverse()  # make it counter-clockwise so normals point out
    bottom = [(x + ox, y + oy, z0 + oz) for x, y in reversed(pts)]  # bottom face looks down
    top = [(x + ox, y + oy, z1 + oz) for x, y in pts]  # top face looks up
    sides = []  # side faces
    for i in range(len(pts)):  # each edge of the outline
        (x1, y1), (x2, y2) = pts[i], pts[(i + 1) % len(pts)]  # edge ends
        sides.append([(x1 + ox, y1 + oy, z0 + oz), (x2 + ox, y2 + oy, z0 + oz), (x2 + ox, y2 + oy, z1 + oz), (x1 + ox, y1 + oy, z1 + oz)])  # quad
    return Solid(name, [bottom, top, *sides])  # closed solid


def box(name: str, size: Point, origin: Point = (0.0, 0.0, 0.0)) -> Solid:  # axis-aligned box from its min corner
    sx, sy, sz = size  # dimensions
    return prism(name, [(0, 0), (sx, 0), (sx, sy), (0, sy)], 0.0, sz, origin)  # rectangle prism


def cylinder(name: str, radius: float, height: float, centre: Point = (0.0, 0.0, 0.0), facets: int = 24) -> Solid:  # faceted cylinder along z
    ring = [(radius * math.cos(2 * math.pi * i / facets), radius * math.sin(2 * math.pi * i / facets)) for i in range(facets)]  # circle points
    return prism(name, ring, 0.0, height, centre)  # extrude the ring


def _f(v: float) -> str:  # STEP real number (always has a dot)
    s = f"{v:.6f}".rstrip("0")  # trim trailing zeros
    return s if not s.endswith(".") else s  # "1." is valid STEP


def _s(text: str) -> str:  # STEP string with quotes escaped
    return "'" + text.replace("'", "''") + "'"  # double single quotes


def write_step(path: Path, product: str, solids: list[Solid], author: str = "Axiom Studio") -> Path:  # write the file
    lines: list[str] = []  # DATA section entities
    n = 0  # entity counter

    def add(text: str) -> int:  # add one entity and return its number
        nonlocal n  # shared counter
        n += 1  # next number
        lines.append(f"#{n}={text};")  # entity line
        return n  # its number

    app = add("APPLICATION_CONTEXT('core data for automotive mechanical design processes')")  # AP214 context
    add(f"APPLICATION_PROTOCOL_DEFINITION('international standard','automotive_design',2000,#{app})")  # protocol
    pctx = add(f"PRODUCT_CONTEXT('',#{app},'mechanical')")  # product context
    prod = add(f"PRODUCT({_s(product)},{_s(product)},'',(#{pctx}))")  # the product
    add(f"PRODUCT_RELATED_PRODUCT_CATEGORY('part',$,(#{prod}))")  # it is a part
    form = add(f"PRODUCT_DEFINITION_FORMATION('','',#{prod})")  # version
    dctx = add(f"PRODUCT_DEFINITION_CONTEXT('part definition',#{app},'design')")  # definition context
    pdef = add(f"PRODUCT_DEFINITION('design','',#{form},#{dctx})")  # definition
    pshape = add(f"PRODUCT_DEFINITION_SHAPE('','',#{pdef})")  # shape link
    mm = add("(LENGTH_UNIT()NAMED_UNIT(*)SI_UNIT(.MILLI.,.METRE.))")  # millimetres
    rad = add("(NAMED_UNIT(*)PLANE_ANGLE_UNIT()SI_UNIT($,.RADIAN.))")  # radians
    sr = add("(NAMED_UNIT(*)SI_UNIT($,.STERADIAN.)SOLID_ANGLE_UNIT())")  # steradians
    unc = add(f"UNCERTAINTY_MEASURE_WITH_UNIT(LENGTH_MEASURE(1.E-07),#{mm},'distance_accuracy_value','confusion accuracy')")  # tolerance
    gctx = add(f"(GEOMETRIC_REPRESENTATION_CONTEXT(3)GLOBAL_UNCERTAINTY_ASSIGNED_CONTEXT((#{unc}))"  # geometry context, part 1
               f"GLOBAL_UNIT_ASSIGNED_CONTEXT((#{mm},#{rad},#{sr}))REPRESENTATION_CONTEXT('Context #1','3D Context with UNIT and UNCERTAINTY'))")  # part 2
    o = add("CARTESIAN_POINT('',(0.,0.,0.))")  # origin
    z = add("DIRECTION('',(0.,0.,1.))")  # z axis
    x = add("DIRECTION('',(1.,0.,0.))")  # x axis
    axis = add(f"AXIS2_PLACEMENT_3D('',#{o},#{z},#{x})")  # world placement
    breps = []  # solid entity numbers
    for solid in solids:  # each solid
        vcache: dict[Point, tuple[int, int]] = {}  # point -> (cartesian point id, vertex id)
        ecache: dict[tuple[Point, Point], int] = {}  # (start, end) -> edge id, stored in the direction first seen

        def vertex(p: Point) -> tuple[Point, int, int]:  # one vertex entity per distinct point
            key = (round(p[0], 6), round(p[1], 6), round(p[2], 6))  # rounded key
            if key not in vcache:  # new point
                cp = add(f"CARTESIAN_POINT('',({_f(key[0])},{_f(key[1])},{_f(key[2])}))")  # point
                vcache[key] = (cp, add(f"VERTEX_POINT('',#{cp})"))  # vertex
            return key, vcache[key][0], vcache[key][1]  # key, point id, vertex id

        face_ids = []  # its faces
        for face in solid.faces:  # each face
            keys = [vertex(p)[0] for p in face]  # vertices of the loop
            oriented = []  # oriented edges of this loop
            for i in range(len(keys)):  # each edge of the loop
                a, b = keys[i], keys[(i + 1) % len(keys)]  # edge ends in loop order
                if (b, a) in ecache:  # edge already made the other way round
                    oriented.append(add(f"ORIENTED_EDGE('',*,*,#{ecache[(b, a)]},.F.)"))  # use it reversed
                    continue  # next edge
                if (a, b) not in ecache:  # new edge
                    d = (b[0] - a[0], b[1] - a[1], b[2] - a[2])  # direction
                    length = math.sqrt(sum(c * c for c in d)) or 1.0  # length
                    dirn = add(f"DIRECTION('',({_f(d[0] / length)},{_f(d[1] / length)},{_f(d[2] / length)}))")  # unit direction
                    vec = add(f"VECTOR('',#{dirn},{_f(length)})")  # vector
                    line = add(f"LINE('',#{vcache[a][0]},#{vec})")  # line through the start
                    ecache[(a, b)] = add(f"EDGE_CURVE('',#{vcache[a][1]},#{vcache[b][1]},#{line},.T.)")  # edge
                oriented.append(add(f"ORIENTED_EDGE('',*,*,#{ecache[(a, b)]},.T.)"))  # same direction
            loop = add("EDGE_LOOP('',(" + ",".join(f"#{i}" for i in oriented) + "))")  # loop
            bound = add(f"FACE_OUTER_BOUND('',#{loop},.T.)")  # outer bound
            nx = ny = nz = 0.0  # Newell normal
            for i in range(len(keys)):  # each edge
                (x1, y1, z1), (x2, y2, z2) = keys[i], keys[(i + 1) % len(keys)]  # ends
                nx += (y1 - y2) * (z1 + z2)  # x part
                ny += (z1 - z2) * (x1 + x2)  # y part
                nz += (x1 - x2) * (y1 + y2)  # z part
            nl = math.sqrt(nx * nx + ny * ny + nz * nz) or 1.0  # length
            ex = (keys[1][0] - keys[0][0], keys[1][1] - keys[0][1], keys[1][2] - keys[0][2])  # first edge, lies in the plane
            el = math.sqrt(sum(c * c for c in ex)) or 1.0  # length
            pn = add(f"DIRECTION('',({_f(nx / nl)},{_f(ny / nl)},{_f(nz / nl)}))")  # plane normal
            pr = add(f"DIRECTION('',({_f(ex[0] / el)},{_f(ex[1] / el)},{_f(ex[2] / el)}))")  # plane x direction
            pa = add(f"AXIS2_PLACEMENT_3D('',#{vcache[keys[0]][0]},#{pn},#{pr})")  # plane placement
            plane = add(f"PLANE('',#{pa})")  # plane
            face_ids.append(add(f"ADVANCED_FACE('',(#{bound}),#{plane},.T.)"))  # face
        shell = add("CLOSED_SHELL('',(" + ",".join(f"#{i}" for i in face_ids) + "))")  # shell
        breps.append(add(f"MANIFOLD_SOLID_BREP({_s(solid.name)},#{shell})"))  # solid
    rep = add(f"ADVANCED_BREP_SHAPE_REPRESENTATION({_s(product)},(#{axis}," + ",".join(f"#{b}" for b in breps) + f"),#{gctx})")  # shape
    add(f"SHAPE_DEFINITION_REPRESENTATION(#{pshape},#{rep})")  # link product and shape
    stamp = datetime.datetime.now().strftime("%Y-%m-%dT%H:%M:%S")  # time
    header = ["ISO-10303-21;", "HEADER;",  # file start
              "FILE_DESCRIPTION(('Axiom Studio simplified body'),'2;1');",  # description
              f"FILE_NAME({_s(Path(path).name)},'{stamp}',({_s(author)}),(''),'Axiom Studio','Axiom Studio','');",  # name
              "FILE_SCHEMA(('AUTOMOTIVE_DESIGN { 1 0 10303 214 1 1 1 1 }'));", "ENDSEC;", "DATA;"]  # schema
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # make the folder
    Path(path).write_text("\n".join(header + lines + ["ENDSEC;", "END-ISO-10303-21;", ""]), encoding="ascii")  # write
    return Path(path)  # file path
