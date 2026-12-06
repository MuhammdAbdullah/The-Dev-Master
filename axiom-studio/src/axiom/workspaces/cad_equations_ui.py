"""Equations dialog and design tables of the Mechanical CAD workspace: global variables, links from variables to feature numbers and sketch dimensions, and a CSV-like grid of variable values per configuration."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtCore import Qt  # flags
from PySide6.QtWidgets import (QComboBox, QDialog, QDialogButtonBox, QHBoxLayout, QLabel, QPlainTextEdit, QPushButton, QTableWidget,  # widgets
                               QTableWidgetItem, QTabWidget, QVBoxLayout, QWidget)  # more widgets

from ..engines import configurations as cfgs  # variants
from ..engines import design_tables as dt  # tables
from ..engines import equations as eq  # variables

FILE = eq.FILE  # cad/equations.json


class EquationsDialog(QDialog):  # three tabs: variables, links, design table
    def __init__(self, eqs: eq.EquationSet, features: list, configset: cfgs.ConfigSet, parent=None) -> None:  # edits copies
        super().__init__(parent)  # dialog
        self.setWindowTitle("Equations, global variables and design table")  # title
        self.features, self.configset = features, configset  # context
        col = QVBoxLayout(self)  # stacked
        self.tabs = QTabWidget()  # tabs
        col.addWidget(self.tabs)  # add
        # variables
        page = QWidget()  # tab
        v = QVBoxLayout(page)  # stacked
        self.vars = QTableWidget(0, 4)  # name, expression, value, comment
        self.vars.setHorizontalHeaderLabels(["Name", "Value or expression", "Evaluated (mm, deg, g or plain)", "Comment"])  # header
        for var in eqs.variables:  # existing
            self._var_row(var.name, var.expr, var.comment)  # row
        self.vars.itemChanged.connect(lambda _i: self._refresh_values())  # live evaluation
        v.addWidget(self.vars)  # table
        row = QHBoxLayout()  # buttons
        for text, fn in (("Add variable", lambda: self._var_row("", "0", "")), ("Remove selected", self._remove_var)):  # actions
            b = QPushButton(text)  # button
            b.clicked.connect(lambda _c=False, f=fn: f())  # wire
            row.addWidget(b)  # add
        row.addStretch(1)  # push left
        v.addLayout(row)  # buttons
        self.status = QLabel("")  # errors and results
        self.status.setWordWrap(True)  # wrap
        v.addWidget(self.status)  # status
        self.tabs.addTab(page, "Variables")  # tab
        # links
        page = QWidget()  # tab
        v = QVBoxLayout(page)  # stacked
        v.addWidget(QLabel("A link makes one number of a feature (or of its sketch) follow an expression. The stored feature keeps its own number; the part is built with the linked value."))  # help
        self.links = QTableWidget(0, 3)  # feature, parameter, expression
        self.links.setHorizontalHeaderLabels(["Feature", "Parameter", "Expression"])  # header
        for ln in eqs.links:  # existing
            self._link_row(ln.feature, ln.param, ln.expr)  # row
        v.addWidget(self.links)  # table
        row = QHBoxLayout()  # buttons
        for text, fn in (("Add link", lambda: self._link_row("", "", "")), ("Remove selected", self._remove_link)):  # actions
            b = QPushButton(text)  # button
            b.clicked.connect(lambda _c=False, f=fn: f())  # wire
            row.addWidget(b)  # add
        row.addStretch(1)  # push left
        v.addLayout(row)  # buttons
        self.tabs.addTab(page, "Links")  # tab
        # suppress when
        page = QWidget()  # tab
        v = QVBoxLayout(page)  # stacked
        v.addWidget(QLabel("A feature is suppressed while its condition is true (any non-zero value), for example width > 50 or use_hole == 0. Variables and configurations drive it."))  # help
        self.rules = QTableWidget(0, 2)  # feature, condition
        self.rules.setHorizontalHeaderLabels(["Feature", "Suppress when"])  # header
        for r in eqs.suppress_when:  # existing
            self._rule_row(r.feature, r.expr)  # row
        v.addWidget(self.rules)  # table
        row = QHBoxLayout()  # buttons
        for text, fn in (("Add rule", lambda: self._rule_row("", "")), ("Remove selected", self._remove_rule)):  # actions
            b = QPushButton(text)  # button
            b.clicked.connect(lambda _c=False, f=fn: f())  # wire
            row.addWidget(b)  # add
        row.addStretch(1)  # push left
        v.addLayout(row)  # buttons
        self.tabs.addTab(page, "Suppress when")  # tab
        # lookup tables
        page = QWidget()  # tab
        v = QVBoxLayout(page)  # stacked
        v.addWidget(QLabel("Lookup tables for table(name, x) in expressions: a [name] line, then one x,y pair per line with x increasing. Values between rows are interpolated; outside the range is an error."))  # help
        self.lookup = QPlainTextEdit()  # text
        self.lookup.setPlainText(dt.tables_to_text(eqs.tables))  # current tables
        self.lookup.textChanged.connect(lambda: self._refresh_values())  # live check
        v.addWidget(self.lookup)  # editor
        self.tabs.addTab(page, "Lookup tables")  # tab
        # design table
        page = QWidget()  # tab
        v = QVBoxLayout(page)  # stacked
        v.addWidget(QLabel("Design table: first column is the configuration name, the other columns are variables. Empty cells keep the variable's own value."))  # help
        self.table = QPlainTextEdit()  # CSV text
        self.table.setPlainText(dt.to_csv(configset, eqs))  # current grid
        self.table.textChanged.connect(self._check_table)  # live check
        v.addWidget(self.table)  # editor
        self.table_status = QLabel("")  # check result
        self.table_status.setWordWrap(True)  # wrap
        v.addWidget(self.table_status)  # status
        self.tabs.addTab(page, "Design table")  # tab
        note = QLabel(eq.LIMITS + " " + dt.LIMITS)  # limits
        note.setWordWrap(True)  # wrap
        note.setStyleSheet("color:#7E848C;")  # muted
        col.addWidget(note)  # note
        self.buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        self.buttons.accepted.connect(self.accept)  # ok
        self.buttons.rejected.connect(self.reject)  # cancel
        col.addWidget(self.buttons)  # add
        self.resize(720, 520)  # size
        self._refresh_values()  # first evaluation

    # ---- variables ---------------------------------------------------------------------
    def _var_row(self, name: str, expr: str, comment: str) -> None:  # add one row
        r = self.vars.rowCount()  # index
        self.vars.blockSignals(True)  # no live evaluation while filling
        self.vars.insertRow(r)  # make it
        self.vars.setItem(r, 0, QTableWidgetItem(name))  # name
        self.vars.setItem(r, 1, QTableWidgetItem(str(expr)))  # expression
        shown = QTableWidgetItem("")  # evaluated value
        shown.setFlags(Qt.ItemIsEnabled)  # read only
        self.vars.setItem(r, 2, shown)  # put
        self.vars.setItem(r, 3, QTableWidgetItem(comment))  # comment
        self.vars.blockSignals(False)  # signals back
        self._refresh_values()  # evaluate

    def _remove_var(self) -> None:  # delete the selected rows
        for r in sorted({i.row() for i in self.vars.selectedIndexes()}, reverse=True):  # bottom up
            self.vars.removeRow(r)  # remove
        self._refresh_values()  # evaluate

    def variable_set(self) -> eq.EquationSet:  # the variables as typed, with the links
        out = eq.EquationSet()  # result
        for r in range(self.vars.rowCount()):  # each row
            name = (self.vars.item(r, 0).text() if self.vars.item(r, 0) else "").strip()  # name
            if not name:  # empty row
                continue  # skip
            out.variables.append(eq.Variable(name, (self.vars.item(r, 1).text() if self.vars.item(r, 1) else "0").strip() or "0", self.vars.item(r, 3).text() if self.vars.item(r, 3) else ""))  # record
        for r in range(self.rules.rowCount()):  # each suppress rule
            f = self.rules.cellWidget(r, 0).currentText().strip() if self.rules.cellWidget(r, 0) is not None else ""  # feature
            ex = (self.rules.item(r, 1).text() if self.rules.item(r, 1) else "").strip()  # condition
            if f and ex:  # complete
                out.suppress_when.append(eq.SuppressRule(f, ex))  # record
        try:  # tables from the text box
            out.tables = dt.parse_tables_text(self.lookup.toPlainText()) if hasattr(self, "lookup") else []  # lookup tables
            self._lookup_err = ""  # fine
        except eq.EquationError as exc:  # a table is wrong: the check reports it
            self._lookup_err = str(exc)  # message
            out.tables = []  # none
        for r in range(self.links.rowCount()):  # each link
            f, p = self._combo_text(r, 0), self._combo_text(r, 1)  # feature and parameter
            ex = (self.links.item(r, 2).text() if self.links.item(r, 2) else "").strip()  # expression
            if f and p and ex:  # complete
                out.links.append(eq.Link(f, p, ex))  # record
        return out  # set

    def _refresh_values(self) -> None:  # show each variable's value, or the error
        if not hasattr(self, "status"):  # still building
            return  # nothing
        s = self.variable_set()  # as typed
        self.vars.blockSignals(True)  # do not loop
        try:  # evaluate
            if getattr(self, "_lookup_err", ""):  # the table text is wrong
                raise eq.EquationError(self._lookup_err)  # report it
            s.check()  # names, syntax, cycles
            vals, dims = s.values(), s.dims()  # values and units
            err = ""  # none
        except eq.EquationError as exc:  # explain
            vals, dims, err = {}, {}, str(exc)  # message
        for r in range(self.vars.rowCount()):  # each row
            name = (self.vars.item(r, 0).text() if self.vars.item(r, 0) else "").strip()  # name
            cell = self.vars.item(r, 2)  # value cell
            if cell is not None:  # exists
                cell.setText(f"{vals[name]:g} {eq.dim_unit(dims.get(name))}".strip() if name in vals else ("error" if err else ""))  # show with its unit
        self.vars.blockSignals(False)  # back
        self.status.setText(("Error: " + err) if err else f"{len(vals)} variable(s) evaluated.")  # message
        self.status.setStyleSheet("color:#B42318;" if err else "color:#1F7A3A;")  # red or green
        self.buttons.button(QDialogButtonBox.Ok).setEnabled(not err)  # cannot accept a broken set
        self._check_table()  # the table depends on the variables

    # ---- links -------------------------------------------------------------------------
    def _link_row(self, feature: str, param: str, expr: str) -> None:  # add one row
        r = self.links.rowCount()  # index
        self.links.insertRow(r)  # make it
        fbox = QComboBox()  # feature
        fbox.addItems([f.name for f in self.features])  # choices
        pbox = QComboBox()  # parameter
        pbox.setEditable(True)  # allows paths of other entities
        self.links.setCellWidget(r, 0, fbox)  # put
        self.links.setCellWidget(r, 1, pbox)  # put
        self.links.setItem(r, 2, QTableWidgetItem(expr))  # expression

        def fill() -> None:  # parameters of the chosen feature
            pbox.clear()  # empty
            ft = next((f for f in self.features if f.name == fbox.currentText()), None)  # feature
            if ft is not None:  # exists
                pbox.addItems(eq.link_targets(ft))  # choices
        fbox.currentIndexChanged.connect(fill)  # follow
        if feature:  # existing
            fbox.setCurrentText(feature)  # choose
        fill()  # first fill
        if param:  # existing
            pbox.setCurrentText(param)  # choose

    def _rule_row(self, feature: str, expr: str) -> None:  # add one suppress rule row
        r = self.rules.rowCount()  # index
        self.rules.insertRow(r)  # make it
        fbox = QComboBox()  # feature
        fbox.addItems([f.name for f in self.features])  # choices
        if feature:  # existing
            fbox.setCurrentText(feature)  # choose
        self.rules.setCellWidget(r, 0, fbox)  # put
        self.rules.setItem(r, 1, QTableWidgetItem(expr))  # condition

    def _remove_rule(self) -> None:  # delete selected rows
        for r in sorted({i.row() for i in self.rules.selectedIndexes()}, reverse=True):  # bottom up
            self.rules.removeRow(r)  # remove

    def _combo_text(self, r: int, c: int) -> str:  # text of a cell combo
        w = self.links.cellWidget(r, c)  # widget
        return w.currentText().strip() if w is not None else ""  # text

    def _remove_link(self) -> None:  # delete selected rows
        for r in sorted({i.row() for i in self.links.selectedIndexes()}, reverse=True):  # bottom up
            self.links.removeRow(r)  # remove

    # ---- design table ------------------------------------------------------------------
    def _check_table(self) -> None:  # validate the CSV against the variables as typed
        if not hasattr(self, "table_status"):  # still building
            return  # nothing
        text = self.table.toPlainText()  # grid
        if not text.strip():  # nothing
            self.table_status.setText("No design table.")  # message
            self.table_status.setStyleSheet("")  # plain
            return  # fine
        try:  # check
            cols, rows = dt.parse_table(text)  # read
            dt.validate(self.variable_set(), cols, rows)  # evaluate
            self.table_status.setText(f"{len(rows)} configuration(s) in the table, all evaluate.")  # ok
            self.table_status.setStyleSheet("color:#1F7A3A;")  # green
        except eq.EquationError as exc:  # explain
            self.table_status.setText("Error: " + str(exc))  # message
            self.table_status.setStyleSheet("color:#B42318;")  # red

    def table_text(self) -> str:  # the grid as edited
        return self.table.toPlainText()  # text


class EquationsMixin:  # mixed into the CAD Workspace
    """Needs features, configset, _rebuild_and_save, _rebuild_part, ctx."""  # class purpose

    def _init_equations(self) -> None:  # load saved variables
        self.equations = eq.load(self.ctx.project.path(FILE))  # variables and links

    def _save_equations(self) -> None:  # write the file
        eq.save(self.ctx.project.path(FILE), self.equations)  # file
        self.ctx.project.dirty = True  # unsaved change

    def variable_values(self) -> dict[str, float]:  # current value of every variable (with the active configuration's overrides)
        c = self.configset.find(self.configset.active)  # variant
        return self.equations.values(c.variables if c else None)  # values

    def set_equations(self, new: eq.EquationSet) -> bool:  # replace variables and links and rebuild; refused (and undone) when it does not build
        try:  # check first
            new.check()  # names, syntax, cycles
        except eq.EquationError as exc:  # explain
            self.ctx.report("Error", f"CAD: Equations: {exc}", "cad")  # Problems tab
            return False  # refused
        old = self.equations  # for undo
        self.equations = new  # try
        if self.features and not self._rebuild_and_save("Equations"):  # does not build
            self.equations = old  # put back
            self._rebuild_part(quiet=True)  # restore the shape
            return False  # failed
        self._save_equations()  # file
        return True  # done

    def set_variable(self, name: str, expr, comment: str | None = None) -> bool:  # add or change one variable
        new = self.equations.copy()  # copy
        cur = new.find(name)  # existing
        if cur is None:  # new variable
            new.variables.append(eq.Variable(name, str(expr), comment or ""))  # add
        else:  # change
            cur.expr = str(expr)  # expression
            if comment is not None:  # given
                cur.comment = comment  # note
        return self.set_equations(new)  # apply

    def delete_variable(self, name: str) -> bool:  # remove a variable (refused while something uses it)
        users = self.equations.dependents(name)  # who uses it
        if users:  # in use
            self.ctx.report("Error", f"CAD: Equations: '{name}' is used by {', '.join(users)}", "cad")  # explain
            return False  # refused
        new = self.equations.copy()  # copy
        new.variables = [v for v in new.variables if v.name != name]  # without it
        return self.set_equations(new)  # apply

    def add_link(self, feature: str, param: str, expr: str) -> bool:  # make a feature number follow an expression
        new = self.equations.copy()  # copy
        new.links = [ln for ln in new.links if (ln.feature, ln.param) != (feature, param)] + [eq.Link(feature, param, expr)]  # replace the same target
        return self.set_equations(new)  # apply

    def remove_link(self, feature: str, param: str) -> bool:  # make a number independent again
        new = self.equations.copy()  # copy
        new.links = [ln for ln in new.links if (ln.feature, ln.param) != (feature, param)]  # without it
        return self.set_equations(new)  # apply

    def evaluate_fx(self, expr: str, kind: str = "mm") -> tuple[float, str]:  # (value, error text) of an expression typed in an fx box, with the active configuration's variables; kind "mm" needs a length
        try:  # evaluate
            quant = self.equations.quantities(self._variable_overrides())  # variables
            val, dim = eq.evaluate_q(expr, {k: q[0] for k, q in quant.items()}, {k: q[1] for k, q in quant.items()}, self.equations.table_map())  # number and unit
        except eq.EquationError as exc:  # explain
            return 0.0, str(exc)  # message
        if dim not in (None, eq.NONE_DIM) and dim != (eq.LENGTH if kind == "mm" else eq.ANGLE):  # wrong kind of quantity
            return 0.0, f"expected a {'length' if kind == 'mm' else 'angle'} but this is a {eq.dim_name(dim)}"  # message
        return val, ""  # fine

    def link_sketch_dimension(self, ent, expr: str, which: str = "width") -> bool:  # make the picked entity's size follow an expression in every feature that uses the open sketch
        sketch = self.sketch_view.sketch  # open sketch
        if ent.kind in ("line", "circle", "arc"):  # a driving dimension
            kind = "length" if ent.kind == "line" else "diameter" if ent.kind == "circle" else "radius"  # which one
            idx = next((i for i, r in enumerate(sketch.relations) if r["kind"] == kind and r["ents"] == [ent.id]), None)  # its position
            if idx is None:  # not found
                return False  # nothing to link
            suffix = f"r{idx}"  # path inside the sketch
        else:  # a rectangle side
            suffix = f"e{ent.id}.{'c' if which == 'width' else 'd'}"  # entity number path
        users = [(f.name, key) for f in self.features for key in ("sketch", "sketch_b") if f.p.get(key + "_name") == sketch.name]  # features that use it
        if not users:  # nothing would follow
            self.ctx.report("Warning", f"Dimension fx: no feature uses sketch '{sketch.name}' yet, so the value was applied once and not linked. Extrude it first, then set the fx expression.", "cad")  # explain
            return False  # not linked
        new = self.equations.copy()  # copy
        mine = {(n, f"{key}.{suffix}") for n, key in users}  # targets
        new.links = [ln for ln in new.links if (ln.feature, ln.param) not in mine] + [eq.Link(n, p, expr) for n, p in sorted(mine)]  # replace
        return self.set_equations(new)  # apply (rebuilds)

    def _variable_overrides(self) -> dict | None:  # variable values of the active configuration (for dialogs that show evaluated expressions)
        c = self.configset.find(self.configset.active)  # variant
        return c.variables if c else None  # overrides

    def set_feature_links(self, feature: str, links: dict, managed: set) -> bool:  # links of one feature: those in `links` are set, other parameters in `managed` lose their link
        new = self.equations.copy()  # copy
        new.links = [ln for ln in new.links if not (ln.feature == feature and (ln.param in managed or ln.param in links))] + [eq.Link(feature, p, e) for p, e in links.items()]  # replace
        if [(ln.feature, ln.param, ln.expr) for ln in new.links] == [(ln.feature, ln.param, ln.expr) for ln in self.equations.links]:  # nothing changed
            return True  # fine
        return self.set_equations(new)  # apply (rebuilds)

    def add_suppress_rule(self, feature: str, expr: str) -> bool:  # suppress a feature while a condition on the variables is true
        new = self.equations.copy()  # copy
        new.suppress_when = [r for r in new.suppress_when if r.feature != feature] + [eq.SuppressRule(feature, expr)]  # one rule per feature
        return self.set_equations(new)  # apply

    def remove_suppress_rule(self, feature: str) -> bool:  # the feature is no longer suppressed by a condition
        new = self.equations.copy()  # copy
        new.suppress_when = [r for r in new.suppress_when if r.feature != feature]  # without it
        return self.set_equations(new)  # apply

    def import_design_table(self, text: str) -> bool:  # create or update configurations from CSV text; nothing changes when a row is wrong
        try:  # validate and apply on a copy
            before = [(c.name, dict(c.variables)) for c in self.configset.configs]  # for undo
            names = dt.apply_table(self.configset, self.equations, text)  # apply
        except eq.EquationError as exc:  # explain
            self.ctx.report("Error", f"CAD: Design table: {exc}", "cad")  # Problems tab
            return False  # refused
        self._save_configurations()  # file and list
        if self.configset.active in names and self.features and not self._rebuild_and_save("Design table"):  # the active variant does not build
            for c in self.configset.configs[:]:  # undo
                old = dict(before).get(c.name)  # earlier variables
                if old is None:  # new row
                    self.configset.configs.remove(c)  # remove
                else:  # restore
                    c.variables = old  # put back
            self._rebuild_part(quiet=True)  # restore the shape
            self._save_configurations()  # file
            return False  # failed
        return True  # done

    def equations_tool(self) -> bool:  # ribbon: Equations and design table dialog
        eqs = self.equations.copy()  # copy to edit
        dlg = EquationsDialog(eqs, self.features, self.configset, self)  # dialog
        if not dlg.exec():  # cancelled
            return False  # nothing changed
        ok = self.set_equations(dlg.variable_set())  # variables and links
        table = dlg.table_text()  # grid
        if ok and table.strip() and table != dt.to_csv(self.configset, self.equations):  # edited
            ok = self.import_design_table(table)  # configurations
        return ok  # result
