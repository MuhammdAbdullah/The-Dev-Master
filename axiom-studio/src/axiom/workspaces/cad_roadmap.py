"""What the Mechanical CAD workspace can and cannot do yet, compared with a full parametric CAD tool. Drives the Roadmap panel, the greyed-out ribbon tools and docs/cad_todo.md."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass  # plain record

DONE, PARTIAL, PLANNED = "done", "partial", "planned"  # the three states


@dataclass(frozen=True)  # fixed record
class RoadmapItem:  # one capability
    area: str  # group heading
    name: str  # capability
    status: str  # done, partial or planned
    note: str  # what exactly works or what is missing


ROADMAP: list[RoadmapItem] = [  # in the order shown
    RoadmapItem("Part modelling", "Parametric part from dimensions", PARTIAL, "Only the RB-1 chassis with a fixed set of parameters; Rebuild works."),  # chassis
    RoadmapItem("Part modelling", "Extrude and extruded cut from your own sketch", PLANNED, "Needs the sketcher first (FreeCAD PartDesign Pad and Pocket)."),  # extrude
    RoadmapItem("Part modelling", "Revolve, sweep, loft", PLANNED, "FreeCAD PartDesign Revolution, AdditivePipe, AdditiveLoft."),  # revolve
    RoadmapItem("Part modelling", "Hole tool (tapped, counterbore, countersink)", PLANNED, "FreeCAD PartDesign Hole; board holes in the chassis are plain drilled holes today."),  # hole
    RoadmapItem("Part modelling", "Fillet and chamfer", PLANNED, "FreeCAD PartDesign Fillet and Chamfer."),  # fillet
    RoadmapItem("Part modelling", "Linear and circular patterns, mirror", PLANNED, "FreeCAD PartDesign patterns."),  # patterns
    RoadmapItem("Part modelling", "Shell, rib, draft", PLANNED, "FreeCAD PartDesign Thickness, Rib (via Pad), Draft."),  # shell
    RoadmapItem("Part modelling", "Reference planes, axes and points", PLANNED, "Default planes and origin are listed in the tree but cannot be selected or added to yet."),  # reference geometry
    RoadmapItem("Part modelling", "Feature tree editing (rollback, reorder, suppress)", PLANNED, "The tree lists the chassis features; it cannot edit them yet."),  # tree editing
    RoadmapItem("Part modelling", "Equations and global variables", PARTIAL, "Chassis parameters act as variables; no equations between them yet."),  # equations
    RoadmapItem("Part modelling", "Materials and mass properties", DONE, "Material picker, volume, mass, centre of mass and inertia from OpenCASCADE."),  # mass
    RoadmapItem("Part modelling", "Configurations (variants of one part)", PLANNED, "Not started."),  # configurations
    RoadmapItem("Part modelling", "Sheet metal", PLANNED, "FreeCAD SheetMetal workbench (bends, flat pattern)."),  # sheet metal
    RoadmapItem("Part modelling", "Weldments and structural members", PLANNED, "FreeCAD frame tools."),  # weldments
    RoadmapItem("Part modelling", "Surfaces", PLANNED, "Not started."),  # surfaces
    RoadmapItem("Sketch", "2D sketcher (line, rectangle, circle, arc, spline)", PLANNED, "FreeCAD Sketcher hosted inside Axiom."),  # sketcher
    RoadmapItem("Sketch", "Dimensions and constraints (relations)", PLANNED, "FreeCAD Sketcher solver."),  # constraints
    RoadmapItem("Sketch", "Trim, extend, offset, mirror entities", PLANNED, "FreeCAD Sketcher tools."),  # sketch tools
    RoadmapItem("Assembly", "Place the PCB on the chassis", PARTIAL, "Board outline on 8 mm standoffs; no components on the board in 3D yet."),  # pcb
    RoadmapItem("Assembly", "Check PCB mounting holes against the board", DONE, "Warns when the hole pitch does not fit the board outline."),  # holes
    RoadmapItem("Assembly", "Insert components", PLANNED, "Only the chassis and the PCB exist today."),  # insert
    RoadmapItem("Assembly", "Mates (coincident, concentric, distance, angle)", PLANNED, "FreeCAD Assembly workbench solver."),  # mates
    RoadmapItem("Assembly", "Interference and clearance check", PLANNED, "OpenCASCADE boolean common."),  # interference
    RoadmapItem("Assembly", "Motion study", PLANNED, "Robot motion is in the Robotics workspace (Gazebo); no CAD motion study yet."),  # motion
    RoadmapItem("Evaluate", "Measure distances and angles", PLANNED, "Needs face and edge picking in the 3D view."),  # measure
    RoadmapItem("Evaluate", "Section view", PLANNED, "Needs a clipping plane in the 3D view."),  # section
    RoadmapItem("Evaluate", "Send mass properties to the robot model", DONE, "Updates base_link mass, centre of mass, inertia and mesh."),  # robot
    RoadmapItem("Evaluate", "Stress and thermal study of the part", PARTIAL, "Analysis workspace runs CalculiX on simple shapes, not on this part yet."),  # simulation
    RoadmapItem("Drawing", "Standard three views with overall dimensions", PARTIAL, "Documents and manufacturing workspace; drawn from bounding boxes."),  # three views
    RoadmapItem("Drawing", "Real edges, hidden lines, section and detail views", PLANNED, "FreeCAD TechDraw."),  # techdraw
    RoadmapItem("Drawing", "Model dimensions, tolerances and GD&T", PLANNED, "FreeCAD TechDraw dimensions."),  # dims
    RoadmapItem("Drawing", "Exploded view with balloons and parts list", PARTIAL, "Bodies are drawn as boxes."),  # exploded
    RoadmapItem("Drawing", "Export PDF, DXF and SVG", DONE, "From the Documents and manufacturing workspace."),  # export
    RoadmapItem("View and files", "Shaded 3D view with orbit, zoom, standard views", DONE, "Axiom's own simple viewer."),  # view
    RoadmapItem("View and files", "Pick faces and edges, hide and show bodies, appearances", PLANNED, "Comes with hosting FreeCAD's 3D view."),  # picking
    RoadmapItem("View and files", "STEP and STL export", DONE, "Written by OpenCASCADE."),  # export
    RoadmapItem("View and files", "Open STEP files from other tools", PARTIAL, "Read for mass properties; not shown or editable as features."),  # import
    RoadmapItem("View and files", "Design library and toolbox (fasteners, bearings)", PLANNED, "Not started."),  # library
]  # end of roadmap

LABEL = {DONE: "Works", PARTIAL: "Partly", PLANNED: "Planned"}  # words shown to the user
MARK = {DONE: "[x]", PARTIAL: "[~]", PLANNED: "[ ]"}  # markdown checkbox per state


def to_markdown() -> str:  # the checklist file docs/cad_todo.md
    lines = ["# Mechanical CAD: to-do list", "",  # title
             "Compared with a full parametric CAD tool such as SolidWorks. Generated from `src/axiom/workspaces/cad_roadmap.py`, which also drives the Roadmap panel in the CAD workspace. `[x]` works, `[~]` partly works, `[ ]` planned.", ""]  # intro
    area = ""  # current group
    for item in ROADMAP:  # each capability
        if item.area != area:  # new group
            area = item.area  # remember it
            lines += [f"## {area}", ""]  # heading
        lines.append(f"- {MARK[item.status]} **{item.name}**: {item.note}")  # one line
        if item is ROADMAP[-1] or ROADMAP[ROADMAP.index(item) + 1].area != area:  # last of its group
            lines.append("")  # blank line after the group
    done = sum(i.status == DONE for i in ROADMAP)  # count done
    part = sum(i.status == PARTIAL for i in ROADMAP)  # count partial
    lines.append(f"Totals: {done} work, {part} partly, {len(ROADMAP) - done - part} planned.")  # summary
    return "\n".join(lines) + "\n"  # text
