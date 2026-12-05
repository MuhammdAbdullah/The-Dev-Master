"""3D view of the factory scene (Factory I/O-style perspective of the same cell the 2D view shows).

Built on Axiom's shaded mesh view. Every refresh rebuilds the solids from the shared Scene, so
the 3D view always matches the 2D view: drag a part in 2D and it moves here; run the PLC and the
belts, pusher, arm, lamps and boxes move here too. The selected part is drawn lighter.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtGui import QColor  # colours

from ..engines import factory_3d as f3  # 3D model of the scene (LIMITS_3D is shown by the workspace)
from ..engines import factory_sim as fs  # scene
from ..ui.mesh_view import MeshView  # shaded viewport

SELECT_TINT = 150  # how much lighter the selected part is drawn (percent)


class FactoryView3D(MeshView):  # perspective of the cell
    """Orbit with the mouse, wheel to zoom, F to fit; Top and Iso buttons live in the workspace bar."""  # class purpose

    def __init__(self) -> None:  # build
        super().__init__()  # mesh view setup
        self.hint = "Drag to orbit · wheel to zoom · F to fit · stand-in shapes"  # short help line (full limits in the workspace note)
        self.view_name = "Isometric"  # starting view label
        self._frame: tuple | None = None  # fixed framing (layout extents) so moving boxes do not shift the camera

    def rebuild(self, scene: fs.Scene, selected: str | None = None, reframe: bool = False) -> int:  # solids from the scene; returns triangle count
        if reframe or self._frame is None:  # framing from the layout only (boxes and moving parts excluded)
            self._frame = f3.extents(scene)  # low and high corners in mm
        self.bodies.clear()  # start again
        lo, hi = self._frame  # framing box
        clear = QColor(0, 0, 0, 0)  # invisible
        self.bodies.append(([(lo, lo, lo), (hi, hi, hi)], clear, (0.0, 0.0, 0.0)))  # two zero-area anchor triangles fix the view's centre and scale
        count = 0  # triangles
        for body in f3.bodies(scene):  # every solid as it is now
            colour = QColor(body.colour)  # base colour
            if selected and body.part == selected:  # selected in either view
                colour = colour.lighter(SELECT_TINT)  # highlight
            tris = f3.triangles(body.solid)  # mesh
            count += len(tris)  # count
            self.bodies.append((tris, colour, (0.0, 0.0, 0.0)))  # add
        self.update()  # repaint
        return count  # size
