"""Runs INSIDE FreeCADCmd (FreeCAD's own Python). Reads a job from AXIOM_JOB, builds geometry, writes result JSON. Tested with FreeCAD 1.1 / 26.3 from conda-forge."""  # module purpose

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
    tools = doc.addObject("Part::MultiFuse", "Cutters")  # all cutters in one
    tools.Shapes = cutters  # members
    body = doc.addObject("Part::Cut", "Chassis")  # plate minus cutters
    body.Base, body.Tool = plate, tools  # operands
    doc.recompute()  # build
    shape = body.Shape  # result of the cut (FreeCAD 1.x returns a Compound here, which has no inertia matrix)
    solids = shape.Solids  # the solid(s) inside it
    shape = solids[0] if len(solids) == 1 else solids[0].fuse(solids[1:])  # one solid for mass and inertia (found in the first real FreeCAD run)
    out = job["out_dir"]  # output folder
    step, stl, fcstd = f"{out}/chassis.step", f"{out}/chassis.stl", f"{out}/chassis.FCStd"  # output files
    shape.exportStep(step)  # STEP
    Mesh.export([body], stl)  # STL
    doc.saveAs(fcstd)  # parametric document
    density = job["density"] * 1e-9  # kg/mm^3
    m = shape.MatrixOfInertia  # mm^5 about the centre of mass (unit density)
    k = density * 1e-6  # to kg m^2
    inertia = [m.A11 * k, m.A12 * k, m.A13 * k, m.A22 * k, m.A23 * k, m.A33 * k]  # upper triangle
    c = shape.CenterOfMass  # centre of mass
    return {"step": step, "stl": stl, "fcstd": fcstd, "holes_mm": holes, "version": ".".join(FreeCAD.Version()[:3]),  # files and version
            "mass": {"volume_mm3": shape.Volume, "mass_kg": shape.Volume * density, "com_mm": [c.x, c.y, c.z], "inertia_kg_m2": inertia}}  # mass section


def main():  # read job, run it, write result
    job = json.load(open(os.environ["AXIOM_JOB"], encoding="utf-8"))  # job file
    try:  # report errors as JSON
        result = {"chassis": chassis}[job["job"]](job)  # run the job
    except Exception:  # any failure
        result = {"error": traceback.format_exc()}  # error text
    with open(job["result"], "w", encoding="utf-8") as f:  # result file
        json.dump(result, f)  # write it


main()  # FreeCADCmd runs this file top to bottom
