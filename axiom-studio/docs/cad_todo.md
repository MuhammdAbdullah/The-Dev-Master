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
- [~] **Fillet and chamfer**: Any part: edges chosen by rule (vertical, top, bottom, top outline, bottom outline, all, horizontal) or clicked in the 3D view (Ctrl+click for several, choose picked in the dialog). Picks are stored as descriptors and matched again after a rebuild; a pick that moved a lot or became ambiguous gives an error, not a wrong edge. Also: variable radius fillet (radius at the start and end of each edge, linear law, checked against the (1 - pi/4) L (r1^2 + r1 r2 + r2^2) / 3 volume), face fillet (the edges between two picked faces, or the outline of one face), full round fillet over a rib or plate edge (radius half the wall; the kernel often refuses the exact half so up to 0.2 percent less is tried, which can leave a hairline flat), chamfer with two distances or with distance and angle (measured on the face that looks most upward, or the other one with Swap). Not done: setback fillets at corners, fillet conic or curvature-continuous shapes, chamfers on curved edges between curved faces. Also the chassis corner fillet and hole chamfer.
- [~] **Hole tool (tapped, counterbore, countersink)**: Hole wizard: ISO metric coarse M2 to M12, tapped (tap drill, thread depth plus two pitches of drill run-out, through or blind), clearance holes close, normal or loose (ISO 273), counterbore for socket head cap screws (ISO 4762 after DIN 974-1) and countersink for flat head screws (ISO 10642, M3 to M12, 90 degrees). Tapped holes store a cosmetic thread record (designation, major, minor, pitch, tap drill, depths) with the feature, or optionally model the helical thread (see Thread). Holes go at a typed x, y on the top face, on a clicked flat face, on the plane of any sketch (so reference planes work) or at a reference point; patterns repeat them. Limits: M2.5 and the M2 counterbore values are derived from head size, not from a table; the position is typed or taken from a point, not clicked on the face; no hole series (several sizes at once), no tapered pipe threads, no fine pitch.
- [~] **Linear and circular patterns, mirror**: Repeat an extrude, cut, revolve or hole: linear (x, y, z spacing), circular (about a vertical axis) and mirror (x, y or z plane). Patterns of faces and bodies are planned.
- [~] **Revolve, sweep, loft**: Revolve and revolved cut (any angle, about the sketch x or y axis or about any reference axis, checked against Pappus), loft between the first outline of two sketches (smooth or straight), sweep of a profile along a path of connected lines drawn on any reference plane (rounded corners, volume checked on Front, Right and an offset plane). No guide curves, no 3D paths, no cut versions of sweep and loft, no revolve about a reference point.
- [~] **Shell, rib, draft**: Shell (open top, bottom or any clicked faces) now works on parts that already have pockets and blind holes: the kernel hollows the part directly when it can, and its answer is checked against the wall you asked for (it sometimes returns a nearly solid block without an error); otherwise the outer solid is shelled and every pocket or hole gets a wall of the same thickness built around it (rounded or square corners, tried in that order), checked against hand-calculated volumes. A pocket whose wall would float free in the cavity is refused with a message. The wall check is an area-volume estimate (mean thickness), not a minimum-thickness analysis. Rib (thin walls on sketch lines, standing from a chosen height) and draft (tilts all vertical flat walls from the bottom). Draft of chosen faces, parting-line drafts and curved ribs are planned.
- [~] **Reference planes, axes and points**: Planes offset from a plane, at an angle to a plane, through three points, or on a face of the part chosen by rule (top, bottom, front, back, left, right); axes through two points or normal to a plane; points by x, y, z or on a plane. Sketches (and so extrude, cut, revolve, loft, rib) sit on Front, Top, Right or any of these planes and are checked against hand-calculated volumes. Revolve takes a reference axis as its axis, holes (plain and wizard) and threads take a sketch plane or a reference point as their position, and a sweep path may lie on any plane. Planes from faces and three points are fixed, they do not follow later edits; a plane cannot be made by clicking a face in the 3D view yet; patterns still turn about a vertical axis only.
- [~] **Helical threads (modelled)**: External thread on a shaft or internal thread in a bore: ISO 60 degree profile swept along a helix and cut from the part, right or left hand, size from the ISO table or typed. Major and minor diameters follow ISO 724 (d3 = d - 1.2268 P, D1 = D - 1.0825 P) and the cut volume is checked against the Pappus formula. Honest limits: the kernel is unreliable on helical booleans, so each thread is cut at several start angles and accepted only when two attempts agree and stay under the hand formula, otherwise the feature fails with a message; a thread takes about 0.3 to 1 s per attempt and every rebuild repeats it unless the inputs are unchanged (the last few results are cached), so suppress threads while editing; ends are blunt unless run through; no thread run-out geometry, no tapered threads, no multi-start threads, no tolerance classes.
- [~] **Dome, thicken, wrap**: Dome (spherical cap on a round flat face, or a dimple; at most a hemisphere; volume checked with pi h (3 a^2 + h^2) / 6), thicken a flat face outwards, inwards or centred, as added or cut material (curved faces by offsetting the surface, with a clear message when the kernel cannot), wrap: emboss or deboss a sketch on the outside of a vertical cylinder (the sketch is unrolled by arc length, so a rectangle keeps its width and height on the surface; volume checked exactly for rectangles, circles and curves are sampled as 72-sided polygons). No wrap on cones, spheres, bores or tilted cylinders; no indent (deforming a body with a tool body) and no flex or bend.
- [~] **Scale, move/copy, split, combine bodies**: Scale (uniform about the origin or the body centre, or per axis; volume times the factors), move and turn the whole body, copy it (two bodies when they do not touch), split at an x, y or z plane keeping one side or both as two bodies, combine with an earlier feature solid (add, subtract, common) or merge the bodies again. The part is still one shape: bodies from a split or copy are listed together, picked and mass-propertied as one, and later features act on the whole shape; no per-body feature scope, no split by a sketch or a surface.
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

Totals: 17 work, 46 partly, 7 planned.
