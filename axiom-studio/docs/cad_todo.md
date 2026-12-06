# Mechanical CAD: to-do list

Compared with a full parametric CAD tool such as SolidWorks. Groups and items are ordered by how often people use them. Generated from `src/axiom/workspaces/cad_roadmap.py`, which also drives the Roadmap panel in the CAD workspace. `[x]` works, `[~]` partly works, `[ ]` planned.

## Sketch

- [~] **Line, rectangle, circle**: Axiom sketcher on the Top plane with grid and end-point snapping; other planes and FreeCAD Sketcher hosting later.
- [~] **Smart dimension**: Select an entity and type its size; sizes are shown on every entity. Not yet stored as driving constraints.
- [ ] **Relations (horizontal, vertical, coincident, equal, tangent)**: Needs a constraint solver (FreeCAD's planegcs).
- [ ] **Arc and spline**: 
- [ ] **Trim, extend, offset, mirror entities**: 

## Part modelling

- [~] **Parametric part from dimensions**: Only the RB-1 chassis with a fixed set of parameters; Rebuild works.
- [~] **Extrude and extruded cut from your own sketch**: Extrude works as a new body from closed outlines; extruded cut and merging with other bodies are planned.
- [ ] **Fillet and chamfer**: OpenCASCADE fillet and chamfer.
- [ ] **Hole tool (tapped, counterbore, countersink)**: Board holes in the chassis are plain drilled holes today.
- [ ] **Linear and circular patterns, mirror**: 
- [ ] **Revolve, sweep, loft**: 
- [ ] **Shell, rib, draft**: 
- [ ] **Reference planes, axes and points**: Default planes and origin are listed in the tree but cannot be picked yet.
- [x] **Materials and mass properties**: Material picker, volume, mass, centre of mass and inertia from OpenCASCADE.
- [~] **Equations and global variables**: Chassis parameters act as variables; no equations between them yet.
- [ ] **Configurations (variants of one part)**: 

## Interface

- [x] **Command ribbon, feature tree, task pane, status bar**: Familiar layout; unfinished tools greyed out and tagged Planned.
- [x] **Command search box**: Type a command name in the ribbon search; planned commands say so.
- [~] **Right-click shortcut menu in the 3D view**: Views, display style and fit work; other entries planned.
- [ ] **Mouse-gesture wheel**: Right-drag gesture menu.
- [ ] **Rollback bar**: Drag to edit earlier features.
- [~] **Rebuild errors list**: Rebuild errors go to the Problems tab; no per-feature list yet.
- [ ] **Version history with compare**: Project history folder exists; no CAD compare view yet.

## View

- [x] **Shaded 3D view with orbit, zoom, standard views**: Axiom's own simple viewer.
- [x] **Display styles (shaded, wireframe)**: Shaded with edges and hidden-lines-removed are planned.
- [ ] **Section view**: Needs a clipping plane in the 3D view.
- [~] **Perspective and orthographic**: Orthographic only.
- [ ] **Camera and lighting presets**: 
- [ ] **Pick faces and edges, hide and show bodies**: 

## Assembly

- [~] **Place the PCB on the chassis**: Board outline on 8 mm standoffs; components not shown in 3D yet.
- [x] **Check PCB mounting holes against the board**: Warns when the hole pitch does not fit the board.
- [~] **Insert components**: Blocks, cylinders, the chassis part and library fasteners; a file browser for any STEP part is planned.
- [x] **Mates (coincident, concentric, distance, angle)**: Also parallel, perpendicular, gear and rotation drive; Axiom least-squares solver on OpenCASCADE geometry with DOF status. Entities are picked from lists (3D picking planned).
- [x] **Exploded view**: Step-by-step explode editor, auto explode and collapse slider; exploded STEP and drawings.
- [~] **Interference and clearance check**: Exact overlap volumes between parts (screw threads flagged as expected); clearance distances planned.
- [x] **Fasteners library (screws, nuts, standoffs)**: ISO 4762, 4017, 10642 screws, ISO 4032 nuts, ISO 7089 washers and hex standoffs; insert on a hole with mates. Threads not modelled.
- [~] **Motion study timeline**: Timeline with key points driving mates, playback and CSV; kinematic only (no forces). Dynamics run in Robotics (Gazebo).

## Drawing

- [x] **Standard three views**: Front, top, side and isometric by OpenCASCADE hidden-line removal on the exact model, first or third angle.
- [~] **Dimensions**: Auto overall sizes and hole callouts, picked linear and diameter dimensions with tolerances, measured from the model; not yet tied to edges when the model changes.
- [x] **Title block and sheet formats (ISO, ANSI)**: ISO A4 to A0 and ANSI A to E sheets, zone borders, ISO 7200 and ASME-style title blocks, projection symbols.
- [x] **Balloons and BOM table**: Balloons from the assembly BOM on any view; BOM table above the title block.
- [~] **Section and detail views**: Straight full sections with hatching and detail circles at any scale; offset, aligned and broken-out sections planned.
- [x] **GD&T symbols and tolerances**: All 14 ASME/ISO characteristics, feature control frames with Ø zone, Ⓜ/Ⓛ and datums, datum feature symbols; composite frames planned.
- [x] **Export PDF, DXF and SVG**: Vector PDF, DXF R12 with layers and line types, and SVG from the drawing sheet; also from Documents and manufacturing.

## Evaluate

- [x] **Mass properties**: 
- [ ] **Measure distances and angles**: Needs picking in the 3D view.
- [x] **Interference detection**: Exact boolean overlap volumes between assembly parts.
- [ ] **Curvature display**: 

## Side panels

- [x] **Roadmap**: This list.
- [x] **File explorer (project CAD files)**: Lists the project's cad folder.
- [ ] **Design library**: 
- [ ] **Appearances**: 
- [ ] **Custom properties**: 
- [ ] **Simulation advisor**: 

## Axiom links

- [x] **Send mass properties to the robot (URDF link)**: Updates base_link mass, inertia and mesh.
- [~] **Send to Analysis**: Opens Analysis; studies run on simple shapes, not this part yet.
- [x] **Send to Documents (drawings, BOM)**: Opens the drawing sheets.
- [~] **PCB enclosure fit**: Checks mounting holes against the board outline.

## Specialist tools

- [ ] **Sheet metal**: FreeCAD SheetMetal workbench.
- [ ] **Weldments and structural members**: 
- [ ] **Surfaces**: 
- [ ] **Mold tools**: 
- [ ] **Direct editing (move face, delete face)**: 

## Files

- [x] **STEP and STL export**: Written by OpenCASCADE.
- [~] **Open STEP files from other tools**: Read for mass properties; not shown or editable as features.

Totals: 21 work, 17 partly, 27 planned.
