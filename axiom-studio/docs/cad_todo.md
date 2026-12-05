# Mechanical CAD: to-do list

Compared with a full parametric CAD tool such as SolidWorks. Generated from `src/axiom/workspaces/cad_roadmap.py`, which also drives the Roadmap panel in the CAD workspace. `[x]` works, `[~]` partly works, `[ ]` planned.

## Part modelling

- [~] **Parametric part from dimensions**: Only the RB-1 chassis with a fixed set of parameters; Rebuild works.
- [ ] **Extrude and extruded cut from your own sketch**: Needs the sketcher first (FreeCAD PartDesign Pad and Pocket).
- [ ] **Revolve, sweep, loft**: FreeCAD PartDesign Revolution, AdditivePipe, AdditiveLoft.
- [ ] **Hole tool (tapped, counterbore, countersink)**: FreeCAD PartDesign Hole; board holes in the chassis are plain drilled holes today.
- [ ] **Fillet and chamfer**: FreeCAD PartDesign Fillet and Chamfer.
- [ ] **Linear and circular patterns, mirror**: FreeCAD PartDesign patterns.
- [ ] **Shell, rib, draft**: FreeCAD PartDesign Thickness, Rib (via Pad), Draft.
- [ ] **Reference planes, axes and points**: Default planes and origin are listed in the tree but cannot be selected or added to yet.
- [ ] **Feature tree editing (rollback, reorder, suppress)**: The tree lists the chassis features; it cannot edit them yet.
- [~] **Equations and global variables**: Chassis parameters act as variables; no equations between them yet.
- [x] **Materials and mass properties**: Material picker, volume, mass, centre of mass and inertia from OpenCASCADE.
- [ ] **Configurations (variants of one part)**: Not started.
- [ ] **Sheet metal**: FreeCAD SheetMetal workbench (bends, flat pattern).
- [ ] **Weldments and structural members**: FreeCAD frame tools.
- [ ] **Surfaces**: Not started.

## Sketch

- [ ] **2D sketcher (line, rectangle, circle, arc, spline)**: FreeCAD Sketcher hosted inside Axiom.
- [ ] **Dimensions and constraints (relations)**: FreeCAD Sketcher solver.
- [ ] **Trim, extend, offset, mirror entities**: FreeCAD Sketcher tools.

## Assembly

- [~] **Place the PCB on the chassis**: Board outline on 8 mm standoffs; no components on the board in 3D yet.
- [x] **Check PCB mounting holes against the board**: Warns when the hole pitch does not fit the board outline.
- [ ] **Insert components**: Only the chassis and the PCB exist today.
- [ ] **Mates (coincident, concentric, distance, angle)**: FreeCAD Assembly workbench solver.
- [ ] **Interference and clearance check**: OpenCASCADE boolean common.
- [ ] **Motion study**: Robot motion is in the Robotics workspace (Gazebo); no CAD motion study yet.

## Evaluate

- [ ] **Measure distances and angles**: Needs face and edge picking in the 3D view.
- [ ] **Section view**: Needs a clipping plane in the 3D view.
- [x] **Send mass properties to the robot model**: Updates base_link mass, centre of mass, inertia and mesh.
- [~] **Stress and thermal study of the part**: Analysis workspace runs CalculiX on simple shapes, not on this part yet.

## Drawing

- [~] **Standard three views with overall dimensions**: Documents and manufacturing workspace; drawn from bounding boxes.
- [ ] **Real edges, hidden lines, section and detail views**: FreeCAD TechDraw.
- [ ] **Model dimensions, tolerances and GD&T**: FreeCAD TechDraw dimensions.
- [~] **Exploded view with balloons and parts list**: Bodies are drawn as boxes.
- [x] **Export PDF, DXF and SVG**: From the Documents and manufacturing workspace.

## View and files

- [x] **Shaded 3D view with orbit, zoom, standard views**: Axiom's own simple viewer.
- [ ] **Pick faces and edges, hide and show bodies, appearances**: Comes with hosting FreeCAD's 3D view.
- [x] **STEP and STL export**: Written by OpenCASCADE.
- [~] **Open STEP files from other tools**: Read for mass properties; not shown or editable as features.
- [ ] **Design library and toolbox (fasteners, bearings)**: Not started.

Totals: 6 work, 7 partly, 25 planned.
