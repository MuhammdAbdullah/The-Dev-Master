"""Custom properties for the Mechanical CAD workspace: name/value pairs (Part number, Vendor, Description, Cost, ...) for the part, the chassis and each assembly component, saved with the project in cad/properties.json."""  # module purpose

from __future__ import annotations  # modern hints

import json  # saved file
from pathlib import Path  # paths

from PySide6.QtCore import Qt  # flags
from PySide6.QtWidgets import (QComboBox, QHBoxLayout, QInputDialog, QLabel, QPushButton, QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)  # widgets

FILE = "cad/properties.json"  # where it is saved (inside the project)
DEFAULT_NAMES = ("Part number", "Vendor", "Description", "Cost")  # offered for every target
LIMITS = "Text and numbers only. Cost is a plain number you type (no currency or price lookup). Properties show in the Documents BOM and as the part number on the CAD part drawing."  # honest limits


def load(path: Path) -> dict[str, dict[str, str]]:  # target -> {name: value}; a missing or damaged file means none
    try:  # read
        data = json.loads(path.read_text(encoding="utf-8"))  # parse
    except (OSError, ValueError):  # missing or broken
        return {}  # empty
    if not isinstance(data, dict):  # wrong shape
        return {}  # empty
    return {str(t): {str(k): str(v) for k, v in props.items()} for t, props in data.items() if isinstance(props, dict)}  # strings only


def save(path: Path, props: dict[str, dict[str, str]]) -> None:  # write the file (empty targets are dropped)
    path.parent.mkdir(parents=True, exist_ok=True)  # cad folder
    path.write_text(json.dumps({t: p for t, p in props.items() if p}, indent=2), encoding="utf-8")  # pretty


def bom_lines(props: dict[str, dict[str, str]], first_item: int, labels: dict[str, str] | None = None):  # BOM lines for every target that has a part number or description
    from ..engines.manufacturing import BomLine  # BOM record
    out = []  # result
    for target, p in props.items():  # each target
        number, desc = p.get("Part number", ""), p.get("Description", "")  # the BOM fields
        if not (number or desc):  # nothing to list
            continue  # skip
        name = {"part": "CAD part", "chassis": "Chassis", **(labels or {})}.get(target, target)  # readable name
        extra = f"; cost {p['Cost']}" if p.get("Cost") else ""  # cost as plain text
        out.append(BomLine(first_item + len(out), [name], 1, (desc or name) + extra, name, number, p.get("Vendor", ""), "Mechanical"))  # one part each
    return out  # lines


