# Mechanical CAD: to-do list

Compared with a full parametric CAD tool such as SolidWorks. Groups and items are ordered by how often people use them. Generated from `src/axiom/workspaces/cad_roadmap.py`, which also drives the Roadmap panel in the CAD workspace. `[x]` works, `[~]` partly works, `[ ]` planned.

## Sketch

- [~] **Line, rectangle, circle**: Axiom sketcher on the Top plane with grid and end-point snapping; other planes and FreeCAD Sketcher hosting later.
- [~] **Smart dimension**: Select a line, circle, arc, ellipse or a rectangle side and type its size: it is stored as a driving dimension and the solver moves everything joined to it. Two-click dimensions (More dimensions): distance between two points, horizontal and vertical distance, angle between two lines. Sizes are shown on every entity. Not available: dimension text placement, reference (driven) dimensions, equations between dimensions.
- [~] **Relations (horizontal, vertical, coincident, equal, tangent)**: Axiom's own small solver (damped Gauss-Newton with retries, pure Python with numpy used when installed, not FreeCAD planegcs), solved per group of joined entities: horizontal, vertical, coincident, equal, parallel, perpendicular, tangent (line-circle, circle-circle, and at the end points of lines, arcs and splines), fixed, midpoint, concentric, collinear, symmetric, point on line or circle. Works on lines, circles, arcs, ellipses, rectangles (a relation names one side or corner; centre and 3-point rectangles are turned and their angle is a solver unknown) and fit-point splines (end and fit points, tangent at the ends). Conflicts are refused and undone with a minimal conflicting set named (a 24-sided polygon with two conflicting lengths: 0.1 s with numpy, 3 s without; was 13 s). The degrees of freedom come from an SVD (numpy) or a pivoted QR (pure Python) with a relative threshold of 1e-8, so constraints 1e-6 rad apart are told apart; below about 1e-7 rad they count as one. The Sketch edit panel lists every relation and dimension with a tick box (suppress), delete and edit value. Tolerance 1e-6 mm. Limits: no relation to the middle of a spline or to the focus of a conic (conics are fit splines), nothing between ellipses except concentric, major and minor.
- [~] **Arc and spline**: Arc by centre and ends or by three points; fit-point spline. The spline is one curve everywhere: the canvas, the mesh extrude, the solver and the OpenCASCADE features use the same C2 cubic interpolation (chord-length parameters, end slopes from the cubic through the end four points), checked against GeomAPI_Interpolate to 1e-9 mm. Arcs and splines join lines into closed profiles for extrude, cut and revolve. No control-point splines, no tangent handles (use a tangent relation); a lone full-circle arc should be drawn as a circle.
- [~] **Trim, extend, offset, mirror entities**: Trim lines, arcs and circles at their crossings with lines, arcs, circles, rectangles and splines; the relations and dimensions of the trimmed entity are kept on the pieces that still hold them (length dimensions are kept at the new length). Extend lines and arcs to the next entity. Offset a line, arc, circle, rectangle (also turned), a whole connected chain of lines, arcs and splines (inner corners trimmed, outer corners rounded or mitered) or a spline (sampled, within 0.01 mm of the offset distance, reported). Mirror entities about a line or the x or y axis. Not available: trim of splines, trimming rectangles (draw lines instead), dynamic mirror and offset (copies are independent), offset of ellipses; a spline joined to a line or arc at a corner is always rounded, not mitered.
- [~] **Degrees of freedom, colours and dragging**: After every change the sketch is classed under-defined, fully defined, over-defined (redundant relations, named) or conflicting; entities are coloured blue, green, magenta and red and the header shows the remaining degrees of freedom. Select tool: drag an end point or an entity and the solver moves what is joined to it (a fixed or sized part resists and the point slides along the constraints). Undo and redo inside the sketch (Ctrl+Z, Ctrl+Y, 100 steps, whole-sketch snapshots, one step per drag). Limits: the count is numerical (cannot separate constraints closer than about 1e-7 rad); dragging is checked headless only, not yet on a real screen.
- [~] **Ellipse, polygon, slot, centre line, construction geometry**: Ellipse (exact in the OpenCASCADE features, a 96-sided polygon in the mesh extrude, area 0.07 % low); regular polygon and slot built from lines and arcs with the relations that keep their shape; four-line rectangle; centre rectangle and 3-point rectangle (one entity that can be turned, with relations and dimensions on its sides); parabola and hyperbola by focus and vertex (centre, vertex and focus for the hyperbola) or by three points, as fit splines through points chosen so the spline stays within 0.005 mm of the true curve (usable in profiles, extrude and cut; relations act on the fit points, not on the focus); sketch text as outline curves made from the installed font (outline stored in the sketch, counters cut out in the exact features; the shape depends on the font present when the text is created); centre line and a Construction toggle. Not available: relations to a conic focus or vertex, text that keeps following a font, ellipse relations except concentric, major and minor dimensions and fixed.
- [~] **Sketch fillet and chamfer**: Round or cut the corner between two lines, or between any two of line, arc and circle that cross (click near the parts to keep; radius or distance from the Size field; hand-checked tangent geometry). Lines and arcs are shortened to the tangent points, a circle becomes an arc, the fillet arc is tangent-related to both, and length dimensions on shortened lines follow the new length. Limits: not for splines, ellipses or rectangles (explode a rectangle first); the fillet arc is the shorter of the two arcs; relations that name a moved end point are dropped and counted.
- [~] **Sketch patterns, move, copy, rotate, scale, convert entities**: Linear (with rows) and circular sketch patterns copy the selection with the relations among its entities; move, copy, rotate and scale (shift-click or Ctrl+A to select several); convert entities projects the edges of the current part (picked edges or all) onto the sketch plane: lines, circles, arcs, exact ellipses for tilted circles, other edges as fit splines within 0.02 mm. Limits: copies and converted entities are independent (no dynamic pattern, no link that follows the part); rotate and scale act about the sketch origin; in-place moves are pulled back by relations to entities that stay.

