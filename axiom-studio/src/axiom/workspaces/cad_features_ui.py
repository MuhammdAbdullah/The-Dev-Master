"""Parameter dialog shared by the feature tools of the Mechanical CAD ribbon (Extrude, Cut, Revolve, Hole, Fillet, Chamfer, patterns, Mirror, Shell). One table describes every tool's fields, so the dialog, the defaults and the tests all read the same source."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass  # records

from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QPushButton, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QSpinBox, QVBoxLayout, QLabel  # widgets

from ..engines.assembly import MATE_KINDS  # assembly mate names
from ..engines.fasteners import KINDS as FASTENER_KINDS, SIZES as FASTENER_SIZES  # fastener library choices
from ..engines.features import EDGE_RULES  # fillet and chamfer edge rules


@dataclass  # plain record
class Field:  # one input in a feature dialog
    key: str  # parameter name stored in the feature
    label: str  # shown to the user
    kind: str  # "mm", "deg", "int", "choice"
    default: object  # starting value
    choices: tuple = ()  # for kind == "choice"; "@sketch" and "@source" are filled from the part
    low: float = -10000.0  # smallest value
    high: float = 10000.0  # largest value
    pick: str = ""  # "edge" or "face": the choice list gets a "picked" entry that uses what is selected in the 3D view


# kind -> (title, mode, fields). Mode is "add" or "cut" for extrude and revolve, "" otherwise.
SPECS: dict[str, tuple[str, str, list[Field]]] = {  # what each tool asks for
    "extrude": ("Extrude (boss)", "add", [Field("sketch", "Sketch", "choice", "", ("@sketch",)), Field("depth", "Depth", "mm", 10.0, low=0.01), Field("z0", "Start height", "mm", 0.0)]),  # add material
    "cut": ("Extruded cut", "cut", [Field("sketch", "Sketch", "choice", "", ("@sketch",)), Field("depth", "Depth", "mm", 5.0, low=0.01), Field("z0", "Start height (bottom of the cut)", "mm", 0.0)]),  # remove material
    "revolve": ("Revolve", "add", [Field("sketch", "Sketch", "choice", "", ("@sketch",)), Field("axis", "Axis", "choice", "y", ("x", "y")), Field("angle", "Angle", "deg", 360.0, low=1.0, high=360.0)]),  # revolve a profile
    "revolved_cut": ("Revolved cut", "cut", [Field("sketch", "Sketch", "choice", "", ("@sketch",)), Field("axis", "Axis", "choice", "y", ("x", "y")), Field("angle", "Angle", "deg", 360.0, low=1.0, high=360.0)]),  # revolve a cut
    "hole": ("Hole", "", [Field("x", "X", "mm", 0.0), Field("y", "Y", "mm", 0.0), Field("d", "Diameter", "mm", 4.0, low=0.01), Field("depth", "Depth (0 = through)", "mm", 0.0, low=0.0),  # drill
                          Field("type", "Type", "choice", "plain", ("plain", "counterbore", "countersink")), Field("cbore_d", "Counterbore diameter", "mm", 8.0, low=0.01), Field("cbore_depth", "Counterbore depth", "mm", 3.0, low=0.01), Field("csink_d", "Countersink diameter", "mm", 8.0, low=0.01), Field("face", "Drill into face (x, y measured on it)", "choice", "top", ("top",), pick="face")]),  # styles; "picked" adds a clicked flat face
    "fillet": ("Fillet", "", [Field("size", "Radius", "mm", 2.0, low=0.01), Field("edges", "Edges", "choice", "vertical", EDGE_RULES, pick="edge")]),  # round edges
    "chamfer": ("Chamfer", "", [Field("size", "Distance", "mm", 1.0, low=0.01), Field("edges", "Edges", "choice", "top", EDGE_RULES, pick="edge")]),  # bevel edges
    "linear_pattern": ("Linear pattern", "", [Field("source", "Feature to repeat", "choice", "", ("@source",)), Field("count", "Copies (with the original)", "int", 3, low=2, high=500), Field("dx", "Spacing X", "mm", 10.0), Field("dy", "Spacing Y", "mm", 0.0), Field("dz", "Spacing Z", "mm", 0.0)]),  # rows
    "circular_pattern": ("Circular pattern", "", [Field("source", "Feature to repeat", "choice", "", ("@source",)), Field("count", "Copies (with the original)", "int", 4, low=2, high=500), Field("angle", "Total angle", "deg", 360.0, low=1.0, high=360.0), Field("cx", "Axis X", "mm", 0.0), Field("cy", "Axis Y", "mm", 0.0)]),  # round an axis
    "mirror": ("Mirror", "", [Field("source", "Feature to mirror", "choice", "", ("@source",)), Field("plane", "Mirror plane", "choice", "x", ("x", "y", "z")), Field("at", "Plane position", "mm", 0.0)]),  # mirror
    "loft": ("Loft", "add", [Field("sketch", "Bottom profile (sketch)", "choice", "", ("@sketch",)), Field("sketch_b", "Top profile (sketch)", "choice", "", ("@sketch",)), Field("height", "Height between them", "mm", 20.0, low=0.01), Field("z0", "Start height", "mm", 0.0), Field("style", "Surface", "choice", "smooth", ("smooth", "straight"))]),  # blend two outlines
    "sweep": ("Sweep", "add", [Field("sketch", "Profile (sketch; x = sideways, y = up)", "choice", "", ("@sketch",)), Field("sketch_b", "Path (sketch of connected lines)", "choice", "", ("@sketch",)), Field("z0", "Path height", "mm", 0.0)]),  # profile along a plan-view path
    "rib": ("Rib", "add", [Field("sketch", "Sketch with the rib lines", "choice", "", ("@sketch",)), Field("thickness", "Wall thickness", "mm", 2.0, low=0.01), Field("depth", "Rib height", "mm", 5.0, low=0.01), Field("z0", "Start height", "mm", 0.0)]),  # thin walls on lines
    "draft": ("Draft", "", [Field("angle", "Draft angle", "deg", 2.0, low=0.1, high=44.0)]),  # mould release angle
    "shell": ("Shell", "", [Field("thickness", "Wall thickness", "mm", 2.0, low=0.01), Field("open", "Open face", "choice", "top", ("top", "bottom"), pick="face")]),  # hollow out
}

PLACEMENT = [Field("x", "X", "mm", 0.0), Field("y", "Y", "mm", 0.0), Field("z", "Z", "mm", 0.0), Field("rx", "Turn about X", "deg", 0.0, low=-360.0, high=360.0),  # where a component sits
             Field("ry", "Turn about Y", "deg", 0.0, low=-360.0, high=360.0), Field("rz", "Turn about Z", "deg", 0.0, low=-360.0, high=360.0)]  # rotations are applied x, then y, then z

ASSEMBLY_SPECS: dict[str, tuple[str, str, list[Field]]] = {  # assembly tools (not part features, so kept apart from SPECS)
    "component": ("Insert component", "", [Field("source", "Insert", "choice", "", ("@source",))] + PLACEMENT),  # a part or STEP file with a position
    "move_component": ("Move component", "", PLACEMENT),  # new position
    "fastener": ("Insert fastener", "", [Field("kind", "Type", "choice", "screw", FASTENER_KINDS), Field("size", "Size", "choice", "M3", FASTENER_SIZES), Field("length", "Length (screw and standoff)", "mm", 10.0, low=1.0, high=200.0)] + PLACEMENT),  # standard parts
    "mate": ("Mate", "", [Field("kind", "Mate", "choice", "rest_on", tuple(MATE_KINDS)), Field("a", "Stays (A)", "choice", "", ("@component",)), Field("b", "Moves (B)", "choice", "", ("@component",)), Field("gap", "Gap", "mm", 0.0, low=-1000.0, high=1000.0)]),  # position relationship
    "clearance": ("Measure distance between components", "", [Field("a", "From", "choice", "", ("@component",)), Field("b", "To", "choice", "", ("@component",))]),  # smallest distance
}

KIND_OF = {"cut": "extrude", "revolved_cut": "revolve"}  # tools that are the same feature kind in cut mode


def tool_of(kind: str, params: dict) -> str:  # which ribbon tool made a stored feature (extrude and revolve have a cut mode)
    if kind in ("extrude", "revolve") and params.get("mode") == "cut":  # removes material
        return "cut" if kind == "extrude" else "revolved_cut"  # the cut tools
    return kind  # same name as the kind


def initial_values(tool: str, params: dict) -> dict:  # dialog values for an existing feature
    out = {}  # result
    for f in SPECS[tool][2]:  # each field
        if f.key in ("sketch", "sketch_b"):  # features store the sketch itself; the dialog shows its name
            out[f.key] = params.get(f.key + "_name", "")  # name
        else:  # plain value
            out[f.key] = params.get(f.key, f.default)  # stored or default
    return out  # values


def defaults(tool: str) -> dict:  # starting values of a tool, without the part-dependent choices
    return {f.key: f.default for f in SPECS[tool][2]}  # key -> default


def make_params(tool: str, values: dict) -> tuple[str, dict]:  # (feature kind, parameters) from dialog values
    title, mode, _fields = SPECS[tool]  # spec
    kind = KIND_OF.get(tool, tool)  # extrude/revolve kinds carry a mode
    params = dict(values)  # copy
    if mode:  # extrude or revolve
        params["mode"] = mode  # add or cut
    if kind == "hole" and not params.get("depth"):  # 0 means through
        params.pop("depth", None)  # engine treats a missing depth as through
    return kind, params  # ready for Feature


class SectionDialog(QDialog):  # asks for the section plane
    def __init__(self, lo_hi: dict[str, tuple[float, float]], parent=None):  # lo_hi: axis -> (start, end) of the part
        super().__init__(parent)  # base
        self.lo_hi = lo_hi  # extents
        self.setWindowTitle("Section view")  # heading
        col = QVBoxLayout(self)  # stacked
        form = QFormLayout()  # rows
        self.axis = QComboBox()  # plane normal
        self.axis.addItems(["x", "y", "z"])  # axes
        self.axis.setCurrentText("y")  # a front section is the usual first look
        self.at = QDoubleSpinBox()  # plane position
        self.at.setDecimals(3)  # precision
        self.at.setRange(-10000, 10000)  # limits
        self.at.setSuffix(" mm")  # unit
        self.keep = QComboBox()  # which side stays
        self.keep.addItems(["below", "above"])  # sides
        self.axis.currentTextChanged.connect(self._centre)  # new axis, new middle
        self._centre(self.axis.currentText())  # start in the middle of the part
        form.addRow("Plane normal", self.axis)  # row
        form.addRow("Plane position", self.at)  # row
        form.addRow("Keep the side", self.keep)  # row
        col.addLayout(form)  # add
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # OK and Cancel
        buttons.accepted.connect(self.accept)  # OK
        buttons.rejected.connect(self.reject)  # Cancel
        col.addWidget(buttons)  # add

    def _centre(self, axis: str) -> None:  # put the plane in the middle of the part along this axis
        lo, hi = self.lo_hi.get(axis, (0.0, 0.0))  # extent
        self.at.setValue((lo + hi) / 2)  # middle

    def values(self) -> tuple[str, float, str]:  # (axis, position, side to keep)
        return self.axis.currentText(), self.at.value(), self.keep.currentText()  # choices


class FeatureDialog(QDialog):  # asks for one feature's parameters
    def __init__(self, tool: str, sketches: list[str], sources: list[str], parent=None, initial: dict | None = None, extra: dict | None = None, picks: dict | None = None):  # build the form (initial = values being edited; extra = more named choice lists, for assembly dialogs; picks = {"edge": n, "face": n} currently selected in the 3D view)
        super().__init__(parent)  # base
        self.tool = tool  # which tool
        extra = extra or {}  # named lists
        title, _mode, fields = ASSEMBLY_SPECS.get(tool) or SPECS[tool]  # spec
        self.setWindowTitle(title)  # heading
        col = QVBoxLayout(self)  # stacked
        form = QFormLayout()  # rows
        self.widgets: dict[str, object] = {}  # input per field
        for f in fields:  # each field
            if f.kind == "choice":  # drop-down
                w = QComboBox()  # picker
                token = f.choices[0] if f.choices and str(f.choices[0]).startswith("@") else None  # a list filled from the part, or None
                items = list(extra[token] if token in extra else sketches if token == "@sketch" else sources if token == "@source" else f.choices)  # real choices
                if f.pick and ((picks or {}).get(f.pick) or (initial or {}).get(f.key) == "picked"):  # selected items can be used
                    items.append("picked")  # "use selected edges / faces"
                w.addItems([str(i) for i in items])  # fill
                if f.pick:  # say what picked means
                    n = (picks or {}).get(f.pick, 0)  # how many are selected
                    w.setToolTip(f"picked = use the {f.pick}s selected in the 3D view ({n} selected now)")  # hint
                if str(f.default) in [str(i) for i in items]:  # preset
                    w.setCurrentText(str(f.default))  # select it
                if f.pick and (picks or {}).get(f.pick) and not initial:  # new feature with a selection: use it
                    w.setCurrentText("picked")  # default
            elif f.kind == "int":  # whole number
                w = QSpinBox()  # counter
                w.setRange(int(f.low), int(f.high))  # limits
                w.setValue(int(f.default))  # start
            else:  # number with unit
                w = QDoubleSpinBox()  # number
                w.setDecimals(3)  # precision
                w.setRange(f.low, f.high)  # limits
                w.setSuffix(" mm" if f.kind == "mm" else "°")  # unit
                w.setValue(float(f.default))  # start
            if initial and f.key in initial:  # editing: start from the stored value
                if isinstance(w, QComboBox):  # drop-down
                    w.setCurrentText(str(initial[f.key]))  # select it
                else:  # number
                    w.setValue(initial[f.key])  # set it
            self.widgets[f.key] = w  # keep it
            form.addRow(f.label, w)  # row
        col.addLayout(form)  # add
        self.picked_faces: dict = {}  # face_a and face_b descriptors taken by Use selected
        self.note = QLabel("")  # short message under the form
        provider = extra.get("@selected") if tool == "mate" else None  # the 3D selection, for mates
        if callable(provider):  # a Use selected button
            self.use_button = QPushButton("Use selected")  # fills the form from the picks in the 3D view
            self.use_button.setToolTip("Take the components (and, for two flat faces, the faces) from what is picked in the 3D view: first pick = A (stays), second pick = B (moves)")  # hint
            self.use_button.clicked.connect(lambda: self.use_selected(provider))  # fill
            col.addWidget(self.use_button)  # add
        click = extra.get("@click") if tool == "hole" else None  # position of the last click on the picked face, for holes
        if callable(click):  # a Click on face mode
            self.click_box = QCheckBox("Click on face: take X and Y from the last click on the picked flat face")  # mode switch
            self.click_box.toggled.connect(lambda on: self.set_click_mode(on, click))  # apply
            col.addWidget(self.click_box)  # add
            if not initial and click() is not None:  # a flat face was just clicked: use it
                self.click_box.setChecked(True)  # on
        col.addWidget(self.note)  # messages
        if any(f.choices in (("@sketch",), ("@source",)) for f in fields) and not (sketches or sources or extra):  # nothing to pick from
            col.addWidget(QLabel("Nothing to pick yet: draw a sketch first (Sketch tab), or add a feature to repeat."))  # hint
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # OK and Cancel
        buttons.accepted.connect(self.accept)  # OK
        buttons.rejected.connect(self.reject)  # Cancel
        col.addWidget(buttons)  # add

    def use_selected(self, provider) -> bool:  # Use selected: A, B and (for two flat faces) the faces come from the 3D selection
        got = provider()  # what is picked
        if not got:  # nothing usable
            self.note.setText("Pick something on one component, then Ctrl+click something on another, then press Use selected.")  # say how
            return False  # nothing changed
        self.widgets["a"].setCurrentText(got["a"])  # stays
        self.widgets["b"].setCurrentText(got["b"])  # moves
        self.picked_faces = {k: got[k] for k in ("face_a", "face_b") if k in got}  # faces, when two flat faces were picked
        if "kind" in got:  # face to face
            self.widgets["kind"].setCurrentText(got["kind"])  # mate kind
        self.note.setText(f"A = {got['a']}, B = {got['b']}" + (" (picked faces)" if self.picked_faces else ""))  # confirm
        return True  # filled

    def set_click_mode(self, on: bool, provider) -> None:  # Click on face: X and Y from the picked point; the face field becomes picked
        if not on:  # back to typing
            self.widgets["x"].setEnabled(True)  # editable
            self.widgets["y"].setEnabled(True)  # editable
            return  # done
        xy = provider()  # position on the face
        if xy is None:  # no flat face picked
            self.note.setText("Click a flat face in the 3D view first, then open Hole.")  # say how
            self.click_box.blockSignals(True)  # no loop
            self.click_box.setChecked(False)  # off again
            self.click_box.blockSignals(False)  # listen again
            return  # nothing changed
        self.widgets["x"].setValue(xy[0])  # on the face
        self.widgets["y"].setValue(xy[1])  # on the face
        self.widgets["x"].setEnabled(False)  # taken from the click
        self.widgets["y"].setEnabled(False)  # taken from the click
        if "picked" in [self.widgets["face"].itemText(i) for i in range(self.widgets["face"].count())]:  # the picked face is the target
            self.widgets["face"].setCurrentText("picked")  # drill into it
        self.note.setText(f"Hole at x {xy[0]:.3f}, y {xy[1]:.3f} mm on the clicked face")  # confirm

    def values(self) -> dict:  # what the user entered
        out = {}  # result
        for key, w in self.widgets.items():  # each input
            out[key] = w.currentText() if isinstance(w, QComboBox) else w.value()  # text or number
        if self.tool == "mate" and out.get("kind") == "face_to_face":  # needs the faces
            out.update(self.picked_faces)  # descriptors
        return out  # values
