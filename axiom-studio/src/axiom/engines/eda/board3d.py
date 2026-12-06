"""3D form of a board: triangles for the built-in 3D view and solids for a STEP file the CAD workspace can load.

Parts are shown as boxes the size of their courtyard (real 3D part models come with KiCad's STEP export when KiCad is
installed). Board y points down on screen, so it is negated to give a right-handed 3D model seen from the top.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

from pathlib import Path  # file paths

import shapely  # triangulation
from shapely.geometry import Polygon  # shapes

from .. import step_writer as sw  # Axiom's STEP writer
from .board import Board  # the board

Tri = tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]  # one triangle


def _prism_tris(poly: Polygon, z0: float, z1: float) -> list[Tri]:  # closed prism from a 2D polygon (holes allowed)
    tris: list[Tri] = []  # result
    for t in shapely.constrained_delaunay_triangles(poly).geoms:  # caps follow the outline exactly
        (a, b, c) = list(t.exterior.coords)[:3]  # corners
        tris.append(((a[0], -a[1], z1), (b[0], -b[1], z1), (c[0], -c[1], z1)))  # top
        tris.append(((a[0], -a[1], z0), (c[0], -c[1], z0), (b[0], -b[1], z0)))  # bottom (reversed)
    for ring in [poly.exterior, *poly.interiors]:  # side walls of the outline and every hole
        pts = list(ring.coords)  # closed ring
        for (x0, y0), (x1, y1) in zip(pts, pts[1:]):  # each edge
            tris.append(((x0, -y0, z0), (x1, -y1, z0), (x1, -y1, z1)))  # lower triangle
            tris.append(((x0, -y0, z0), (x1, -y1, z1), (x0, -y0, z1)))  # upper triangle
    return tris  # triangles


def board_meshes(board: Board) -> list[tuple[list[Tri], str]]:  # (triangles, colour) groups for the 3D view
    out = []  # groups
    t = board.thickness  # board thickness
    shape = board.outline()  # board outline
    if shape is not None:  # board exists
        holes = [p for f in board.footprints for p in f.pads if p.drill > 0]  # drilled pads
        from shapely.geometry import Point  # local import
        drilled = shape  # board minus holes
        for f in board.footprints:  # each part
            for p in f.pads:  # each drilled pad
                if p.drill > 0:  # hole
                    drilled = drilled.difference(Point(f.pad_xy(p)).buffer(p.drill / 2, 12))  # cut it
        for v in board.vias:  # via holes
            drilled = drilled.difference(Point(v.at).buffer(v.drill / 2, 8))  # cut it
        geoms = [drilled] if isinstance(drilled, Polygon) else list(drilled.geoms)  # pieces
        tris = [tri for g in geoms for tri in _prism_tris(g, 0.0, t)]  # board body
        out.append((tris, "#1E6B33"))  # solder-mask green
        del holes  # not needed further
    for f in board.footprints:  # pads, one group per part so the painter's sort keeps them under that part's body
        copper = []  # this part's pad copper
        for p in f.pads:  # each pad
            if p.kind == "np_thru_hole":  # plain hole
                continue  # no copper
            poly = board.pad_shape(f, p)  # pad shape
            if "F.Cu" in p.layers or "*.Cu" in p.layers:  # top copper
                copper += _prism_tris(poly, t, t + 0.04)  # thin pad
            if "B.Cu" in p.layers or "*.Cu" in p.layers:  # bottom copper
                copper += _prism_tris(poly, -0.04, 0.0)  # thin pad
        if copper:  # something to draw
            out.append((copper, "#D4AF37"))  # gold pads
    for f in board.footprints:  # part bodies
        poly = f.courtyard().buffer(-0.15) if f.courtyard().area > 1 else f.courtyard()  # slightly inside the courtyard
        if poly.is_empty or not isinstance(poly, Polygon):  # odd shape
            continue  # skip
        h = min(f.height, 10.0)  # body height
        z0, z1 = (t + 0.04, t + 0.04 + h) if f.layer == "F.Cu" else (-0.04 - h, -0.04)  # top or bottom side
        out.append((_prism_tris(poly, z0, z1), "#2B2B2B" if f.ref[:1] in ("U", "Q") else "#8A6D3B" if f.ref[:1] in ("C", "L") else "#3A3A3A"))  # dark bodies
    return out  # groups


def export_step(board: Board, path: Path, product: str = "board") -> Path:  # board plus part boxes as a STEP file (for the CAD workspace)
    solids = []  # STEP solids
    shape = board.outline()  # outline
    if shape is not None:  # board exists
        outer = [(x, -y) for x, y in list(shape.exterior.coords)[:-1]]  # outline points (y up)
        if shapely.Polygon(outer).exterior.is_ccw is False:  # STEP writer wants counter-clockwise outlines
            outer.reverse()  # turn it round
        solids.append(sw.prism("PCB", outer, 0.0, board.thickness))  # board body (holes are not cut in this simple export)
    for f in board.footprints:  # part boxes
        poly = f.courtyard().buffer(-0.15)  # body outline
        if poly.is_empty or not isinstance(poly, Polygon):  # odd shape
            continue  # skip
        pts = [(x, -y) for x, y in list(poly.exterior.coords)[:-1]]  # outline points (y up)
        if not shapely.Polygon(pts).exterior.is_ccw:  # make it counter-clockwise
            pts.reverse()  # turn it round
        h = min(f.height, 10.0)  # height
        z0, z1 = (board.thickness, board.thickness + h) if f.layer == "F.Cu" else (-h, 0.0)  # side
        solids.append(sw.prism(f.ref or "part", pts, z0, z1))  # body
    return sw.write_step(Path(path), product, solids)  # written file