## Part modelling

- [~] **Parametric part from dimensions**: The RB-1 chassis with its parameters, plus a feature-history part built from sketches (saved in cad/part.json). Double-click a feature to edit its numbers; features follow their sketch; right-click to suppress, roll back or delete.
- [~] **Extrude and extruded cut from your own sketch**: Exact OpenCASCADE solids: extrude and extruded cut merge with the part, circles are true circles. Sketches can be on any plane (start height is measured along the plane normal); no mid-plane or two-direction extrude, no draft.
- [~] **Fillet and chamfer**: Any part: edges chosen by rule (vertical, top, bottom, top outline, bottom outline, all, horizontal) or clicked in the 3D view (Ctrl+click for several, choose picked in the dialog). Picks are stored as descriptors and matched again after a rebuild; a pick that moved a lot or became ambiguous gives an error, not a wrong edge. Also the chassis corner fillet and hole chamfer.
- [~] **Hole tool (tapped, counterbore, countersink)**: Holes at any x, y on the top face or on a clicked flat face (x, y measured on that face from the world origin projected onto it): plain, blind, counterbore, countersink, plus the chassis board holes. Tapped (threaded) holes are planned; the position is typed, not clicked.
- [~] **Linear and circular patterns, mirror**: Repeat an extrude, cut, revolve or hole: linear (x, y, z spacing), circular (about a vertical axis) and mirror (x, y or z plane). Patterns of faces and bodies are planned.
- [~] **Revolve, sweep, loft**: Revolve and revolved cut (any angle, about the sketch x or y axis), loft between the first outline of two sketches (smooth or straight), sweep of a profile along a plan-view path of connected lines (rounded corners). No guide curves, no 3D paths, no cut versions of sweep and loft.
- [~] **Shell, rib, draft**: Shell (open top, bottom or any clicked faces; it must come before pockets and blind holes, a kernel limit the message explains), rib (thin walls on sketch lines, standing from a chosen height) and draft (tilts all vertical flat walls from the bottom). Draft of chosen faces, parting-line drafts and curved ribs are planned.
- [~] **Reference planes, axes and points**: Planes offset from a plane, at an angle to a plane, through three points, or on a face of the part chosen by rule (top, bottom, front, back, left, right); axes through two points or normal to a plane; points by x, y, z or on a plane. Sketches (and so extrude, cut, revolve, loft, rib) sit on Front, Top, Right or any of these planes and are checked against hand-calculated volumes. Planes from faces and three points are fixed, they do not follow later edits; axes and points are drawn but no feature uses them as input yet; sweep and holes ignore the plane; a plane cannot be made by clicking a face in the 3D view yet.
- [x] **Materials and mass properties**: Material picker, volume, mass, centre of mass and inertia from OpenCASCADE.
- [~] **Equations and global variables**: Chassis parameters act as variables; no equations between them yet.
- [~] **Configurations (variants of one part)**: Named variants that override top-level feature numbers (depth, diameter, size, ...) and suppress states; switch the active one and the part rebuilds (checked by volume of each variant). Saved in cad/configurations.json. Sketch dimensions, assembly components and drawings do not follow configurations yet; no design tables.

