"""Scene editing commands shared by the 2D and 3D factory views: move with snapping, rotate, raise,
delete, copy and paste, with undo and redo.

Pure logic on the Scene (no Qt, no engine), so it is tested on its own. Undo keeps whole layout
snapshots (scene.to_dict()), which are small for factory cells (tens of parts).
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import copy  # deep copies for the clipboard
import math  # distances
from dataclasses import asdict  # part -> dict

from . import factory_sim as fs  # scene model

GRID = 0.05  # snap grid (m)
SNAP_ENDS = 0.15  # conveyor ends closer than this snap together (m)
LEVEL_STEP = 0.1  # Page Up / Page Down height step (m)
UNDO_DEPTH = 100  # snapshots kept


def snap(v: float, grid: float = GRID) -> float:  # round to the grid
    return round(round(v / grid) * grid, 4)  # snapped value without float dust


def part_centre(p: fs.Part) -> tuple[float, float]:  # where a part is held when dragged (belts by their middle)
    return p.point(p.length / 2) if isinstance(p, fs.Conveyor) else (p.x, p.y)  # centre


class SceneEditor:  # edits one scene with undo
    """Call begin() before a change that should be one undo step (drags call it once on mouse down)."""  # class purpose

    def __init__(self, scene: fs.Scene) -> None:  # bind to a scene
        self.scene = scene  # the scene being edited
        self.undo_stack: list[dict] = []  # earlier layouts
        self.redo_stack: list[dict] = []  # undone layouts
        self.clipboard: list[dict] = []  # copied parts as plain data

    def rebind(self, scene: fs.Scene) -> None:  # the session loaded another scene
        if scene is not self.scene:  # changed
            self.scene = scene  # new scene
            self.undo_stack.clear()  # history belongs to the old one
            self.redo_stack.clear()  # same

    # ---- history --------------------------------------------------------
    def begin(self) -> None:  # remember the layout before a change
        self.undo_stack.append(self.scene.to_dict())  # snapshot
        del self.undo_stack[:-UNDO_DEPTH]  # keep a bounded history
        self.redo_stack.clear()  # a new change ends the redo chain

    def _restore(self, data: dict) -> None:  # put a snapshot back into the same Scene object (views keep their reference)
        fresh = fs.Scene.from_dict(data)  # rebuilt parts
        self.scene.parts = fresh.parts  # swap in the parts
        self.scene.reset()  # clean run state (and physics bodies)

    def undo(self) -> bool:  # Ctrl+Z
        if not self.undo_stack:  # nothing
            return False  # no change
        self.redo_stack.append(self.scene.to_dict())  # current goes to redo
        self._restore(self.undo_stack.pop())  # previous layout
        return True  # changed

    def redo(self) -> bool:  # Ctrl+Y
        if not self.redo_stack:  # nothing
            return False  # no change
        self.undo_stack.append(self.scene.to_dict())  # current goes to undo
        self._restore(self.redo_stack.pop())  # next layout
        return True  # changed

    # ---- commands -------------------------------------------------------
    def move_to(self, name: str, x: float, y: float, use_snap: bool = True) -> tuple[float, float]:  # put a part's centre at a point; returns where it landed
        p = self.scene.parts[name]  # part
        if use_snap:  # grid
            x, y = snap(x), snap(y)  # snapped
        cx, cy = part_centre(p)  # current centre
        p.x, p.y = round(p.x + x - cx, 4), round(p.y + y - cy, 4)  # move by the difference
        if use_snap and isinstance(p, fs.Conveyor):  # belts join end to end
            self._snap_ends(p)  # line up with a neighbour
        return part_centre(p)  # final centre

    def _snap_ends(self, c: fs.Conveyor) -> None:  # move a belt so its start meets another belt's end (or its end meets another's start)
        start, end = (c.x, c.y), c.point(c.length)  # this belt's ends
        best, shift = SNAP_ENDS, None  # nearest join so far
        for o in self.scene.of(fs.Conveyor):  # other belts
            if o is c:  # itself
                continue  # skip
            for mine, theirs in ((start, o.point(o.length)), (end, (o.x, o.y))):  # start to their end, end to their start
                d = math.dist(mine, theirs)  # gap
                if d < best:  # closer join
                    best, shift = d, (theirs[0] - mine[0], theirs[1] - mine[1])  # remember
        if shift is not None:  # join found
            c.x, c.y = round(c.x + shift[0], 4), round(c.y + shift[1], 4)  # move onto it
            other_z = [o.z for o in self.scene.of(fs.Conveyor) if o is not c and (math.dist((c.x, c.y), o.point(o.length)) < 1e-6 or math.dist(c.point(c.length), (o.x, o.y)) < 1e-6)]  # levels of the joined belts
            if other_z:  # take the neighbour's level so boxes run across
                c.z = other_z[0]  # same height

    def rotate(self, name: str) -> None:  # R: quarter turn about the part's centre where the part has a direction
        p = self.scene.parts[name]  # part
        cx, cy = part_centre(p)  # keep the centre
        if isinstance(p, fs.Conveyor):  # belt: x <-> y
            p.axis = "y" if p.axis == "x" else "x"  # turn
            self.move_to(name, cx, cy, use_snap=False)  # same centre
        elif isinstance(p, fs.LinearAxis):  # axis: x <-> y
            p.axis = "y" if p.axis == "x" else "x"  # turn
        elif isinstance(p, fs.Pusher):  # pusher: push the other way
            p.direction = -p.direction  # flip
        elif isinstance(p, fs.DistanceSensor):  # beam heading
            p.heading = (p.heading + 90.0) % 360.0  # quarter turn

    def raise_by(self, name: str, dz: float) -> float:  # Page Up / Page Down: change the level (never below the floor)
        p = self.scene.parts[name]  # part
        p.z = round(max(0.0, p.z + dz), 4)  # new level
        return p.z  # level

    def delete(self, names: list[str]) -> None:  # Delete
        for n in names:  # each part
            self.scene.parts.pop(n, None)  # gone

    def copy(self, names: list[str]) -> int:  # Ctrl+C
        self.clipboard = []  # fresh clipboard
        for n in names:  # each part
            p = self.scene.parts.get(n)  # part
            if p is not None:  # exists
                d = {k: v for k, v in asdict(p).items() if not k.startswith("_") and k not in fs.RUN_STATE}  # layout fields
                d["kind"] = p.kind  # type
                self.clipboard.append(d)  # keep
        return len(self.clipboard)  # copied

    def paste(self, offset: tuple[float, float] = (0.5, 0.5)) -> list[str]:  # Ctrl+V: copies with new names, shifted
        made = []  # new names
        for d in copy.deepcopy(self.clipboard):  # each copied part
            kind = d.pop("kind")  # type
            base = d["name"].rstrip("0123456789").rstrip("_") or kind  # name stem
            n = 1  # suffix
            while f"{base}_{n}" in self.scene.parts:  # unique
                n += 1  # next
            d["name"] = f"{base}_{n}"  # new name
            d["x"], d["y"] = round(d["x"] + offset[0], 4), round(d["y"] + offset[1], 4)  # shifted
            self.scene.add(fs.PART_TYPES[kind](**d))  # add
            made.append(d["name"])  # remember
        return made  # new parts

    def add(self, kind: str, x: float, y: float, z: float = 0.0) -> fs.Part:  # drop a new part from the catalogue
        n = 1  # suffix
        while f"{kind}_{n}" in self.scene.parts:  # unique
            n += 1  # next
        part = fs.PART_TYPES[kind](f"{kind}_{n}", snap(x), snap(y))  # new part
        part.z = z  # level
        if isinstance(part, fs.Conveyor):  # belts are placed by their middle
            part.x = snap(x - part.length / 2) if part.axis == "x" else part.x  # start point
        return self.scene.add(part)  # added
