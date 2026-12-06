"""Track router: finds a 45-degree path that keeps the clearance to other nets (used for walkaround routing and auto-routing a connection).

Grid A* search over one or more copper layers, with vias allowed where they fit. It is a simple router: it does not push
other tracks out of the way (push-and-shove is planned) and it does not optimise a whole board at once.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import heapq  # priority queue
import math  # distances

import numpy as np  # occupancy grids
from shapely import contains_xy  # fast point-in-shape tests
from shapely.geometry import Point  # shapes
from shapely.ops import unary_union  # merge shapes

from . import geom  # point helpers
from .board import Board, Track, Via, Zone  # the board

DIRS = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]  # eight 45-degree moves
VIA_COST = 25.0  # a via costs as much as this many grid steps
TURN_COST = 0.4  # small cost for each change of direction (straighter tracks)


class RouteResult:  # what the router found
    """Tracks and vias of a route, or a reason why there is none."""  # class purpose

    def __init__(self, tracks: list[Track], vias: list[Via], reason: str = "") -> None:  # build
        self.tracks = tracks  # new tracks
        self.vias = vias  # new vias
        self.reason = reason  # why it failed ("" when found)

    @property  # computed
    def ok(self) -> bool:  # a route was found
        return not self.reason  # no failure reason


def _obstacles(board: Board, net: str, layer: str, grow: float, ignore: list | None = None):  # every shape the new track must not touch, grown by the clearance
    shapes = []  # obstacles
    for shape, n, item in board.copper_items(layer):  # copper on this layer
        if n and n == net:  # own net: can touch
            continue  # skip
        if ignore and item in ignore:  # caller asked to ignore it
            continue  # skip
        if isinstance(item, Zone):  # pours are refilled around new tracks
            continue  # skip
        shapes.append(shape.buffer(grow, 6))  # grown obstacle
    for fp in board.footprints:  # plain holes block every layer
        for pad in fp.pads:  # each pad
            if pad.kind == "np_thru_hole":  # hole
                shapes.append(Point(fp.pad_xy(pad)).buffer(pad.drill / 2 + grow, 12))  # grown hole
    return unary_union(shapes) if shapes else None  # one shape


def route(board: Board, net: str, start: tuple[float, float], goal: tuple[float, float], layer: str, width: float | None = None, layers: list[str] | None = None, grid: float | None = None, margin: float = 6.0, max_cells: int = 250_000, end_layer: str | None = None) -> RouteResult:  # find a path from start to goal (small window first, then the whole board)
    if end_layer is None:  # find which layers the goal copper is on (an SMD pad on top must be reached on top)
        on = [L for L in (layers or [layer]) if board.item_net_at(goal, L) == net]  # own-net copper at the goal
        end_layer = on[0] if len(on) == 1 else None  # one layer only: must end there
    res = _route(board, net, start, goal, layer, width, layers, grid, margin, max_cells, end_layer)  # quick search near the straight line
    if not res.ok:  # blocked nearby: search the whole board
        bx0, by0, bx1, by1 = board.bounds()  # board extents
        big = max(abs(bx0 - min(start[0], goal[0])), abs(bx1 - max(start[0], goal[0])), abs(by0 - min(start[1], goal[1])), abs(by1 - max(start[1], goal[1]))) + 1.0  # margin to reach every edge
        if big > margin:  # a bigger window helps
            res = _route(board, net, start, goal, layer, width, layers, grid, big, max_cells, end_layer)  # search again
    return res  # result


def _route(board: Board, net: str, start, goal, layer: str, width, layers, grid, margin: float, max_cells: int, end_layer) -> RouteResult:  # one A* search in a window
    width = width or board.rules.track_width  # track width
    clearance = board.rules.clearance  # copper gap
    layers = layers or [layer]  # layers the route may use
    grid = grid or max(0.1, min(0.25, round((width + clearance) / 2, 3)))  # grid step (final clearance is checked by the DRC)
    x0, x1 = min(start[0], goal[0]) - margin, max(start[0], goal[0]) + margin  # search window
    y0, y1 = min(start[1], goal[1]) - margin, max(start[1], goal[1]) + margin  # search window
    nx, ny = int((x1 - x0) / grid) + 1, int((y1 - y0) / grid) + 1  # cells
    if nx * ny > max_cells:  # window too large for this grid
        grid = math.sqrt((x1 - x0) * (y1 - y0) / max_cells)  # coarser grid
        nx, ny = int((x1 - x0) / grid) + 1, int((y1 - y0) / grid) + 1  # cells
    x0 = start[0] - round((start[0] - x0) / grid) * grid  # align the grid so the start is exactly on a cell
    y0 = start[1] - round((start[1] - y0) / grid) * grid  # same for y
    xs = x0 + np.arange(nx) * grid  # cell x
    ys = y0 + np.arange(ny) * grid  # cell y
    X, Y = np.meshgrid(xs, ys, indexing="ij")  # all cell centres
    board_shape = board.outline()  # board edge
    inside = np.ones((nx, ny), bool) if board_shape is None else contains_xy(board_shape.buffer(-(board.rules.edge_clearance + width / 2)), X, Y)  # cells inside the board with edge clearance
    free = {}  # layer -> free cells
    for L in layers:  # each layer
        obs = _obstacles(board, net, L, clearance + width / 2)  # grown obstacles
        free[L] = inside & (~contains_xy(obs, X, Y) if obs is not None else True)  # free cells
    via_r = board.rules.via_size / 2  # via radius
    via_ok = inside.copy()  # cells where a via fits on every layer
    if len(layers) > 1:  # vias are possible
        for L in board.copper:  # a through via touches every copper layer
            obs = _obstacles(board, net, L, clearance + via_r)  # grown for the via
            if obs is not None:  # something there
                via_ok &= ~contains_xy(obs, X, Y)  # block
    si, sj = int(round((start[0] - x0) / grid)), int(round((start[1] - y0) / grid))  # start cell
    gi, gj = int(round((goal[0] - x0) / grid)), int(round((goal[1] - y0) / grid))  # goal cell
    goal_layers = [end_layer] if end_layer else layers  # layers allowed at the goal
    for L in layers:  # the start and goal sit on own-net copper: free them and a small ring around
        for (ci, cj) in ((si, sj), (gi, gj)):  # both ends
            r = max(1, int(math.ceil((width / 2 + clearance) / grid)))  # ring radius in cells
            for di in range(-r, r + 1):  # ring
                for dj in range(-r, r + 1):  # ring
                    i, j = ci + di, cj + dj  # cell
                    if 0 <= i < nx and 0 <= j < ny and math.hypot(di, dj) * grid <= width / 2 + 1e-9:  # only the track's own footprint
                        free[L][i, j] = free[L][i, j] or inside[i, j]  # allow it
    li0 = layers.index(layer) if layer in layers else 0  # start layer
    INF = float("inf")  # unreached
    gscore = {(si, sj, li0, -1): 0.0}  # cost so far (cell, layer, last direction)
    came: dict = {}  # back pointers
    heap = [(0.0, 0.0, si, sj, li0, -1)]  # open set
    hgoal = lambda i, j: (max(abs(i - gi), abs(j - gj)) + (math.sqrt(2) - 1) * min(abs(i - gi), abs(j - gj)))  # octile distance
    found = None  # final state
    steps = 0  # work counter
    while heap:  # search
        _f, g, i, j, li, d = heapq.heappop(heap)  # best open state
        if g > gscore.get((i, j, li, d), INF):  # stale entry
            continue  # skip
        if i == gi and j == gj and layers[li] in goal_layers:  # arrived
            found = (i, j, li, d)  # remember
            break  # done
        steps += 1  # count
        if steps > max_cells * 3:  # give up on very hard searches
            break  # stop
        for k, (di, dj) in enumerate(DIRS):  # each move
            ni, nj = i + di, j + dj  # neighbour
            if not (0 <= ni < nx and 0 <= nj < ny) or not free[layers[li]][ni, nj]:  # blocked
                continue  # skip
            if di and dj and not (free[layers[li]][i + di, j] and free[layers[li]][i, j + dj]):  # do not cut corners past obstacles
                continue  # skip
            cost = g + (math.sqrt(2) if di and dj else 1.0) + (TURN_COST if d not in (-1, k) else 0.0)  # step cost
            key = (ni, nj, li, k)  # new state
            if cost < gscore.get(key, INF):  # better
                gscore[key] = cost  # keep it
                came[key] = (i, j, li, d)  # back pointer
                heapq.heappush(heap, (cost + 1.3 * hgoal(ni, nj), cost, ni, nj, li, k))  # open it (weighted A*: much faster, nearly as short)
        if len(layers) > 1 and via_ok[i, j]:  # change layer with a via here
            for lj in range(len(layers)):  # each other layer
                if lj == li or not free[layers[lj]][i, j]:  # same or blocked
                    continue  # skip
                cost = g + VIA_COST  # via cost
                key = (i, j, lj, -1)  # new state
                if cost < gscore.get(key, INF):  # better
                    gscore[key] = cost  # keep it
                    came[key] = (i, j, li, d)  # back pointer
                    heapq.heappush(heap, (cost + hgoal(i, j), cost, i, j, lj, -1))  # open it
    if found is None:  # no path
        return RouteResult([], [], "No path keeps the clearance. Move parts, use another layer, or route by hand with Ignore obstacles.")  # explain
    path = [found]  # walk back
    while path[-1] in came:  # until the start
        path.append(came[path[-1]])  # previous state
    path.reverse()  # start first
    pts = [(round(x0 + i * grid, 4), round(y0 + j * grid, 4), layers[li]) for i, j, li, _d in path]  # world points with layers
    pts[0] = (start[0], start[1], pts[0][2])  # exact start
    tracks, vias = [], []  # results
    run = [pts[0]]  # current straight run
    for p in pts[1:]:  # build segments, merging straight runs
        if p[2] != run[-1][2]:  # layer change: via here
            vias.append(Via((p[0], p[1]), board.rules.via_size, board.rules.via_drill, net))  # via
            tracks += _segments(run, width, net)  # finish the run
            run = [p]  # new run on the new layer
        else:  # same layer
            run.append(p)  # extend
    end_pt = (goal[0], goal[1], run[-1][2])  # exact goal
    if not geom.same(end_pt[:2], run[-1][:2]):  # last cell is not exactly the goal
        run.append(end_pt)  # finish on the pad centre
    tracks += _segments(run, width, net)  # last run
    return RouteResult(tracks, vias)  # found


def _segments(run: list, width: float, net: str) -> list[Track]:  # merge points into straight tracks
    if len(run) < 2:  # nothing to draw
        return []  # no tracks
    out = []  # tracks
    a = run[0]  # segment start
    prev = run[0]  # last point
    direction = None  # current direction
    for p in run[1:]:  # each point
        d = (round(p[0] - prev[0], 4), round(p[1] - prev[1], 4))  # step
        n = math.hypot(*d) or 1.0  # length
        d = (round(d[0] / n, 3), round(d[1] / n, 3))  # unit direction
        if direction is not None and d != direction:  # turned
            out.append(Track((a[0], a[1]), (prev[0], prev[1]), width, prev[2], net))  # finish segment
            a = prev  # new start
        direction = d  # remember
        prev = p  # move on
    out.append(Track((a[0], a[1]), (prev[0], prev[1]), width, prev[2], net))  # last segment
    return [t for t in out if not geom.same(t.a, t.b)]  # drop zero-length pieces


def first_collision(board: Board, net: str, pts: list[tuple[float, float]], layer: str, width: float) -> int | None:  # index of the first leg that breaks the clearance (Stop-at-obstacle mode)
    obs = _obstacles(board, net, layer, board.rules.clearance + width / 2 - 1e-4)  # grown obstacles
    if obs is None:  # nothing to hit
        return None  # clear
    from shapely.geometry import LineString  # local import
    for k, (a, b) in enumerate(zip(pts, pts[1:])):  # each leg
        leg = LineString([a, b]) if not geom.same(a, b) else Point(a)  # the leg
        start_free = Point(a).buffer(width / 2)  # the leg's own start sits on own-net copper
        if leg.difference(start_free).intersects(obs) if k == 0 else leg.intersects(obs):  # collides
            return k  # first bad leg
    return None  # clear
