"""Small parameter form shared by the Weldments, Mold tools and Direct editing tabs of the Mechanical CAD workspace. One field table describes a dialog, so the dialog and the tests read the same source."""  # module purpose

from __future__ import annotations  # allow modern type hints

from PySide6.QtWidgets import QCheckBox, QComboBox, QDialog, QDialogButtonBox, QDoubleSpinBox, QFormLayout, QLabel, QLineEdit, QVBoxLayout  # widgets

# a field is (key, label, kind, default, choices); kinds: mm, deg, float, percent, choice, text, bool
Field = tuple[str, str, str, object, tuple]


class FormDialog(QDialog):  # a titled form with OK and Cancel
    def __init__(self, title: str, fields: list[Field], note: str = "", parent=None):  # build the form
        super().__init__(parent)  # base
        self.setWindowTitle(title)  # heading
        col = QVBoxLayout(self)  # stacked
        form = QFormLayout()  # rows
        self.widgets: dict = {}  # input per field
        for key, label, kind, default, choices in fields:  # each field
            if kind == "choice":  # drop-down
                w = QComboBox()  # picker
                w.addItems([str(c) for c in choices])  # items
                if str(default) in [w.itemText(i) for i in range(w.count())]:  # preset
                    w.setCurrentText(str(default))  # select
            elif kind == "text":  # free text
                w = QLineEdit(str(default))  # entry
            elif kind == "bool":  # tick box
                w = QCheckBox()  # box
                w.setChecked(bool(default))  # start
            else:  # number
                w = QDoubleSpinBox()  # number
                w.setDecimals(4 if kind == "percent" else 3)  # precision
                w.setRange(-100000.0, 100000.0)  # limits
                w.setSuffix({"mm": " mm", "deg": "°", "percent": " %"}.get(kind, ""))  # unit
                w.setValue(float(default))  # start
            self.widgets[key] = w  # keep
            form.addRow(label, w)  # row
        col.addLayout(form)  # add
        if note:  # honest limits
            lab = QLabel(note)  # text
            lab.setWordWrap(True)  # wrap
            col.addWidget(lab)  # add
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # OK and Cancel
        buttons.accepted.connect(self.accept)  # OK
        buttons.rejected.connect(self.reject)  # Cancel
        col.addWidget(buttons)  # add

    def values(self) -> dict:  # what the user entered
        out = {}  # result
        for k, w in self.widgets.items():  # each field
            out[k] = w.currentText() if isinstance(w, QComboBox) else w.text() if isinstance(w, QLineEdit) else w.isChecked() if isinstance(w, QCheckBox) else w.value()  # value
        return out  # key -> value


def ask(title: str, fields: list[Field], note: str = "", parent=None) -> dict | None:  # show the form; None = cancelled
    dlg = FormDialog(title, fields, note, parent)  # form
    return dlg.values() if dlg.exec() == QDialog.Accepted else None  # values


PULL_CHOICES = ("+Z (up)", "-Z (down)", "+X", "-X", "+Y", "-Y")  # pull directions of the dialogs
PULL_VECTORS = {"+Z (up)": (0.0, 0.0, 1.0), "-Z (down)": (0.0, 0.0, -1.0), "+X": (1.0, 0.0, 0.0), "-X": (-1.0, 0.0, 0.0), "+Y": (0.0, 1.0, 0.0), "-Y": (0.0, -1.0, 0.0)}  # name -> vector


class FormMixin:  # gives a workspace one overridable place that shows forms (tests replace _ask_form)
    def _ask_form(self, title: str, fields: list[Field], note: str = "") -> dict | None:  # values or None when cancelled
        return ask(title, fields, note, self)  # dialog