## Interface

- [x] **Command ribbon, feature tree, task pane, status bar**: Familiar layout; unfinished tools greyed out and tagged Planned.
- [x] **Feature tree icons**: Every row has an icon by feature type; suppressed and rolled-back features go grey.
- [x] **Command search box**: Type a command name in the ribbon search; planned commands say so.
- [~] **Right-click shortcut menu in the 3D view**: Views, display style, fit, hide body, show all, clear selection and measure picked work; other entries planned.
- [~] **Mouse-gesture wheel**: Right-drag in the 3D view opens a wheel of 8 commands (front, right, top, isometric, fit, perspective, wireframe, appearance); release over a sector to run it, release in the centre to cancel. A right click without a drag still opens the normal menu. Fixed command set, not customisable.
- [~] **Rollback bar**: Right-click a feature: Roll back to here, Roll forward. Later features are greyed and not built. No draggable bar; new features can only be added at the end.
- [~] **Rebuild errors list**: Errors name the failing feature and go to the Problems tab; no clickable per-feature list yet.
- [~] **Version history with compare**: The part is snapshotted into the project history folder on every change; Evaluate > Version history lists them and shows a text diff of the feature lists (added, removed, changed numbers, suppressed, order). No graphical compare and no restore button yet.

## View

- [x] **Shaded 3D view with orbit, zoom, standard views**: Axiom's own simple viewer.
- [x] **Display styles (shaded, wireframe)**: Shaded (with dark lines on sharp edges) and wireframe. Hidden-line display in the 3D view is planned (drawings already do it).
- [x] **View cube and CAD-style viewport**: Clickable view cube (click a face to look at it), edge lines, blue-grey gradient background, axis triad. Axiom drawn, own look.
- [~] **Section view**: Feature parts: cut at an x, y or z plane and keep either side (display only; mass and STEP stay whole). Not for the chassis or in drawings yet; no interactive plane drag.
- [x] **Perspective and orthographic**: Toolbar toggle; perspective divide with an adjustable field of view (10 to 120 degrees); faces are ordered by distance from the eye. Painter-style software rendering, so interpenetrating faces can still show ordering artefacts.
- [~] **Camera and lighting presets**: Isometric, dimetric, trimetric and default cameras; six light-direction presets (default, top, front, left, right, back). No saved custom cameras, no shadows, no headlight.
- [~] **Pick faces and edges, hide and show bodies**: Click a face or edge of the feature part or a component (hover and selection highlight, Ctrl+click for several, status bar shows type, area or length). Hide and show bodies (the part, components, chassis) from the right-click menu or a component row; hiding is display only and is saved in cad/hidden.json. Limits: the highlight of a picked edge is drawn over the model even when it is behind a face; the chassis, board and older mesh extrudes are not pickable; picking is off in a section view; with an assembly, the part is picked as its component; no box or lasso select; no vertex picking.

## Assembly

- [~] **Place the PCB on the chassis**: Board outline on 8 mm standoffs; components not shown in 3D yet.
- [x] **Check PCB mounting holes against the board**: Warns when the hole pitch does not fit the board.
- [~] **Insert components**: Insert the feature part, the RB-1 chassis or any STEP file in the cad folder, with a position and rotation; saved in cad/assembly.json. Components cannot be edited in place yet.
- [~] **Mates (coincident, concentric, distance, angle)**: Position mates with a gap: rest on, under, beside (x or y), centre, flush bottom; solved in order. No concentric or angle mates, no face picking, no solver for loops.
- [~] **Exploded view**: Exploded drawing with an explode slider; no step-by-step explode editor yet.
- [~] **Interference and clearance check**: Overlap volume of every pair of components (touching is not interference) and the smallest distance between two components. Clashes are listed, not highlighted in 3D.
- [~] **Fasteners library (screws, nuts, standoffs)**: Socket head cap screws (ISO 4762), hex nuts (ISO 4032), plain washers (ISO 7089) and hex standoffs, M2 to M12, built from the standard tables and inserted as assembly components (mates, interference and clearance work on them). No threads, no automatic placement into holes. They are counted in the assembly BOM (Documents and manufacturing).
- [ ] **Motion study timeline**: Robot motion runs in the Robotics workspace (Gazebo).

## Drawing

