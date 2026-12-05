"""Meshing for the Analysis workspace: Gmsh (and Netgen through Gmsh) plus a built-in structured box mesher.

Units are millimetres. Node order inside elements follows CalculiX/Abaqus (also used by Elmer), so the
same mesh feeds CalculiX, Elmer and the result plots without conversion.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry helpers
import re  # version text
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths

from .solver import run_process  # capped subprocess runner

TET_FACES = ((0, 1, 2), (0, 3, 1), (1, 3, 2), (2, 3, 0))  # CalculiX tet faces F1..F4 (corner indices)
HEX_FACES = ((0, 1, 2, 3), (4, 7, 6, 5), (0, 4, 5, 1), (1, 5, 6, 2), (2, 6, 7, 3), (3, 7, 4, 0))  # hex faces F1..F6
BOX_FACES = ("xmin", "xmax", "ymin", "ymax", "zmin", "zmax")  # named faces of a box


@dataclass  # plain record
class Mesh:  # a 3D solid mesh with named surfaces
    nodes: dict[int, tuple[float, float, float]] = field(default_factory=dict)  # node id -> (x, y, z) in mm
    elements: dict[int, tuple[int, ...]] = field(default_factory=dict)  # element id -> node ids (CalculiX order)
    element_type: str = "C3D10"  # C3D4, C3D10 or C3D8I (one type per mesh)
    facets: dict[str, list[tuple[int, ...]]] = field(default_factory=dict)  # face name -> surface facets (node ids)
    source: str = ""  # what made it ("Gmsh 4.12", "built-in structured")

    @property  # computed value
    def order(self) -> int:  # 1 = linear, 2 = quadratic
        return 2 if self.element_type == "C3D10" else 1  # only tet10 is quadratic here

    def unknowns(self, dofs_per_node: int = 3) -> int:  # equation count for memory estimates
        return len(self.nodes) * dofs_per_node  # nodes times degrees of freedom

    def face_nodes(self, name: str) -> set[int]:  # every node on a named face
        return {n for facet in self.facets.get(name, []) for n in facet}  # flatten facets

    def corners(self, facet: tuple[int, ...]) -> tuple[int, ...]:  # corner nodes of a surface facet
        return facet[:3] if len(facet) in (3, 6) else facet[:4]  # triangles keep 3, quads keep 4

    def facet_area(self, facet: tuple[int, ...]) -> float:  # area of one facet in mm²
        pts = [self.nodes[n] for n in self.corners(facet)]  # corner points
        if len(pts) == 3:  # triangle
            return _norm(_cross(_sub(pts[1], pts[0]), _sub(pts[2], pts[0]))) / 2.0  # half the cross product
        return (_norm(_cross(_sub(pts[1], pts[0]), _sub(pts[2], pts[0]))) +  # quad as two triangles
                _norm(_cross(_sub(pts[2], pts[0]), _sub(pts[3], pts[0])))) / 2.0  # second triangle

    def face_area(self, name: str) -> float:  # total area of a named face in mm²
        return sum(self.facet_area(f) for f in self.facets.get(name, []))  # sum of facets

    def bounds(self) -> tuple[tuple[float, float, float], tuple[float, float, float]]:  # bounding box
        xs, ys, zs = zip(*self.nodes.values())  # coordinates by axis
        return (min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs))  # min and max corners

    def volume(self) -> float:  # solid volume in mm³ (from corner nodes)
        total = 0.0  # running sum
        for conn in self.elements.values():  # each element
            if self.element_type in ("C3D4", "C3D10"):  # tetrahedron
                total += abs(_tet_volume(*(self.nodes[n] for n in conn[:4])))  # one tet
            else:  # hexahedron as five tets
                p = [self.nodes[n] for n in conn[:8]]  # corners
                for a, b, c, d in ((0, 1, 3, 4), (1, 2, 3, 6), (1, 4, 5, 6), (3, 4, 6, 7), (1, 3, 4, 6)):  # split
                    total += abs(_tet_volume(p[a], p[b], p[c], p[d]))  # each piece
        return total  # mm³

    def element_faces(self) -> dict[frozenset[int], tuple[int, int]]:  # corner set -> (element id, face number 1-based)
        table = TET_FACES if self.element_type in ("C3D4", "C3D10") else HEX_FACES  # face layout
        out: dict[frozenset[int], tuple[int, int]] = {}  # result
        for eid, conn in self.elements.items():  # each element
            for i, face in enumerate(table):  # each face
                out[frozenset(conn[j] for j in face)] = (eid, i + 1)  # boundary faces are unique; inner ones overwrite
        return out  # lookup table

    def faces_on(self, name: str) -> list[tuple[int, int, tuple[int, ...]]]:  # (element, face number, facet) on a surface
        lookup = self.element_faces()  # corner-set lookup
        result = []  # matches
        for facet in self.facets.get(name, []):  # each facet
            hit = lookup.get(frozenset(self.corners(facet)))  # owning element face
            if hit:  # found
                result.append((hit[0], hit[1], facet))  # keep it
        return result  # list


def _sub(a, b):  # vector a - b
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # difference


def _cross(a, b):  # cross product
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # vector


def _norm(a) -> float:  # vector length
    return math.sqrt(a[0] ** 2 + a[1] ** 2 + a[2] ** 2)  # Euclidean length


def _tet_volume(a, b, c, d) -> float:  # signed tetrahedron volume
    u, v, w = _sub(b, a), _sub(c, a), _sub(d, a)  # edge vectors
    cr = _cross(v, w)  # v × w
    return (u[0] * cr[0] + u[1] * cr[1] + u[2] * cr[2]) / 6.0  # triple product / 6


# ---- built-in structured mesher (no external program needed) -------------------------------------------
def box_mesh(lx: float, ly: float, lz: float, size: float) -> Mesh:  # hexahedral mesh of a box from (0,0,0)
    nx, ny, nz = (max(1, round(l / size)) for l in (lx, ly, lz))  # divisions per axis
    nid = lambda i, j, k: 1 + i + (nx + 1) * (j + (ny + 1) * k)  # node numbering  # noqa: E731
    mesh = Mesh(element_type="C3D8I", source="Axiom built-in structured mesher")  # incompatible-mode hexes bend well
    for k in range(nz + 1):  # z layers
        for j in range(ny + 1):  # y rows
            for i in range(nx + 1):  # x columns
                mesh.nodes[nid(i, j, k)] = (lx * i / nx, ly * j / ny, lz * k / nz)  # node position
    eid = 0  # element counter
    for k in range(nz):  # z layers
        for j in range(ny):  # y rows
            for i in range(nx):  # x columns
                eid += 1  # next element id
                mesh.elements[eid] = (nid(i, j, k), nid(i + 1, j, k), nid(i + 1, j + 1, k), nid(i, j + 1, k),  # bottom
                                      nid(i, j, k + 1), nid(i + 1, j, k + 1), nid(i + 1, j + 1, k + 1), nid(i, j + 1, k + 1))  # top
    f = {name: [] for name in BOX_FACES}  # facets per face
    for k in range(nz):  # xmin / xmax faces
        for j in range(ny):  # each quad
            f["xmin"].append((nid(0, j, k), nid(0, j + 1, k), nid(0, j + 1, k + 1), nid(0, j, k + 1)))  # x = 0
            f["xmax"].append((nid(nx, j, k), nid(nx, j + 1, k), nid(nx, j + 1, k + 1), nid(nx, j, k + 1)))  # x = lx
    for k in range(nz):  # ymin / ymax faces
        for i in range(nx):  # each quad
            f["ymin"].append((nid(i, 0, k), nid(i + 1, 0, k), nid(i + 1, 0, k + 1), nid(i, 0, k + 1)))  # y = 0
            f["ymax"].append((nid(i, ny, k), nid(i + 1, ny, k), nid(i + 1, ny, k + 1), nid(i, ny, k + 1)))  # y = ly
    for j in range(ny):  # zmin / zmax faces
        for i in range(nx):  # each quad
            f["zmin"].append((nid(i, j, 0), nid(i + 1, j, 0), nid(i + 1, j + 1, 0), nid(i, j + 1, 0)))  # z = 0
            f["zmax"].append((nid(i, j, nz), nid(i + 1, j, nz), nid(i + 1, j + 1, nz), nid(i, j + 1, nz)))  # z = lz
    mesh.facets = f  # store named faces
    return mesh  # finished mesh


# ---- Gmsh ------------------------------------------------------------------------------------------------
def gmsh_version(exe: str) -> str:  # "Gmsh 4.12.1"
    try:  # the program may be broken
        from .solver import run_process as _run  # local import keeps the module light
        out = _run([exe, "--version"], Path.cwd(), memory_gb=2, timeout_s=30).output  # ask for the version
        m = re.search(r"\d+\.\d+(\.\d+)?", out)  # find the number
        return f"Gmsh {m.group(0)}" if m else "Gmsh"  # label
    except Exception:  # could not run
        return "Gmsh"  # unknown version


def box_geo(lx: float, ly: float, lz: float) -> str:  # Gmsh script body for a box with named faces
    return "\n".join([  # OpenCASCADE kernel box; faces named like the built-in mesher
        'SetFactory("OpenCASCADE");',  # geometry kernel
        f"Box(1) = {{0, 0, 0, {lx}, {ly}, {lz}}};",  # the solid
        'Physical Volume("solid") = {1};',  # the body
        'Physical Surface("xmin") = {1};', 'Physical Surface("xmax") = {2};',  # OCC box face order: x faces
        'Physical Surface("ymin") = {3};', 'Physical Surface("ymax") = {4};',  # y faces
        'Physical Surface("zmin") = {5};', 'Physical Surface("zmax") = {6};',  # z faces
    ])  # joined lines


def step_geo(step_file: Path) -> str:  # Gmsh script body for a STEP part: every surface gets a name face_<n>
    path = str(step_file).replace("\\", "/")  # Gmsh wants forward slashes
    return "\n".join([  # import and tag
        'SetFactory("OpenCASCADE");',  # geometry kernel
        f'v() = ShapeFromFile("{path}");',  # import the solid(s)
        'Physical Volume("solid") = {v()};',  # every imported volume
        's() = Surface{:};',  # every surface
        'For i In {0 : #s()-1}',  # name each surface
        '  Physical Surface(Sprintf("face_%g", s(i))) = {s(i)};',  # face_<tag>
        'EndFor',  # end loop
    ])  # joined lines


def write_geo(body: str, size: float, order: int, algorithm: str, path: Path) -> Path:  # full .geo file
    algo3d = {"delaunay": 1, "netgen": 4}.get(algorithm, 1)  # Gmsh 3D algorithm number (4 = Netgen frontal)
    text = "\n".join([body,  # geometry
                      f"Mesh.MeshSizeMax = {size};", f"Mesh.MeshSizeMin = {size / 4};",  # target size
                      f"Mesh.ElementOrder = {order};", f"Mesh.Algorithm3D = {algo3d};",  # order and algorithm
                      "Mesh.Optimize = 1;", "Mesh.HighOrderOptimize = 2;",  # improve element quality (tets and curved tets)
                      "Mesh.SecondOrderLinear = 0;", "Mesh.MshFileVersion = 2.2;", ""])  # curved edges, old ASCII format
    path.write_text(text, encoding="utf-8")  # save it
    return path  # file path


def run_gmsh(exe: str, geo: Path, memory_gb: float = 4.0) -> tuple[Path, str]:  # mesh a .geo file -> .msh
    out = geo.with_suffix(".msh")  # output file
    result = run_process([exe, str(geo), "-3", "-format", "msh22", "-o", str(out)], geo.parent, memory_gb=memory_gb)  # run it
    if result.returncode != 0 or not out.exists():  # failed
        raise RuntimeError("Gmsh failed:\n" + result.output[-2000:])  # show the end of its log
    return out, result.output  # mesh file and log


GMSH_TET10_TO_CCX = (0, 1, 2, 3, 4, 5, 6, 7, 9, 8)  # Gmsh tet10 edge order differs from CalculiX in the last two
GMSH_TRI6 = (0, 1, 2, 3, 4, 5)  # triangles share the same order


def read_msh22(path: Path, source: str = "Gmsh") -> Mesh:  # parse a Gmsh 2.2 ASCII mesh
    lines = path.read_text(encoding="utf-8", errors="replace").splitlines()  # whole file
    names: dict[int, str] = {}  # physical tag -> name
    mesh = Mesh(source=source)  # result
    i = 0  # line pointer
    vol_types: set[int] = set()  # volume element types seen
    while i < len(lines):  # scan sections
        tag = lines[i].strip()  # section header
        if tag == "$PhysicalNames":  # names of groups
            count = int(lines[i + 1])  # how many
            for line in lines[i + 2:i + 2 + count]:  # each name
                dim, num, name = line.split(maxsplit=2)  # dimension, tag, quoted name
                names[int(num)] = name.strip().strip('"')  # store without quotes
            i += 2 + count  # skip the section
        elif tag == "$Nodes":  # node list
            count = int(lines[i + 1])  # how many
            for line in lines[i + 2:i + 2 + count]:  # each node
                n, x, y, z = line.split()  # id and coordinates
                mesh.nodes[int(n)] = (float(x), float(y), float(z))  # store
            i += 2 + count  # skip the section
        elif tag == "$Elements":  # element list
            count = int(lines[i + 1])  # how many
            eid = 0  # our own volume element numbering
            for line in lines[i + 2:i + 2 + count]:  # each element
                parts = [int(p) for p in line.split()]  # numbers
                etype, ntags = parts[1], parts[2]  # type and tag count
                phys = parts[3] if ntags else 0  # physical group
                conn = tuple(parts[3 + ntags:])  # node ids
                if etype in (4, 11):  # tet4 or tet10
                    eid += 1  # next id
                    vol_types.add(etype)  # remember the type
                    mesh.elements[eid] = conn if etype == 4 else tuple(conn[k] for k in GMSH_TET10_TO_CCX)  # reorder
                elif etype in (2, 9) and phys in names:  # named surface triangle
                    mesh.facets.setdefault(names[phys], []).append(conn)  # store facet
            i += 2 + count  # skip the section
        else:  # anything else
            i += 1  # next line
    mesh.element_type = "C3D10" if 11 in vol_types else "C3D4"  # one type per mesh
    used = {n for conn in mesh.elements.values() for n in conn}  # nodes used by volume elements
    mesh.nodes = {n: p for n, p in mesh.nodes.items() if n in used}  # drop geometry-only nodes
    return mesh  # finished mesh


def mesh_with_gmsh(exe: str, body: str, size: float, workdir: Path, order: int = 2,  # convenience: script -> Mesh
                   algorithm: str = "delaunay") -> Mesh:  # Delaunay or Netgen
    workdir.mkdir(parents=True, exist_ok=True)  # make sure the folder exists
    geo = write_geo(body, size, order, algorithm, workdir / "part.geo")  # script file
    note = " (Netgen algorithm)" if algorithm == "netgen" else ""  # engine label suffix
    try:  # first choice
        msh, _log = run_gmsh(exe, geo)  # run Gmsh
    except RuntimeError as exc:  # some Gmsh builds ship without Netgen
        if algorithm != "netgen" or "requires Netgen" not in str(exc):  # a different failure
            raise  # report it
        geo = write_geo(body, size, order, "delaunay", geo)  # fall back to Delaunay
        msh, _log = run_gmsh(exe, geo)  # run again
        note = " (Delaunay; this Gmsh build has no Netgen)"  # say so
    return read_msh22(msh, gmsh_version(exe) + note)  # parsed mesh
