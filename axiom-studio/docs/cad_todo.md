# Mechanical CAD: to-do list

Compared with a full parametric CAD tool such as SolidWorks. Groups and items are ordered by how often people use them. Generated from `src/axiom/workspaces/cad_roadmap.py`, which also drives the Roadmap panel in the CAD workspace. `[x]` works, `[~]` partly works, `[ ]` planned.

## Sketch

- [~] **Line, rectangle, circle**: Axiom sketcher on the Top plane with grid and end-point snapping; other planes and FreeCAD Sketcher hosting later.
- [~] **Smart dimension**: Select an entity and type its size; sizes are shown on every entity. Features that use the sketch follow the new size. Not yet stored as driving constraints or relations.
- [~] **Relations (horizontal, vertical, coincident, equal, tangent)**: Axiom's own small solver (damped Gauss-Newton, pure Python, not FreeCAD planegcs): horizontal, vertical, coincident, equal, parallel, perpendicular, tangent (line-circle, circle-circle), fixed, plus driving length/radius/diameter dimensions typed in Smart dimension; conflicts are refused and undone. Lines, circles and arcs only: no relations on rectangles or splines, no point-to-point distance or angle dimensions, no colour display of fully constrained sketches.
- [~] **Arc and spline**: Arc by centre and ends or by three points; fit-point spline (Catmull-Rom on screen and in the mesh extrude, exact interpolating B-spline in the OpenCASCADE features, so the two differ by a small amount between fit points). Arcs and splines join lines into closed profiles for extrude, cut and revolve. No control-point splines, no tangent handles, no ellipses; a lone full-circle arc should be drawn as a circle.
- [~] **Trim, extend, offset, mirror entities**: Trim lines, arcs and circles at their crossings with lines, arcs, circles, rectangles and splines; extend lines and arcs to the next entity; offset a line, arc, circle or rectangle (click the side); mirror entities about a line or the x or y axis. Not available: trim or offset of splines, trimming rectangles (draw lines instead), offset of connected chains, dynamic mirror (copies are independent).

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

- [~] **Standard three views**: The CAD feature part is drawn from its real solid by hidden-line projection (front, top, left or right side, back, bottom; first or third angle; hidden edges dashed). Drawings are stored as a definition (Drawing > Drawing view, Documents sheet) and regenerate from the solid when the model changes; references stay attached where a model point or hole is still found within the snap distance and are flagged dangling (drawn red, listed in Problems) where not. Views take their own scale and can be dragged on the sheet (checked headless). Other bodies are still drawn from bounding boxes.
- [~] **Dimensions**: Pick vertices, edge middles, hole circles or edges on the sheet (Documents > Drawings tools) to place linear (horizontal, vertical, aligned), diameter, radius, angular, ordinate, chain and baseline dimensions, stored as model references. Tolerances: plus/minus, limits, and ISO 286-1 fit codes (H7/g6): grades IT01 to IT16 up to 500 mm (IT6 to IT16 from 500 to 3150 mm), shaft letters c d e f g h js k m n p r s and hole letters C D E F G H JS K M N P R S up to 500 mm, only h, H, js, JS above 500 mm; tables transcribed from the standard and spot-checked against known values, other letters refused. Hole callouts such as 4x diameter 3.4 THRU (axes along x, y or z only), counterbores (CBORE diameter 8 x 3 DEEP), countersinks (CSK diameter 8 x 90) read from the solid, and threads (M3x0.5 THRU) from typed thread specs or, when switched on, from tap-drill diameters (a thread is not in the solid), plus a hole table with tags. Dimension texts avoid each other (fixed glyph width boxes, sliding, pushing out with a leader) and parallel dimension lines stack at 7 mm; they do not avoid view linework. Picking and dragging are exercised with real QTest mouse events on the Documents sheet.
- [x] **Title block and sheet formats (ISO, ANSI)**: ISO A0 to A4 in landscape or portrait and ANSI A to D, with border, zone letters and numbers (ISO 5457 style counts: A3 is 8 x 6), an ISO 7200 style title block on ISO sheets (legal owner, title, document type and status, technical reference, identification number, revision, date of issue, language, sheet n of m, drawn / checked / approved with dates, material, finish, mass, general tolerance, scale, size, first or third angle projection symbol) and an ASME Y14.1 style block on ANSI sheets (tolerance strip, drawn / checked / engineering / manufacturing / QA approvals, material, finish, next assembly, company, title, size, CAGE code, drawing number, revision, scale, weight, sheet, projection), and a revision table. Mass is estimated from the volume and a handbook density when the material name is known. The layouts follow the field lists of the standards but are not certified templates. PDF pages match the sheet size and orientation.
- [~] **Balloons and BOM table**: Balloons on the exploded view. The CAD assembly BOM sheet in Documents and manufacturing lists every component including fasteners, grouped by designation with quantities (item, designation, quantity, type). No balloons on the CAD assembly drawing, no custom columns.
- [~] **Section and detail views**: Plain, offset (stepped plane), aligned (inclined part unfolded about an x, y or z axis lying in the plane) and half sections on x, y or z planes, broken-out sections, break views (zig-zag), auxiliary views from a direction or a picked inclined face, isometric view (hidden-line, or shaded with a depth buffer so concave and interlocking parts hide correctly), detail views with scale, letters, arrows and cutting plane lines. Cut-face areas are checked against hand calculations. Hatch follows the material (steel, cast iron, aluminium, copper alloys, plastic, rubber, glass, concrete) and the bodies of an assembly section are hatched in different directions where they touch; detail views keep the general hatch. Break views work on sections. Limits: the bend of an aligned section about a non-vertical axis is not drawn on the cutting plane line; shaded edges are stepped by one depth-buffer sample (500 across).
- [~] **GD&T symbols and tolerances**: Feature control frames drawn on the sheet: 14 characteristic symbols, tolerance value, diameter zone, MMC/LMC and up to three datum letters, datum feature symbols and leaders, now also as annotations attached to model points. Weld symbols (ISO 2553 style reference line: fillet, square, V, bevel, U, J, plug, spot, seam, backing; size, length-pitch, all around, field, tail), surface finish symbols (any, removal required, removal prohibited; Ra), centre marks, chain centre lines and notes with leaders. Annotations only: nothing is checked against the model or a weld procedure.
- [x] **Export PDF, DXF and SVG**: PDF (page size and orientation of the sheet), DXF R12 with a layer table (OUTLINE, HIDDEN, CENTRE, HATCH, DIM, TEXT, SYMBOLS, FRAME, SHADE, DANGLING) and SVG with one group per layer, from Documents > Drawings > Export drawing. Tests read the DXF, SVG and PDF back (entity counts, layers, positions, page size, PDF text). Dashes and chain lines are separate short lines, not DXF line types. Offscreen Qt has no fonts, so PDF text was verified with the Windows platform plugin in a child process.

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

Totals: 18 work, 42 partly, 7 planned.
