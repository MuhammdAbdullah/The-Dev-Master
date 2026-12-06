"""Configurations tab of the Mechanical CAD workspace: named variants of the part (parameter overrides and suppress states), switch the active one and rebuild."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtCore import Qt  # flags
from PySide6.QtWidgets import (QDialog, QDialogButtonBox, QHBoxLayout, QInputDialog, QLabel, QListWidget, QListWidgetItem, QPushButton,  # widgets
                               QTableWidget, QTableWidgetItem, QVBoxLayout, QWidget)  # more widgets

from ..engines import configurations as cfg  # variants
from ..engines import features as ftr  # feature engine

FILE = "cad/configurations.json"  # where variants are saved (inside the project)


class ConfigDialog(QDialog):  # edit one variant: a row per number parameter and a row per feature's suppress state
    def __init__(self, features: list, config: cfg.Configuration, parent=None) -> None:  # features: base list
        super().__init__(parent)  # dialog
        self.setWindowTitle(f"Configuration: {config.name}")  # title
        self.features, self.config = features, config  # inputs
        self.rows: list[tuple[str, str]] = []  # (feature, parameter or "" for the suppress row)
        col = QVBoxLayout(self)  # stacked
        self.table = QTableWidget(0, 3)  # table
        self.table.setHorizontalHeaderLabels(["Feature / parameter", "Base value", "This configuration"])  # header
        for ft in features:  # each feature
            self._row(ft.name + "  (suppressed)", "suppressed" if ft.suppressed else "active", ft.name, "", config.suppressed.get(ft.name, ft.suppressed))  # suppress row
            for key, base in cfg.overridable(ft).items():  # each number
                self._row(f"   {key}", f"{base:g}", ft.name, key, config.params.get(ft.name, {}).get(key, base))  # value row
        self.table.resizeColumnsToContents()  # fit
        col.addWidget(self.table)  # table
        note = QLabel(cfg.LIMITS)  # limits
        note.setWordWrap(True)  # wrap
        note.setStyleSheet("color:#7E848C;")  # muted
        col.addWidget(note)  # note
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        buttons.accepted.connect(self.accept)  # ok
        buttons.rejected.connect(self.reject)  # cancel
        col.addWidget(buttons)  # buttons
        self.resize(520, 420)  # size

    def _row(self, label: str, base: str, feature: str, key: str, value) -> None:  # add one row
        r = self.table.rowCount()  # index
        self.table.insertRow(r)  # make it
        self.rows.append((feature, key))  # remember
        head = QTableWidgetItem(label)  # label
        head.setFlags(Qt.ItemIsEnabled)  # fixed
        self.table.setItem(r, 0, head)  # put
        b = QTableWidgetItem(base)  # base value
        b.setFlags(Qt.ItemIsEnabled)  # fixed
        self.table.setItem(r, 1, b)  # put
        if key:  # number
            self.table.setItem(r, 2, QTableWidgetItem(f"{value:g}"))  # editable
        else:  # suppress checkbox
            cell = QTableWidgetItem("")  # cell
            cell.setFlags(Qt.ItemIsEnabled | Qt.ItemIsUserCheckable)  # tick box
            cell.setCheckState(Qt.Checked if value else Qt.Unchecked)  # state
            self.table.setItem(r, 2, cell)  # put

    def result_config(self) -> cfg.Configuration:  # variant with only the differences from the base part
        out = cfg.Configuration(self.config.name)  # new
        by_name = {f.name: f for f in self.features}  # lookup
        for r, (fname, key) in enumerate(self.rows):  # each row
            ft = by_name[fname]  # feature
            cell = self.table.item(r, 2)  # value cell
            if key:  # number
                try:  # parse
                    v = float(cell.text())  # value
                except ValueError:  # ignore a bad entry
                    continue  # keep base
                if abs(v - float(ft.p[key])) > 1e-12:  # differs
                    out.params.setdefault(fname, {})[key] = v  # keep
            elif (cell.checkState() == Qt.Checked) != ft.suppressed:  # suppress differs
                out.suppressed[fname] = cell.checkState() == Qt.Checked  # keep
        return out  # variant


class ConfigurationsMixin:  # mixed into the CAD Workspace
    """Needs features, part_shape, _rebuild_part, _after_part_change, _refresh_tree and ctx."""  # class purpose

    def _init_configurations(self) -> None:  # load saved variants
        self.configset = cfg.load(self.ctx.project.path(FILE))  # variants and the active name
        self._fill_config_list()  # list

    def active_config(self) -> cfg.Configuration | None:  # the variant in use (None = base part)
        return self.configset.find(self.configset.active)  # variant

    def _save_configurations(self) -> None:  # write and refresh the list
        cfg.save(self.ctx.project.path(FILE), self.configset)  # file
        self.ctx.project.dirty = True  # unsaved change
        self._fill_config_list()  # list

    def add_configuration(self, name: str, params: dict | None = None, suppressed: dict | None = None) -> bool:  # new variant
        name = name.strip()  # tidy
        if not name or name in self.configset.names():  # empty or taken (also "Default")
            self.ctx.report("Error", f"CAD: Configurations: '{name}' is empty or already used", "cad")  # explain
            return False  # refused
        self.configset.configs.append(cfg.Configuration(name, params or {}, suppressed or {}))  # keep
        self._save_configurations()  # file
        return True  # done

    def update_configuration(self, name: str, new: cfg.Configuration) -> bool:  # replace a variant's overrides (rebuilds when it is active)
        old = self.configset.find(name)  # current
        if old is None:  # unknown
            return False  # refused
        old_state = (old.params, old.suppressed)  # for undo
        old.params, old.suppressed = new.params, new.suppressed  # change
        if self.configset.active == name and not self._rebuild_and_save(f"Configuration {name}"):  # does not build
            old.params, old.suppressed = old_state  # put back
            self._rebuild_part(quiet=True)  # restore the shape
            return False  # failed
        if self.configset.active != name:  # a variant that is not on screen may still be in the assembly or on the drawing
            if hasattr(self, "refresh_drawing_configuration"):  # drawing mixin present
                self.refresh_drawing_configuration()  # its STEP follows
            if self.assembly.components and self._refresh_assembly(quiet=True):  # components in this variant follow
                self._redraw()  # picture
        self._save_configurations()  # file
        return True  # done

    def delete_configuration(self, name: str) -> bool:  # remove a variant (the base part cannot be removed)
        c = self.configset.find(name)  # variant
        if c is None:  # base or unknown
            return False  # refused
        self.configset.configs.remove(c)  # gone
        self.forget_configuration_users(name)  # assemblies and drawings that used it
        if self.configset.active == name:  # it was active
            self.configset.active = cfg.BASE  # back to the base part
            self._rebuild_and_save("Configuration Default")  # rebuild
        self._save_configurations()  # file
        return True  # done

    def forget_configuration_users(self, name: str) -> None:  # components and the drawing that showed a deleted configuration go back to following the part
        if hasattr(self, "forget_assembly_configuration"):  # assembly mixin present
            self.forget_assembly_configuration(name)  # components
        if hasattr(self, "forget_drawing_configuration"):  # drawing mixin present
            self.forget_drawing_configuration(name)  # drawing

    def set_active_configuration(self, name: str) -> bool:  # switch variant and rebuild
        if name not in self.configset.names():  # unknown
            return False  # refused
        old = self.configset.active  # for undo
        self.configset.active = name  # switch
        if not self._rebuild_and_save(f"Configuration {name}"):  # variant does not build
            self.configset.active = old  # back
            self._rebuild_part(quiet=True)  # restore the shape
            return False  # failed
        self._save_configurations()  # file
        return True  # done

    def _rebuild_and_save(self, what: str) -> bool:  # rebuild from the active variant, then save files and redraw
        if not self.features:  # nothing to build
            return True  # fine
        if not self._rebuild_part():  # error already reported
            return False  # failed
        self._after_part_change(what)  # STEP, STL, numbers
        self._redraw()  # picture
        self._refresh_tree()  # suppressed rows
        return True  # done

    def configuration_volume(self, name: str) -> float:  # volume in mm^3 of one variant, built without changing the active shape
        c = self.configset.find(name)  # variant (None = base)
        return ftr.volume(ftr.build(self._effective_list(self.features, c)))  # exact volume (variables of that variant included)

    def _config_page(self) -> QWidget:  # left tab
        page = QWidget()  # page
        col = QVBoxLayout(page)  # stacked
        col.setContentsMargins(4, 4, 4, 4)  # tight
        self.config_list = QListWidget()  # variants
        self.config_list.itemDoubleClicked.connect(lambda item: self.set_active_configuration(item.data(Qt.UserRole)))  # double-click switches
        col.addWidget(self.config_list, 1)  # list
        row = QHBoxLayout()  # buttons
        for text, fn in (("New...", self._new_config_dialog), ("Edit...", self._edit_config_dialog), ("Activate", self._activate_selected), ("Delete", self._delete_selected)):  # actions
            b = QPushButton(text)  # button
            b.clicked.connect(lambda _c=False, f=fn: f())  # wire
            row.addWidget(b)  # add
        col.addLayout(row)  # row
        hint = QLabel("Double-click to switch. " + cfg.LIMITS)  # help
        hint.setWordWrap(True)  # wrap
        hint.setStyleSheet("color:#7E848C;")  # muted
        col.addWidget(hint)  # help
        self._fill_config_list()  # first fill
        return page  # page

    def _fill_config_list(self) -> None:  # show variants with the active one marked
        if not hasattr(self, "config_list") or not hasattr(self, "configset"):  # not built yet
            return  # nothing
        self.config_list.clear()  # empty
        for n in self.configset.names():  # each name
            item = QListWidgetItem(("● " if n == self.configset.active else "   ") + n)  # marker is a shape, not just a colour
            item.setData(Qt.UserRole, n)  # which
            self.config_list.addItem(item)  # add

    def _selected_config(self) -> str:  # name chosen in the list
        item = self.config_list.currentItem()  # row
        return item.data(Qt.UserRole) if item is not None else ""  # name

    def _new_config_dialog(self) -> None:  # ask a name, then edit it
        name, ok = QInputDialog.getText(self, "New configuration", "Name:")  # ask
        if ok and self.add_configuration(name):  # created
            self._edit_config(name.strip())  # set its overrides

    def _edit_config_dialog(self) -> None:  # edit the chosen variant
        self._edit_config(self._selected_config())  # edit

    def _edit_config(self, name: str) -> None:  # dialog for one variant
        c = self.configset.find(name)  # variant
        if c is None or not self.features:  # base part or nothing to override
            return  # nothing
        dlg = ConfigDialog(self.features, c, self)  # form
        if dlg.exec():  # accepted
            self.update_configuration(name, dlg.result_config())  # apply

    def _activate_selected(self) -> None:  # button
        name = self._selected_config()  # chosen
        if name:  # something chosen
            self.set_active_configuration(name)  # switch

    def _delete_selected(self) -> None:  # button
        self.delete_configuration(self._selected_config())  # remove
