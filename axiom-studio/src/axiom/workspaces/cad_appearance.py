"""Appearances for the Mechanical CAD workspace: a colour per chassis, feature part and assembly component, chosen from material presets or any custom colour, saved with the project (cad/appearance.json). Colour only: no textures, reflections or decals."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # saved file
from pathlib import Path  # paths

from PySide6.QtCore import QSize, Qt  # sizes and flags
from PySide6.QtGui import QColor, QIcon, QPixmap  # swatches
from PySide6.QtWidgets import (QColorDialog, QComboBox, QDialog, QDialogButtonBox, QFormLayout, QLabel, QListWidget, QListWidgetItem,  # widgets
                               QPushButton, QVBoxLayout, QWidget)  # more widgets

PRESETS = {"Steel": "#8E98A4", "Aluminium": "#C4CAD2", "Brass": "#C8A24A", "Copper": "#B87333", "ABS black": "#2B2E33", "ABS white": "#EDEDED",  # metals and plastics
           "Red plastic": "#C9363E", "Blue plastic": "#2F6FDE", "Green board": "#1E7A46", "Amber (chassis)": "#F5A524", "Grey (default part)": "#9AA4B1"}  # more
LIMITS = "Colour only: no textures, shine, transparency or decals. Colours are for looking at; they do not change the material used for mass."  # honest limits
FILE = "cad/appearance.json"  # where it is saved (inside the project)


def valid(colour: str) -> bool:  # a #RRGGBB colour
    return isinstance(colour, str) and len(colour) == 7 and colour.startswith("#") and QColor.isValidColor(colour)  # strict


def swatch(colour: str, size: int = 16) -> QIcon:  # small colour square for lists
    pix = QPixmap(size, size)  # canvas
    pix.fill(QColor(colour))  # colour
    return QIcon(pix)  # icon


def load(path: Path) -> dict[str, str]:  # saved colours; a missing or damaged file means defaults
    try:  # read
        data = json.loads(Path(path).read_text(encoding="utf-8"))  # parse
    except (OSError, ValueError):  # none or broken
        return {}  # defaults
    return {k: v for k, v in data.items() if isinstance(k, str) and valid(v)} if isinstance(data, dict) else {}  # keep good entries


def save(path: Path, colours: dict[str, str]) -> None:  # write the file
    Path(path).parent.mkdir(parents=True, exist_ok=True)  # folder
    Path(path).write_text(json.dumps(colours, indent=2, sort_keys=True), encoding="utf-8")  # file


class AppearanceDialog(QDialog):  # pick what to colour and the colour
    def __init__(self, targets: dict[str, str], current: dict[str, str], parent=None, target: str = "") -> None:  # targets: label -> key
        super().__init__(parent)  # dialog
        self.setWindowTitle("Appearance")  # title
        self.targets, self.current = targets, current  # what can be coloured, and how now
        self.colour = "#9AA4B1"  # chosen colour
        form = QFormLayout(self)  # rows
        self.target = QComboBox()  # what
        self.target.addItems(list(targets))  # choices
        if target in targets:  # preselected
            self.target.setCurrentText(target)  # it
        self.preset = QComboBox()  # material presets
        self.preset.addItem("Custom colour")  # own colour
        for name, hexcol in PRESETS.items():  # each preset
            self.preset.addItem(swatch(hexcol), name)  # with swatch
        self.pick = QPushButton("Choose colour...")  # colour dialog
        self.preview = QLabel("      ")  # colour patch
        self.preview.setAutoFillBackground(True)  # show the colour
        self.pick.clicked.connect(self._choose)  # open picker
        self.preset.currentTextChanged.connect(self._preset_changed)  # preset picked
        self.target.currentTextChanged.connect(self._target_changed)  # show that item's colour
        form.addRow("Apply to", self.target)  # row
        form.addRow("Material preset", self.preset)  # row
        form.addRow(self.pick, self.preview)  # row
        note = QLabel(LIMITS)  # limits
        note.setWordWrap(True)  # wrap
        note.setStyleSheet("color:#7E848C;")  # muted
        form.addRow(note)  # row
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        buttons.accepted.connect(self.accept)  # ok
        buttons.rejected.connect(self.reject)  # cancel
        form.addRow(buttons)  # row
        self._target_changed(self.target.currentText())  # first colour

    def _set_colour(self, colour: str) -> None:  # remember and show
        self.colour = colour  # value
        self.preview.setStyleSheet(f"background:{colour};border:1px solid #6B7280;")  # patch

    def _target_changed(self, label: str) -> None:  # show the colour that item has now
        key = self.targets.get(label, "")  # key
        self._set_colour(self.current.get(key, "#9AA4B1"))  # its colour

    def _preset_changed(self, name: str) -> None:  # a preset chosen
        if name in PRESETS:  # not "Custom colour"
            self._set_colour(PRESETS[name])  # use it

    def _choose(self) -> None:  # colour picker
        picked = QColorDialog.getColor(QColor(self.colour), self, "Choose colour")  # dialog
        if picked.isValid():  # not cancelled
            self._set_colour(picked.name().upper())  # use it

    def values(self) -> tuple[str, str]:  # (key, colour)
        return self.targets[self.target.currentText()], self.colour  # result


class AppearanceMixin:  # appearances for the workspace
    """Needs the workspace's ctx, result, part_shape, assembly, _redraw and view."""  # class purpose

    def _init_appearance(self) -> None:  # load saved colours
        self.appearance: dict[str, str] = load(self.ctx.project.path(FILE))  # key -> colour

    def colour_of(self, key: str, default: str) -> str:  # colour for a chassis, part or component
        return self.appearance.get(key, default)  # saved or default

    def appearance_targets(self) -> dict[str, str]:  # label -> key for everything that can be coloured now
        out: dict[str, str] = {}  # result
        if self.result is not None:  # chassis built
            out["Chassis"] = "chassis"  # it
        if self.part_shape is not None:  # feature part
            out["Part"] = "part"  # it
        for c in self.assembly.components:  # components
            out[f"Component: {c.name}"] = c.name  # each
        return out  # targets

    def appearance_tool(self, target: str = "") -> bool:  # view toolbar and ribbon: Appearance
        targets = self.appearance_targets()  # what exists
        if not targets:  # nothing to colour
            self.ctx.report("Warning", "CAD: Appearance: nothing to colour yet. Build the chassis, add a feature or insert a component first.", "cad")  # explain
            return False  # refused
        dlg = AppearanceDialog(targets, {k: self.colour_of(k, "#9AA4B1") for k in targets.values()}, self, target)  # form
        if not dlg.exec():  # cancelled
            return False  # nothing
        key, colour = dlg.values()  # chosen
        return self.set_appearance(key, colour)  # apply

    def set_appearance(self, key: str, colour: str) -> bool:  # colour one thing, save, redraw
        if not valid(colour):  # not #RRGGBB
            self.ctx.report("Error", f"CAD: Appearance: '{colour}' is not a colour like #RRGGBB", "cad")  # explain
            return False  # refused
        self.appearance[key] = colour.upper()  # keep
        save(self.ctx.project.path(FILE), self.appearance)  # file
        self.ctx.project.dirty = True  # unsaved change
        self._redraw()  # picture
        self._refresh_appearance_list()  # display manager
        return True  # done

    def reset_appearance(self, key: str) -> None:  # back to the default colour
        if self.appearance.pop(key, None) is not None:  # was set
            save(self.ctx.project.path(FILE), self.appearance)  # file
            self._redraw()  # picture
            self._refresh_appearance_list()  # list

    def _display_page(self) -> QWidget:  # left tab: every coloured thing with its colour
        page = QWidget()  # page
        col = QVBoxLayout(page)  # stacked
        col.setContentsMargins(4, 4, 4, 4)  # tight
        self.appearance_list = QListWidget()  # rows
        self.appearance_list.setIconSize(QSize(16, 16))  # swatches
        self.appearance_list.itemDoubleClicked.connect(lambda item: self.appearance_tool(item.text().split("  ")[0]))  # double-click edits
        col.addWidget(self.appearance_list, 1)  # list
        reset = QPushButton("Reset selected to default")  # undo a colour
        reset.clicked.connect(self._reset_selected_appearance)  # wire
        col.addWidget(reset)  # button
        hint = QLabel("Double-click a row to change its colour. " + LIMITS)  # help
        hint.setWordWrap(True)  # wrap
        hint.setStyleSheet("color:#7E848C;")  # muted
        col.addWidget(hint)  # help
        return page  # page

    def _refresh_appearance_list(self) -> None:  # redraw the display manager list
        if not hasattr(self, "appearance_list"):  # not built yet
            return  # nothing
        self.appearance_list.clear()  # empty
        for label, key in self.appearance_targets().items():  # everything colourable
            item = QListWidgetItem(swatch(self.colour_of(key, "#9AA4B1")), f"{label}  {self.colour_of(key, 'default')}")  # row
            item.setData(Qt.UserRole, key)  # which
            self.appearance_list.addItem(item)  # add

    def _reset_selected_appearance(self) -> None:  # button
        item = self.appearance_list.currentItem()  # chosen row
        if item is not None:  # something chosen
            self.reset_appearance(item.data(Qt.UserRole))  # default again