class PropertiesMixin:  # mixed into the CAD Workspace
    """Needs ctx and appearance_targets() (label -> key) from the appearance mixin."""  # class purpose

    def _init_properties(self) -> None:  # load saved properties
        self.cad_properties: dict[str, dict[str, str]] = load(self.ctx.project.path(FILE))  # target -> name -> value

    def property_targets(self) -> dict[str, str]:  # label -> key; the part is always offered
        out = {"Part": "part"}  # the feature part
        out.update(self.appearance_targets())  # chassis and components
        return out  # targets

    def get_properties(self, key: str) -> dict[str, str]:  # copy of one target's properties
        return dict(self.cad_properties.get(key, {}))  # copy

    def set_property(self, key: str, name: str, value: str) -> bool:  # add or change one property and save
        name = name.strip()  # tidy
        if not name:  # needs a name
            self.ctx.report("Error", "CAD: Properties: a property needs a name", "cad")  # explain
            return False  # refused
        self.cad_properties.setdefault(key, {})[name] = str(value)  # keep
        self._save_properties()  # file
        return True  # done

    def remove_property(self, key: str, name: str) -> bool:  # delete one property
        if name not in self.cad_properties.get(key, {}):  # not there
            return False  # nothing
        del self.cad_properties[key][name]  # remove
        self._save_properties()  # file
        return True  # done

    def _save_properties(self) -> None:  # write and refresh
        save(self.ctx.project.path(FILE), self.cad_properties)  # file
        self.ctx.project.dirty = True  # unsaved change
        self._fill_properties_table()  # pane

    def _properties_pane(self) -> QWidget:  # right task pane: choose a target, edit its table
        page = QWidget()  # page
        col = QVBoxLayout(page)  # stacked
        col.setContentsMargins(6, 6, 6, 6)  # margin
        col.addWidget(QLabel("Custom properties"))  # heading
        self.prop_target = QComboBox()  # what the properties belong to
        self.prop_target.currentTextChanged.connect(lambda _t: self._fill_properties_table())  # show its table
        col.addWidget(self.prop_target)  # picker
        self.prop_table = QTableWidget(0, 2)  # name | value
        self.prop_table.setHorizontalHeaderLabels(["Property", "Value"])  # header
        self.prop_table.horizontalHeader().setStretchLastSection(True)  # fill
        self.prop_table.cellChanged.connect(self._property_cell_edited)  # edits are saved
        col.addWidget(self.prop_table, 1)  # table
        row = QHBoxLayout()  # buttons
        add = QPushButton("Add property...")  # new row
        add.clicked.connect(self._add_property_dialog)  # ask a name
        rem = QPushButton("Remove selected")  # delete row
        rem.clicked.connect(self._remove_selected_property)  # remove
        row.addWidget(add)  # add
        row.addWidget(rem)  # add
        col.addLayout(row)  # buttons
        note = QLabel(LIMITS)  # limits
        note.setWordWrap(True)  # wrap
        note.setStyleSheet("color:#7E848C;font-size:11px;")  # muted
        col.addWidget(note)  # note
        self._fill_properties_table()  # first fill
        return page  # page

    def current_property_key(self) -> str:  # key of the target chosen in the pane
        return self.property_targets().get(self.prop_target.currentText(), "part")  # default part

    def _fill_properties_table(self) -> None:  # show the chosen target's properties (the standard names always appear)
        if not hasattr(self, "prop_table") or not hasattr(self, "part_shape"):  # pane or workspace not built yet
            return  # nothing
        targets = self.property_targets()  # now
        cur = self.prop_target.currentText()  # keep selection
        self.prop_target.blockSignals(True)  # no loop
        self.prop_target.clear()  # rebuild
        self.prop_target.addItems(list(targets))  # choices
        self.prop_target.setCurrentText(cur if cur in targets else "Part")  # restore
        self.prop_target.blockSignals(False)  # back on
        key = targets.get(self.prop_target.currentText(), "part")  # key
        props = self.get_properties(key)  # saved
        names = list(DEFAULT_NAMES) + [n for n in props if n not in DEFAULT_NAMES]  # standard first
        self.prop_table.blockSignals(True)  # filling is not an edit
        self.prop_table.setRowCount(len(names))  # rows
        for r, n in enumerate(names):  # each row
            head = QTableWidgetItem(n)  # name (not editable)
            head.setFlags(head.flags() & ~Qt.ItemIsEditable)  # fixed
            self.prop_table.setItem(r, 0, head)  # name
            self.prop_table.setItem(r, 1, QTableWidgetItem(props.get(n, "")))  # value
        self.prop_table.blockSignals(False)  # back on

    def _property_cell_edited(self, row: int, col: int) -> None:  # a value changed
        if col != 1:  # only values
            return  # ignore
        name = self.prop_table.item(row, 0).text()  # property
        value = self.prop_table.item(row, 1).text()  # new value
        key = self.current_property_key()  # target
        if value or name in self.cad_properties.get(key, {}):  # skip saving empty defaults
            self.cad_properties.setdefault(key, {})[name] = value  # keep
            save(self.ctx.project.path(FILE), self.cad_properties)  # file
            self.ctx.project.dirty = True  # unsaved change

    def _add_property_dialog(self) -> None:  # ask for a new name
        name, ok = QInputDialog.getText(self, "Add property", "Property name:")  # ask
        if ok and name.strip():  # accepted
            self.set_property(self.current_property_key(), name, "")  # add empty

    def _remove_selected_property(self) -> None:  # delete the chosen row
        r = self.prop_table.currentRow()  # row
        if r >= 0:  # something chosen
            self.remove_property(self.current_property_key(), self.prop_table.item(r, 0).text())  # remove
            self._fill_properties_table()  # refresh (standard names stay, empty)
