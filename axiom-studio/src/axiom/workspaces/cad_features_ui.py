"""Parameter dialog shared by the feature tools of the Mechanical CAD ribbon (Extrude, Cut, Revolve, Hole, Fillet, Chamfer, patterns, Mirror, Shell). One table describes every tool's fields, so the dialog, the defaults and the tests all read the same source."""  # module purpose

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass  # records

from PySide6.QtWidgets import QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QPushButton, QSpinBox, QVBoxLayout, QWidget  # widgets

from ..engines import equations as eq  # variables and expressions behind the fx buttons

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
    def __init__(self, tool: str, sketches: list[str], sources: list[str], parent=None, initial: dict | None = None, extra: dict | None = None, picks: dict | None = None,
                 eqs: eq.EquationSet | None = None, overrides: dict | None = None, links: dict | None = None):  # build the form (initial = values being edited; extra = more named choice lists, for assembly dialogs; picks = {"edge": n, "face": n} currently selected in the 3D view; eqs = the part's variables, which switches on the fx buttons next to the numbers; overrides = the active configuration's variable values; links = {parameter: expression} already linked)
        super().__init__(parent)  # base
        self.tool = tool  # which tool
        self.eqs, self.overrides = eqs, overrides  # variables for the fx buttons
        self.fx: dict[str, dict] = {}  # key -> parts of the fields that can be linked
        self.fx_errors: dict[str, str] = {}  # key -> message of expressions that do not evaluate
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
            if eqs is not None and tool in SPECS and f.kind in ("mm", "deg", "int"):  # a number that can follow a variable
                form.addRow(f.label, self._fx_row(f, w, (links or {}).get(f.key)))  # spin box with its fx button
            else:  # plain row
                form.addRow(f.label, w)  # row
        col.addLayout(form)  # add
        if any(f.choices in (("@sketch",), ("@source",)) for f in fields) and not (sketches or sources or extra):  # nothing to pick from
            col.addWidget(QLabel("Nothing to pick yet: draw a sketch first (Sketch tab), or add a feature to repeat."))  # hint
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # OK and Cancel
        buttons.accepted.connect(self.accept)  # OK
        buttons.rejected.connect(self.reject)  # Cancel
        self.buttons = buttons  # for the fx checks
        col.addWidget(buttons)  # add
        for key in self.fx:  # show the first evaluation of linked fields
            self._fx_update(key)  # evaluate

    # ---- fx: link a number to a variable or expression ---------------------------------------
    def _fx_row(self, f: Field, spin, expr: str | None) -> QWidget:  # [number | expression] [= value] [fx]
        row = QWidget()  # container
        lay = QHBoxLayout(row)  # side by side
        lay.setContentsMargins(0, 0, 0, 0)  # tight
        edit = QLineEdit()  # expression
        edit.setPlaceholderText("variable or expression, for example width / 2")  # hint
        edit.setObjectName(f"fxedit_{f.key}")  # for tests
        result = QLabel("")  # evaluated value or the error
        result.setObjectName(f"fxval_{f.key}")  # for tests
        button = QPushButton("fx")  # toggle
        button.setCheckable(True)  # on = linked
        button.setFixedWidth(34)  # small
        button.setObjectName(f"fxbtn_{f.key}")  # for tests
        button.setToolTip("Link this number to a variable or an expression (width, width / 2, 2 in + 5). The part then follows the variables.")  # help
        lay.addWidget(spin, 1)  # number
        lay.addWidget(edit, 1)  # expression
        lay.addWidget(result)  # value
        lay.addWidget(button)  # toggle
        self.fx[f.key] = {"button": button, "edit": edit, "result": result, "spin": spin, "field": f, "value": None}  # keep
        button.toggled.connect(lambda on, k=f.key: self._fx_toggle(k, on))  # follow
        edit.textChanged.connect(lambda _t, k=f.key: self._fx_update(k))  # live evaluation
        edit.setText(expr or "")  # starting expression
        button.setChecked(bool(expr))  # linked already?
        self._fx_toggle(f.key, bool(expr))  # show the right widgets
        return row  # widget

    def _fx_toggle(self, key: str, on: bool) -> None:  # switch between a typed number and an expression
        d = self.fx[key]  # parts
        if not on and d["value"] is not None:  # leaving fx: the typed number becomes the last evaluated value
            d["spin"].setValue(d["value"])  # keep it
        d["spin"].setVisible(not on)  # number
        d["edit"].setVisible(on)  # expression
        d["result"].setVisible(on)  # value
        if on and not d["edit"].text().strip():  # start from the typed number
            d["edit"].setText(f"{d['spin'].value():g}")  # as text
        self._fx_update(key)  # evaluate

    def set_expression(self, key: str, expr: str) -> None:  # link a field to an expression (what typing in the box does)
        d = self.fx[key]  # parts
        d["button"].setChecked(True)  # on
        d["edit"].setText(expr)  # expression

    def _fx_eval(self, key: str) -> tuple[float | None, str]:  # (value, error message) of a linked field
        d = self.fx[key]  # parts
        f = d["field"]  # field
        text = d["edit"].text().strip()  # expression
        if not text:  # nothing typed
            return None, "type a variable or expression"  # message
        try:  # evaluate
            quant = self.eqs.quantities(self.overrides)  # variables
            val, dim = eq.evaluate_q(text, {k: q[0] for k, q in quant.items()}, {k: q[1] for k, q in quant.items()}, self.eqs.table_map())  # number and unit
        except eq.EquationError as exc:  # explain
            return None, str(exc)  # message
        want = {"mm": eq.LENGTH, "deg": eq.ANGLE, "int": eq.NONE_DIM}[f.kind]  # what the field takes
        if dim not in (None, want) and not (dim == eq.NONE_DIM and f.kind != "int"):  # wrong kind of quantity
            return None, f"{f.label} needs a {eq.dim_name(want)} but this is a {eq.dim_name(dim)}"  # message
        if f.kind == "int" and abs(val - round(val)) > 1e-9:  # a count
            return None, f"{f.label} must be a whole number (got {val:g})"  # message
        if not f.low <= val <= f.high:  # outside the allowed range
            return None, f"{val:g} is outside the allowed range {f.low:g} to {f.high:g}"  # message
        return val, ""  # fine

    def _fx_update(self, key: str) -> None:  # show the evaluated value (or the error) and update OK
        d = self.fx[key]  # parts
        if d["button"].isChecked():  # linked
            val, err = self._fx_eval(key)  # evaluate
            d["value"] = val  # keep
            unit = " mm" if d["field"].kind == "mm" else "°" if d["field"].kind == "deg" else ""  # unit
            d["result"].setText(f"= {val:g}{unit}" if val is not None else "")  # shown value
            d["edit"].setToolTip(err)  # explain
            d["edit"].setStyleSheet("background:#FDECEA;" if err else "")  # red when wrong
            if err:  # keep it
                self.fx_errors[key] = err  # remember
            else:  # clear
                self.fx_errors.pop(key, None)  # fine
        else:  # a typed number
            d["value"] = None  # not linked
            self.fx_errors.pop(key, None)  # nothing to check
        if hasattr(self, "buttons"):  # built
            self.buttons.button(QDialogButtonBox.Ok).setEnabled(not self.fx_errors)  # cannot accept a broken expression

    def fx_links(self) -> dict[str, str]:  # {parameter: expression} of the linked fields
        return {k: d["edit"].text().strip() for k, d in self.fx.items() if d["button"].isChecked() and d["edit"].text().strip()}  # linked fields

    def values(self) -> dict:  # what the user entered (a linked field gives its evaluated value)
        out = {}  # result
        for key, w in self.widgets.items():  # each input
            d = self.fx.get(key)  # linked?
            if d is not None and d["value"] is not None:  # an expression that evaluates
                out[key] = int(round(d["value"])) if d["field"].kind == "int" else float(d["value"])  # its value
            else:  # typed
                out[key] = w.currentText() if isinstance(w, QComboBox) else w.value()  # text or number
        return out  # values
