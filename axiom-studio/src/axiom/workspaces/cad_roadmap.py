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
    RoadmapItem('Sketch', 'Smart dimension', PARTIAL, 'Select an entity and type its size; sizes are shown on every entity. Features that use the sketch follow the new size. Not yet stored as driving constraints or relations.'),  # smart dimension
    RoadmapItem('Sketch', 'Relations (horizontal, vertical, coincident, equal, tangent)', PARTIAL, "Axiom's own small solver (damped Gauss-Newton, pure Python, not FreeCAD planegcs): horizontal, vertical, coincident, equal, parallel, perpendicular, tangent (line-circle, circle-circle), fixed, plus driving length/radius/diameter dimensions typed in Smart dimension; conflicts are refused and undone. Lines, circles and arcs only: no relations on rectangles or splines, no point-to-point distance or angle dimensions, no colour display of fully constrained sketches."),  # relations
    RoadmapItem('Sketch', 'Arc and spline', PARTIAL, 'Arc by centre and ends or by three points; fit-point spline (Catmull-Rom on screen and in the mesh extrude, exact interpolating B-spline in the OpenCASCADE features, so the two differ by a small amount between fit points). Arcs and splines join lines into closed profiles for extrude, cut and revolve. No control-point splines, no tangent handles, no ellipses; a lone full-circle arc should be drawn as a circle.'),  # arc and spline
    RoadmapItem('Sketch', 'Trim, extend, offset, mirror entities', PARTIAL, 'Trim lines, arcs and circles at their crossings with lines, arcs, circles, rectangles and splines; extend lines and arcs to the next entity; offset a line, arc, circle or rectangle (click the side); mirror entities about a line or the x or y axis. Not available: trim or offset of splines, trimming rectangles (draw lines instead), offset of connected chains, dynamic mirror (copies are independent).'),  # editing tools
    RoadmapItem('Part modelling', 'Parametric part from dimensions', PARTIAL, 'The RB-1 chassis with its parameters, plus a feature-history part built from sketches (saved in cad/part.json). Double-click a feature to edit its numbers; features follow their sketch; right-click to suppress, roll back or delete.'),  # parametric part from dimensions
    RoadmapItem('Part modelling', 'Extrude and extruded cut from your own sketch', PARTIAL, 'Exact OpenCASCADE solids: extrude and extruded cut merge with the part, circles are true circles. Sketches can be on any plane (start height is measured along the plane normal); no mid-plane or two-direction extrude, no draft.'),  # extrude and extruded cut from your own sketch
    RoadmapItem('Part modelling', 'Fillet and chamfer', PARTIAL, 'Any part: edges chosen by rule (vertical, top, bottom, top outline, bottom outline, all, horizontal) or clicked in the 3D view (Ctrl+click for several, choose picked in the dialog). Picks are stored as descriptors and matched again after a rebuild; a pick that moved a lot or became ambiguous gives an error, not a wrong edge. Also the chassis corner fillet and hole chamfer.'),  # fillet and chamfer
    RoadmapItem('Part modelling', 'Hole tool (tapped, counterbore, countersink)', PARTIAL, 'Holes at any x, y on the top face or on a clicked flat face (x, y measured on that face from the world origin projected onto it): plain, blind, counterbore, countersink, plus the chassis board holes. Tapped (threaded) holes are planned; the position is typed, not clicked.'),  # hole tool
    RoadmapItem('Part modelling', 'Linear and circular patterns, mirror', PARTIAL, 'Repeat an extrude, cut, revolve or hole: linear (x, y, z spacing), circular (about a vertical axis) and mirror (x, y or z plane). Patterns of faces and bodies are planned.'),  # linear and circular patterns, mirror
    RoadmapItem('Part modelling', 'Revolve, sweep, loft', PARTIAL, 'Revolve and revolved cut (any angle, about the sketch x or y axis), loft between the first outline of two sketches (smooth or straight), sweep of a profile along a plan-view path of connected lines (rounded corners). No guide curves, no 3D paths, no cut versions of sweep and loft.'),  # revolve, sweep, loft
    RoadmapItem('Part modelling', 'Shell, rib, draft', PARTIAL, 'Shell (open top, bottom or any clicked faces; it must come before pockets and blind holes, a kernel limit the message explains), rib (thin walls on sketch lines, standing from a chosen height) and draft (tilts all vertical flat walls from the bottom). Draft of chosen faces, parting-line drafts and curved ribs are planned.'),  # shell, rib, draft
    RoadmapItem('Part modelling', 'Reference planes, axes and points', PARTIAL, 'Planes offset from a plane, at an angle to a plane, through three points, or on a face of the part chosen by rule (top, bottom, front, back, left, right); axes through two points or normal to a plane; points by x, y, z or on a plane. Sketches (and so extrude, cut, revolve, loft, rib) sit on Front, Top, Right or any of these planes and are checked against hand-calculated volumes. Planes from faces and three points are fixed, they do not follow later edits; axes and points are drawn but no feature uses them as input yet; sweep and holes ignore the plane; a plane cannot be made by clicking a face in the 3D view yet.'),  # reference planes, axes and points
    RoadmapItem('Part modelling', 'Materials and mass properties', DONE, 'Material picker, volume, mass, centre of mass and inertia from OpenCASCADE.'),  # materials and mass properties
    RoadmapItem('Part modelling', 'Equations and global variables', PARTIAL, 'Chassis parameters act as variables; no equations between them yet.'),  # equations and global variables
    RoadmapItem('Part modelling', 'Configurations (variants of one part)', PARTIAL, 'Named variants that override top-level feature numbers (depth, diameter, size, ...) and suppress states; switch the active one and the part rebuilds (checked by volume of each variant). Saved in cad/configurations.json. Sketch dimensions, assembly components and drawings do not follow configurations yet; no design tables.'),  # configurations
    RoadmapItem('Interface', 'Command ribbon, feature tree, task pane, status bar', DONE, 'Familiar layout; unfinished tools greyed out and tagged Planned.'),  # command ribbon, feature tree, task pane, status bar
    RoadmapItem('Interface', 'Feature tree icons', DONE, 'Every row has an icon by feature type; suppressed and rolled-back features go grey.'),  # feature tree icons
    RoadmapItem('Interface', 'Command search box', DONE, 'Type a command name in the ribbon search; planned commands say so.'),  # command search box
    RoadmapItem('Interface', 'Right-click shortcut menu in the 3D view', PARTIAL, 'Views, display style, fit, hide body, show all, clear selection and measure picked work; other entries planned.'),  # right-click shortcut menu in the 3d view
    RoadmapItem('Interface', 'Mouse-gesture wheel', PARTIAL, 'Right-drag in the 3D view opens a wheel of 8 commands (front, right, top, isometric, fit, perspective, wireframe, appearance); release over a sector to run it, release in the centre to cancel. A right click without a drag still opens the normal menu. Fixed command set, not customisable.'),  # mouse-gesture wheel
    RoadmapItem('Interface', 'Rollback bar', PARTIAL, 'Right-click a feature: Roll back to here, Roll forward. Later features are greyed and not built. No draggable bar; new features can only be added at the end.'),  # rollback bar
    RoadmapItem('Interface', 'Rebuild errors list', PARTIAL, 'Errors name the failing feature and go to the Problems tab; no clickable per-feature list yet.'),  # rebuild errors list
    RoadmapItem('Interface', 'Version history with compare', PARTIAL, 'The part is snapshotted into the project history folder on every change; Evaluate > Version history lists them and shows a text diff of the feature lists (added, removed, changed numbers, suppressed, order). No graphical compare and no restore button yet.'),  # version history with compare
    RoadmapItem('View', 'Shaded 3D view with orbit, zoom, standard views', DONE, "Axiom's own simple viewer."),  # shaded 3d view with orbit, zoom, standard views
    RoadmapItem('View', 'Display styles (shaded, wireframe)', DONE, 'Shaded (with dark lines on sharp edges) and wireframe. Hidden-line display in the 3D view is planned (drawings already do it).'),  # display styles
    RoadmapItem('View', 'View cube and CAD-style viewport', DONE, 'Clickable view cube (click a face to look at it), edge lines, blue-grey gradient background, axis triad. Axiom drawn, own look.'),  # view cube
    RoadmapItem('View', 'Section view', PARTIAL, 'Feature parts: cut at an x, y or z plane and keep either side (display only; mass and STEP stay whole). Not for the chassis or in drawings yet; no interactive plane drag.'),  # section view
    RoadmapItem('View', 'Perspective and orthographic', DONE, 'Toolbar toggle; perspective divide with an adjustable field of view (10 to 120 degrees); faces are ordered by distance from the eye. Painter-style software rendering, so interpenetrating faces can still show ordering artefacts.'),  # perspective and orthographic
    RoadmapItem('View', 'Camera and lighting presets', PARTIAL, 'Isometric, dimetric, trimetric and default cameras; six light-direction presets (default, top, front, left, right, back). No saved custom cameras, no shadows, no headlight.'),  # camera and lighting presets
    RoadmapItem('View', 'Pick faces and edges, hide and show bodies', PARTIAL, 'Click a face or edge of the feature part or a component (hover and selection highlight, Ctrl+click for several, status bar shows type, area or length). Hide and show bodies (the part, components, chassis) from the right-click menu or a component row; hiding is display only and is saved in cad/hidden.json. Limits: the highlight of a picked edge is drawn over the model even when it is behind a face; the chassis, board and older mesh extrudes are not pickable; picking is off in a section view; with an assembly, the part is picked as its component; no box or lasso select; no vertex picking.'),  # pick faces and edges, hide and show bodies
    RoadmapItem('Assembly', 'Place the PCB on the chassis', PARTIAL, 'Board outline on 8 mm standoffs; components not shown in 3D yet.'),  # place the pcb on the chassis
    RoadmapItem('Assembly', 'Check PCB mounting holes against the board', DONE, 'Warns when the hole pitch does not fit the board.'),  # check pcb mounting holes against the board
    RoadmapItem('Assembly', 'Insert components', PARTIAL, 'Insert the feature part, the RB-1 chassis or any STEP file in the cad folder, with a position and rotation; saved in cad/assembly.json. Components cannot be edited in place yet.'),  # insert components
    RoadmapItem('Assembly', 'Mates (coincident, concentric, distance, angle)', PARTIAL, 'Position mates with a gap: rest on, under, beside (x or y), centre, flush bottom; solved in order. No concentric or angle mates, no face picking, no solver for loops.'),  # mates
    RoadmapItem('Assembly', 'Exploded view', PARTIAL, 'Exploded drawing with an explode slider; no step-by-step explode editor yet.'),  # exploded view
    RoadmapItem('Assembly', 'Interference and clearance check', PARTIAL, 'Overlap volume of every pair of components (touching is not interference) and the smallest distance between two components. Clashes are listed, not highlighted in 3D.'),  # interference and clearance check
    RoadmapItem('Assembly', 'Fasteners library (screws, nuts, standoffs)', PARTIAL, 'Socket head cap screws (ISO 4762), hex nuts (ISO 4032), plain washers (ISO 7089) and hex standoffs, M2 to M12, built from the standard tables and inserted as assembly components (mates, interference and clearance work on them). No threads, no automatic placement into holes. They are counted in the assembly BOM (Documents and manufacturing).'),  # fasteners library
    RoadmapItem('Assembly', 'Motion study timeline', PLANNED, 'Robot motion runs in the Robotics workspace (Gazebo).'),  # motion study timeline
    RoadmapItem('Drawing', 'Standard three views', PARTIAL, 'The CAD feature part is drawn from its real solid by hidden-line projection (front, top, left side; first-angle; hidden edges dashed). Other bodies are still drawn from bounding boxes.'),  # standard three views
    RoadmapItem('Drawing', 'Dimensions', PARTIAL, 'Overall sizes plus hole diameters on the CAD feature part. With Drawing > Auto dimensions the sheet also gets hole positions from the left and bottom edges (axis-aligned circular holes only). No tolerances, no dimensions picked from edges.'),  # dimensions
    RoadmapItem('Drawing', 'Title block and sheet formats (ISO, ANSI)', PARTIAL, 'ISO-style A3 frame and title block, plus ANSI A (279.4 x 215.9), B (431.8 x 279.4), C (558.8 x 431.8) and D (863.6 x 558.8 mm) with frame and title block (Drawing > Sheet format; ANSI sheets default to third-angle projection). Simplified frame: no zone letters or numbers, title block is not the full standard layout; the PDF page matches the sheet size.'),  # title block and sheet formats
    RoadmapItem('Drawing', 'Balloons and BOM table', PARTIAL, 'Balloons on the exploded view. The CAD assembly BOM sheet in Documents and manufacturing lists every component including fasteners, grouped by designation with quantities (item, designation, quantity, type). No balloons on the CAD assembly drawing, no custom columns.'),  # balloons and bom table
    RoadmapItem('Drawing', 'Section and detail views', PARTIAL, 'Section views cut the solid with an x, y or z plane (keeps the lower side), project the cut with 45 degree hatching on the cut face, draw the cutting plane with arrows and letters, and label SECTION A-A. Detail views cut a circle out of any view and enlarge it by a chosen zoom with the letter and scale label. Axis-aligned planes only: no offset or aligned sections, no half sections, hatch is not material specific, no break views.'),  # section and detail views
    RoadmapItem('Drawing', 'GD&T symbols and tolerances', PARTIAL, 'Feature control frames drawn on the sheet: 14 characteristic symbols (flatness, perpendicularity, position, and so on), tolerance value, diameter zone, MMC/LMC and up to three datum letters, datum feature symbols and leaders. Annotations only: nothing is checked against the model, no automatic placement on faces, no dimension tolerances.'),  # gd&t symbols and tolerances
    RoadmapItem('Drawing', 'Export PDF, DXF and SVG', DONE, 'From Documents and manufacturing.'),  # export pdf, dxf and svg
    RoadmapItem('Evaluate', 'Mass properties', DONE, ''),  # mass properties
    RoadmapItem('Evaluate', 'Measure distances and angles', PARTIAL, 'Smallest distance between two components, with the closest points; or pick two faces or edges in the 3D view for the smallest distance, the distance between the click points and the angle (two flat faces: between outward normals and interior angle; two straight edges: acute angle). No vertex snapping, radius or diameter readout, or persistent measurement annotations yet.'),  # measure distances and angles
    RoadmapItem('Evaluate', 'Interference detection', PARTIAL, 'Same check as in Assembly: overlap volume per pair, reported in the Problems tab.'),  # interference detection
    RoadmapItem('Evaluate', 'Curvature display', PLANNED, ''),  # curvature display
    RoadmapItem('Side panels', 'Roadmap', DONE, 'This list.'),  # roadmap
    RoadmapItem('Side panels', 'File explorer (project CAD files)', DONE, "Lists the project's cad folder."),  # file explorer
    RoadmapItem('Side panels', 'Design library', PARTIAL, 'The fastener library only. Saved personal parts and templates are planned.'),  # design library
    RoadmapItem('Side panels', 'Appearances', PARTIAL, 'A colour for the chassis, the feature part and each component: material presets or any colour, saved with the project, listed in the Display tab. Colour only: no textures, shine, transparency or decals; not per face.'),  # appearances
    RoadmapItem('Side panels', 'Custom properties', DONE, 'Name/value pairs (Part number, Vendor, Description, Cost and your own) for the part, chassis and each component, saved in cad/properties.json. They appear in the Documents BOM (Mechanical lines) and the part number is used on the CAD part drawing. Text only: no cost roll-up, no property-driven drawing notes.'),  # custom properties
    RoadmapItem('Side panels', 'Simulation advisor', PLANNED, ''),  # simulation advisor
    RoadmapItem('Axiom links', 'Send mass properties to the robot (URDF link)', DONE, 'Updates base_link mass, inertia and mesh.'),  # send mass properties to the robot
    RoadmapItem('Axiom links', 'Send to Analysis', PARTIAL, 'Opens Analysis; studies run on simple shapes, not this part yet.'),  # send to analysis
    RoadmapItem('Axiom links', 'Send to Documents (drawings, BOM)', DONE, 'Opens the drawing sheets.'),  # send to documents
    RoadmapItem('Axiom links', 'PCB enclosure fit', PARTIAL, 'Checks mounting holes against the board outline.'),  # pcb enclosure fit
    RoadmapItem('Specialist tools', 'Sheet metal', PARTIAL, 'Base flange from a sketch (circles become holes), edge flange and hem (front, back, left, right, edge N or a clicked straight plate edge; several flanges per edge on split ranges; flanges on flanges; up or down; any angle, inside radius), jog (two opposite bends, offset height and angle), sketched bend (one straight line across the plate, up to 180 degrees), circles and slots in flange faces, corner relief proposed where flanges meet, bend allowance BA = angle x (R + K x T), flat pattern with blank size, DXF with bend lines, direction and angle text and a bend table, and a Flat check that prints blank length per bend and the flat-versus-solid volume (equal only at K = 0.5). Checks per material table: minimum radius, minimum flange length, minimum relief. Typical values only, verify with your shop. Sketched bend needs a rectangular bend zone and one bend per part. Lofted bends, forming tools and springback are planned.'),  # sheet metal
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
