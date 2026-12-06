"""Rebuild errors list of the Mechanical CAD workspace: after every rebuild, each failing feature is listed with its reason; click an entry to select that feature in the tree (double-click to edit it). Features that do not use a failing one still build, so every independent failure is listed; features that refer to a failed one (as pattern source, by a picked face or edge name, or as a sketch plane) are listed as not built."""  # module purpose

from __future__ import annotations  # modern hints

from PySide6.QtCore import Qt  # flags
from PySide6.QtGui import QColor  # row colours
from PySide6.QtWidgets import QLabel, QListWidget, QListWidgetItem, QVBoxLayout, QWidget  # widgets

NO_FEATURE = -1  # entries that are not a feature (the equations)


class RebuildErrorsMixin:  # mixed into the CAD Workspace
    """Needs features, tree, left_stack, edit_feature, ctx. `build_errors` is a list of (feature index, feature name, reason); `build_not_built` the names of features skipped because they use a failed one, `build_skipped` maps each to that failed feature."""  # class purpose

    def _init_rebuild_errors(self) -> None:  # empty state
        self.build_errors: list[tuple[int, str, str]] = []  # failures of the last rebuild
        self.build_not_built: list[str] = []  # features that were not tried because they use a failed feature
        self.build_skipped: dict[str, str] = {}  # skipped feature -> the failed feature it uses
        self.part_names = None  # persistent names of the part shape (set by the rebuild)

    def _rebuild_errors_widget(self) -> QWidget:  # list under the feature tree
        box = QWidget()  # container
        col = QVBoxLayout(box)  # stacked
        col.setContentsMargins(0, 0, 0, 0)  # tight
        self.rebuild_errors_title = QLabel("")  # header with the count
        self.rebuild_errors_title.setStyleSheet("color:#B42318;font-weight:600;")  # red text (the word Error is also in the header)
        col.addWidget(self.rebuild_errors_title)  # header
        self.rebuild_errors_list = QListWidget()  # entries
        self.rebuild_errors_list.setMaximumHeight(130)  # stays small
        self.rebuild_errors_list.setWordWrap(True)  # long reasons
        self.rebuild_errors_list.itemClicked.connect(lambda item: self.go_to_feature(item.data(Qt.UserRole)))  # go to feature
        self.rebuild_errors_list.itemDoubleClicked.connect(lambda item: self._edit_error_target(item.data(Qt.UserRole)))  # edit it
        col.addWidget(self.rebuild_errors_list)  # list
        box.setVisible(False)  # only when there is something to show
        self.rebuild_errors_box = box  # remember
        return box  # widget

    def record_build(self, report) -> None:  # remember the outcome of a rebuild (a BuildReport, or None to clear) and refresh the list and tree
        self.build_errors = list(report.errors) if report is not None else []  # failures
        self.build_not_built = list(report.not_built) if report is not None else []  # not tried
        self.build_skipped = {n: because for _i, n, because in getattr(report, "skipped", [])} if report is not None else {}  # why
        self.part_names = report.names if report is not None else None  # for picking
        self._fill_rebuild_errors()  # list

    def record_build_error(self, name: str, reason: str, index: int = NO_FEATURE) -> None:  # an error that came from outside the feature build (equations)
        self.build_errors = [(index, name, reason)]  # only this one
        self.build_not_built = []  # unknown
        self.build_skipped = {}  # unknown
        self.part_names = None  # no names
        self._fill_rebuild_errors()  # list

    def _fill_rebuild_errors(self) -> None:  # show the entries
        if not hasattr(self, "rebuild_errors_list"):  # page not built yet
            return  # nothing
        lst = self.rebuild_errors_list  # list
        lst.clear()  # empty
        for idx, name, reason in self.build_errors:  # each failing feature
            item = QListWidgetItem(f"Error in {name or 'part'}: {reason}")  # text
            item.setData(Qt.UserRole, idx)  # which feature
            item.setForeground(QColor("#B42318"))  # red
            item.setToolTip("Click to select this feature in the tree. Double-click to edit it.")  # help
            lst.addItem(item)  # add
        for name in self.build_not_built:  # features after the failure
            item = QListWidgetItem(f"Not built: {name} (uses {self.build_skipped.get(name, 'a failed feature')}, which failed)")  # text
            item.setForeground(QColor("#7E848C"))  # grey
            item.setFlags(Qt.ItemIsEnabled)  # not clickable
            lst.addItem(item)  # add
        self.rebuild_errors_title.setText(f"Rebuild errors ({len(self.build_errors)}): independent features still build" if self.build_errors else "")  # header
        self.rebuild_errors_box.setVisible(bool(self.build_errors))  # show or hide
        if getattr(self, "_tree_ready", False):  # tree marks follow
            self._refresh_tree()  # redraw rows

    def _mark_build_state(self, item, index: int) -> None:  # tree row of a feature: red when it failed, grey when it was not built
        failed = {i for i, _n, _r in self.build_errors}  # failing numbers
        name = self.features[index].name  # its name
        if index in failed:  # failed
            item.setForeground(0, QColor("#B42318"))  # red
            item.setText(0, item.text(0) + " [error]")  # say so (not colour alone)
        elif name in self.build_not_built:  # after the failure
            item.setForeground(0, QColor("#8A9099"))  # grey
            item.setText(0, item.text(0) + " [not built]")  # say so

    def go_to_feature(self, index: int):  # select the feature's row in the tree and show the tree page; returns the row (None for non-feature entries)
        if index is None or index < 0:  # the equations
            return None  # no row
        self.left_stack.setCurrentIndex(0)  # tree page
        for i in range(self.tree.topLevelItemCount()):  # search every row
            found = self._find_feature_row(self.tree.topLevelItem(i), index)  # recurse
            if found is not None:  # found
                self.tree.setCurrentItem(found)  # select
                self.tree.scrollToItem(found)  # make visible
                return found  # done
        return None  # not in the tree

    def _find_feature_row(self, item, index: int):  # row carrying a feature number
        if item.data(0, Qt.UserRole) == index and isinstance(item.data(0, Qt.UserRole), int):  # match
            return item  # found
        for k in range(item.childCount()):  # children
            hit = self._find_feature_row(item.child(k), index)  # look
            if hit is not None:  # found
                return hit  # done
        return None  # none

    def _edit_error_target(self, index) -> None:  # double-click on an entry
        if index is None or index < 0:  # equations
            self.equations_tool()  # open the dialog
        else:  # a feature
            self.go_to_feature(index)  # show it
            self.edit_feature(index)  # edit it

    def show_rebuild_errors(self) -> bool:  # ribbon: Evaluate > Rebuild errors
        self.left_stack.setCurrentIndex(0)  # tree page holds the list
        if not self.build_errors:  # clean
            self.ctx.log("Rebuild errors: none. Every feature built.")  # console
            return True  # fine
        for idx, name, reason in self.build_errors:  # tell the Problems tab too
            self.ctx.report("Error", f"CAD: {name or 'part'}: {reason}", "cad")  # Problems tab
        return False  # there are errors