- [~] **Standard three views**: The CAD feature part is drawn from its real solid by hidden-line projection (front, top, left side; first-angle; hidden edges dashed). Other bodies are still drawn from bounding boxes.
- [~] **Dimensions**: Overall sizes plus hole diameters on the CAD feature part. With Drawing > Auto dimensions the sheet also gets hole positions from the left and bottom edges (axis-aligned circular holes only). No tolerances, no dimensions picked from edges.
- [~] **Title block and sheet formats (ISO, ANSI)**: ISO-style A3 frame and title block, plus ANSI A (279.4 x 215.9), B (431.8 x 279.4), C (558.8 x 431.8) and D (863.6 x 558.8 mm) with frame and title block (Drawing > Sheet format; ANSI sheets default to third-angle projection). Simplified frame: no zone letters or numbers, title block is not the full standard layout; the PDF page matches the sheet size.
- [~] **Balloons and BOM table**: Balloons on the exploded view. The CAD assembly BOM sheet in Documents and manufacturing lists every component including fasteners, grouped by designation with quantities (item, designation, quantity, type). No balloons on the CAD assembly drawing, no custom columns.
- [~] **Section and detail views**: Section views cut the solid with an x, y or z plane (keeps the lower side), project the cut with 45 degree hatching on the cut face, draw the cutting plane with arrows and letters, and label SECTION A-A. Detail views cut a circle out of any view and enlarge it by a chosen zoom with the letter and scale label. Axis-aligned planes only: no offset or aligned sections, no half sections, hatch is not material specific, no break views.
- [~] **GD&T symbols and tolerances**: Feature control frames drawn on the sheet: 14 characteristic symbols (flatness, perpendicularity, position, and so on), tolerance value, diameter zone, MMC/LMC and up to three datum letters, datum feature symbols and leaders. Annotations only: nothing is checked against the model, no automatic placement on faces, no dimension tolerances.
- [x] **Export PDF, DXF and SVG**: From Documents and manufacturing.

## Evaluate

- [x] **Mass properties**: 
- [~] **Measure distances and angles**: Smallest distance between two components, with the closest points; or pick two faces or edges in the 3D view for the smallest distance, the distance between the click points and the angle (two flat faces: between outward normals and interior angle; two straight edges: acute angle). No vertex snapping, radius or diameter readout, or persistent measurement annotations yet.
- [~] **Interference detection**: Same check as in Assembly: overlap volume per pair, reported in the Problems tab.
- [ ] **Curvature display**: 

## Side panels

- [x] **Roadmap**: This list.
- [x] **File explorer (project CAD files)**: Lists the project's cad folder.
- [~] **Design library**: The fastener library only. Saved personal parts and templates are planned.
- [~] **Appearances**: A colour for the chassis, the feature part and each component: material presets or any colour, saved with the project, listed in the Display tab. Colour only: no textures, shine, transparency or decals; not per face.
- [x] **Custom properties**: Name/value pairs (Part number, Vendor, Description, Cost and your own) for the part, chassis and each component, saved in cad/properties.json. They appear in the Documents BOM (Mechanical lines) and the part number is used on the CAD part drawing. Text only: no cost roll-up, no property-driven drawing notes.
- [ ] **Simulation advisor**: 

## Axiom links

- [x] **Send mass properties to the robot (URDF link)**: Updates base_link mass, inertia and mesh.
- [~] **Send to Analysis**: Opens Analysis; studies run on simple shapes, not this part yet.
- [x] **Send to Documents (drawings, BOM)**: Opens the drawing sheets.
- [~] **PCB enclosure fit**: Checks mounting holes against the board outline.

## Specialist tools

- [~] **Sheet metal**: Base flange from a sketch (circles become holes), edge flange and hem (front, back, left, right or edge N; up or down; any angle, inside radius), corner relief, bend allowance BA = angle x (R + K x T), flat pattern with flat area and DXF export (saved in cad/sheetmetal.json). Checks: flange under 2 x thickness, radius under the material minimum, K outside 0 to 1. Typical K and radius values only, verify with your shop. Jog, sketched bend, mouse-picked edges, forming tools and springback are planned.
- [ ] **Weldments and structural members**: 
- [ ] **Surfaces**: 
- [ ] **Mold tools**: 
- [ ] **Direct editing (move face, delete face)**: 

## Files

- [x] **STEP and STL export**: Written by OpenCASCADE.
- [~] **Open STEP files from other tools**: Read for mass properties; not shown or editable as features.

Totals: 17 work, 47 partly, 7 planned.
