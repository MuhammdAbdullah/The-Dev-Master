"""CAD engine: parametric parts, STEP/STL export and mass properties. FreeCAD when installed, plain OpenCASCADE (OCP) otherwise."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # job files for the FreeCAD host
import os  # environment for the FreeCAD host
import struct  # binary STL
import subprocess  # run FreeCADCmd
from dataclasses import asdict, dataclass, field  # simple records
from pathlib import Path  # file paths

from .discovery import find_engine  # locate FreeCADCmd

DENSITIES = {"PLA": 1240.0, "ABS": 1050.0, "PETG": 1270.0, "Aluminium 6061": 2700.0, "Steel": 7850.0, "FR-4": 1850.0}  # kg/m^3, typical datasheet values

HOST_SCRIPT = Path(__file__).with_name("freecad_host.py")  # script run inside FreeCADCmd


@dataclass  # plain record
class ChassisParams:  # RB-1 chassis plate (all mm); every number is editable in the CAD workspace
    length: float = 150.0  # plate length along x
    width: float = 100.0  # plate width along y
    thickness: float = 4.0  # plate thickness
    wheel_cut_length: float = 50.0  # notch length for each wheel
    wheel_cut_depth: float = 16.0  # notch depth into the plate from each side
    axle_x: float = 40.0  # axle position from the plate centre along x
    hole_d: float = 3.2  # mounting hole diameter (M3 clearance)
    board_hole_pitch_x: float = 60.0  # PCB mounting hole spacing along x
    board_hole_pitch_y: float = 50.0  # PCB mounting hole spacing along y
    material: str = "PLA"  # material for mass and inertia
    corner_fillet: float = 0.0  # radius of the four vertical plate corners; 0 = sharp
    hole_chamfer: float = 0.0  # 45 degree lead-in on the top of each mounting hole; 0 = none (plain holes only)
    hole_type: str = "plain"  # board mounting holes: plain, counterbore or countersink
    cbore_d: float = 6.0  # counterbore diameter
    cbore_depth: float = 2.0  # counterbore depth from the top face
    csink_d: float = 6.4  # countersink diameter at the top face (90 degree countersink)


OPTIONAL_PARAMS = ("corner_fillet", "hole_chamfer")  # parameters that may be 0 (feature off)
HOLE_TYPES = ("plain", "counterbore", "countersink")  # board hole styles the Hole tool can make


@dataclass  # plain record
class MassProps:  # result of a mass-properties run
    volume_mm3: float  # volume
    mass_kg: float  # mass from volume and density
    com_mm: tuple[float, float, float]  # centre of mass
    inertia_kg_m2: tuple[float, float, float, float, float, float]  # ixx, ixy, ixz, iyy, iyz, izz about the centre of mass
    engine: str  # which engine computed it
    limits: str = "Uniform density assumed; holes and notches are modelled, fasteners and electronics are not."  # honest limits


@dataclass  # plain record
class CadResult:  # files and numbers from one build
    step: str  # STEP path
    stl: str  # STL path (for the viewport and URDF meshes)
    mass: MassProps  # mass properties
    holes_mm: list[tuple[float, float]] = field(default_factory=list)  # PCB mounting hole centres (for PCB sync)
    fcstd: str = ""  # FreeCAD document, when FreeCAD built it


def board_holes(p: ChassisParams) -> list[tuple[float, float]]:  # PCB mounting hole centres on the plate (plate centre is 0,0)
    hx, hy = p.board_hole_pitch_x / 2, p.board_hole_pitch_y / 2  # half pitches
    return [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]  # four corners


def backend_name() -> str:  # which engine will be used
    if find_engine("freecad"):  # FreeCAD installed
        return "FreeCAD"  # preferred
    try:  # OCP wheel installed
        import OCP  # noqa: F401  OpenCASCADE bindings
        return "OpenCASCADE (OCP)"  # fallback
    except ImportError:  # neither
        return ""  # nothing


def build_chassis(params: ChassisParams, out_dir: Path) -> CadResult:  # build the parametric chassis
    out_dir = Path(out_dir)  # accept strings
    out_dir.mkdir(parents=True, exist_ok=True)  # make the folder
    if find_engine("freecad"):  # FreeCAD preferred
        return _run_freecad({"job": "chassis", "params": asdict(params), "out_dir": str(out_dir), "density": DENSITIES[params.material]})  # FreeCAD host
    return _occt_chassis(params, out_dir)  # OpenCASCADE directly


def _run_freecad(job: dict) -> CadResult:  # run one job inside FreeCADCmd
    out_dir = Path(job["out_dir"])  # output folder
    job_file = out_dir / "job.json"  # job description
    result_file = out_dir / "result.json"  # answer
    job["result"] = str(result_file)  # tell the host where to answer
    job_file.write_text(json.dumps(job), encoding="utf-8")  # write job
    env = dict(os.environ, AXIOM_JOB=str(job_file))  # pass the job path
    proc = subprocess.run([find_engine("freecad"), str(HOST_SCRIPT)], env=env, capture_output=True, text=True, timeout=600)  # run FreeCAD
    if not result_file.exists():  # host failed
        raise RuntimeError(f"FreeCAD job failed:\n{(proc.stdout + proc.stderr)[-2000:]}")  # show why
    data = json.loads(result_file.read_text(encoding="utf-8"))  # read answer
    if data.get("error"):  # host reported an error
        raise RuntimeError(data["error"])  # pass it on
    m = data["mass"]  # mass section
    mass = MassProps(m["volume_mm3"], m["mass_kg"], tuple(m["com_mm"]), tuple(m["inertia_kg_m2"]), "FreeCAD " + data.get("version", ""))  # record
    return CadResult(data["step"], data["stl"], mass, [tuple(h) for h in data.get("holes_mm", [])], data.get("fcstd", ""))  # result


# ---- OpenCASCADE (OCP) backend ------------------------------------------------------
def _occt_chassis(p: ChassisParams, out_dir: Path) -> CadResult:  # same chassis with OCP
    from OCP.BRepAlgoAPI import BRepAlgoAPI_Cut  # boolean cut
    from OCP.BRepPrimAPI import BRepPrimAPI_MakeBox, BRepPrimAPI_MakeCone, BRepPrimAPI_MakeCylinder  # primitives
    from OCP.gp import gp_Ax2, gp_Dir, gp_Pnt  # geometry
    shape = BRepPrimAPI_MakeBox(gp_Pnt(-p.length / 2, -p.width / 2, 0), p.length, p.width, p.thickness).Shape()  # plate
    if p.corner_fillet > 0:  # round the four vertical corners before anything is cut
        shape = _occt_fillet_vertical_edges(shape, p.corner_fillet)  # OpenCASCADE fillet
    for sx in (-1, 1):  # front and back axle are not both used; RB-1 has one axle, so cut only at +axle_x
        if sx < 0:  # rear has the caster, no notch
            continue  # skip
        for sy in (-1, 1):  # left and right wheel
            y0 = p.width / 2 - p.wheel_cut_depth if sy > 0 else -p.width / 2  # notch start in y
            notch = BRepPrimAPI_MakeBox(gp_Pnt(sx * p.axle_x - p.wheel_cut_length / 2, y0, -1), p.wheel_cut_length, p.wheel_cut_depth, p.thickness + 2).Shape()  # notch block
            shape = BRepAlgoAPI_Cut(shape, notch).Shape()  # cut it
    for hx, hy in board_holes(p):  # PCB mounting holes
        cyl = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(hx, hy, -1), gp_Dir(0, 0, 1)), p.hole_d / 2, p.thickness + 2).Shape()  # drill
        shape = BRepAlgoAPI_Cut(shape, cyl).Shape()  # cut it
        r = p.hole_d / 2  # hole radius
        if p.hole_type == "counterbore":  # flat-bottomed recess for a socket head
            recess = BRepPrimAPI_MakeCylinder(gp_Ax2(gp_Pnt(hx, hy, p.thickness - p.cbore_depth), gp_Dir(0, 0, 1)), p.cbore_d / 2, p.cbore_depth + 1).Shape()  # sticks out of the top so the cut is clean
            shape = BRepAlgoAPI_Cut(shape, recess).Shape()  # cut the counterbore
        elif p.hole_type == "countersink" or (p.hole_type == "plain" and p.hole_chamfer > 0):  # 90 degree cone on the top face (a chamfer is a small countersink)
            c = (p.csink_d / 2 - r) if p.hole_type == "countersink" else p.hole_chamfer  # cone height = radius growth at 45 degrees
            cone = BRepPrimAPI_MakeCone(gp_Ax2(gp_Pnt(hx, hy, p.thickness - c), gp_Dir(0, 0, 1)), r, r + c + 1e-3, c + 1e-3).Shape()  # slightly oversize so the cut is clean
            shape = BRepAlgoAPI_Cut(shape, cone).Shape()  # cut the cone
    step = out_dir / "chassis.step"  # STEP output
    stl = out_dir / "chassis.stl"  # STL output
    occt_write_step(shape, step)  # write STEP
    occt_write_stl(shape, stl)  # write STL
    mass = occt_mass_props(shape, DENSITIES[p.material])  # mass properties
    return CadResult(str(step), str(stl), mass, board_holes(p))  # result


def _occt_fillet_vertical_edges(shape, radius: float):  # fillet every edge that runs along z
    from OCP.BRepFilletAPI import BRepFilletAPI_MakeFillet  # fillet builder
    from OCP.BRep import BRep_Tool  # vertex points
    from OCP.TopAbs import TopAbs_EDGE  # edge type
    from OCP.TopExp import TopExp, TopExp_Explorer  # walk the shape
    from OCP.TopoDS import TopoDS  # casts
    maker = BRepFilletAPI_MakeFillet(shape)  # builder
    explorer = TopExp_Explorer(shape, TopAbs_EDGE)  # every edge
    while explorer.More():  # each edge
        edge = getattr(TopoDS, "Edge_s", None) or TopoDS.Edge  # cast name differs between OCP releases (Edge_s up to 7.x, Edge in 8.x)
        edge = edge(explorer.Current())  # edge
        a, b = BRep_Tool.Pnt_s(TopExp.FirstVertex_s(edge)), BRep_Tool.Pnt_s(TopExp.LastVertex_s(edge))  # end points
        if abs(a.X() - b.X()) < 1e-6 and abs(a.Y() - b.Y()) < 1e-6 and abs(a.Z() - b.Z()) > 1e-6:  # runs along z
            maker.Add(radius, edge)  # fillet it
        explorer.Next()  # next edge
    return maker.Shape()  # rounded plate


def occt_mass_props(shape, density: float) -> MassProps:  # volume, mass, centre of mass and inertia with OCP
    from OCP.BRepGProp import BRepGProp  # property tools
    from OCP.GProp import GProp_GProps  # property container
    props = GProp_GProps()  # container
    BRepGProp.VolumeProperties_s(shape, props)  # compute (unit density, mm units)
    vol = props.Mass()  # volume in mm^3
    c = props.CentreOfMass()  # centre of mass
    mat = props.MatrixOfInertia()  # about the centre of mass, mm^5 at unit density
    k = density * 1e-9 * 1e-6  # density in kg/mm^3 times mm^2 -> m^2
    inertia = tuple(mat.Value(i, j) * k for i, j in ((1, 1), (1, 2), (1, 3), (2, 2), (2, 3), (3, 3)))  # upper triangle
    return MassProps(vol, vol * density * 1e-9, (c.X(), c.Y(), c.Z()), inertia, "OpenCASCADE (OCP)")  # record


def occt_write_step(shape, path: Path) -> None:  # STEP export with OCP
    from OCP.IFSelect import IFSelect_RetDone  # status code
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer  # writer
    writer = STEPControl_Writer()  # writer
    writer.Transfer(shape, STEPControl_AsIs)  # add the shape
    if writer.Write(str(path)) != IFSelect_RetDone:  # write and check
        raise RuntimeError(f"STEP export failed: {path}")  # error


def occt_write_stl(shape, path: Path, deflection: float = 0.2) -> None:  # STL export with OCP
    from OCP.BRepMesh import BRepMesh_IncrementalMesh  # mesher
    from OCP.StlAPI import StlAPI_Writer  # writer
    BRepMesh_IncrementalMesh(shape, deflection)  # mesh it
    writer = StlAPI_Writer()  # writer
    writer.Write(shape, str(path))  # write


def occt_read_step(path: Path):  # read a STEP file into one shape (for example the board from KiCad)
    from OCP.IFSelect import IFSelect_RetDone  # status code
    from OCP.STEPControl import STEPControl_Reader  # reader
    reader = STEPControl_Reader()  # reader
    if reader.ReadFile(str(path)) != IFSelect_RetDone:  # read it
        raise RuntimeError(f"Could not read STEP {path}")  # error
    reader.TransferRoots()  # convert
    return reader.OneShape()  # the shape


# ---- STL reading for the viewport ---------------------------------------------------
def read_stl(path: Path) -> list[tuple[tuple[float, float, float], ...]]:  # triangles from ASCII or binary STL
    data = Path(path).read_bytes()  # whole file
    if data[:5].lower() == b"solid" and b"facet" in data[:400]:  # ASCII STL
        tris, pts = [], []  # result and current points
        for line in data.decode(errors="replace").splitlines():  # each line
            parts = line.split()  # words
            if parts and parts[0] == "vertex":  # a vertex
                pts.append(tuple(float(v) for v in parts[1:4]))  # keep it
                if len(pts) == 3:  # triangle complete
                    tris.append(tuple(pts))  # keep it
                    pts = []  # start next
        return tris  # triangles
    count = struct.unpack_from("<I", data, 80)[0]  # binary: triangle count after the 80-byte header
    tris = []  # result
    for i in range(count):  # each triangle
        vals = struct.unpack_from("<12f", data, 84 + i * 50)  # normal + 3 vertices
        tris.append((vals[3:6], vals[6:9], vals[9:12]))  # vertices only
    return tris  # triangles
