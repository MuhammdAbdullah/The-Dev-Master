"""Robotics workspace, laid out like RViz/Gazebo: displays tree left, 3D view centre, URDF and joints in tabs, ROS 2 export."""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # joint angle display
import shutil  # find ros2
import subprocess  # launch Gazebo through ros2

from PySide6.QtWidgets import (QHBoxLayout, QLabel, QPlainTextEdit,  # widgets
                               QPushButton, QTableWidget, QTableWidgetItem,  # more widgets
                               QTabWidget, QTreeWidgetItem)  # more widgets

from ..engines import cad  # STL reading
from ..engines.discovery import find_engine  # find ros2
from ..robotics import urdf  # URDF export
from ..ui.mesh_view import MeshView  # 3D view
from ..ui.workspace_base import WorkspaceWidget  # skeleton


class Workspace(WorkspaceWidget):  # Robotics
    """URDF is generated from CAD and the model, never typed by hand; ROS 2 and Gazebo run from the exported package."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        bar = QHBoxLayout()  # toolbar
        for text, slot in (("Refresh", self.refresh), ("Check URDF", self.check), ("Export ROS 2 package", self.export), ("Launch in Gazebo", self.launch)):  # actions
            btn = QPushButton(text)  # button
            btn.clicked.connect(slot)  # wire
            bar.addWidget(btn)  # add
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # top
        self.tabs = QTabWidget()  # Scene | URDF | Joints | ROS 2 graph
        self.view = MeshView()  # robot preview
        self.urdf_text = QPlainTextEdit()  # URDF text
        self.urdf_text.setReadOnly(True)  # generated, not typed
        self.urdf_text.setObjectName("Mono")  # mono font
        self.joints = QTableWidget(0, 6)  # joint table
        self.joints.setHorizontalHeaderLabels(["Joint", "Type", "Parent", "Child", "Limits", "Effort / speed"])  # columns
        self.graph = QPlainTextEdit()  # ROS 2 node graph (text until the live graph is wired)
        self.graph.setReadOnly(True)  # read only
        for widget, name in ((self.view, "Scene"), (self.urdf_text, "URDF"), (self.joints, "Joints"), (self.graph, "ROS 2 graph")):  # tabs
            self.tabs.addTab(widget, name)  # add
        self.canvas_layout.addWidget(self.tabs, 1)  # fill
        self.status = QLabel("")  # status line
        self.status.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.status)  # add
        self.inspector_layout.addWidget(QLabel("Simulated or real: Simulated (Device Bridge switch comes with micro-ROS firmware)"))  # honest status
        self.ctx.project.model.changed.connect(self._model_changed)  # follow robot changes
        self.refresh()  # first fill

    def _model_changed(self, kind: str, _oid: str) -> None:  # model listener
        if kind == "robot":  # only robot changes
            self.refresh()  # rebuild views

    def refresh(self) -> None:  # rebuild tree, URDF, joints and preview
        m = self.ctx.project.model  # short name
        self.tree.clear()  # empty
        links = QTreeWidgetItem(self.tree, ["Links"])  # links node
        for link in m.robot_links.values():  # each link
            QTreeWidgetItem(links, [f"{link.name}  {link.mass_kg * 1000:.1f} g"])  # row
        joints = QTreeWidgetItem(self.tree, ["Joints"])  # joints node
        for j in m.robot_joints.values():  # each joint
            QTreeWidgetItem(joints, [f"{j.name} ({j.type})"])  # row
        self.tree.expandAll()  # show all
        if not m.robot_links:  # no robot
            self.status.setText("No robot yet. Load the RB-1 template on the Project hub, then build the chassis in Mechanical CAD.")  # guidance
            return  # stop
        problems = urdf.tree_problems(m)  # checks
        try:  # URDF may fail on a broken model
            self.urdf_text.setPlainText(urdf.build_urdf(m))  # URDF text
        except ValueError as exc:  # broken
            problems.append(str(exc))  # report
        self.status.setText("Robot model OK" if not problems else "Problems: " + "; ".join(problems))  # status
        self.joints.setRowCount(0)  # empty table
        for j in m.robot_joints.values():  # each joint
            r = self.joints.rowCount()  # next row
            self.joints.insertRow(r)  # add
            limits = f"{math.degrees(j.lower):.0f}° to {math.degrees(j.upper):.0f}°" if j.type == "revolute" else "-"  # limits text
            for c, text in enumerate((j.name, j.type, j.parent, j.child, limits, f"{j.effort} / {j.velocity}")):  # cells
                self.joints.setItem(r, c, QTableWidgetItem(text))  # set
        self.graph.setPlainText("robot_state_publisher  -> /tf, /robot_description\nros_gz_bridge  /cmd_vel -> Gazebo DiffDrive\nGazebo DiffDrive -> /odom, /joint_states\n(micro-ROS agent on the real robot: planned)")  # node graph
        self._draw()  # preview

    def _draw(self) -> None:  # simple 3D preview: chassis mesh plus wheel boxes
        m = self.ctx.project.model  # short name
        self.view.clear()  # empty
        base = m.robot_links.get("base_link")  # chassis
        if base and base.mesh:  # CAD mesh available
            try:  # file may be missing
                self.view.add_body(cad.read_stl(base.mesh), "#38BDF8")  # chassis in the robotics hue
            except OSError:  # missing
                pass  # skip
        for j in m.robot_joints.values():  # wheels and sensors as small boxes at their joint origins (mm)
            child = m.robot_links.get(j.child)  # child link
            if not child:  # missing
                continue  # skip
            sx, sy, sz = (child.box or (child.cylinder[0] * 2, child.cylinder[1], child.cylinder[0] * 2) if child.cylinder else (0.01, 0.01, 0.01))  # size in m
            x, y, z = (v * 1000 for v in j.xyz)  # origin in mm
            hx, hy, hz = sx * 500, sy * 500, sz * 500  # half sizes in mm
            c = [(x + dx * hx, y + dy * hy, z + dz * hz) for dx in (-1, 1) for dy in (-1, 1) for dz in (-1, 1)]  # 8 corners
            quads = [(0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3)]  # 6 faces
            tris = [t for a, b, cc, d in quads for t in ((c[a], c[b], c[cc]), (c[a], c[cc], c[d]))]  # 12 triangles
            self.view.add_body(tris, "#E7EAF0" if "wheel" in j.child else "#A78BFA")  # wheels light, sensors violet

    def check(self) -> None:  # validate URDF with urdfdom
        out = self.ctx.project.path("robot/rb1.urdf")  # file
        out.parent.mkdir(parents=True, exist_ok=True)  # folder
        out.write_text(urdf.build_urdf(self.ctx.project.model), encoding="utf-8")  # write
        ok, msg = urdf.check_urdf(out)  # check
        (self.ctx.log if ok else lambda t: self.ctx.report("Error", t, "robotics"))(f"check_urdf: {msg.splitlines()[0] if msg else 'OK'}")  # report

    def export(self) -> None:  # write the ROS 2 package
        problems = urdf.tree_problems(self.ctx.project.model)  # checks first
        if problems:  # broken model
            for p in problems:  # each problem
                self.ctx.report("Error", p, "robotics")  # Problems
            return  # do not export a broken robot
        pkg = urdf.export_ros2_package(self.ctx.project.model, self.ctx.project.path("robot"))  # export
        self.ctx.project.model.files["ros2_package"] = "robot/" + pkg.name  # remember it
        self.ctx.log(f"ROS 2 package written: robot/{pkg.name} (build with colcon, launch gazebo.launch.py)")  # console

    def launch(self) -> None:  # start Gazebo through ROS 2 when installed
        ros2 = find_engine("ros2", self.ctx.settings.engine_paths) or shutil.which("ros2")  # bundled WSL wrapper (ros2.cmd), PATH, or the usual folder
        if not ros2:  # ROS 2 missing
            self.ctx.report("Warning", "ROS 2 Jazzy was not found on this computer. The package is exported; Gazebo starts here once ROS 2 is installed (bundled in the full installer).", "robotics")  # honest
            return  # stop
        self.export()  # make sure the package is current
        pkg = self.ctx.project.path("robot")  # workspace folder
        subprocess.Popen([ros2, "launch", str(pkg / "rb1_description" / "launch" / "gazebo.launch.py")])  # start it (runs in its own process)
        self.ctx.log("Gazebo starting. Limits: physics is simplified (rigid bodies, ideal motors); real traction and battery sag are not modelled.")  # honest
