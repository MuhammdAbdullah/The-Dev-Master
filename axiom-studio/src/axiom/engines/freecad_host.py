"""Runs INSIDE FreeCADCmd (FreeCAD's own Python). Reads a job from AXIOM_JOB, builds geometry, writes result JSON. Not tested in the cloud (FreeCAD not installed there)."""  # module purpose

import json  # job and result files
import os  # environment
import traceback  # error text

import FreeCAD  # FreeCAD core (available only inside FreeCAD)  # noqa: E402
import Mesh  # STL export  # noqa: E402
import Part  # OpenCASCADE shapes  # noqa: E402


def chassis(job):  # parametric RB-1 chassis as a FreeCAD document
    p = job["params"]  # parameters in mm
    doc = FreeCAD.newDocument("Chassis")  # new document
    sheet = doc.addObject("Spreadsheet::Sheet", "Params")  # parameters table, editable in FreeCAD
    for row, (key, value) in enumerate(sorted((k, v) for k, v in p.items() if isinstance(v, (int, float))), start=1):  # each number
        sheet.set(f"A{row}", key)  # name
        sheet.set(f"B{row}", str(value))  # value
        sheet.setAlias(f"B{row}", key)  # alias so features can use =Params.length
    doc.recompute()  # evaluate the sheet
    plate = doc.addObject("Part::Box", "Plate")  # plate feature
    plate.setExpression("Length", "Params.length")  # driven by the sheet
    plate.setExpression("Width", "Params.width")  # driven by the sheet
    plate.setExpression("Height", "Params.thickness")  # driven by the sheet
    plate.Placement.Base = FreeCAD.Vector(-p["length"] / 2, -p["width"] / 2, 0)  # centred
    base = plate  # what the cutters are removed from
    if p.get("corner_fillet", 0) > 0:  # round the four vertical corners before anything is cut
        doc.recompute()  # the plate must have its real size before its edges are picked
        rounded = doc.addObject("Part::Fillet", "PlateFillet")  # OpenCASCADE fillet feature
        rounded.Base = plate  # fillet the plate
        vertical = [i + 1 for i, e in enumerate(plate.Shape.Edges) if abs(e.Vertexes[0].Z - e.Vertexes[-1].Z) > 1e-6]  # edges that run along z, 1-based
        rounded.Edges = [(i, p["corner_fillet"], p["corner_fillet"]) for i in vertical]  # same radius at both ends
        base = rounded  # cut from the rounded plate
    cutters = []  # notch and hole features
    for sy in (-1, 1):  # left and right wheel notches
        notch = doc.addObject("Part::Box", f"WheelNotch{'L' if sy > 0 else 'R'}")  # notch block
        notch.Length, notch.Width, notch.Height = p["wheel_cut_length"], p["wheel_cut_depth"], p["thickness"] + 2  # size
        y0 = p["width"] / 2 - p["wheel_cut_depth"] if sy > 0 else -p["width"] / 2  # start in y
        notch.Placement.Base = FreeCAD.Vector(p["axle_x"] - p["wheel_cut_length"] / 2, y0, -1)  # position
        cutters.append(notch)  # keep it
    hx, hy = p["board_hole_pitch_x"] / 2, p["board_hole_pitch_y"] / 2  # half pitches
    holes = [(-hx, -hy), (hx, -hy), (hx, hy), (-hx, hy)]  # PCB mounting holes
    for i, (x, y) in enumerate(holes):  # each hole
        cyl = doc.addObject("Part::Cylinder", f"BoardHole{i + 1}")  # drill
        cyl.Radius, cyl.Height = p["hole_d"] / 2, p["thickness"] + 2  # size
        cyl.Placement.Base = FreeCAD.Vector(x, y, -1)  # position
        cutters.append(cyl)  # keep it
        kind = p.get("hole_type", "plain")  # Hole tool style
        r = p["hole_d"] / 2  # hole radius
        if kind == "counterbore":  # flat-bottomed recess
            recess = doc.addObject("Part::Cylinder", f"Counterbore{i + 1}")  # recess
            recess.Radius, recess.Height = p["cbore_d"] / 2, p["cbore_depth"] + 1  # sticks out of the top so the cut is clean
            recess.Placement.Base = FreeCAD.Vector(x, y, p["thickness"] - p["cbore_depth"])  # sits in the top face
            cutters.append(recess)  # keep it
        else:  # cone: countersink, or a small chamfer on plain holes
            c = (p["csink_d"] / 2 - r) if kind == "countersink" else p.get("hole_chamfer", 0)  # cone height = radius growth at 45 degrees
            if c > 0:  # feature on
                cone = doc.addObject("Part::Cone", f"HoleCone{i + 1}")  # countersink or chamfer cone
                cone.Radius1, cone.Radius2, cone.Height = r, r + c + 1e-3, c + 1e-3  # 90 degrees, slightly oversize for a clean cut
                cone.Placement.Base = FreeCAD.Vector(x, y, p["thickness"] - c)  # sits in the top face
                cutters.append(cone)  # keep it
    tools = doc.addObject("Part::MultiFuse", "Cutters")  # all cutters in one
    tools.Shapes = cutters  # members
    body = doc.addObject("Part::Cut", "Chassis")  # plate minus cutters
    body.Base, body.Tool = base, tools  # operands
    doc.recompute()  # build
    shape = body.Shape  # final solid
    out = job["out_dir"]  # output folder
    step, stl, fcstd = f"{out}/chassis.step", f"{out}/chassis.stl", f"{out}/chassis.FCStd"  # output files
    shape.exportStep(step)  # STEP
    Mesh.export([body], stl)  # STL
    doc.saveAs(fcstd)  # parametric document
    density = job["density"] * 1e-9  # kg/mm^3
    solid = shape.Solids[0] if len(shape.Solids) == 1 else shape  # newer FreeCAD returns a Compound around the one solid, and only a Solid has MatrixOfInertia
    m = solid.MatrixOfInertia  # mm^5 about the centre of mass (unit density)
    k = density * 1e-6  # to kg m^2
    inertia = [m.A11 * k, m.A12 * k, m.A13 * k, m.A22 * k, m.A23 * k, m.A33 * k]  # upper triangle
    c = solid.CenterOfMass  # centre of mass
    return {"step": step, "stl": stl, "fcstd": fcstd, "holes_mm": holes, "version": ".".join(FreeCAD.Version()[:3]),  # files and version
            "mass": {"volume_mm3": solid.Volume, "mass_kg": solid.Volume * density, "com_mm": [c.x, c.y, c.z], "inertia_kg_m2": inertia}}  # mass section


def main():  # read job, run it, write result
    job = json.load(open(os.environ["AXIOM_JOB"], encoding="utf-8"))  # job file
    try:  # report errors as JSON
        result = {"chassis": chassis}[job["job"]](job)  # run the job
    except Exception:  # any failure
        result = {"error": traceback.format_exc()}  # error text
    with open(job["result"], "w", encoding="utf-8") as f:  # result file
        json.dump(result, f)  # write it


main()  # FreeCADCmd runs this file top to bottom
