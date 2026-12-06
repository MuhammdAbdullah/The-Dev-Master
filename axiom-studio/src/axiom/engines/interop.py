"""CAD interoperability on OpenCASCADE (OCP): read STEP (with names, colours and assembly structure through XCAF), IGES, BREP, STL, OBJ and 3MF as real bodies; write STEP, IGES, BREP, STL, OBJ and 3MF with a units option; read and write 2D DXF; check and heal imported solids; and the 'imported body' feature that lets cuts, holes and fillets work on a file that came from another tool. Feature recognition and hole editing are in interop_recognize.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # colour maps and reports
import math  # geometry
import re  # DXF and STEP text scans
import struct  # binary STL
import zipfile  # 3MF container
from dataclasses import dataclass, field  # records
from pathlib import Path  # files
from xml.etree import ElementTree as ET  # 3MF model

from .features import FeatureError, _cast, _edges, _faces, _s, bbox, volume  # shared OpenCASCADE helpers

LIMITS = ("Imports are as good as the file: STEP, IGES and BREP carry exact surfaces, STL, OBJ and 3MF carry only triangles. "
          "A triangle mesh becomes a solid only when it is closed and has at most 4000 flat regions after merging coplanar triangles; curved meshes stay triangle facets (a cylinder is many flat faces, so hole recognition does not see it) or are kept as a reference mesh. "
          "Units come from the file when it says (STEP, 3MF, DXF header) and are assumed millimetres otherwise; check the size after import. "
          "Healing fixes small gaps and bad edge data; it cannot invent missing faces. Colours and names are kept for STEP; OBJ (with its .mtl) and 3MF carry body and face colours in both directions, STL, IGES and BREP carry none. A flat face takes the majority colour of its triangles.")  # honest limits

UNIT_MM = {"mm": 1.0, "cm": 10.0, "m": 1000.0, "in": 25.4, "ft": 304.8, "um": 0.001}  # unit -> millimetres
IMPORT_FORMATS = {".step": "STEP", ".stp": "STEP", ".iges": "IGES", ".igs": "IGES", ".brep": "BREP", ".brp": "BREP", ".stl": "STL", ".obj": "OBJ", ".3mf": "3MF"}  # suffix -> format
EXPORT_FORMATS = ("STEP", "IGES", "BREP", "STL", "OBJ", "3MF")  # what can be written
MAX_MESH_FACES = 4000  # a mesh with more flat regions than this stays a reference mesh
IMPORT_DIR = "cad/imports"  # where imported bodies are kept inside the project

PROJECT_ROOT: Path | None = None  # set by the workspace so features can find their files
_SHAPE_CACHE: dict = {}  # (path, mtime) -> shape, so a rebuild does not read the file every time


def set_project_root(path: Path | None) -> None:  # tell the engine where relative feature files live
    global PROJECT_ROOT
    PROJECT_ROOT = Path(path) if path else None  # remember


def resolve(file: str) -> Path:  # a feature's file path (relative to the project, or absolute)
    p = Path(file)  # path
    if not p.is_absolute():  # relative
        if PROJECT_ROOT is None:  # nobody told us
            raise FeatureError(f"Imported file {file} cannot be found (no project folder known)")  # clear error
        p = PROJECT_ROOT / p  # project file
    if not p.exists():  # missing
        raise FeatureError(f"Imported file {p.name} is missing (restore it to {p.parent})")  # clear error
    return p  # found


# ---- records ------------------------------------------------------------------------
@dataclass  # plain record
class HealthReport:  # result of checking a shape
    valid: bool  # BRepCheck says the topology and geometry are consistent
    solids: int  # number of solids
    shells: int  # number of shells
    faces: int  # number of faces
    edges: int  # number of edges
    vertices: int  # number of vertices
    free_edges: int  # edges used by one face only (an open shell has them)
    max_tolerance: float  # largest tolerance on any edge or vertex, mm
    small_edges: int  # edges shorter than 1e-4 mm
    volume_mm3: float  # volume (0 for open shells)
    messages: list[str] = field(default_factory=list)  # plain-language findings
    fixes: list[str] = field(default_factory=list)  # what healing did (empty for a plain check)


@dataclass  # plain record
class Part:  # one body of an import
    name: str  # name from the file (or the file name)
    shape: object  # its solid or shell, in world coordinates
    colour: str = ""  # #RRGGBB or empty
    face_colours: list = field(default_factory=list)  # [(face, "#RRGGBB")] from the file
    path: str = ""  # assembly path such as "Top/Base"


@dataclass  # plain record
class ImportResult:  # what a file contained
    format: str  # STEP, IGES, BREP, STL, OBJ or 3MF
    name: str  # file stem
    shape: object | None  # one shape with every part (None for a reference mesh)
    parts: list[Part] = field(default_factory=list)  # bodies (one for a plain part, many for an assembly)
    mesh: list = field(default_factory=list)  # triangles when the file is a mesh that could not become a solid
    units: str = "mm"  # unit found in the file (or assumed)
    unit_source: str = "assumed"  # "file" or "assumed"
    scale: float = 1.0  # factor applied to reach millimetres
    is_assembly: bool = False  # more than one part, or an assembly tree in the file
    warnings: list[str] = field(default_factory=list)  # things to tell the user
    health: HealthReport | None = None  # check of the shape
    colour: str = ""  # dominant colour of a reference mesh


# ---- small shape helpers ------------------------------------------------------------
def _xyz(p) -> tuple[float, float, float]:  # gp_Pnt / gp_Dir -> tuple
    return (p.X(), p.Y(), p.Z())  # tuple


def count(shape, kind: str) -> int:  # distinct sub-shapes of one kind
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID, TopAbs_VERTEX  # kinds
    from .features import _unique  # distinct explorer
    enum = {"solid": TopAbs_SOLID, "shell": TopAbs_SHELL, "face": TopAbs_FACE, "edge": TopAbs_EDGE, "vertex": TopAbs_VERTEX}[kind]  # type
    return len(_unique(shape, enum, kind.capitalize()))  # count


def solids_of(shape) -> list:  # every solid in a shape
    from OCP.TopAbs import TopAbs_SOLID  # kind
    from .features import _unique  # distinct explorer
    return _unique(shape, TopAbs_SOLID, "Solid")  # solids


def exact_bbox(shape) -> tuple[float, float, float, float, float, float]:  # tight bounding box from the exact surfaces (features.bbox is enlarged by a mesh's deflection after the part was drawn, and by control polygons of B-splines)
    from OCP.Bnd import Bnd_Box  # box
    from OCP.BRepBndLib import BRepBndLib  # bounds
    box = Bnd_Box()  # container
    _s(BRepBndLib, "AddOptimal")(shape, box, False, False)  # no triangulation, no tolerance
    lo, hi = box.CornerMin(), box.CornerMax()  # corners
    return (lo.X(), lo.Y(), lo.Z(), hi.X(), hi.Y(), hi.Z())  # six numbers


def scale_shape(shape, factor: float):  # uniform scale about the origin (a copy)
    if abs(factor - 1.0) < 1e-12:  # nothing to do
        return shape  # same
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Transform  # transform
    from OCP.gp import gp_Pnt, gp_Trsf  # geometry
    t = gp_Trsf()  # transform
    t.SetScale(gp_Pnt(0, 0, 0), factor)  # scale
    return BRepBuilderAPI_Transform(shape, t, True).Shape()  # copy


def _compound(shapes: list):  # one compound from several shapes
    from OCP.BRep import BRep_Builder  # builder
    from OCP.TopoDS import TopoDS_Compound  # compound
    comp, b = TopoDS_Compound(), BRep_Builder()  # empty
    b.MakeCompound(comp)  # start
    for s in shapes:  # each
        b.Add(comp, s)  # put in
    return comp  # result


def compound(shapes: list):  # public alias
    return _compound(shapes)  # compound


def _hex(r: float, g: float, b: float) -> str:  # 0..1 sRGB -> #RRGGBB
    return "#%02X%02X%02X" % tuple(max(0, min(255, int(round(v * 255)))) for v in (r, g, b))  # hex


# ---- STEP (with XCAF: names, colours, assembly) -------------------------------------
def step_units(path: Path) -> tuple[str, str]:  # (unit, source): the length unit the file declares
    try:  # reader knows
        from OCP.collections import Sequence_TCollection_AsciiString as Seq  # name lists
        from OCP.STEPControl import STEPControl_Reader  # reader
        r = STEPControl_Reader()  # reader
        if r.ReadFile(str(path)).name != "IFSelect_RetDone":  # unreadable
            raise ValueError  # fall to text scan
        a, b, c = Seq(), Seq(), Seq()  # length, angle, solid angle
        r.FileUnits(a, b, c)  # ask
        if a.Length():  # declared
            name = a.Value(1).ToCString().lower()  # text
            for key, unit in (("millimet", "mm"), ("centimet", "cm"), ("metre", "m"), ("meter", "m"), ("inch", "in"), ("foot", "ft"), ("feet", "ft"), ("micro", "um")):  # known names
                if key in name:  # match
                    return unit, "file"  # found
    except Exception:  # fall back to text
        pass  # next
    try:  # scan the header text
        text = Path(path).read_text(encoding="latin-1", errors="replace")  # whole file
        if re.search(r"CONVERSION_BASED_UNIT\s*\(\s*'INCH'", text, re.I):  # inch
            return "in", "file"  # found
        if re.search(r"SI_UNIT\s*\(\s*\.MILLI\.\s*,\s*\.METRE\.", text, re.I):  # millimetre
            return "mm", "file"  # found
        if re.search(r"SI_UNIT\s*\(\s*\.CENTI\.\s*,\s*\.METRE\.", text, re.I):  # centimetre
            return "cm", "file"  # found
        if re.search(r"SI_UNIT\s*\(\s*\$\s*,\s*\.METRE\.", text, re.I):  # metre
            return "m", "file"  # found
    except OSError:  # unreadable
        pass  # assume
    return "mm", "assumed"  # default


def _colour_of(ct, label, shape=None) -> str:  # colour of a label as #RRGGBB, or ""
    from OCP.Quantity import Quantity_Color, Quantity_TOC_sRGB  # colour
    from OCP.XCAFDoc import XCAFDoc_ColorType  # kinds
    for kind in (XCAFDoc_ColorType.XCAFDoc_ColorSurf, XCAFDoc_ColorType.XCAFDoc_ColorGen):  # surface colour first
        col = Quantity_Color()  # out value
        try:  # label or shape
            ok = _s(type(ct), "GetColor")(label, kind, col) if shape is None else ct.GetColor(shape, kind, col)  # ask
        except TypeError:  # signature differs
            ok = False  # none
        if ok:  # found
            r, g, b = col.Values(Quantity_TOC_sRGB)  # sRGB 0..1
            return _hex(r, g, b)  # hex
    return ""  # none


def read_step(path: Path, units: str | None = None) -> ImportResult:  # STEP file with names, colours and assembly structure
    from OCP.IFSelect import IFSelect_RetDone  # status
    from OCP.TCollection import TCollection_ExtendedString  # names
    from OCP.TDataStd import TDataStd_Name  # name attribute
    from OCP.TDF import TDF_Label  # label
    from OCP.TDocStd import TDocStd_Document  # document
    from OCP.XCAFApp import XCAFApp_Application  # application
    from OCP.XCAFDoc import XCAFDoc_DocumentTool  # tools
    from OCP.STEPCAFControl import STEPCAFControl_Reader  # reader
    from OCP.collections import Sequence_TDF_Label as Labels  # label list
    from OCP.TopLoc import TopLoc_Location  # placement
    from OCP.TopAbs import TopAbs_FACE  # kind
    path = Path(path)  # accept strings
    unit, source = step_units(path)  # declared unit
    app = XCAFApp_Application.GetApplication_s()  # application
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))  # document
    app.InitDocument(doc)  # start it
    rd = STEPCAFControl_Reader()  # reader
    rd.SetColorMode(True)  # colours
    rd.SetNameMode(True)  # names
    rd.SetLayerMode(False)  # not needed
    if rd.ReadFile(str(path)) != IFSelect_RetDone:  # unreadable
        raise FeatureError(f"Could not read STEP file {path.name} (not a STEP file, or damaged)")  # clear error
    if not rd.Transfer(doc):  # nothing converted
        raise FeatureError(f"STEP file {path.name} has no geometry the CAD kernel could convert")  # clear error
    shapes = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())  # structure
    colours = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())  # colours
    parts: list[Part] = []  # result

    def name_of(label) -> str:  # label name or ""
        n = TDataStd_Name()  # attribute
        return n.Get().ToExtString() if label.FindAttribute(TDataStd_Name.GetID_s(), n) else ""  # text

    def leaf(label, loc, trail: str, inherited: str) -> None:  # collect one simple shape
        shape = _s(type(shapes), "GetShape")(label)  # its geometry
        if shape is None or shape.IsNull():  # empty
            return  # skip
        shape = shape.Moved(loc) if not loc.IsIdentity() else shape  # into world coordinates
        nm = name_of(label) or Path(path).stem  # name
        part = Part(nm, shape, _colour_of(colours, label) or inherited, [], f"{trail}/{nm}".lstrip("/"))  # record
        sub = Labels()  # sub-shape labels (faces with their own colour)
        try:  # not every kernel build lists them
            _s(type(shapes), "GetSubShapes")(label, sub)  # ask
        except Exception:  # none
            sub = Labels()  # empty
        for i in range(1, sub.Length() + 1):  # each coloured sub-shape
            sl = sub.Value(i)  # label
            c = _colour_of(colours, sl)  # colour
            sh = _s(type(shapes), "GetShape")(sl)  # shape
            if c and sh is not None and not sh.IsNull() and sh.ShapeType() == TopAbs_FACE:  # a coloured face
                part.face_colours.append((sh.Moved(loc) if not loc.IsIdentity() else sh, c))  # keep
        parts.append(part)  # collected

    def walk(label, loc, trail: str, inherited: str) -> None:  # follow assembly links down to the simple shapes
        if _s(type(shapes), "IsAssembly")(label):  # an assembly
            nm = name_of(label)  # its name
            colour = _colour_of(colours, label) or inherited  # colour handed down
            comps = Labels()  # components
            _s(type(shapes), "GetComponents")(label, comps)  # list
            for i in range(1, comps.Length() + 1):  # each
                walk(comps.Value(i), loc, f"{trail}/{nm}" if nm else trail, colour)  # deeper
        elif _s(type(shapes), "IsReference")(label):  # an instance: placement plus the shape it points to
            ref = TDF_Label()  # target
            _s(type(shapes), "GetReferredShape")(label, ref)  # follow
            here = loc.Multiplied(_s(type(shapes), "GetLocation")(label))  # accumulated placement
            walk(ref, here, trail, _colour_of(colours, label) or inherited)  # target
        else:  # a simple shape
            leaf(label, loc, trail, inherited)  # collect

    free = Labels()  # top-level shapes
    shapes.GetFreeShapes(free)  # list
    for i in range(1, free.Length() + 1):  # each
        walk(free.Value(i), TopLoc_Location(), "", "")  # recurse
    if not parts:  # nothing usable
        raise FeatureError(f"STEP file {path.name} contains no solids or surfaces")  # clear error
    factor = UNIT_MM[units] / UNIT_MM.get(unit, 1.0) if units else 1.0  # user says the declared unit is wrong: rescale from what the reader produced (millimetres)
    res = ImportResult("STEP", path.stem, None, parts, units=unit, unit_source=source)  # record
    if units:  # explicit override: treat the numbers as if they were in this unit
        res.units, res.unit_source, res.scale = units, "user", UNIT_MM[units] / (UNIT_MM.get(unit, 1.0) if source == "file" else 1.0)  # correction factor
        for p in parts:  # rescale everything
            p.shape = scale_shape(p.shape, res.scale)  # shape
            p.face_colours = [(scale_shape(f, res.scale), c) for f, c in p.face_colours]  # coloured faces
    res.is_assembly = len(parts) > 1  # several bodies
    res.shape = parts[0].shape if len(parts) == 1 else _compound([p.shape for p in parts])  # one shape
    return res  # done


# ---- IGES and BREP ------------------------------------------------------------------
def read_iges(path: Path) -> ImportResult:  # IGES file
    from OCP.IFSelect import IFSelect_RetDone  # status
    from OCP.IGESControl import IGESControl_Reader  # reader
    path = Path(path)  # accept strings
    r = IGESControl_Reader()  # reader
    if r.ReadFile(str(path)) != IFSelect_RetDone:  # unreadable
        raise FeatureError(f"Could not read IGES file {path.name}")  # clear error
    r.TransferRoots()  # convert (units converted to mm by the reader)
    shape = r.OneShape()  # shape
    if shape.IsNull():  # nothing
        raise FeatureError(f"IGES file {path.name} has no geometry the CAD kernel could convert")  # clear error
    res = ImportResult("IGES", path.stem, shape, [Part(path.stem, shape)], units="mm", unit_source="file")  # record
    res.warnings.append("IGES often carries surfaces without a solid: use Check and heal to sew them into a solid.")  # honest note
    return res  # done


def read_brep(path: Path) -> object:  # OpenCASCADE BREP file -> shape
    from OCP.BRep import BRep_Builder  # builder
    from OCP.BRepTools import BRepTools  # reader
    from OCP.TopoDS import TopoDS_Shape  # shape
    shape = TopoDS_Shape()  # empty
    if not _s(BRepTools, "Read")(shape, str(path), BRep_Builder()) or shape.IsNull():  # failed
        raise FeatureError(f"Could not read BREP file {Path(path).name}")  # clear error
    return shape  # shape


def write_brep(shape, path: Path) -> None:  # BREP file
    from OCP.BRepTools import BRepTools  # writer
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    if not _s(BRepTools, "Write")(shape, str(path)):  # failed
        raise FeatureError(f"Could not write BREP file {Path(path).name}")  # clear error


# ---- triangle meshes ----------------------------------------------------------------
def norm_hex(c) -> str:  # "#RRGGBB" in capitals from "#rrggbb", "#RRGGBBAA" or "" (anything else gives "")
    c = (c or "").strip()  # text
    if len(c) in (7, 9) and c[0] == "#" and all(ch in "0123456789abcdefABCDEF" for ch in c[1:]):  # a hex colour
        return c[:7].upper()  # drop alpha
    return ""  # none


def _rgb_hex(r: float, g: float, b: float) -> str:  # 0..1 floats -> "#RRGGBB"
    return "#%02X%02X%02X" % tuple(max(0, min(255, round(v * 255))) for v in (r, g, b))  # text


def read_obj_colours(path: Path) -> tuple[list, list]:  # (triangles, colour of each triangle as "#RRGGBB" or "") from an OBJ and the MTL file it names (Kd colours)
    path = Path(path)  # accept strings
    verts: list = []  # points
    tris: list = []  # result
    cols: list = []  # per-triangle colour
    materials: dict = {}  # name -> "#RRGGBB"
    current = ""  # active material colour
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():  # each line
        parts = line.split()  # words
        if not parts:  # blank
            continue  # skip
        if parts[0] == "mtllib" and len(parts) >= 2:  # colour library next to the file
            mtl = path.parent / " ".join(parts[1:])  # its path
            try:  # a missing library only loses colours
                name = ""  # material being read
                for ml in mtl.read_text(encoding="utf-8", errors="replace").splitlines():  # each MTL line
                    w = ml.split()  # words
                    if not w:  # blank
                        continue  # skip
                    if w[0] == "newmtl" and len(w) >= 2:  # new material
                        name = " ".join(w[1:])  # its name
                    elif w[0] == "Kd" and len(w) >= 4 and name:  # diffuse colour
                        materials[name] = _rgb_hex(float(w[1]), float(w[2]), float(w[3]))  # keep
            except (OSError, ValueError):  # unreadable
                pass  # no colours
        elif parts[0] == "usemtl" and len(parts) >= 2:  # switch material
            current = materials.get(" ".join(parts[1:]), "")  # its colour
        elif parts[0] == "v" and len(parts) >= 4:  # vertex
            verts.append((float(parts[1]), float(parts[2]), float(parts[3])))  # keep
        elif parts[0] == "f" and len(parts) >= 4:  # face
            idx = []  # vertex numbers
            for tok in parts[1:]:  # each corner
                i = int(tok.split("/")[0])  # vertex number (1-based, negative counts from the end)
                idx.append(i - 1 if i > 0 else len(verts) + i)  # zero-based
            for k in range(1, len(idx) - 1):  # fan
                tris.append((verts[idx[0]], verts[idx[k]], verts[idx[k + 1]]))  # triangle
                cols.append(current)  # its colour
    return tris, cols  # result


def read_obj(path: Path) -> list:  # triangles from a Wavefront OBJ (polygons are fanned)
    return read_obj_colours(path)[0]  # triangles only


_3MF_UNITS = {"micron": 0.001, "millimeter": 1.0, "centimeter": 10.0, "inch": 25.4, "foot": 304.8, "meter": 1000.0}  # 3MF unit names -> mm


def read_3mf(path: Path) -> tuple[list, str]:  # triangles (millimetres) and the file's unit name
    tris, _cols, unit = read_3mf_colours(path)  # geometry
    return tris, unit  # without colours


def read_3mf_colours(path: Path) -> tuple[list, list, str]:  # triangles (millimetres), the colour of each ("#RRGGBB" or "") from base materials and colour groups, and the unit name
    with zipfile.ZipFile(path) as z:  # container
        model = next((n for n in z.namelist() if n.lower().endswith(".model")), None)  # the model part
        if model is None:  # nothing
            raise FeatureError(f"{Path(path).name} is not a valid 3MF file (no model part)")  # clear error
        root = ET.fromstring(z.read(model))  # XML
    unit = root.get("unit", "millimeter")  # declared unit
    factor = _3MF_UNITS.get(unit, 1.0)  # to mm
    ns = root.tag.split("}")[0] + "}" if root.tag.startswith("{") else ""  # namespace
    objects: dict = {}  # id -> ("mesh", tris, colours) or ("comp", [(id, matrix)])
    palettes: dict = {}  # resource id -> list of "#RRGGBB" (base materials and colour groups)
    for el in root.iter():  # every element
        tag = el.tag.split("}")[-1]  # name without namespace
        if tag == "basematerials":  # material list
            palettes[el.get("id")] = [norm_hex(b.get("displaycolor")) for b in el if b.tag.split("}")[-1] == "base"]  # colours
        elif tag == "colorgroup":  # colour list of the materials extension
            palettes[el.get("id")] = [norm_hex(c.get("color")) for c in el if c.tag.split("}")[-1] == "color"]  # colours

    def pick(pid, index) -> str:  # a palette entry
        pal = palettes.get(pid)  # list
        try:  # missing or out of range means no colour
            return pal[int(index)] if pal is not None else ""  # colour
        except (TypeError, ValueError, IndexError):  # bad number
            return ""  # none

    def matrix(text: str | None):  # 3MF transform "m00 m01 m02 m10 ... m30 m31 m32"
        if not text:  # none
            return None  # identity
        v = [float(x) for x in text.split()]  # twelve numbers
        return v if len(v) == 12 else None  # valid or ignore

    def apply(m, p):  # row-vector transform
        if m is None:  # identity
            return p  # same
        return (p[0] * m[0] + p[1] * m[3] + p[2] * m[6] + m[9], p[0] * m[1] + p[1] * m[4] + p[2] * m[7] + m[10], p[0] * m[2] + p[1] * m[5] + p[2] * m[8] + m[11])  # moved point

    for obj in root.iter(ns + "object"):  # each object
        oid = obj.get("id")  # number
        mesh = obj.find(ns + "mesh")  # geometry
        if mesh is not None:  # triangles
            vs = [(float(v.get("x")), float(v.get("y")), float(v.get("z"))) for v in mesh.iter(ns + "vertex")]  # points
            tr, tc = [], []  # triangles and their colours
            base = pick(obj.get("pid"), obj.get("pindex"))  # colour of the whole object
            for t in mesh.iter(ns + "triangle"):  # each triangle
                tr.append((vs[int(t.get("v1"))], vs[int(t.get("v2"))], vs[int(t.get("v3"))]))  # corners
                own = pick(t.get("pid") or obj.get("pid"), t.get("p1")) if t.get("p1") is not None else ""  # its own colour
                tc.append(own or base)  # own colour first, then the object's
            objects[oid] = ("mesh", tr, tc)  # keep
        else:  # components
            comps = obj.find(ns + "components")  # list
            objects[oid] = ("comp", [(c.get("objectid"), matrix(c.get("transform"))) for c in (comps.iter(ns + "component") if comps is not None else [])])  # references

    def expand(oid: str, m, depth: int = 0) -> list:  # (triangle, colour) pairs of an object with its transforms
        entry = objects.get(oid, ("mesh", [], []))  # entry
        if entry[0] == "mesh":  # leaf
            return [(tuple(apply(m, p) for p in t) if m else t, c) for t, c in zip(entry[1], entry[2])]  # moved
        out: list = []  # result
        if depth > 8:  # runaway reference
            return out  # stop
        for cid, cm in entry[1]:  # each component
            sub = expand(cid, cm, depth + 1)  # its triangles
            out += [(tuple(apply(m, p) for p in t), c) for t, c in sub] if m else sub  # moved by the parent
        return out  # triangles

    pairs: list = []  # result
    items = list(root.iter(ns + "item"))  # build items
    for it in items or [type("I", (), {"get": lambda self, k, d=None: {"objectid": o}.get(k, d)})() for o in objects]:  # no build section: take everything
        pairs += expand(it.get("objectid"), matrix(it.get("transform")))  # triangles
    return [tuple(tuple(c * factor for c in p) for p in t) for t, _c in pairs], [c for _t, c in pairs], unit  # millimetres


def weld_mesh(tris: list, tol: float = 1e-5) -> tuple[list, list]:  # unique vertices and index triangles (degenerate ones dropped)
    index: dict = {}  # rounded point -> number
    verts: list = []  # points
    out: list = []  # triangles as index triples
    inv = 1.0 / tol  # rounding factor
    for t in tris:  # each
        ids = []  # corner numbers
        for p in t:  # each corner
            key = (round(p[0] * inv), round(p[1] * inv), round(p[2] * inv))  # grid cell
            if key not in index:  # new
                index[key] = len(verts)  # number
                verts.append((float(p[0]), float(p[1]), float(p[2])))  # keep
            ids.append(index[key])  # number
        if len(set(ids)) == 3:  # not collapsed
            out.append(tuple(ids))  # keep
    return verts, out  # result


def _sub(a, b):  # vector difference
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])  # tuple


def _cross(a, b):  # cross product
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])  # tuple


def _dot(a, b) -> float:  # dot product
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]  # number


def mesh_volume(tris: list) -> float:  # signed volume of a closed triangle mesh, mm^3 (positive when the normals point out)
    return sum(_dot(t[0], _cross(t[1], t[2])) for t in tris) / 6.0  # divergence theorem


def mesh_bbox(tris: list) -> tuple:  # xmin, ymin, zmin, xmax, ymax, zmax
    pts = [p for t in tris for p in t]  # all corners
    return tuple(min(p[i] for p in pts) for i in range(3)) + tuple(max(p[i] for p in pts) for i in range(3))  # six numbers


def mesh_to_solid(tris: list, max_faces: int = MAX_MESH_FACES, tol: float = 1e-5):  # (solid or None, reason): closed triangle mesh -> B-rep with coplanar triangles merged
    verts, idx = weld_mesh(tris, tol)  # shared vertices
    if len(idx) < 4:  # not a body
        return None, "the mesh has fewer than 4 triangles"  # reason
    edge_users: dict = {}  # undirected edge -> triangle numbers
    for ti, (a, b, c) in enumerate(idx):  # each
        for u, v in ((a, b), (b, c), (c, a)):  # its edges
            edge_users.setdefault((min(u, v), max(u, v)), []).append(ti)  # register
    bad = sum(1 for users in edge_users.values() if len(users) != 2)  # open or non-manifold edges
    if bad:  # not closed
        return None, f"the mesh is not closed ({bad} edges are not shared by exactly two triangles)"  # reason
    idx = _orient_consistently(idx, edge_users)  # same winding everywhere
    if idx is None:  # not orientable
        return None, "the mesh cannot be oriented consistently (a Moebius-like or self-touching surface)"  # reason
    if mesh_volume([(verts[a], verts[b], verts[c]) for a, b, c in idx]) < 0:  # inside out
        idx = [(a, c, b) for a, b, c in idx]  # flip all
    regions = _coplanar_regions(verts, idx, edge_users)  # merge flat neighbours
    if len(regions) > max_faces:  # too many for a reasonable B-rep
        return None, f"the mesh still has {len(regions)} flat regions after merging coplanar triangles (limit {max_faces}); it is a curved or organic surface"  # reason
    from OCP.BRepBuilderAPI import BRepBuilderAPI_MakeFace, BRepBuilderAPI_MakePolygon, BRepBuilderAPI_MakeSolid, BRepBuilderAPI_Sewing  # builders
    from OCP.gp import gp_Pnt  # point
    from OCP.ShapeFix import ShapeFix_Solid  # solid builder
    from OCP.TopAbs import TopAbs_SHELL  # kind
    from OCP.TopExp import TopExp_Explorer  # walker
    sew = BRepBuilderAPI_Sewing(max(tol * 10, 1e-6))  # joins the faces
    for loops in regions:  # each flat region
        outer, holes = loops  # its boundary
        try:  # a bad loop skips that region and the shell check below reports it
            def wire(loop):  # closed polygon through the vertices
                poly = BRepBuilderAPI_MakePolygon()  # builder
                for vi in loop:  # each corner
                    poly.Add(gp_Pnt(*verts[vi]))  # point
                poly.Close()  # close
                return poly.Wire()  # wire
            mk = BRepBuilderAPI_MakeFace(wire(outer), True)  # face on the loop's plane
            for h in holes:  # inner loops
                mk.Add(wire(h))  # hole
            sew.Add(mk.Face())  # collect
        except Exception:  # degenerate loop
            return None, "a flat region could not be turned into a face (degenerate outline)"  # reason
    sew.Perform()  # sew
    ex = TopExp_Explorer(sew.SewedShape(), TopAbs_SHELL)  # find the shell
    if not ex.More():  # no shell
        return None, "the faces could not be sewn into a shell"  # reason
    shell = _cast("Shell", ex.Current())  # the shell
    solid = ShapeFix_Solid().SolidFromShell(shell)  # solid with the right orientation
    if solid is None or solid.IsNull():  # failed
        solid = BRepBuilderAPI_MakeSolid(shell).Solid()  # plain
    if volume(solid) < 0:  # inside out
        solid = solid.Reversed()  # flip
    if volume(solid) <= 0:  # empty
        return None, "the sewn shell has no volume"  # reason
    return solid, ""  # ok


def _orient_consistently(idx: list, edge_users: dict):  # flip triangles so every shared edge is used once in each direction; None when impossible
    flipped = [False] * len(idx)  # per triangle
    seen = [False] * len(idx)  # visited
    tri = lambda i: (idx[i][0], idx[i][2], idx[i][1]) if flipped[i] else idx[i]  # current winding
    for start in range(len(idx)):  # every component of the mesh
        if seen[start]:  # done
            continue  # next
        seen[start] = True  # begin
        stack = [start]  # work list
        while stack:  # walk
            i = stack.pop()  # current
            a, b, c = tri(i)  # its corners
            for u, v in ((a, b), (b, c), (c, a)):  # directed edges
                for j in edge_users[(min(u, v), max(u, v))]:  # triangles on this edge
                    if j == i:  # itself
                        continue  # skip
                    ja, jb, jc = tri(j)  # neighbour corners
                    uses_same_direction = (u, v) in ((ja, jb), (jb, jc), (jc, ja))  # would be wrong
                    if not seen[j]:  # first visit: fix it
                        if uses_same_direction:  # flip it
                            flipped[j] = not flipped[j]  # flip
                        seen[j] = True  # done
                        stack.append(j)  # continue from it
                    elif uses_same_direction:  # already placed and inconsistent: not orientable
                        return None  # give up
    return [tri(i) for i in range(len(idx))]  # oriented


def _coplanar_regions(verts: list, idx: list, edge_users: dict) -> list:  # [(outer loop, [hole loops])] of vertex numbers, one per flat region
    normals = []  # unit normal per triangle
    for a, b, c in idx:  # each
        n = _cross(_sub(verts[b], verts[a]), _sub(verts[c], verts[a]))  # normal
        ln = math.sqrt(_dot(n, n)) or 1.0  # length
        normals.append((n[0] / ln, n[1] / ln, n[2] / ln))  # unit
    region = [-1] * len(idx)  # region of each triangle
    regions: list = []  # triangle lists
    for s in range(len(idx)):  # each unvisited triangle starts a region
        if region[s] != -1:  # done
            continue  # next
        region[s] = len(regions)  # new region
        members, stack = [s], [s]  # contents and work list
        while stack:  # grow
            i = stack.pop()  # current
            a, b, c = idx[i]  # corners
            for u, v in ((a, b), (b, c), (c, a)):  # edges
                for j in edge_users[(min(u, v), max(u, v))]:  # neighbours
                    if region[j] == -1 and _dot(normals[i], normals[j]) > 1 - 1e-9:  # coplanar neighbour (the edge is shared, so the plane is the same)
                        region[j] = region[s]  # join
                        members.append(j)  # keep
                        stack.append(j)  # continue
        regions.append(members)  # done
    out: list = []  # result
    for ri, members in enumerate(regions):  # each region
        directed: dict = {}  # start vertex -> end vertices of boundary edges
        for i in members:  # its triangles
            a, b, c = idx[i]  # corners
            for u, v in ((a, b), (b, c), (c, a)):  # directed edges
                other = [j for j in edge_users[(min(u, v), max(u, v))] if j != i]  # the triangle across
                if other and region[other[0]] != ri:  # boundary of the region
                    directed.setdefault(u, []).append(v)  # remember
        loops: list = []  # closed chains
        while directed:  # chain them
            start = next(iter(directed))  # any
            loop, cur = [start], start  # chain so far
            while True:  # follow
                nxt = directed[cur].pop()  # next vertex
                if not directed[cur]:  # used up
                    del directed[cur]  # drop
                if nxt == start:  # closed
                    break  # done
                loop.append(nxt)  # extend
                cur = nxt  # move
                if cur not in directed:  # dead end (should not happen in a closed mesh)
                    break  # give up
            if len(loop) >= 3:  # usable
                loops.append(loop)  # keep
        if not loops:  # nothing
            continue  # skip
        n = normals[members[0]]  # region normal
        ax = (1.0, 0.0, 0.0) if abs(n[0]) < 0.9 else (0.0, 1.0, 0.0)  # helper axis
        u = _cross(n, ax)  # in-plane x
        lu = math.sqrt(_dot(u, u))  # length
        u = (u[0] / lu, u[1] / lu, u[2] / lu)  # unit
        w = _cross(n, u)  # in-plane y

        def area(loop):  # signed area in the plane (positive anticlockwise seen from the normal)
            pts = [(_dot(verts[i], u), _dot(verts[i], w)) for i in loop]  # 2D
            return sum(pts[k][0] * pts[(k + 1) % len(pts)][1] - pts[(k + 1) % len(pts)][0] * pts[k][1] for k in range(len(pts))) / 2  # shoelace
        areas = [area(lp) for lp in loops]  # per loop
        outers = [lp for lp, a in zip(loops, areas) if a > 0]  # outlines
        holes = [lp for lp, a in zip(loops, areas) if a < 0]  # holes
        for k, o in enumerate(outers):  # each outline (a pinched region gives several)
            out.append((o, holes if k == 0 else []))  # holes go with the first
    return out  # regions


# ---- tessellation for export --------------------------------------------------------
def mesh_of(shape, deflection: float = 0.05) -> tuple[list, list]:  # (vertices, triangles as index triples) with shared vertices across faces
    from OCP.BRep import BRep_Tool  # triangulation
    from OCP.BRepMesh import BRepMesh_IncrementalMesh  # mesher
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    from OCP.TopLoc import TopLoc_Location  # placement
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.3, True)  # mesh it (angular 0.3 rad keeps arcs round)
    tris: list = []  # triangles as point triples
    for face in _faces(shape):  # each face
        loc = TopLoc_Location()  # placement
        tri = _s(BRep_Tool, "Triangulation")(face, loc)  # mesh
        if tri is None:  # not meshed
            continue  # skip
        trsf = loc.Transformation()  # placement
        nodes = [_xyz(tri.Node(k).Transformed(trsf)) for k in range(1, tri.NbNodes() + 1)]  # points
        flip = face.Orientation() == TopAbs_REVERSED  # keep outward winding
        for k in range(1, tri.NbTriangles() + 1):  # each
            a, b, c = (tri.Triangle(k).Value(j) - 1 for j in (1, 2, 3))  # corners
            if flip:  # reversed face
                b, c = c, b  # swap
            tris.append((nodes[a], nodes[b], nodes[c]))  # keep
    return weld_mesh(tris, 1e-6)  # shared vertices


def _dominant(cols: list) -> str:  # the most common non-empty colour
    count: dict = {}  # colour -> triangles
    for c in cols:  # each
        if c:  # coloured
            count[c] = count.get(c, 0) + 1  # tally
    return max(count, key=count.get) if count else ""  # winner


def _mesh_colours_to_part(part, tris: list, cols: list) -> str:  # give the solid made from a coloured mesh its colours: the main colour for the body, other colours on the flat faces whose triangles carry them (by majority). Returns a note for the user, or "".
    if not cols or not any(cols):  # no colours in the file
        return ""  # nothing
    main = _dominant(cols)  # body colour
    part.colour = main  # whole body
    if len(set(cols)) <= 1:  # one colour only
        return f"Colour {main} read from the file."  # done
    faces = _faces(part.shape)  # solid faces
    if len(faces) * len(tris) > 4_000_000:  # too slow in plain Python
        return f"The mesh has several colours; the whole body was given the main one ({main}) because it is too large to match colours to faces."  # honest note
    from .interop_recognize import face_mid  # outward normal and a point of a face
    cen, nrm = [], []  # per triangle centre and unit normal
    for t in tris:  # each triangle
        n = _cross(_sub(t[1], t[0]), _sub(t[2], t[0]))  # normal
        ln = math.sqrt(_dot(n, n)) or 1.0  # length
        nrm.append((n[0] / ln, n[1] / ln, n[2] / ln))  # unit
        cen.append(tuple(sum(t[k][i] for k in range(3)) / 3 for i in range(3)))  # centre
    given = 0  # faces with another colour
    for face in faces:  # each solid face
        try:  # curved faces are skipped
            pt, n = face_mid(face)  # a point and normal
        except Exception:  # not usable
            continue  # next
        x0, y0, z0, x1, y1, z1 = exact_bbox(face)  # extent
        tol = 1e-3 + 1e-4 * max(x1 - x0, y1 - y0, z1 - z0)  # slack
        votes: dict = {}  # colour -> triangles
        for i, c in enumerate(cen):  # each triangle
            if _dot(nrm[i], n) < 0.9999 or abs(_dot(_sub(c, pt), n)) > tol:  # not in this plane
                continue  # next
            if x0 - tol <= c[0] <= x1 + tol and y0 - tol <= c[1] <= y1 + tol and z0 - tol <= c[2] <= z1 + tol:  # inside the face's box
                votes[cols[i]] = votes.get(cols[i], 0) + 1  # vote
        if votes:  # triangles found
            win = max(votes, key=votes.get)  # majority
            if win and win != main:  # differs from the body colour
                part.face_colours.append((face, win))  # keep
                given += 1  # count
    return f"Colours read from the file: body {main}, {given} face(s) in other colours (a flat face takes the majority colour of its triangles)."  # note


# ---- the generic importer -----------------------------------------------------------
def detect_format(path: Path) -> str:  # format from the file suffix
    fmt = IMPORT_FORMATS.get(Path(path).suffix.lower())  # lookup
    if fmt is None:  # unknown
        raise FeatureError(f"Cannot import '{Path(path).suffix}' files. Supported: STEP, IGES, BREP, STL, OBJ, 3MF (and DXF for sketches).")  # clear error
    return fmt  # format


def import_file(path: Path, units: str | None = None, heal: bool = False, mesh_to_brep: bool = True, mesh_primitives: bool = False) -> ImportResult:  # read any supported 3D file
    from . import cad  # STL reader
    path = Path(path)  # accept strings
    if not path.exists():  # missing
        raise FeatureError(f"File not found: {path}")  # clear error
    if units is not None and units not in UNIT_MM:  # nonsense
        raise FeatureError(f"Unit must be one of {', '.join(UNIT_MM)}")  # clear error
    fmt = detect_format(path)  # which reader
    if fmt == "STEP":  # exact geometry with structure
        res = read_step(path, units)  # read
    elif fmt == "IGES":  # exact geometry
        res = read_iges(path)  # read
        if units:  # user override
            res.scale, res.units, res.unit_source = UNIT_MM[units], units, "user"  # note
            res.shape = scale_shape(res.shape, res.scale)  # apply
            res.parts[0].shape = res.shape  # same shape
    elif fmt == "BREP":  # exact geometry, no units in the format
        shape = read_brep(path)  # read
        res = ImportResult("BREP", path.stem, shape, [Part(path.stem, shape)], units="mm", unit_source="assumed")  # record
        res.warnings.append("BREP files carry no unit; millimetres assumed.")  # honest note
        if units:  # override
            res.scale, res.units, res.unit_source = UNIT_MM[units], units, "user"  # note
            res.shape = res.parts[0].shape = scale_shape(shape, res.scale)  # apply
    else:  # triangle meshes
        tri_cols: list = []  # colour of each triangle (OBJ with MTL, 3MF materials)
        if fmt == "STL":  # STL
            tris, unit, src = cad.read_stl(path), "mm", "assumed"  # triangles
        elif fmt == "OBJ":  # OBJ
            (tris, tri_cols), unit, src = read_obj_colours(path), "mm", "assumed"  # triangles
        else:  # 3MF knows its unit
            tris, tri_cols, unit_name = read_3mf_colours(path)  # triangles in mm
            unit, src = {"micron": "um", "millimeter": "mm", "centimeter": "cm", "inch": "in", "foot": "ft", "meter": "m"}.get(unit_name, "mm"), "file"  # unit
        if not tris:  # empty
            raise FeatureError(f"{path.name} contains no triangles")  # clear error
        res = ImportResult(fmt, path.stem, None, [], units=unit, unit_source=src)  # record
        if units:  # user override: numbers are in this unit (3MF values are already millimetres)
            f = UNIT_MM[units] if fmt != "3MF" else UNIT_MM[units] / UNIT_MM.get(unit, 1.0)  # factor
            tris = [tuple(tuple(c * f for c in p) for p in t) for t in tris]  # rescale
            res.units, res.unit_source, res.scale = units, "user", f  # note
        if src == "assumed" and not units:  # no unit information
            res.warnings.append(f"{fmt} files carry no unit; millimetres assumed.")  # honest note
        res.mesh = tris  # triangles kept for display
        solid, reason = mesh_to_solid(tris) if mesh_to_brep else (None, "conversion switched off")  # try a solid
        prim_note = ""  # what the cylinder step did
        if solid is not None and mesh_primitives:  # rebuild holes and pins as true cylinders
            from .interop_mesh import mesh_to_solid_with_cylinders  # cylinder detection
            better, prim_note, _found, done = mesh_to_solid_with_cylinders(tris)  # again, with primitives
            if better is not None and done:  # something was replaced
                solid = better  # use it
        if solid is not None:  # converted
            part = Part(path.stem, solid)  # solid body
            res.shape, res.parts = solid, [part]  # keep
            note = _mesh_colours_to_part(part, tris, tri_cols)  # file colours onto the solid
            if note:  # something to say
                res.warnings.append(note)  # tell
            if prim_note:  # cylinder step
                res.warnings.append(prim_note)  # tell
            res.warnings.append(f"Mesh converted to a solid with {count(solid, 'face')} flat faces (coplanar triangles merged). Curved surfaces are facets, not true cylinders (import with cylinder detection to rebuild round holes and pins).")  # honest note
        else:  # reference mesh only
            res.warnings.append(f"Kept as a reference mesh (not editable): {reason}.")  # honest note
            res.colour = _dominant(tri_cols)  # one colour for the whole reference mesh
    if res.shape is not None:  # a B-rep exists
        res.health = check(res.shape)  # always report
        if heal and not (res.health.valid and res.health.free_edges == 0):  # needs fixing
            res.shape, res.health = heal_shape(res.shape)  # fix
            res.parts = [Part(res.name, res.shape)] if len(res.parts) == 1 else res.parts  # keep parts
        res.warnings += [m for m in res.health.messages if m not in res.warnings]  # report findings
    return res  # done


# ---- checking and healing -----------------------------------------------------------
def free_edge_count(shape) -> int:  # edges used by exactly one face (a watertight solid has none)
    from OCP.BRep import BRep_Tool  # edge facts
    from OCP.TopAbs import TopAbs_EDGE, TopAbs_FACE  # kinds
    from OCP.TopExp import TopExp  # map builder
    try:  # the map class name differs between releases
        from OCP.collections import IndexedDataMap_TopoDS_Shape_List_TopoDS_Shape_TopTools_ShapeMapHasher as Map  # OCP 8
    except ImportError:  # OCP 7
        from OCP.TopTools import TopTools_IndexedDataMapOfShapeListOfShape as Map  # older name
    m = Map()  # edge -> faces
    TopExp.MapShapesAndAncestors_s(shape, TopAbs_EDGE, TopAbs_FACE, m)  # fill
    free = 0  # result
    for i in range(1, m.Extent() + 1):  # each edge
        edge = _cast("Edge", m.FindKey(i))  # the edge
        if _s(BRep_Tool, "Degenerated")(edge):  # pole of a sphere or cone: not a real edge
            continue  # skip
        faces: list = []  # distinct faces
        for f in m.FindFromIndex(i):  # users
            if not any(f.IsSame(g) for g in faces):  # new
                faces.append(f)  # keep
        if len(faces) == 1 and not _s(BRep_Tool, "IsClosed")(edge, _cast("Face", faces[0])):  # one face, not a seam
            free += 1  # open edge
    return free  # count


def check(shape) -> HealthReport:  # BRepCheck, counts, free edges, tolerance and small edges
    from OCP.BRep import BRep_Tool  # tolerances
    from OCP.BRepCheck import BRepCheck_Analyzer  # checker
    from OCP.GProp import GProp_GProps  # properties
    from OCP.BRepGProp import BRepGProp  # properties
    valid = BRepCheck_Analyzer(shape).IsValid()  # topology and geometry consistent
    edges = _edges(shape)  # edges
    from OCP.TopAbs import TopAbs_VERTEX  # kind
    from .features import _unique  # distinct explorer
    verts = _unique(shape, TopAbs_VERTEX, "Vertex")  # vertices
    tol = max([_s(BRep_Tool, "Tolerance")(e) for e in edges] + [_s(BRep_Tool, "Tolerance")(v) for v in verts] + [0.0])  # largest
    small = 0  # short edges
    for e in edges:  # each
        props = GProp_GProps()  # container
        _s(BRepGProp, "LinearProperties")(e, props)  # length
        if props.Mass() < 1e-4 and not _s(BRep_Tool, "Degenerated")(e):  # tiny
            small += 1  # count
    free = free_edge_count(shape)  # open edges
    n_solid = count(shape, "solid")  # solids
    rep = HealthReport(valid, n_solid, count(shape, "shell"), count(shape, "face"), len(edges), len(verts), free, float(tol), small, volume(shape) if n_solid else 0.0)  # record
    if not valid:  # BRepCheck failed
        rep.messages.append("The CAD kernel's validity check fails: some faces or edges are inconsistent (use Check and heal).")  # message
    if free:  # open
        rep.messages.append(f"{free} open edge(s): the faces do not close into a watertight solid (sewing may close gaps up to the tolerance).")  # message
    if not n_solid:  # surfaces only
        rep.messages.append("No solid in the file, only faces or shells: mass, cuts and holes need a solid.")  # message
    if tol > 0.1:  # sloppy file
        rep.messages.append(f"Largest tolerance in the file is {tol:.3g} mm: gaps this big were accepted by the exporter.")  # message
    if small:  # tiny edges
        rep.messages.append(f"{small} edge(s) shorter than 0.0001 mm: these often break fillets and booleans.")  # message
    return rep  # report


def heal_shape(shape, sew_tol: float | None = None, unify: bool = False) -> tuple[object, HealthReport]:  # sew gaps, fix with ShapeFix, make a solid from a closed shell; returns the new shape and its report (fixes listed)
    from OCP.BRepBuilderAPI import BRepBuilderAPI_Sewing  # sewing
    from OCP.ShapeFix import ShapeFix_Shape  # fixer
    from OCP.TopAbs import TopAbs_FACE, TopAbs_SHELL, TopAbs_SOLID  # kinds
    from OCP.TopExp import TopExp_Explorer  # walker
    before = check(shape)  # state at the start
    fixes: list[str] = []  # log
    diag = math.sqrt(sum((bbox(shape)[i + 3] - bbox(shape)[i]) ** 2 for i in range(3))) or 1.0  # size
    tol = sew_tol if sew_tol is not None else max(1e-4, min(before.max_tolerance * 2, diag * 1e-3))  # sewing tolerance: tied to the file's own tolerance, capped at 0.1 % of the size
    out = shape  # working copy
    if before.free_edges or not before.solids:  # open: sew the faces together
        sew = BRepBuilderAPI_Sewing(tol)  # builder
        ex = TopExp_Explorer(out, TopAbs_FACE)  # every face
        while ex.More():  # add
            sew.Add(ex.Current())  # face
            ex.Next()  # next
        sew.Perform()  # sew
        out = sew.SewedShape()  # result
        fixes.append(f"Sewed faces with tolerance {tol:.3g} mm ({sew.NbFreeEdges()} free edges left)")  # log
    fix = ShapeFix_Shape(out)  # general repair
    fix.Perform()  # run
    out = fix.Shape()  # fixed
    fixes.append("Ran ShapeFix (wires, faces, edge geometry, orientation)")  # log
    if count(out, "solid") == 0:  # still no solid: close the shell
        shells = []  # shells found
        ex = TopExp_Explorer(out, TopAbs_SHELL)  # walk
        while ex.More():  # each
            shells.append(_cast("Shell", ex.Current()))  # keep
            ex.Next()  # next
        from OCP.ShapeFix import ShapeFix_Solid  # solid builder
        solids = []  # made
        for sh in shells:  # each shell
            if free_edge_count(sh) == 0:  # closed
                s = ShapeFix_Solid().SolidFromShell(sh)  # solid
                if s is not None and not s.IsNull() and volume(s) < 0:  # inside out
                    s = s.Reversed()  # flip
                if s is not None and not s.IsNull():  # made
                    solids.append(s)  # keep
        if solids:  # got some
            out = solids[0] if len(solids) == 1 else _compound(solids)  # result
            fixes.append(f"Made {len(solids)} solid(s) from closed shells")  # log
    if unify:  # merge faces that were split by the exporter
        from OCP.ShapeUpgrade import ShapeUpgrade_UnifySameDomain  # merger
        u = ShapeUpgrade_UnifySameDomain(out, True, True, True)  # faces, edges, planes only
        u.Build()  # run
        out = u.Shape()  # merged
        fixes.append("Merged faces on the same surface")  # log
    after = check(out)  # state now
    after.fixes = fixes  # record
    if after.valid and after.free_edges == 0 and after.solids:  # fully repaired
        after.messages = ["Healed: valid solid with no open edges."]  # good news
    return out, after  # shape and report


# ---- storing an import in the project ------------------------------------------------
def face_signature(face) -> tuple:  # position, size and kind of a face: matches the same face after later cuts
    from OCP.BRepGProp import BRepGProp  # properties
    from OCP.GProp import GProp_GProps  # container
    props = GProp_GProps()  # container
    _s(BRepGProp, "SurfaceProperties")(face, props)  # area and centre
    c = props.CentreOfMass()  # centre
    return (round(c.X(), 3), round(c.Y(), 3), round(c.Z(), 3), round(props.Mass(), 3))  # key


def store_import(res: ImportResult, folder: Path, base: str | None = None) -> dict:  # write the body to <folder>/<base>.brep (+ colour map) and return the feature parameters
    folder = Path(folder)  # accept strings
    folder.mkdir(parents=True, exist_ok=True)  # make it
    name = re.sub(r"[^\w.-]+", "_", base or res.name) or "import"  # file-safe name
    shape = res.shape  # what to keep
    if shape is None:  # reference mesh only
        raise FeatureError("This import has no solid to store (it is a reference mesh)")  # clear error
    write_brep(shape, folder / f"{name}.brep")  # exact geometry
    colours: list = []  # [{"sig": [...], "rgb": "#"}]
    for part in res.parts:  # each body
        if part.colour:  # whole-body colour: every face
            colours += [{"sig": list(face_signature(f)), "rgb": part.colour} for f in _faces(part.shape)]  # per face
        for f, c in part.face_colours:  # faces with their own colour override
            colours.append({"sig": list(face_signature(f)), "rgb": c})  # per face
    (folder / f"{name}.colours.json").write_text(json.dumps(colours), encoding="utf-8")  # colour map
    rel = f"{IMPORT_DIR}/{name}.brep"  # path inside the project
    return {"file": rel, "colours": f"{IMPORT_DIR}/{name}.colours.json", "source": res.name, "format": res.format, "units": res.units, "scale": res.scale, "mode": "add"}  # parameters


def load_imported(p: dict):  # the shape of an 'imported' feature (cached by file time)
    path = resolve(p["file"])  # file
    key = (str(path), path.stat().st_mtime_ns)  # cache key
    if key not in _SHAPE_CACHE:  # new or changed
        if len(_SHAPE_CACHE) > 16:  # keep it small
            _SHAPE_CACHE.clear()  # reset
        _SHAPE_CACHE[key] = read_brep(path)  # read
    return _SHAPE_CACHE[key]  # shape


def load_colour_map(p: dict) -> list:  # [(signature, "#RRGGBB")] of an imported feature
    try:  # missing or damaged means no colours
        path = resolve(p["colours"]) if p.get("colours") else None  # file
        return [(tuple(d["sig"]), d["rgb"]) for d in json.loads(path.read_text(encoding="utf-8"))] if path else []  # entries
    except (FeatureError, OSError, ValueError, KeyError):  # unreadable
        return []  # none


def colour_groups(shape, colour_map: list, tol: float = 1e-2) -> dict:  # colour -> [face indices] for the faces of a shape that still match an imported coloured face
    if not colour_map:  # nothing coloured
        return {}  # empty
    table = {}  # signature -> colour
    for sig, rgb in colour_map:  # each
        table[sig] = rgb  # remember
    by_area: dict = {}  # rounded area -> signatures, to avoid comparing everything with everything
    for sig, rgb in colour_map:  # each
        by_area.setdefault(round(sig[3], 1), []).append((sig, rgb))  # bucket
    out: dict = {}  # colour -> indices
    for i, f in enumerate(_faces(shape)):  # each current face
        sig = face_signature(f)  # its key
        found = table.get(sig)  # exact match
        if found is None:  # nearby match
            for a in (round(sig[3], 1) - 0.1, round(sig[3], 1), round(sig[3], 1) + 0.1):  # neighbouring buckets
                for s, rgb in by_area.get(round(a, 1), []):  # candidates
                    if abs(s[0] - sig[0]) < tol and abs(s[1] - sig[1]) < tol and abs(s[2] - sig[2]) < tol and abs(s[3] - sig[3]) < max(tol, 1e-4 * s[3]):  # same place and size
                        found = rgb  # match
                        break  # done
                if found:  # done
                    break  # stop
        if found:  # coloured
            out.setdefault(found, []).append(i)  # group
    return out  # groups


# ---- the 'imported' feature kinds ----------------------------------------------------
def apply_feature(ft, shape, tools: dict):  # called by features._apply for kinds 'imported' and 'hole_edit'
    p = ft.p  # parameters
    if ft.kind == "imported":  # a body from a file
        body = load_imported(p)  # shape
        if shape is None:  # base body
            tools[ft.name] = ("add", body)  # remember (patterns may repeat it)
            return body  # the part
        from .features import _cut, _fuse  # booleans
        mode = p.get("mode", "add")  # add or cut
        tools[ft.name] = (mode, body)  # remember
        return _fuse(shape, body) if mode == "add" else _cut(shape, body)  # combine
    if shape is None:  # hole_edit needs a body
        raise FeatureError("Add a base feature first")  # clear error
    from . import interop_recognize as rec  # recognition and editing
    if ft.kind == "hole_edit":  # resize, move or delete a hole found by recognition
        return rec.apply_hole_edit(shape, p)  # new shape
    if ft.kind == "feature_edit":  # resize, move or delete a recognised fillet, boss or pocket
        return rec.apply_feature_edit(shape, p)  # new shape
    raise FeatureError(f"Unknown interop feature kind '{ft.kind}'")  # clear error


KINDS = ("imported", "hole_edit", "feature_edit")  # feature kinds handled here


# ---- writing files ------------------------------------------------------------------
def _unit_factor(units: str) -> float:  # millimetres per unit
    if units not in UNIT_MM:  # nonsense
        raise FeatureError(f"Unit must be one of {', '.join(UNIT_MM)}")  # clear error
    return UNIT_MM[units]  # factor


_STEP_UNIT = {"mm": "MM", "cm": "CM", "m": "M", "in": "INCH", "ft": "FT", "um": "UM"}  # our unit -> write.step.unit value


def write_step(shape, path: Path, units: str = "mm") -> None:  # STEP file with the length unit declared in the file
    from OCP.IFSelect import IFSelect_RetDone  # status
    from OCP.Interface import Interface_Static  # settings
    from OCP.STEPControl import STEPControl_AsIs, STEPControl_Writer  # writer
    _unit_factor(units)  # validate
    writer = STEPControl_Writer()  # writer (creates the settings)
    Interface_Static.SetCVal_s("write.step.unit", _STEP_UNIT[units])  # unit declared and applied by the writer
    try:  # always restore the default
        writer.Transfer(shape, STEPControl_AsIs)  # add the shape
        Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
        if writer.Write(str(path)) != IFSelect_RetDone:  # write
            raise FeatureError(f"STEP export failed: {path}")  # clear error
    finally:  # restore
        Interface_Static.SetCVal_s("write.step.unit", "MM")  # default


def write_step_assembly(parts: list, path: Path, units: str = "mm", top_name: str = "Assembly") -> None:  # STEP with an assembly tree: parts = [(name, shape, "#RRGGBB" or "") or (name, shape, colour, "Group/Sub")]
    from OCP.IFSelect import IFSelect_RetDone  # status
    from OCP.Interface import Interface_Static  # settings
    from OCP.Quantity import Quantity_Color, Quantity_TOC_sRGB  # colour
    from OCP.STEPCAFControl import STEPCAFControl_Writer  # writer
    from OCP.STEPControl import STEPControl_AsIs  # mode
    from OCP.TCollection import TCollection_ExtendedString  # names
    from OCP.TDataStd import TDataStd_Name  # name attribute
    from OCP.TDocStd import TDocStd_Document  # document
    from OCP.TopLoc import TopLoc_Location  # placement
    from OCP.XCAFApp import XCAFApp_Application  # application
    from OCP.XCAFDoc import XCAFDoc_ColorType, XCAFDoc_DocumentTool  # tools
    _unit_factor(units)  # validate
    app = XCAFApp_Application.GetApplication_s()  # application
    doc = TDocStd_Document(TCollection_ExtendedString("MDTV-XCAF"))  # document
    app.InitDocument(doc)  # start
    st = XCAFDoc_DocumentTool.ShapeTool_s(doc.Main())  # structure
    ct = XCAFDoc_DocumentTool.ColorTool_s(doc.Main())  # colours
    top = st.NewShape()  # assembly label
    TDataStd_Name.Set_s(top, TCollection_ExtendedString(top_name))  # name it
    groups: dict[str, object] = {"": top}  # group path -> its assembly label
    def group_label(path: str):  # the sub-assembly for "A/B", made (with its parents) on first use
        if path not in groups:  # new group
            parent, _, leaf = path.rpartition("/")  # its parent path and own name
            lab = st.NewShape()  # assembly label
            TDataStd_Name.Set_s(lab, TCollection_ExtendedString(leaf))  # name
            st.AddComponent(group_label(parent), lab, TopLoc_Location())  # inside its parent
            groups[path] = lab  # remember
        return groups[path]  # label
    for item in parts:  # each part: (name, shape, colour) or (name, shape, colour, "Group/Sub")
        name, shape, colour = item[0], item[1], item[2]  # fields
        where = (item[3] if len(item) > 3 else "").strip("/")  # group path
        label = st.AddShape(shape, False)  # simple shape
        TDataStd_Name.Set_s(label, TCollection_ExtendedString(name))  # name
        if colour:  # coloured
            r, g, b = (int(colour[i:i + 2], 16) / 255 for i in (1, 3, 5))  # sRGB
            ct.SetColor(label, Quantity_Color(r, g, b, Quantity_TOC_sRGB), XCAFDoc_ColorType.XCAFDoc_ColorSurf)  # set
        st.AddComponent(group_label(where), label, TopLoc_Location())  # instance in its group
    st.UpdateAssemblies()  # finish
    writer = STEPCAFControl_Writer()  # writer
    Interface_Static.SetCVal_s("write.step.unit", _STEP_UNIT[units])  # unit
    try:  # restore afterwards
        writer.Transfer(doc, STEPControl_AsIs)  # convert
        Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
        if writer.Write(str(path)) != IFSelect_RetDone:  # write
            raise FeatureError(f"STEP export failed: {path}")  # clear error
    finally:  # restore
        Interface_Static.SetCVal_s("write.step.unit", "MM")  # default


def write_iges(shape, path: Path, units: str = "mm") -> None:  # IGES file
    from OCP.IGESControl import IGESControl_Controller, IGESControl_Writer  # writer
    _unit_factor(units)  # validate
    IGESControl_Controller.Init_s()  # settings
    name = {"mm": "MM", "cm": "CM", "m": "M", "in": "IN", "ft": "FT", "um": "UM"}[units]  # IGES unit names
    w = IGESControl_Writer(name, 0)  # unit, mode 0 = faces
    w.AddShape(shape)  # add
    w.ComputeModel()  # build
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    if not w.Write(str(path)):  # write
        raise FeatureError(f"IGES export failed: {path}")  # clear error


def write_stl(shape, path: Path, units: str = "mm", binary: bool = True, deflection: float = 0.05) -> None:  # STL with the coordinates in the chosen unit
    verts, idx = mesh_of(shape, deflection)  # mesh
    f = 1.0 / _unit_factor(units)  # mm -> unit
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    out = []  # triangles with normals
    for a, b, c in idx:  # each
        pa, pb, pc = (tuple(x * f for x in verts[i]) for i in (a, b, c))  # corners
        n = _cross(_sub(pb, pa), _sub(pc, pa))  # normal
        ln = math.sqrt(_dot(n, n)) or 1.0  # length
        out.append(((n[0] / ln, n[1] / ln, n[2] / ln), pa, pb, pc))  # record
    if binary:  # compact
        data = bytearray(b"Axiom Studio STL".ljust(80, b" ") + struct.pack("<I", len(out)))  # header and count
        for n, pa, pb, pc in out:  # each
            data += struct.pack("<12fH", *n, *pa, *pb, *pc, 0)  # triangle
        Path(path).write_bytes(bytes(data))  # write
    else:  # text
        lines = ["solid axiom"]  # start
        for n, pa, pb, pc in out:  # each
            lines += [f"facet normal {n[0]:.6g} {n[1]:.6g} {n[2]:.6g}", " outer loop"] + [f"  vertex {p[0]:.9g} {p[1]:.9g} {p[2]:.9g}" for p in (pa, pb, pc)] + [" endloop", "endfacet"]  # facet
        lines.append("endsolid axiom")  # end
        Path(path).write_text("\n".join(lines) + "\n", encoding="ascii")  # write


def _mesh_tagged(shape, deflection: float = 0.05) -> tuple[list, list, list]:  # (vertices, triangles as index triples, face index of each triangle in features._faces order)
    from OCP.BRep import BRep_Tool  # triangulation
    from OCP.BRepMesh import BRepMesh_IncrementalMesh  # mesher
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    from OCP.TopLoc import TopLoc_Location  # placement
    BRepMesh_IncrementalMesh(shape, deflection, False, 0.3, True)  # mesh it
    tris, tags = [], []  # triangles and their face numbers
    for fi, face in enumerate(_faces(shape)):  # each face
        loc = TopLoc_Location()  # placement
        tri = _s(BRep_Tool, "Triangulation")(face, loc)  # mesh
        if tri is None:  # not meshed
            continue  # skip
        trsf = loc.Transformation()  # placement
        nodes = [_xyz(tri.Node(k).Transformed(trsf)) for k in range(1, tri.NbNodes() + 1)]  # points
        flip = face.Orientation() == TopAbs_REVERSED  # keep outward winding
        for k in range(1, tri.NbTriangles() + 1):  # each
            a, b, c = (tri.Triangle(k).Value(j) - 1 for j in (1, 2, 3))  # corners
            if flip:  # reversed face
                b, c = c, b  # swap
            tris.append((nodes[a], nodes[b], nodes[c]))  # keep
            tags.append(fi)  # which face
    index: dict = {}  # rounded point -> number
    verts: list = []  # points
    out, out_tags = [], []  # welded triangles
    for t, tag in zip(tris, tags):  # weld like weld_mesh, keeping the face number
        ids = []  # corner numbers
        for q in t:  # each corner
            key = (round(q[0] * 1e6), round(q[1] * 1e6), round(q[2] * 1e6))  # grid cell
            if key not in index:  # new
                index[key] = len(verts)  # number
                verts.append((float(q[0]), float(q[1]), float(q[2])))  # keep
            ids.append(index[key])  # number
        if len(set(ids)) == 3:  # not collapsed
            out.append(tuple(ids))  # keep
            out_tags.append(tag)  # its face
    return verts, out, out_tags  # result


def _body_list(shapes) -> list:  # normalise the shapes given to the mesh writers to [(name, shape, colour, {face index: colour})]
    if not isinstance(shapes, list):  # one shape
        shapes = [("Part", shapes)]  # wrap
    out = []  # result
    for it in shapes:  # each body
        name, shape = it[0], it[1]  # name and geometry
        colour = norm_hex(it[2]) if len(it) > 2 else ""  # whole-body colour
        faces = {int(k): norm_hex(v) for k, v in (it[3] or {}).items() if norm_hex(v)} if len(it) > 3 else {}  # colours of single faces
        out.append((name, shape, colour, faces))  # record
    return out  # list


def write_obj(shapes, path: Path, units: str = "mm", deflection: float = 0.05) -> None:  # Wavefront OBJ with shared vertices; shapes = one shape or [(name, shape[, "#RRGGBB"[, {face index: colour}]])]. Colours go into a .mtl file next to it.
    path = Path(path)  # accept strings
    bodies = _body_list(shapes)  # normalised
    f = 1.0 / _unit_factor(units)  # mm -> unit
    coloured = any(b[2] or b[3] for b in bodies)  # needs an MTL file
    lines = [f"# Axiom Studio, units: {units}"] + ([f"mtllib {path.stem}.mtl"] if coloured else [])  # header
    palette: dict = {}  # colour -> material name
    offset = 0  # vertex numbers continue across bodies
    body_lines: list = []  # faces
    for name, shape, colour, faces in bodies:  # each body
        verts, idx, tags = _mesh_tagged(shape, deflection)  # mesh
        lines += [f"v {v[0] * f:.9g} {v[1] * f:.9g} {v[2] * f:.9g}" for v in verts]  # vertices
        if len(bodies) > 1 or name != "Part":  # name the object
            body_lines.append("o " + re.sub(r"\s+", "_", name))  # object
        current = None  # active material
        for (a, b, c), tag in zip(idx, tags):  # each triangle
            col = faces.get(tag, colour)  # its colour
            if col != current and (col or current is not None):  # material change
                mat = palette.setdefault(col, f"c_{col[1:]}") if col else None  # material name
                body_lines.append(f"usemtl {mat}" if mat else "usemtl none")  # switch
                current = col  # remember
            body_lines.append(f"f {a + 1 + offset} {b + 1 + offset} {c + 1 + offset}")  # triangle
        offset += len(verts)  # next body
    path.parent.mkdir(parents=True, exist_ok=True)  # folder
    path.write_text("\n".join(lines + body_lines) + "\n", encoding="ascii")  # write
    if coloured:  # material library
        mtl = ["# Axiom Studio materials"]  # header
        for col, mat in palette.items():  # each colour
            r, g, b = (int(col[i:i + 2], 16) / 255 for i in (1, 3, 5))  # sRGB
            mtl += [f"newmtl {mat}", f"Kd {r:.4f} {g:.4f} {b:.4f}", "Ka 0 0 0", "d 1", ""]  # material
        mtl += ["newmtl none", "Kd 0.6 0.6 0.6", ""]  # uncoloured faces
        path.with_suffix(".mtl").write_text("\n".join(mtl) + "\n", encoding="ascii")  # write


_3MF_UNIT_NAME = {"mm": "millimeter", "cm": "centimeter", "m": "meter", "in": "inch", "ft": "foot", "um": "micron"}  # our unit -> 3MF unit


def write_3mf(shapes, path: Path, units: str = "mm", deflection: float = 0.05) -> None:  # 3MF: shapes = one shape or [(name, shape[, "#RRGGBB"[, {face index: colour}]])]; coordinates in the chosen unit; colours as base materials
    bodies = _body_list(shapes)  # normalised
    f = 1.0 / _unit_factor(units)  # mm -> unit
    palette: list = []  # colours in order
    def cindex(col: str) -> int:  # position in the palette
        if col not in palette:  # new
            palette.append(col)  # add
        return palette.index(col)  # number
    n = len(bodies)  # object ids 1..n, the material list comes after them
    objs, items = [], []  # xml pieces
    for i, (name, shape, colour, faces) in enumerate(bodies, start=1):  # each body
        verts, idx, tags = _mesh_tagged(shape, deflection)  # mesh
        vx = "".join(f'<vertex x="{v[0] * f:.9g}" y="{v[1] * f:.9g}" z="{v[2] * f:.9g}"/>' for v in verts)  # vertices
        tx = []  # triangles
        for (a, b, c), tag in zip(idx, tags):  # each
            col = faces.get(tag)  # its own colour
            tx.append(f'<triangle v1="{a}" v2="{b}" v3="{c}" pid="{n + 1}" p1="{cindex(col)}"/>' if col else f'<triangle v1="{a}" v2="{b}" v3="{c}"/>')  # triangle
        safe = re.sub(r'[<>&"]', "_", name)  # xml-safe
        attr = f' pid="{n + 1}" pindex="{cindex(colour)}"' if colour else ""  # colour of the whole body
        objs.append(f'<object id="{i}" type="model" name="{safe}"{attr}><mesh><vertices>{vx}</vertices><triangles>{"".join(tx)}</triangles></mesh></object>')  # object
        items.append(f'<item objectid="{i}"/>')  # build item
    mats = (f'<basematerials id="{n + 1}">' + "".join(f'<base name="{c[1:]}" displaycolor="{c}FF"/>' for c in palette) + '</basematerials>') if palette else ""  # colours
    model = ('<?xml version="1.0" encoding="UTF-8"?>\n<model unit="' + _3MF_UNIT_NAME[units] + '" xml:lang="en-US" xmlns="http://schemas.microsoft.com/3dmanufacturing/core/2015/02">'
             '<resources>' + mats + "".join(objs) + '</resources><build>' + "".join(items) + '</build></model>')  # document
    types = '<?xml version="1.0" encoding="UTF-8"?>\n<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types"><Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/><Default Extension="model" ContentType="application/vnd.ms-package.3dmanufacturing-3dmodel+xml"/></Types>'  # content types
    rels = '<?xml version="1.0" encoding="UTF-8"?>\n<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships"><Relationship Target="/3D/3dmodel.model" Id="rel0" Type="http://schemas.microsoft.com/3dmanufacturing/2013/01/3dmodel"/></Relationships>'  # package relationship
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:  # container
        z.writestr("[Content_Types].xml", types)  # types
        z.writestr("_rels/.rels", rels)  # relationships
        z.writestr("3D/3dmodel.model", model)  # geometry


def export_shape(shape, path: Path, units: str = "mm", binary_stl: bool = True, colour: str = "", face_colours: dict | None = None) -> str:  # write one shape; the format comes from the suffix; returns the format name. colour and face_colours ({face index: "#RRGGBB"}) are written to OBJ (.mtl) and 3MF; STEP keeps its own colours; STL, IGES and BREP cannot carry colours.
    path = Path(path)  # accept strings
    fmt = {".step": "STEP", ".stp": "STEP", ".iges": "IGES", ".igs": "IGES", ".brep": "BREP", ".stl": "STL", ".obj": "OBJ", ".3mf": "3MF"}.get(path.suffix.lower())  # format
    if fmt is None:  # unknown
        raise FeatureError(f"Cannot export '{path.suffix}' files. Supported: STEP, IGES, BREP, STL, OBJ, 3MF.")  # clear error
    if shape is None or shape.IsNull():  # nothing
        raise FeatureError("Nothing to export yet: build a part first")  # clear error
    if fmt == "STEP":  # STEP
        write_step(shape, path, units)  # write
    elif fmt == "IGES":  # IGES
        write_iges(shape, path, units)  # write
    elif fmt == "BREP":  # BREP has no unit; millimetres
        write_brep(shape, path)  # write
    elif fmt == "STL":  # STL
        write_stl(shape, path, units, binary_stl)  # write
    elif fmt == "OBJ":  # OBJ
        write_obj([(path.stem, shape, colour, face_colours or {})], path, units)  # write
    else:  # 3MF
        write_3mf([(path.stem, shape, colour, face_colours or {})], path, units)  # write
    return fmt  # done


# ---- DXF: tolerant reader and writer --------------------------------------------------
DXF_UNITS = {1: "in", 2: "ft", 4: "mm", 5: "cm", 6: "m", 13: "um"}  # $INSUNITS code -> unit


@dataclass  # plain record
class DxfResult:  # what a DXF import found
    entities: list = field(default_factory=list)  # ("line", x1, y1, x2, y2) | ("circle", cx, cy, r) | ("arc", cx, cy, r, a1, a2) | ("spline", [(x, y)...])
    units: str = "mm"  # unit used
    unit_source: str = "assumed"  # "file", "user" or "assumed"
    skipped: dict = field(default_factory=dict)  # entity type -> count of things ignored
    layers: dict = field(default_factory=dict)  # layer -> entity count
    warnings: list[str] = field(default_factory=list)  # plain-language notes


def _dxf_pairs(text: str):  # (group code, value) pairs; a damaged pair is skipped instead of stopping the file
    lines = text.splitlines()  # lines
    i = 0  # position
    while i + 1 < len(lines):  # code and value
        try:  # code is a number
            code = int(lines[i].strip())  # group code
        except ValueError:  # junk: move on by one line
            i += 1  # resync
            continue  # next
        yield code, lines[i + 1].strip()  # pair
        i += 2  # next pair


def _bulge_arc(p1, p2, bulge):  # (cx, cy, r, a1, a2) of the anticlockwise arc a polyline segment with a bulge makes
    theta = 4 * math.atan(bulge)  # included angle (signed)
    chord = math.hypot(p2[0] - p1[0], p2[1] - p1[1])  # chord length
    if chord < 1e-12 or abs(theta) < 1e-9:  # degenerate
        return None  # a line
    r = chord / (2 * math.sin(abs(theta) / 2))  # radius
    mx, my = (p1[0] + p2[0]) / 2, (p1[1] + p2[1]) / 2  # chord midpoint
    d = math.sqrt(max(r * r - (chord / 2) ** 2, 0.0))  # distance from the chord to the centre
    ux, uy = (p2[0] - p1[0]) / chord, (p2[1] - p1[1]) / chord  # chord direction
    side = 1.0 if (theta > 0) == (abs(theta) < math.pi) else -1.0  # centre side for ccw / major arcs
    cx, cy = mx - uy * d * side, my + ux * d * side  # centre
    a_start = math.degrees(math.atan2(p1[1] - cy, p1[0] - cx))  # start angle
    a_end = math.degrees(math.atan2(p2[1] - cy, p2[0] - cx))  # end angle
    return (cx, cy, r, a_start, a_end) if theta > 0 else (cx, cy, r, a_end, a_start)  # clockwise swaps the ends so the arc runs anticlockwise


def _bspline_points(degree: int, knots: list, ctrl: list, per_span: int = 24) -> list:  # points on a B-spline curve (Cox-de Boor)
    n = len(ctrl) - 1  # last control index
    if degree < 1 or n < degree or len(knots) != n + degree + 2:  # inconsistent: use the control polygon
        return list(ctrl)  # fallback

    def basis(i, k, t):  # Cox-de Boor
        if k == 0:  # constant
            return 1.0 if (knots[i] <= t < knots[i + 1]) else 0.0  # step
        a = 0.0 if knots[i + k] == knots[i] else (t - knots[i]) / (knots[i + k] - knots[i]) * basis(i, k - 1, t)  # left
        b = 0.0 if knots[i + k + 1] == knots[i + 1] else (knots[i + k + 1] - t) / (knots[i + k + 1] - knots[i + 1]) * basis(i + 1, k - 1, t)  # right
        return a + b  # sum
    t0, t1 = knots[degree], knots[n + 1]  # valid range
    pts = []  # result
    steps = max(8, (n - degree + 1) * per_span)  # samples
    for s in range(steps + 1):  # along the curve
        t = t0 + (t1 - t0) * s / steps  # parameter
        if s == steps:  # the end belongs to the last span
            t = t1 - 1e-12  # stay inside
        x = y = 0.0  # point
        for i in range(n + 1):  # each control point
            w = basis(i, degree, t)  # weight
            x += w * ctrl[i][0]  # sum
            y += w * ctrl[i][1]  # sum
        pts.append((x, y))  # keep
    return pts  # polyline


def read_dxf(path: Path, units: str | None = None, layers: list | None = None, ellipse_segments: int = 48) -> DxfResult:  # tolerant ASCII DXF reader (lines, circles, arcs, polylines with bulges, splines, ellipses, block inserts)
    raw = Path(path).read_bytes()  # whole file
    if raw[:22] == b"AutoCAD Binary DXF\r\n\x1a\x00":  # binary DXF
        raise FeatureError("Binary DXF files are not supported. Save the drawing as ASCII DXF (R12 to R2018) and try again.")  # clear error
    text = raw.decode("utf-8", errors="replace") if b"\xef\xbf\xbd" not in raw else raw.decode("cp1252", errors="replace")  # text (UTF-8, else Windows)
    pairs = list(_dxf_pairs(text))  # all pairs
    res = DxfResult()  # result
    ins_code = 0  # header unit code
    for k in range(len(pairs) - 1):  # find $INSUNITS and the number after it
        if pairs[k] == (9, "$INSUNITS") and pairs[k + 1][0] == 70:  # header variable
            try:  # a number
                ins_code = int(pairs[k + 1][1])  # code
            except ValueError:  # junk
                pass  # unknown
            break  # found
    if units:  # user override
        res.units, res.unit_source = units, "user"  # use it
    elif ins_code in DXF_UNITS:  # file says
        res.units, res.unit_source = DXF_UNITS[ins_code], "file"  # use it
    else:  # unitless
        res.warnings.append("The DXF has no drawing unit ($INSUNITS); millimetres assumed.")  # honest note
    scale = UNIT_MM.get(res.units, 1.0)  # to mm
    sections: dict = {}  # section name -> pairs
    cur, name = None, ""  # state
    for code, val in pairs:  # split into sections
        if code == 0 and val == "SECTION":  # start
            cur, name = [], ""  # new
        elif code == 2 and cur is not None and not name:  # section name
            name = val.upper()  # remember
        elif code == 0 and val == "ENDSEC" and cur is not None:  # end
            sections[name] = cur  # keep
            cur = None  # closed
        elif cur is not None:  # inside
            cur.append((code, val))  # keep
    if not sections:  # no sections (a bare entity list)
        sections["ENTITIES"] = pairs  # try anyway
        res.warnings.append("The file has no SECTION structure; read as a plain entity list.")  # honest note

    def split_entities(seq):  # list of (type, [pairs]) for group-code 0 records
        out, cur_t, cur_p = [], None, []  # state
        for code, val in seq:  # each pair
            if code == 0:  # new record
                if cur_t is not None:  # finish the last
                    out.append((cur_t, cur_p))  # keep
                cur_t, cur_p = val.upper(), []  # start
            elif cur_t is not None:  # data
                cur_p.append((code, val))  # keep
        if cur_t is not None:  # last
            out.append((cur_t, cur_p))  # keep
        return out  # records
    blocks: dict = {}  # name -> entity records
    cur_name, cur_recs = None, []  # block being read
    for t, data in split_entities(sections.get("BLOCKS", [])):  # block definitions
        if t == "BLOCK":  # start
            cur_name = next((v for c, v in data if c == 2), None)  # name
            cur_recs = []  # fresh
        elif t == "ENDBLK" and cur_name is not None:  # end
            blocks[cur_name] = cur_recs  # keep
            cur_name = None  # closed
        elif cur_name is not None:  # entity inside
            cur_recs.append((t, data))  # keep

    def fnum(data, code, default=0.0):  # first float with a group code
        for c, v in data:  # scan
            if c == code:  # match
                try:  # number
                    return float(v)  # value
                except ValueError:  # junk
                    return default  # fallback
        return default  # missing

    def all_nums(data, code):  # every float with a group code, in order
        out = []  # result
        for c, v in data:  # scan
            if c == code:  # match
                try:  # number
                    out.append(float(v))  # value
                except ValueError:  # junk
                    pass  # skip
        return out  # values

    def emit(ent, layer, xf):  # transform and store one entity
        if layers and layer not in layers:  # filtered out
            return  # skip
        res.layers[layer] = res.layers.get(layer, 0) + 1  # count
        res.entities.append(xf(ent))  # keep

    def handle(records, xf, depth=0):  # convert entity records, applying the block transform xf to each result
        i = 0  # position
        while i < len(records):  # each record
            t, data = records[i]  # type and data
            layer = next((v for c, v in data if c == 8), "0")  # layer name
            flip = fnum(data, 230, 1.0) < 0  # extrusion (0,0,-1): mirrored in x
            fx = (lambda x: -x) if flip else (lambda x: x)  # x mirror

            def arc_fix(cx, cy, r, a1, a2):  # mirrored arcs
                return (-cx, cy, r, 180.0 - a2, 180.0 - a1) if flip else (cx, cy, r, a1, a2)  # angles reflected
            if t == "LINE":  # line
                emit(("line", fx(fnum(data, 10)), fnum(data, 20), fx(fnum(data, 11)), fnum(data, 21)), layer, xf)  # store
            elif t == "CIRCLE":  # circle
                emit(("circle", fx(fnum(data, 10)), fnum(data, 20), fnum(data, 40)), layer, xf)  # store
            elif t == "ARC":  # arc
                emit(("arc",) + arc_fix(fnum(data, 10), fnum(data, 20), fnum(data, 40), fnum(data, 50), fnum(data, 51)), layer, xf)  # store
            elif t == "LWPOLYLINE":  # light polyline: repeated 10/20 with optional 42 bulge
                verts, cur_v = [], None  # vertices [x, y, bulge]
                for c, v in data:  # in order
                    try:  # numbers
                        if c == 10:  # new vertex
                            cur_v = [fx(float(v)), 0.0, 0.0]  # x
                            verts.append(cur_v)  # keep
                        elif c == 20 and cur_v is not None:  # y
                            cur_v[1] = float(v)  # set
                        elif c == 42 and cur_v is not None:  # bulge
                            cur_v[2] = -float(v) if flip else float(v)  # set (mirroring reverses the bulge)
                    except ValueError:  # junk
                        pass  # skip
                closed = bool(int(fnum(data, 70, 0)) & 1)  # closed flag
                self_poly(verts, closed, layer, xf)  # store segments
            elif t == "POLYLINE":  # old-style polyline: VERTEX records follow until SEQEND
                flags = int(fnum(data, 70, 0))  # flags
                verts = []  # collected
                j = i + 1  # look ahead
                while j < len(records) and records[j][0] != "SEQEND":  # until the end marker
                    if records[j][0] == "VERTEX":  # a vertex
                        vd = records[j][1]  # its data
                        verts.append([fx(fnum(vd, 10)), fnum(vd, 20), -fnum(vd, 42) if flip else fnum(vd, 42)])  # x, y, bulge
                    j += 1  # next
                i = j  # skip them
                if flags & (16 | 64):  # 3D mesh: not a 2D outline
                    res.skipped["POLYLINE (3D mesh)"] = res.skipped.get("POLYLINE (3D mesh)", 0) + 1  # note
                else:  # plain
                    self_poly(verts, bool(flags & 1), layer, xf)  # store segments
            elif t == "ELLIPSE":  # ellipse or elliptical arc: a point list
                cx, cy, mx, my, ratio = fx(fnum(data, 10)), fnum(data, 20), fx(fnum(data, 11)), fnum(data, 21), fnum(data, 40, 1.0)  # centre, major axis end, ratio
                t0, t1 = fnum(data, 41, 0.0), fnum(data, 42, 2 * math.pi)  # parameter range
                if t1 <= t0:  # wraps
                    t1 += 2 * math.pi  # unwrap
                pts = []  # points
                for s in range(ellipse_segments + 1):  # sample
                    u = t0 + (t1 - t0) * s / ellipse_segments  # parameter
                    pts.append((cx + mx * math.cos(u) - my * ratio * math.sin(u), cy + my * math.cos(u) + mx * ratio * math.cos(u)))  # point
                emit(("spline", pts), layer, xf)  # store as a spline through the samples
            elif t == "SPLINE":  # B-spline: fit points if present, else evaluate the control points
                fit = list(zip([fx(x) for x in all_nums(data, 11)], all_nums(data, 21)))  # fit points
                if len(fit) >= 2:  # use them
                    emit(("spline", fit), layer, xf)  # store
                else:  # evaluate the curve
                    ctrl = list(zip([fx(x) for x in all_nums(data, 10)], all_nums(data, 20)))  # control points
                    knots = all_nums(data, 40)  # knot vector
                    pts = _bspline_points(int(fnum(data, 71, 3)), knots, ctrl) if len(ctrl) >= 2 else []  # curve
                    if len(pts) >= 2:  # usable
                        emit(("spline", pts), layer, xf)  # store
            elif t == "INSERT" and depth < 6:  # block reference: expand with its transform
                bname = next((v for c, v in data if c == 2), "")  # block name
                bx, by, sx, sy, rot = fnum(data, 10), fnum(data, 20), fnum(data, 41, 1.0), fnum(data, 42, 1.0), math.radians(fnum(data, 50))  # placement
                if bname in blocks:  # known block
                    cr, sr = math.cos(rot), math.sin(rot)  # rotation

                    def child(ent, bx=bx, by=by, sx=sx, sy=sy, cr=cr, sr=sr, parent=xf):  # block coordinates -> parent coordinates
                        def mv(x, y):  # move one point
                            return (bx + (x * sx) * cr - (y * sy) * sr, by + (x * sx) * sr + (y * sy) * cr)  # scale, rotate, shift
                        return parent(_xform(ent, mv, sx, sy, rot))  # then the parent's
                    handle(blocks[bname], child, depth + 1)  # recurse
            elif t not in ("SEQEND", "VERTEX", "ENDBLK", "ATTRIB", "ATTDEF", "TEXT", "MTEXT", "DIMENSION", "HATCH", "POINT", "SOLID", "VIEWPORT"):  # something we do not draw
                res.skipped[t] = res.skipped.get(t, 0) + 1  # note
            elif t in ("TEXT", "MTEXT", "DIMENSION", "HATCH", "POINT", "SOLID"):  # annotation or fills
                res.skipped[t] = res.skipped.get(t, 0) + 1  # note
            i += 1  # next record

    def self_poly(verts, closed, layer, xf):  # polyline -> lines and bulge arcs
        n = len(verts)  # count
        for k in range(n if closed else n - 1):  # each segment
            a, b = verts[k], verts[(k + 1) % n]  # ends
            arc = _bulge_arc((a[0], a[1]), (b[0], b[1]), a[2]) if abs(a[2]) > 1e-12 else None  # bulge
            if arc is not None:  # curved
                emit(("arc",) + arc, layer, xf)  # arc
            elif math.hypot(b[0] - a[0], b[1] - a[1]) > 1e-12:  # not a zero-length segment
                emit(("line", a[0], a[1], b[0], b[1]), layer, xf)  # line
    handle(split_entities(sections.get("ENTITIES", [])), lambda e: e)  # model space
    s = scale  # millimetres per drawing unit
    scaled = []  # result in mm
    for e in res.entities:  # each
        if e[0] == "line":  # line
            scaled.append(("line",) + tuple(v * s for v in e[1:]))  # scale
        elif e[0] == "circle":  # circle
            scaled.append(("circle",) + tuple(v * s for v in e[1:]))  # scale
        elif e[0] == "arc":  # arc: angles stay
            scaled.append(("arc", e[1] * s, e[2] * s, e[3] * s, e[4], e[5]))  # scale lengths only
        else:  # spline
            scaled.append(("spline", [(x * s, y * s) for x, y in e[1]]))  # scale
    res.entities = scaled  # in mm
    if res.skipped:  # tell what was dropped
        res.warnings.append("Ignored: " + ", ".join(f"{n} x {k}" for k, n in sorted(res.skipped.items())) + " (text, dimensions, hatches and 3D entities are not outlines).")  # honest note
    if not res.entities:  # nothing drawable
        res.warnings.append("No lines, arcs, circles or polylines were found.")  # honest note
    return res  # done


def _xform(ent, mv, sx, sy, rot):  # transform one entity by a block placement (uniform scale only for circles and arcs)
    if ent[0] == "line":  # line
        a, b = mv(ent[1], ent[2]), mv(ent[3], ent[4])  # ends
        return ("line", a[0], a[1], b[0], b[1])  # moved
    if ent[0] == "circle":  # circle
        c = mv(ent[1], ent[2])  # centre
        return ("circle", c[0], c[1], ent[3] * abs(sx))  # moved
    if ent[0] == "arc":  # arc
        c = mv(ent[1], ent[2])  # centre
        a1, a2 = ent[4] + math.degrees(rot), ent[5] + math.degrees(rot)  # rotated angles
        if sx * sy < 0:  # mirrored block reverses the sweep
            a1, a2 = 180 - a2 - 0 + 2 * math.degrees(rot) * 0, 180 - a1  # reflect (approximate for rotated mirrors)
        return ("arc", c[0], c[1], ent[3] * abs(sx), a1 % 360, a2 % 360)  # moved
    return ("spline", [mv(x, y) for x, y in ent[1]])  # spline


def dxf_to_sketch(res: DxfResult, name: str = "DXF sketch", plane: str = "Top plane"):  # entities -> an Axiom Sketch (lines, circles, arcs, fit-point splines); mm
    from .sketch import Sketch  # sketch model
    sk = Sketch(name=name, plane=plane)  # new sketch
    for e in res.entities:  # each
        if e[0] == "line":  # line
            sk.add("line", e[1], e[2], e[3], e[4])  # line
        elif e[0] == "circle":  # circle
            if e[3] > 0:  # real
                sk.add("circle", e[1], e[2], e[3])  # circle
        elif e[0] == "arc":  # arc
            if e[3] > 0:  # real
                sk.add_arc(e[1], e[2], e[3], e[4], e[5])  # arc
        elif e[0] == "spline" and len(e[1]) >= 2:  # spline
            sk.add_spline(e[1])  # spline
    return sk  # sketch


def _dxf_text(items: list, units: str = "mm") -> str:  # R12 ASCII DXF text from ("line", ...), ("circle", ...), ("arc", ...) and ("poly", points, closed) items
    code = {"in": 1, "ft": 2, "mm": 4, "cm": 5, "m": 6}.get(units, 4)  # $INSUNITS
    f = 1.0 / UNIT_MM.get(units, 1.0)  # mm -> unit
    out = ["0", "SECTION", "2", "HEADER", "9", "$ACADVER", "1", "AC1009", "9", "$INSUNITS", "70", str(code), "0", "ENDSEC", "0", "SECTION", "2", "ENTITIES"]  # header
    for it in items:  # each entity
        kind = it[0]  # type
        if kind == "line":  # line
            out += ["0", "LINE", "8", "0", "10", f"{it[1] * f:.9g}", "20", f"{it[2] * f:.9g}", "30", "0", "11", f"{it[3] * f:.9g}", "21", f"{it[4] * f:.9g}", "31", "0"]  # record
        elif kind == "circle":  # circle
            out += ["0", "CIRCLE", "8", "0", "10", f"{it[1] * f:.9g}", "20", f"{it[2] * f:.9g}", "30", "0", "40", f"{it[3] * f:.9g}"]  # record
        elif kind == "arc":  # arc: centre, radius, start and end angle (anticlockwise)
            out += ["0", "ARC", "8", "0", "10", f"{it[1] * f:.9g}", "20", f"{it[2] * f:.9g}", "30", "0", "40", f"{it[3] * f:.9g}", "50", f"{it[4] % 360:.9g}", "51", f"{it[5] % 360:.9g}"]  # record
        elif kind == "poly":  # sampled curve
            out += ["0", "POLYLINE", "8", "0", "66", "1", "70", "1" if it[2] else "0"]  # open record
            for x, y in it[1]:  # vertices
                out += ["0", "VERTEX", "8", "0", "10", f"{x * f:.9g}", "20", f"{y * f:.9g}", "30", "0"]  # vertex
            out += ["0", "SEQEND", "8", "0"]  # close
    out += ["0", "ENDSEC", "0", "EOF"]  # trailer
    return "\n".join(out) + "\n"  # text


def sketch_to_dxf(sketch, path: Path, units: str = "mm", spline_segments: int = 32) -> int:  # write a sketch's lines, rectangles, circles, arcs and splines; returns the number of entities
    from . import sketch_geom as geom  # spline sampling
    items: list = []  # entities
    for e in sketch.entities:  # each
        if e.kind == "line":  # line
            items.append(("line", e.a, e.b, e.c, e.d))  # line
        elif e.kind == "rect":  # four lines
            x0, y0, x1, y1 = e.a, e.b, e.a + e.c, e.b + e.d  # corners
            items += [("line", x0, y0, x1, y0), ("line", x1, y0, x1, y1), ("line", x1, y1, x0, y1), ("line", x0, y1, x0, y0)]  # sides
        elif e.kind == "circle":  # circle
            items.append(("circle", e.a, e.b, e.c))  # circle
        elif e.kind == "arc":  # arc
            items.append(("arc", e.a, e.b, e.c, e.d, e.e))  # arc
        elif e.kind == "spline":  # sampled
            pts = geom.spline_points(e, spline_segments) if hasattr(geom, "spline_points") else [tuple(p) for p in e.pts]  # points
            items.append(("poly", [tuple(p) for p in pts], False))  # polyline
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    Path(path).write_text(_dxf_text(items, units), encoding="ascii")  # write
    return len(items)  # count


def face_dxf_items(face) -> list:  # DXF items for every edge of a planar face, in the face's own plane seen from outside (x right, y up)
    from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface  # geometry
    from OCP.GeomAbs import GeomAbs_Circle, GeomAbs_Line, GeomAbs_Plane  # types
    from OCP.TopAbs import TopAbs_REVERSED  # orientation
    surf = BRepAdaptor_Surface(face)  # surface
    if surf.GetType() != GeomAbs_Plane:  # curved
        raise FeatureError("DXF export of a face needs a planar face")  # clear error
    pl = surf.Plane()  # plane
    n = _xyz(pl.Axis().Direction())  # normal
    if face.Orientation() == TopAbs_REVERSED:  # outward is opposite
        n = (-n[0], -n[1], -n[2])  # flip
    ax = _xyz(pl.XAxis().Direction())  # in-plane x
    ay = _cross(n, ax)  # in-plane y so that x cross y = outward normal
    o = _xyz(pl.Location())  # origin

    def to2d(p):  # 3D -> plane coordinates
        d = _sub(p, o)  # offset
        return (_dot(d, ax), _dot(d, ay))  # 2D
    items: list = []  # result
    seen: list = []  # edges already written (an edge appears once per wire)
    for e in _edges(face):  # distinct edges
        if any(e.IsSame(s) for s in seen):  # repeat
            continue  # skip
        seen.append(e)  # mark
        c = BRepAdaptor_Curve(e)  # curve
        u0, u1 = c.FirstParameter(), c.LastParameter()  # range
        t = c.GetType()  # kind
        if t == GeomAbs_Line:  # straight
            a, b = to2d(_xyz(c.Value(u0))), to2d(_xyz(c.Value(u1)))  # ends
            items.append(("line", a[0], a[1], b[0], b[1]))  # line
        elif t == GeomAbs_Circle:  # circle or arc
            circ = c.Circle()  # circle
            centre = to2d(_xyz(circ.Location()))  # centre
            if abs((u1 - u0) - 2 * math.pi) < 1e-7:  # full circle
                items.append(("circle", centre[0], centre[1], circ.Radius()))  # circle
            else:  # arc through three points
                p1, pm, p2 = (to2d(_xyz(c.Value(u))) for u in (u0, (u0 + u1) / 2, u1))  # start, mid, end
                cross = (pm[0] - p1[0]) * (p2[1] - p1[1]) - (pm[1] - p1[1]) * (p2[0] - p1[0])  # orientation of start -> mid -> end
                a_s, a_e = (math.degrees(math.atan2(p[1] - centre[1], p[0] - centre[0])) for p in (p1, p2))  # angles
                items.append(("arc", centre[0], centre[1], circ.Radius(), a_s, a_e) if cross < 0 else ("arc", centre[0], centre[1], circ.Radius(), a_e, a_s))  # anticlockwise from first to second
        else:  # other curve: polyline
            pts = [to2d(_xyz(c.Value(u0 + (u1 - u0) * k / 48))) for k in range(49)]  # samples
            items.append(("poly", pts, False))  # polyline
    return items  # entities


def face_to_dxf(face, path: Path, units: str = "mm") -> int:  # write a planar face's outline and holes
    items = face_dxf_items(face)  # entities
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    Path(path).write_text(_dxf_text(items, units), encoding="ascii")  # write
    return len(items)  # count
