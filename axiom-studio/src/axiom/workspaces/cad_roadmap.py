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


ROADMAP: list[RoadmapItem] = [  # areas and items ordered by how often people use them
    RoadmapItem('Sketch', 'Line, rectangle, circle', PARTIAL, 'Axiom sketcher on the Top plane with grid and end-point snapping; other planes and FreeCAD Sketcher hosting later.'),  # line, rectangle, circle
    RoadmapItem('Sketch', 'Smart dimension', PARTIAL, 'Select an entity and type its size; sizes are shown on every entity. Not yet stored as driving constraints.'),  # smart dimension
    RoadmapItem('Sketch', 'Relations (horizontal, vertical, coincident, equal, tangent)', PLANNED, "Needs a constraint solver (FreeCAD's planegcs)."),  # relations
    RoadmapItem('Sketch', 'Arc and spline', PLANNED, ''),  # arc and spline
    RoadmapItem('Sketch', 'Trim, extend, offset, mirror entities', PLANNED, ''),  # trim, extend, offset, mirror entities
    RoadmapItem('Part modelling', 'Parametric part from dimensions', PARTIAL, 'Only the RB-1 chassis with a fixed set of parameters; Rebuild works.'),  # parametric part from dimensions
    RoadmapItem('Part modelling', 'Extrude and extruded cut from your own sketch', PARTIAL, 'Extrude works as a new body from closed outlines; extruded cut and merging with other bodies are planned.'),  # extrude and extruded cut from your own sketch
    RoadmapItem('Part modelling', 'Fillet and chamfer', PARTIAL, 'Chassis only: corner fillet on the plate and a 45 degree lead-in on the mounting holes (OpenCASCADE fillet; FreeCAD and OCP backends). Picking any edge in the 3D view is planned.'),  # fillet and chamfer
    RoadmapItem('Part modelling', 'Hole tool (tapped, counterbore, countersink)', PARTIAL, 'Chassis board holes: plain, counterbore or 90 degree countersink with their own sizes. Tapped (threaded) holes and holes placed on any face are planned.'),  # hole tool
    RoadmapItem('Part modelling', 'Linear and circular patterns, mirror', PLANNED, ''),  # linear and circular patterns, mirror
    RoadmapItem('Part modelling', 'Revolve, sweep, loft', PLANNED, ''),  # revolve, sweep, loft
    RoadmapItem('Part modelling', 'Shell, rib, draft', PLANNED, ''),  # shell, rib, draft
    RoadmapItem('Part modelling', 'Reference planes, axes and points', PLANNED, 'Default planes and origin are listed in the tree but cannot be picked yet.'),  # reference planes, axes and points
    RoadmapItem('Part modelling', 'Materials and mass properties', DONE, 'Material picker, volume, mass, centre of mass and inertia from OpenCASCADE.'),  # materials and mass properties
    RoadmapItem('Part modelling', 'Equations and global variables', PARTIAL, 'Chassis parameters act as variables; no equations between them yet.'),  # equations and global variables
    RoadmapItem('Part modelling', 'Configurations (variants of one part)', PLANNED, ''),  # configurations
    RoadmapItem('Interface', 'Command ribbon, feature tree, task pane, status bar', DONE, 'Familiar layout; unfinished tools greyed out and tagged Planned.'),  # command ribbon, feature tree, task pane, status bar
    RoadmapItem('Interface', 'Command search box', DONE, 'Type a command name in the ribbon search; planned commands say so.'),  # command search box
    RoadmapItem('Interface', 'Right-click shortcut menu in the 3D view', PARTIAL, 'Views, display style and fit work; other entries planned.'),  # right-click shortcut menu in the 3d view
    RoadmapItem('Interface', 'Mouse-gesture wheel', PLANNED, 'Right-drag gesture menu.'),  # mouse-gesture wheel
    RoadmapItem('Interface', 'Rollback bar', PLANNED, 'Drag to edit earlier features.'),  # rollback bar
    RoadmapItem('Interface', 'Rebuild errors list', PARTIAL, 'Rebuild errors go to the Problems tab; no per-feature list yet.'),  # rebuild errors list
    RoadmapItem('Interface', 'Version history with compare', PLANNED, 'Project history folder exists; no CAD compare view yet.'),  # version history with compare
    RoadmapItem('View', 'Shaded 3D view with orbit, zoom, standard views', DONE, "Axiom's own simple viewer."),  # shaded 3d view with orbit, zoom, standard views
    RoadmapItem('View', 'Display styles (shaded, wireframe)', DONE, 'Shaded with edges and hidden-lines-removed are planned.'),  # display styles
    RoadmapItem('View', 'Section view', PLANNED, 'Needs a clipping plane in the 3D view.'),  # section view
    RoadmapItem('View', 'Perspective and orthographic', PARTIAL, 'Orthographic only.'),  # perspective and orthographic
    RoadmapItem('View', 'Camera and lighting presets', PLANNED, ''),  # camera and lighting presets
    RoadmapItem('View', 'Pick faces and edges, hide and show bodies', PLANNED, ''),  # pick faces and edges, hide and show bodies
    RoadmapItem('Assembly', 'Place the PCB on the chassis', PARTIAL, 'Board outline on 8 mm standoffs; components not shown in 3D yet.'),  # place the pcb on the chassis
    RoadmapItem('Assembly', 'Check PCB mounting holes against the board', DONE, 'Warns when the hole pitch does not fit the board.'),  # check pcb mounting holes against the board
    RoadmapItem('Assembly', 'Insert components', PLANNED, ''),  # insert components
    RoadmapItem('Assembly', 'Mates (coincident, concentric, distance, angle)', PLANNED, 'FreeCAD Assembly solver.'),  # mates
    RoadmapItem('Assembly', 'Exploded view', PARTIAL, 'Exploded drawing with an explode slider; no step-by-step explode editor yet.'),  # exploded view
    RoadmapItem('Assembly', 'Interference and clearance check', PLANNED, ''),  # interference and clearance check
    RoadmapItem('Assembly', 'Fasteners library (screws, nuts, standoffs)', PLANNED, ''),  # fasteners library
    RoadmapItem('Assembly', 'Motion study timeline', PLANNED, 'Robot motion runs in the Robotics workspace (Gazebo).'),  # motion study timeline
    RoadmapItem('Drawing', 'Standard three views', PARTIAL, 'Drawn from bounding boxes.'),  # standard three views
    RoadmapItem('Drawing', 'Dimensions', PARTIAL, 'Overall sizes only.'),  # dimensions
    RoadmapItem('Drawing', 'Title block and sheet formats (ISO, ANSI)', PARTIAL, 'ISO-style A3 frame and title block; ANSI formats planned.'),  # title block and sheet formats
    RoadmapItem('Drawing', 'Balloons and BOM table', PARTIAL, 'On the exploded view.'),  # balloons and bom table
    RoadmapItem('Drawing', 'Section and detail views', PLANNED, 'FreeCAD TechDraw.'),  # section and detail views
    RoadmapItem('Drawing', 'GD&T symbols and tolerances', PLANNED, ''),  # gd&t symbols and tolerances
    RoadmapItem('Drawing', 'Export PDF, DXF and SVG', DONE, 'From Documents and manufacturing.'),  # export pdf, dxf and svg
    RoadmapItem('Evaluate', 'Mass properties', DONE, ''),  # mass properties
    RoadmapItem('Evaluate', 'Measure distances and angles', PLANNED, 'Needs picking in the 3D view.'),  # measure distances and angles
    RoadmapItem('Evaluate', 'Interference detection', PLANNED, ''),  # interference detection
    RoadmapItem('Evaluate', 'Curvature display', PLANNED, ''),  # curvature display
    RoadmapItem('Side panels', 'Roadmap', DONE, 'This list.'),  # roadmap
    RoadmapItem('Side panels', 'File explorer (project CAD files)', DONE, "Lists the project's cad folder."),  # file explorer
    RoadmapItem('Side panels', 'Design library', PLANNED, ''),  # design library
    RoadmapItem('Side panels', 'Appearances', PLANNED, ''),  # appearances
    RoadmapItem('Side panels', 'Custom properties', PLANNED, ''),  # custom properties
    RoadmapItem('Side panels', 'Simulation advisor', PLANNED, ''),  # simulation advisor
    RoadmapItem('Axiom links', 'Send mass properties to the robot (URDF link)', DONE, 'Updates base_link mass, inertia and mesh.'),  # send mass properties to the robot
    RoadmapItem('Axiom links', 'Send to Analysis', PARTIAL, 'Opens Analysis; studies run on simple shapes, not this part yet.'),  # send to analysis
    RoadmapItem('Axiom links', 'Send to Documents (drawings, BOM)', DONE, 'Opens the drawing sheets.'),  # send to documents
    RoadmapItem('Axiom links', 'PCB enclosure fit', PARTIAL, 'Checks mounting holes against the board outline.'),  # pcb enclosure fit
    RoadmapItem('Specialist tools', 'Sheet metal', PLANNED, 'FreeCAD SheetMetal workbench.'),  # sheet metal
    RoadmapItem('Specialist tools', 'Weldments and structural members', PLANNED, ''),  # weldments and structural members
    RoadmapItem('Specialist tools', 'Surfaces', PLANNED, ''),  # surfaces
    RoadmapItem('Specialist tools', 'Mold tools', PLANNED, ''),  # mold tools
    RoadmapItem('Specialist tools', 'Direct editing (move face, delete face)', PLANNED, ''),  # direct editing
    RoadmapItem('Files', 'STEP and STL export', DONE, 'Written by OpenCASCADE.'),  # step and stl export
    RoadmapItem('Files', 'Open STEP files from other tools', PARTIAL, 'Read for mass properties; not shown or editable as features.'),  # open step files from other tools
]  # end of roadmap

LABEL = {DONE: "Works", PARTIAL: "Partly", PLANNED: "Planned"}  # words shown to the user
MARK = {DONE: "[x]", PARTIAL: "[~]", PLANNED: "[ ]"}  # markdown checkbox per state


def to_markdown() -> str:  # the checklist file docs/cad_todo.md
    lines = ["# Mechanical CAD: to-do list", "",  # title
             "Compared with a full parametric CAD tool such as SolidWorks. Groups and items are ordered by how often people use them. Generated from `src/axiom/workspaces/cad_roadmap.py`, which also drives the Roadmap panel in the CAD workspace. `[x]` works, `[~]` partly works, `[ ]` planned.", ""]  # intro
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
