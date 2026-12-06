"""Toolbar wiring for the perspective switch and the camera / light preset menu of the CAD viewport."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtWidgets import QInputDialog, QMenu, QToolButton  # widgets

from ..ui.mesh_camera import CAMERA_PRESETS, FOV_MAX, FOV_MIN, LIGHT_PRESETS  # presets


class CameraUiMixin:  # mixed into the CAD Workspace
    def _wire_perspective(self, button: QToolButton) -> None:  # checkable toggle
        button.setCheckable(True)  # on / off
        button.setToolTip("Perspective projection (off = orthographic)")  # what it does
        button.toggled.connect(lambda on: self.view.set_perspective(on))  # view exists later  # switch

    def _wire_camera_menu(self, button: QToolButton) -> None:  # camera, field of view and light presets
        button.setToolTip("Camera presets (isometric, dimetric), field of view and light direction")  # what it does
        menu = QMenu(button)  # list
        for name in CAMERA_PRESETS:  # each camera preset
            menu.addAction(name, lambda n=name: self.view.apply_camera_preset(n))  # jump
        menu.addSeparator()  # group
        menu.addAction("Field of view...", self._ask_fov)  # perspective only
        lights = menu.addMenu("Light direction")  # light presets
        for name in LIGHT_PRESETS:  # each preset
            lights.addAction(name, lambda n=name: self.view.set_light_preset(n))  # apply
        button.setMenu(menu)  # attach
        button.setPopupMode(QToolButton.InstantPopup)  # open on click

    def _ask_fov(self) -> None:  # field of view dialog
        val, ok = QInputDialog.getDouble(self, "Field of view", "Vertical field of view (degrees, perspective only):", self.view.fov_deg, FOV_MIN, FOV_MAX, 1)  # ask
        if ok:  # accepted
            self.view.set_fov(val)  # apply

    def _install_gesture_wheel(self) -> None:  # right-drag radial menu in the 3D view
        from ..ui.gesture_wheel import GestureWheel  # overlay and event filter
        v = self.view  # viewport
        self.gesture_commands = [("Front", lambda: v.set_view("Front", 0.0, 0.0)), ("Right", lambda: v.set_view("Right", -90.0, 0.0)),  # standard views
                                 ("Top", lambda: v.set_view("Top", 0.0, 89.0)), ("Isometric", lambda: v.apply_camera_preset("Isometric")),  # more views
                                 ("Fit", self._fit), ("Perspective", lambda: v.set_perspective(not v.perspective)),  # view options
                                 ("Wireframe", lambda: self._set_display("shaded" if v.display == "wireframe" else "wireframe")), ("Appearance", lambda: self.appearance_tool())]  # style and colour
        self.gesture_wheel = GestureWheel(v, self.gesture_commands)  # install
