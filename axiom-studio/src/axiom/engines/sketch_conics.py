"""Parabolas and hyperbolas for the sketcher, as fit curves.

A conic is stored as an ordinary fit-point spline (kind "spline") so that it joins lines and arcs into profiles and goes through extrude, cut, revolve and the exact OpenCASCADE features like any spline. The fit points lie exactly on the conic and are chosen so that the cubic spline through them stays within CONIC_TOL_MM of it (checked at 8 points per span with the first-order distance |g| / |grad g| of the implicit form); the number of points and the error reached are stored in `meta` and reported in `Sketch.last_note`.
Limits: the curve is an interpolating spline, not a true conic (relations act on its fit points, not on the focus or the vertex, and moving a fit point deforms the curve); only a finite piece is made (the extent you give); a conic through three points needs its axis square to the chord of the outer two points (the one parabola with that axis).

Hand-checked forms (local frame, origin at the vertex or centre, x across and y along the axis for the parabola):
  parabola  y = x^2 / (4 f), f = distance focus - vertex
  hyperbola x^2 / a^2 - y^2 / b^2 = 1, a = centre - vertex, c = centre - focus, b = sqrt(c^2 - a^2)
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # geometry

from . import sketch_geom as _geom  # splines

CONIC_TOL_MM = 0.005  # largest distance between the spline and the true conic
MAX_POINTS = 120  # most fit points one conic uses


def _unit(x: float, y: float) -> tuple[float, float]:  # unit vector
    n = math.hypot(x, y)  # length
    if n < 1e-12:  # nothing
        raise ValueError("Two of the points coincide")  # clear error
    return x / n, y / n  # unit


def _fit(sketch, kind: str, local_point, param_range, dist_to_conic, to_world, extra: dict, tol: float):  # sample, refine until within tolerance, add the spline
    t0, t1 = param_range  # parameter range
    n = 6  # fit points to start with
    while True:  # refine
        pts = [to_world(*local_point(t0 + (t1 - t0) * k / (n - 1))) for k in range(n)]  # points exactly on the conic
        curve = _geom.SplineCurve(pts)  # the spline that will be drawn and built
        err = 0.0  # worst distance
        for q in curve.samples(8):  # points of the spline
            err = max(err, dist_to_conic(q))  # distance to the conic
        if err <= tol or n >= MAX_POINTS:  # good enough or limit
            break  # stop
        n = min(MAX_POINTS, n * 2 - 1)  # more points
    ent = sketch.add_spline(pts)  # entity
    ent.meta.update({"conic": kind, "fit_points": n, "tolerance_mm": float(err), **extra})  # facts
    sketch.last_note = f"{kind.capitalize()} as a spline through {n} points, within {err:.5f} mm of the true curve" + ("" if err <= tol else f" (above the {tol:g} mm target: the point limit was reached)")  # report
    return ent  # spline


def _frame(origin, ux: float, uy: float):  # local (x along u, y along the left normal) to world and back
    def to_world(x: float, y: float) -> tuple[float, float]:  # local to world
        return (origin[0] + x * ux - y * uy, origin[1] + x * uy + y * ux)  # point

    def to_local(px: float, py: float) -> tuple[float, float]:  # world to local
        dx, dy = px - origin[0], py - origin[1]  # relative
        return (dx * ux + dy * uy, -dx * uy + dy * ux)  # components

    return to_world, to_local  # functions


def add_parabola(sketch, focus, vertex, extent: float, tol: float = CONIC_TOL_MM):  # parabola with the given focus and vertex, from -extent to +extent across the axis
    f = math.hypot(focus[0] - vertex[0], focus[1] - vertex[1])  # focal length
    if f < 1e-9:  # same point
        raise ValueError("The focus and the vertex of a parabola must differ")  # clear error
    if extent <= 0:  # nothing
        raise ValueError("The extent of the parabola must be greater than zero")  # clear error
    ax, ay = _unit(focus[0] - vertex[0], focus[1] - vertex[1])  # axis direction (vertex to focus)
    # local frame: y along the axis, x across; local (x, y) -> world uses u = (ay, -ax) as x direction so that y = (ax, ay)
    to_world, _to_local = _frame(vertex, ay, -ax)  # x along (ay, -ax), y along (ax, ay)

    def dist(q) -> float:  # first-order distance of a world point to the parabola
        x, y = _to_local(*q)  # local
        return abs(y - x * x / (4 * f)) / math.sqrt(1 + (x / (2 * f)) ** 2)  # |g| / |grad g|

    return _fit(sketch, "parabola", lambda x: (x, x * x / (4 * f)), (-extent, extent), dist, to_world, {"focus": list(focus), "vertex": list(vertex), "extent": extent}, tol)  # spline


def add_parabola_3pt(sketch, p1, p2, p3, tol: float = CONIC_TOL_MM):  # the parabola through three points whose axis is square to the chord p1 - p3; drawn from p1 to p3
    L = math.hypot(p3[0] - p1[0], p3[1] - p1[1])  # chord
    ux, uy = _unit(p3[0] - p1[0], p3[1] - p1[1])  # chord direction
    to_world, to_local = _frame(p1, ux, uy)  # frame with x along the chord
    x2, y2 = to_local(*p2)  # middle point in it
    if abs(y2) < 1e-9 or abs(x2) < 1e-9 or abs(x2 - L) < 1e-9:  # straight or doubled
        raise ValueError("The three points lie on a straight line or two of them coincide, so no parabola passes through them")  # clear error
    k = y2 / (x2 * (x2 - L))  # y = k x (x - L) passes through (0, 0), (L, 0) and (x2, y2)

    def dist(q) -> float:  # first-order distance to the parabola
        x, y = to_local(*q)  # local
        return abs(y - k * x * (x - L)) / math.sqrt(1 + (k * (2 * x - L)) ** 2)  # |g| / |grad g|

    return _fit(sketch, "parabola", lambda x: (x, k * x * (x - L)), (0.0, L), dist, to_world, {"through": [list(p1), list(p2), list(p3)]}, tol)  # spline


def _hyperbola(sketch, centre, vertex, a: float, b: float, extent: float, tol: float, extra: dict):  # right branch in the frame whose x axis runs centre -> vertex
    ux, uy = _unit(vertex[0] - centre[0], vertex[1] - centre[1])  # transverse axis
    to_world, to_local = _frame(centre, ux, uy)  # frame
    t_end = math.asinh(extent / b)  # parameter at the given half height

    def dist(q) -> float:  # first-order distance to the hyperbola
        x, y = to_local(*q)  # local
        g = (x / a) ** 2 - (y / b) ** 2 - 1  # implicit form
        grad = math.hypot(2 * x / a ** 2, 2 * y / b ** 2) or 1.0  # its slope
        return abs(g) / grad  # distance

    return _fit(sketch, "hyperbola", lambda t: (a * math.cosh(t), b * math.sinh(t)), (-t_end, t_end), dist, to_world, {"a": a, "b": b, "centre": list(centre), "vertex": list(vertex), "extent": extent, **extra}, tol)  # spline


def add_hyperbola(sketch, centre, vertex, focus, extent: float, tol: float = CONIC_TOL_MM):  # branch through the vertex, from the centre, the vertex and a focus; extent = half height across the axis
    a = math.hypot(vertex[0] - centre[0], vertex[1] - centre[1])  # distance centre - vertex
    c = math.hypot(focus[0] - centre[0], focus[1] - centre[1])  # distance centre - focus
    if a < 1e-9 or c <= a + 1e-9:  # a hyperbola needs its focus beyond its vertex
        raise ValueError("For a hyperbola the focus must lie farther from the centre than the vertex")  # clear error
    if extent <= 0:  # nothing
        raise ValueError("The extent of the hyperbola must be greater than zero")  # clear error
    return _hyperbola(sketch, centre, vertex, a, math.sqrt(c * c - a * a), extent, tol, {"focus": list(focus)})  # spline


def add_hyperbola_3pt(sketch, centre, vertex, point, extent: float | None = None, tol: float = CONIC_TOL_MM):  # branch through the vertex and one more point; the branch runs to that point's height (or `extent`)
    a = math.hypot(vertex[0] - centre[0], vertex[1] - centre[1])  # distance centre - vertex
    ux, uy = _unit(vertex[0] - centre[0], vertex[1] - centre[1])  # transverse axis
    _w, to_local = _frame(centre, ux, uy)  # frame
    x, y = to_local(*point)  # the point in it
    if a < 1e-9 or abs(x) <= a + 1e-9 or abs(y) < 1e-9:  # not on a branch
        raise ValueError("The third point must lie beyond the vertex along the axis and off the axis, so that a hyperbola branch passes through it")  # clear error
    b = abs(y) / math.sqrt((x / a) ** 2 - 1)  # from x^2/a^2 - y^2/b^2 = 1
    return _hyperbola(sketch, centre, vertex, a, b, extent or abs(y), tol, {"through": list(point)})  # spline
