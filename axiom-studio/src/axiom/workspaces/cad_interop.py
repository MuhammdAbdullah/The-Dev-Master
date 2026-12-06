"""Files and imported geometry in the Mechanical CAD workspace (ribbon tab 'Files'): import STEP, IGES, BREP, STL, OBJ and 3MF as real bodies or sub-assemblies, export with a units option, DXF in and out, feature recognition on imported solids with hole editing, check and heal, and the Design library. Engines: engines/interop.py, interop_recognize.py, design_library.py."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # reference mesh list
import re  # safe names
import shutil  # copy library files
from pathlib import Path  # files

from PySide6.QtCore import QMimeData, QSize, Qt  # flags
from PySide6.QtGui import QIcon, QPixmap  # thumbnails
from PySide6.QtWidgets import (QAbstractItemView, QComboBox, QDialog, QDoubleSpinBox, QDialogButtonBox, QFileDialog, QFormLayout, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QListWidget,  # widgets
                               QListWidgetItem, QPushButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout)

from ..engines import assembly as asm  # components
from ..engines import cad  # STL reading and writing
from ..engines import design_library as lib  # personal library
from ..engines import features as ftr  # history
from ..engines import fasteners as fst  # library fasteners
from ..engines import interop as io  # file formats
from ..engines import interop_recognize as rec  # recognition and editing
from ..engines import picking as pk  # picks
from ..engines.sketch import Sketch  # DXF sketches

LIB_MIME = "application/x-axiom-library-entry"  # drag payload: entry id
FILE_FILTER = "3D files (*.step *.stp *.iges *.igs *.brep *.stl *.obj *.3mf);;All files (*)"  # open dialog
EXPORT_FILTER = "STEP (*.step);;IGES (*.iges);;BREP (*.brep);;STL (*.stl);;OBJ (*.obj);;3MF (*.3mf)"  # save dialog
REFS_FILE = "cad/imports/refs.json"  # reference meshes and import groups


class ExportDialog(QDialog):  # asks for the file and the unit
    def __init__(self, parent=None, path: str = "") -> None:  # build the form
        super().__init__(parent)  # base
        self.setWindowTitle("Export file")  # heading
        col = QVBoxLayout(self)  # stacked
        form = QFormLayout()  # rows
        self.path = QLineEdit(path)  # file name
        browse = QPushButton("Browse...")  # chooser
        browse.clicked.connect(self._browse)  # open chooser
        row = QHBoxLayout()  # field plus button
        row.addWidget(self.path)  # field
        row.addWidget(browse)  # button
        self.units = QComboBox()  # length unit
        self.units.addItems(list(io.UNIT_MM))  # units
        form.addRow("File (.step .iges .brep .stl .obj .3mf)", row)  # row
        form.addRow("Length unit in the file", self.units)  # row
        col.addLayout(form)  # add
        note = QLabel("BREP files carry no unit (millimetres). STEP, 3MF and IGES declare the unit; STL and OBJ only scale the numbers.")  # honesty
        note.setWordWrap(True)  # wrap
        col.addWidget(note)  # add
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        buttons.accepted.connect(self.accept)  # OK
        buttons.rejected.connect(self.reject)  # Cancel
        col.addWidget(buttons)  # add

    def _browse(self) -> None:  # file chooser
        name, _ = QFileDialog.getSaveFileName(self, "Export file", self.path.text(), EXPORT_FILTER)  # ask
        if name:  # chosen
            self.path.setText(name)  # keep

    def values(self) -> dict:  # what was entered
        return {"path": self.path.text().strip(), "units": self.units.currentText()}  # result


class RecognizeDialog(QDialog):  # list of recognised features with edit buttons
    def __init__(self, ws, parent=None) -> None:  # build the panel
        super().__init__(parent)  # base
        self.ws = ws  # workspace
        self.setWindowTitle("Recognised features")  # heading
        self.resize(560, 420)  # size
        col = QVBoxLayout(self)  # stacked
        self.summary = QLabel("")  # counts
        self.summary.setWordWrap(True)  # wrap
        col.addWidget(self.summary)  # add
        self.tree = QTreeWidget()  # features
        self.tree.setHeaderLabels(["Feature", "Edit"])  # columns
        self.tree.setColumnWidth(0, 400)  # width
        self.tree.itemSelectionChanged.connect(self._select)  # highlight
        col.addWidget(self.tree)  # add
        row = QHBoxLayout()  # buttons
        for text, fn in (("Resize...", self._resize), ("Move...", self._move), ("Delete", self._delete), ("Refresh", self.fill)):  # actions
            b = QPushButton(text)  # button
            b.clicked.connect(fn)  # connect
            row.addWidget(b)  # add
        col.addLayout(row)  # add
        note = QLabel(rec.LIMITS)  # honest limits
        note.setWordWrap(True)  # wrap
        col.addWidget(note)  # add
        self.fill()  # first fill

    def fill(self) -> None:  # list the features of the current part
        self.tree.clear()  # empty
        found = self.ws.recognize_features()  # recognise
        s = rec.summarize(found)  # counts
        self.summary.setText(f"{s['holes']} hole(s) {s['holes_by_diameter']}, fillets by radius {s['fillets_by_radius']}, {s['bosses']} boss(es), {s['pockets']} pocket(s), {s['planar_faces']} flat face(s).")  # text
        order = ["hole", "pocket", "boss", "fillet", "round_wall", "planar_face"]  # display order
        titles = {"hole": "Holes", "pocket": "Pockets", "boss": "Bosses", "fillet": "Fillets", "round_wall": "Round walls", "planar_face": "Flat faces"}  # headings
        for kind in order:  # each group
            items = [(i, f) for i, f in enumerate(found) if f.kind == kind]  # members
            if not items:  # none
                continue  # next
            top = QTreeWidgetItem(self.tree, [f"{titles[kind]} ({len(items)})", ""])  # heading
            for i, f in items:  # each
                row = QTreeWidgetItem(top, [f.label, ({"hole": "resize, move, delete", "fillet": "resize, delete", "boss": "resize, move, delete", "pocket": "resize, move, delete"}.get(f.kind, "") if f.editable else "")])  # row
                row.setData(0, Qt.UserRole, i)  # which
            top.setExpanded(kind != "planar_face")  # flat faces collapsed

    def _current(self) -> int | None:  # selected feature number
        it = self.tree.currentItem()  # row
        return it.data(0, Qt.UserRole) if it is not None else None  # number or None

    def _select(self) -> None:  # show the faces in the 3D view
        i = self._current()  # number
        if i is not None:  # a feature
            self.ws.select_recognized(i)  # highlight

    def _resize(self) -> None:  # ask the new size of a hole, fillet, boss or pocket
        i = self._current()  # which
        if i is None:  # nothing selected
            return  # stop
        f = self.ws.recognized[i]  # feature
        if f.kind == "hole":  # diameter
            d, ok = QInputDialog.getDouble(self, "Resize hole", "New diameter (mm)", f.params["d"], 0.01, 1000.0, 3)  # ask
            if ok and self.ws.edit_hole(i, "resize", d_new=d):  # apply
                self.fill()  # refresh
        elif f.kind == "fillet" and f.editable:  # radius
            r, ok = QInputDialog.getDouble(self, "Resize fillet", "New radius (mm)", f.params["radius"], 0.01, 1000.0, 3)  # ask
            if ok and self.ws.edit_recognized(i, "resize", r_new=r):  # apply
                self.fill()  # refresh
        elif f.kind == "boss" and f.editable:  # diameter and height
            d, ok = QInputDialog.getDouble(self, "Resize boss", "New diameter (mm)", f.params["d"], 0.01, 10000.0, 3)  # ask
            h, ok2 = QInputDialog.getDouble(self, "Resize boss", "New height (mm)", f.params["height"], 0.01, 10000.0, 3) if ok else (0.0, False)  # ask
            if ok2 and self.ws.edit_recognized(i, "resize", d_new=d, h_new=h):  # apply
                self.fill()  # refresh
        elif f.kind == "pocket" and f.editable:  # depth
            depth, ok = QInputDialog.getDouble(self, "Resize pocket", "New depth (mm)", f.params["depth"], 0.01, 10000.0, 3)  # ask
            if ok and self.ws.edit_recognized(i, "resize", depth_new=depth):  # apply
                self.fill()  # refresh

    def _move(self) -> None:  # ask the shift
        i = self._current()  # which
        if i is None or self.ws.recognized[i].kind not in ("hole", "boss", "pocket"):  # nothing movable
            return  # stop
        kind = self.ws.recognized[i].kind  # what
        dx, ok1 = QInputDialog.getDouble(self, f"Move {kind}", "Shift in x (mm)", 0.0, -10000, 10000, 3)  # ask
        dy, ok2 = QInputDialog.getDouble(self, f"Move {kind}", "Shift in y (mm)", 0.0, -10000, 10000, 3) if ok1 else (0.0, False)  # ask
        dz, ok3 = QInputDialog.getDouble(self, f"Move {kind}", "Shift in z (mm)", 0.0, -10000, 10000, 3) if ok2 else (0.0, False)  # ask
        if not ok3:  # cancelled
            return  # stop
        done = self.ws.edit_hole(i, "move", dx=dx, dy=dy, dz=dz) if kind == "hole" else self.ws.edit_recognized(i, "move", dx=dx, dy=dy, dz=dz)  # apply
        if done:  # changed
            self.fill()  # refresh

    def _delete(self) -> None:  # fill the hole or pocket, remove the boss, sharpen the fillet
        i = self._current()  # which
        if i is None:  # nothing selected
            return  # stop
        kind = self.ws.recognized[i].kind  # what
        if kind == "hole" and self.ws.edit_hole(i, "delete"):  # apply
            self.fill()  # refresh
        elif kind in ("fillet", "boss", "pocket") and self.ws.edit_recognized(i, "delete"):  # apply
            self.fill()  # refresh


class LibraryList(QListWidget):  # entries with thumbnails; dragging one carries its id
    def mimeData(self, items) -> QMimeData:  # payload
        m = QMimeData()  # container
        if items:  # something dragged
            m.setData(LIB_MIME, str(items[0].data(Qt.UserRole)).encode("utf-8"))  # entry id
        return m  # data


class LibraryDialog(QDialog):  # browse, search, insert and delete library entries
    def __init__(self, ws, parent=None) -> None:  # build the panel
        super().__init__(parent)  # base
        self.ws = ws  # workspace
        self.setWindowTitle("Design library")  # heading
        self.resize(640, 460)  # size
        col = QVBoxLayout(self)  # stacked
        self.search = QLineEdit()  # filter
        self.search.setPlaceholderText("Search name, tags, description")  # hint
        self.search.textChanged.connect(self.fill)  # live
        col.addWidget(self.search)  # add
        self.list = LibraryList()  # entries
        self.list.setViewMode(QListWidget.IconMode)  # thumbnails
        self.list.setIconSize(QSize(96, 96))  # size
        self.list.setResizeMode(QListWidget.Adjust)  # wrap
        self.list.setMovement(QListWidget.Static)  # fixed
        self.list.setDragEnabled(True)  # drag into the 3D view
        self.list.setDragDropMode(QAbstractItemView.DragOnly)  # out only
        self.list.currentItemChanged.connect(self._details)  # show facts
        col.addWidget(self.list, 1)  # add
        self.details = QLabel("")  # facts
        self.details.setWordWrap(True)  # wrap
        col.addWidget(self.details)  # add
        scale_row = QHBoxLayout()  # size on insert
        scale_row.addWidget(QLabel("Scale on insert (1 = saved size)"))  # label
        self.scale = QDoubleSpinBox()  # factor
        self.scale.setDecimals(4)  # precision
        self.scale.setRange(0.001, 1000.0)  # limits
        self.scale.setValue(1.0)  # saved size
        scale_row.addWidget(self.scale)  # add
        scale_row.addStretch(1)  # left aligned
        col.addLayout(scale_row)  # add
        row = QHBoxLayout()  # buttons
        for text, fn in (("Insert", self._insert), ("Insert as feature steps", self._insert_features), ("Delete", self._delete), ("Save part...", self._save_part), ("Save assembly...", self._save_assembly), ("Save features...", self._save_features)):  # actions
            b = QPushButton(text)  # button
            b.clicked.connect(fn)  # connect
            row.addWidget(b)  # add
        col.addLayout(row)  # add
        note = QLabel(lib.LIMITS + " Fasteners (screws, nuts, washers, standoffs) are in Assembly > Fasteners.")  # honest limits
        note.setWordWrap(True)  # wrap
        col.addWidget(note)  # add
        self.fill()  # first fill

    def fill(self, *_a) -> None:  # list entries
        self.list.clear()  # empty
        for e in lib.list_entries(self.ws.library_root, self.search.text()):  # each match
            it = QListWidgetItem(QIcon(QPixmap(str(e.thumbnail))) if e.thumbnail.exists() else QIcon(), f"{e.name}\n({e.kind})")  # item
            it.setData(Qt.UserRole, e.id)  # id
            self.list.addItem(it)  # add

    def _entry(self):  # selected entry
        it = self.list.currentItem()  # item
        return lib.get(it.data(Qt.UserRole), self.ws.library_root) if it is not None else None  # entry

    def _details(self, *_a) -> None:  # facts about the selection
        e = self._entry()  # entry
        self.details.setText("" if e is None else f"{e.name}: {e.kind}, {e.size_mm[0]:.1f} x {e.size_mm[1]:.1f} x {e.size_mm[2]:.1f} mm, {e.volume_mm3 / 1000:.2f} cm³, {e.count} item(s). Tags: {', '.join(e.tags) or 'none'}. {e.description}")  # text

    def _insert(self) -> None:  # insert with the default meaning
        e = self._entry()  # entry
        if e is not None:  # something chosen
            self.ws.insert_library(e.id, scale=self.scale.value())  # insert

    def _insert_features(self) -> None:  # a part as an imported body feature
        e = self._entry()  # entry
        if e is not None:  # chosen
            self.ws.insert_library(e.id, "feature", scale=self.scale.value())  # insert

    def _delete(self) -> None:  # remove
        e = self._entry()  # entry
        if e is not None:  # chosen
            lib.delete(e.id, self.ws.library_root)  # remove
            self.fill()  # refresh

    def _ask(self, title: str):  # name and tags
        name, ok = QInputDialog.getText(self, title, "Name")  # ask
        if not ok or not name.strip():  # cancelled
            return None  # nothing
        tags, _ = QInputDialog.getText(self, title, "Tags (comma separated)")  # ask
        return name, tags  # values

    def _save_part(self) -> None:  # current part
        v = self._ask("Save part")  # ask
        if v:  # given
            self.ws.save_part_to_library(v[0], tags=v[1])  # save
            self.fill()  # refresh

    def _save_assembly(self) -> None:  # current assembly
        v = self._ask("Save assembly")  # ask
        if v:  # given
            self.ws.save_assembly_to_library(v[0], tags=v[1])  # save
            self.fill()  # refresh

    def _save_features(self) -> None:  # current feature history
        v = self._ask("Save feature set")  # ask
        if v:  # given
            self.ws.save_features_to_library(v[0], tags=v[1])  # save
            self.fill()  # refresh


class InteropMixin:  # methods added to the CAD workspace
    # ---- state -----------------------------------------------------------------------------
    def _init_interop(self) -> None:  # tell the engine where project files live; load reference meshes
        io.set_project_root(self.ctx.project.path("cad").parent)  # relative feature files resolve here
        self.recognized: list = []  # last recognition result
        self.library_root: Path | None = None  # None = the personal folder (or AXIOM_DESIGN_LIBRARY)
        self.import_groups: dict[str, list[str]] = {}  # imported assembly -> its component names
        self.group_paths: dict[str, str] = {}  # component name -> its group path in the imported assembly ("Box/Cover"), shown as folders in the tree
        self.ref_meshes: list[dict] = []  # reference meshes that could not become solids: {"name", "file"}
        try:  # a damaged file just means none
            data = json.loads(self.ctx.project.path(REFS_FILE).read_text(encoding="utf-8"))  # file
            self.ref_meshes, self.import_groups = list(data.get("meshes", [])), dict(data.get("groups", {}))  # restore
            self.group_paths = dict(data.get("paths", {}))  # group hierarchy
        except (OSError, ValueError, AttributeError):  # none saved
            pass  # nothing
        self.view.setAcceptDrops(True)  # files and library entries can be dropped into the 3D view
        self.view.installEventFilter(self)  # see the drops

    def _group_row(self, top, path: str, cache: dict):  # group row for a path
        if path not in cache:  # new
            parent_path, _, leaf = path.rpartition("/")  # parent and own name
            parent = self._group_row(top, parent_path, cache) if parent_path else top  # parent row
            row = QTreeWidgetItem(parent, [f"{leaf} (group)"])  # row
            row.setExpanded(True)  # open
            cache[path] = row  # remember
        return cache[path]  # row

    def _save_refs(self) -> None:  # write the reference mesh list
        path = self.ctx.project.path(REFS_FILE)  # file
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(json.dumps({"meshes": self.ref_meshes, "groups": self.import_groups, "paths": self.group_paths}, indent=2), encoding="utf-8")  # save

    def _imports_dir(self) -> Path:  # folder for imported bodies
        d = self.ctx.project.path(io.IMPORT_DIR)  # path
        d.mkdir(parents=True, exist_ok=True)  # make it
        return d  # folder

    def _free_name(self, base: str, taken: set[str]) -> str:  # "Name", "Name 2", ...
        out, n = base, 1  # counter
        while out in taken:  # taken
            n += 1  # next
            out = f"{base} {n}"  # numbered
        return out  # free

    def _append_features(self, new: list, what: str) -> bool:  # add features at the end, rebuild, undo when it does not build
        if self.rollback is not None:  # new features go at the end
            self.ctx.report("Warning", "Roll forward first (right-click a feature, Roll forward): new features are added at the end of the history.", "cad")  # explain
            return False  # stop
        self._sync_sketches()  # current sketches
        try:  # build before keeping
            shape = ftr.build(self.features + list(new))  # whole history
        except ftr.FeatureError as exc:  # does not build
            self.ctx.report("Error", f"CAD: {exc}", "cad")  # Problems tab
            return False  # unchanged
        self.features.extend(new)  # keep
        self.part_shape = shape  # result
        self._after_part_change(what)  # save and redraw
        return True  # done

    # ---- import ----------------------------------------------------------------------------
    def import_file_tool(self) -> bool:  # ribbon Files > Import file
        name, _ = QFileDialog.getOpenFileName(self, "Import file", "", FILE_FILTER + ";;DXF drawing (*.dxf)")  # ask
        if not name:  # cancelled
            return False  # nothing
        return self.import_dxf(name) if name.lower().endswith(".dxf") else self.import_path(name)  # act

    def mesh_to_solid_tool(self) -> bool:  # ribbon Files > Mesh to solid: import a mesh and rebuild its round holes and pins as true cylinders
        name, _ = QFileDialog.getOpenFileName(self, "Mesh to solid (STL, OBJ, 3MF)", "", "Meshes (*.stl *.obj *.3mf)")  # ask
        return bool(name) and self.import_path(name, mesh_primitives=True) is not None  # import with cylinder detection

    def convert_reference_mesh(self, name: str) -> bool:  # a reference mesh already in the project: try again as a solid with true cylinders
        m = next((r for r in self.ref_meshes if r["name"] == name), None)  # entry
        if m is None:  # unknown
            self.ctx.report("Warning", f"CAD: Mesh to solid: no reference mesh called '{name}'.", "cad")  # explain
            return False  # stop
        res = self.import_path(self.ctx.project.path(m["file"]), mesh_primitives=True)  # same file again
        if res is None or res.shape is None:  # still not a solid
            return False  # kept as it was
        self.ref_meshes = [r for r in self.ref_meshes if r is not m]  # the solid replaces the reference
        self._save_refs()  # save
        self._redraw()  # draw
        return True  # done

    def import_path(self, path, units: str | None = None, as_assembly: bool | None = None, heal: bool = False, mode: str = "add", mesh_primitives: bool = False):  # import a 3D file; returns the ImportResult, or None when it failed. mesh_primitives: rebuild round holes and pins of a closed mesh as true cylinders
        try:  # any file problem is reported, not raised
            res = io.import_file(Path(path), units=units, heal=heal, mesh_primitives=mesh_primitives)  # read
        except (ftr.FeatureError, OSError, ValueError, KeyError) as exc:  # bad file
            self.ctx.report("Error", f"CAD: Import {Path(path).name}: {exc}", "cad")  # Problems tab
            return None  # failed
        for w in res.warnings:  # tell what to know
            self.ctx.report("Warning", f"CAD: Import {Path(path).name}: {w}", "cad")  # Problems tab
        self.last_import = res  # for tests and the panel
        if res.shape is None:  # reference mesh
            return self._keep_reference_mesh(res) and res  # kept
        if (res.is_assembly if as_assembly is None else as_assembly) and len(res.parts) > 1:  # several parts: components
            ok = self._import_as_components(res)  # sub-assembly
        else:  # one body
            base = self._free_name(re.sub(r"[^\w-]+", "_", res.name), {f.p.get("source") for f in self.features})  # unique file stem
            params = io.store_import(res, self._imports_dir(), base)  # keep the exact geometry in the project
            params["mode"] = mode  # add or cut
            feature = ftr.Feature("imported", self._free_name(f"Imported {res.name}", {f.name for f in self.features}), params)  # history step
            ok = self._append_features([feature], f"Imported {res.name}")  # build
        if ok:  # tell the size
            self.ctx.log(f"Imported {Path(path).name}: {res.format}, {len(res.parts)} part(s), unit {res.units} ({res.unit_source}). {io.LIMITS}")  # console
        return res if ok else None  # result

    def _keep_reference_mesh(self, res) -> bool:  # store a mesh that is not a solid: shown, not editable
        name = self._free_name(res.name, {m["name"] for m in self.ref_meshes})  # unique
        safe = re.sub(r"[^\w-]+", "_", name)  # file-safe
        path = self._imports_dir() / f"{safe}.stl"  # file
        _write_triangles_stl(res.mesh, path)  # keep the triangles
        self.ref_meshes.append({"name": name, "file": f"{io.IMPORT_DIR}/{path.name}", "colour": res.colour})  # remember (colour from OBJ/3MF when the file had one)
        self._save_refs()  # save
        self._redraw()  # draw
        self.ctx.log(f"Imported {name} as a reference mesh ({len(res.mesh)} triangles): shown in the view, not editable and not part of mass or export.")  # console
        return True  # done

    def _import_as_components(self, res) -> bool:  # each part of the file becomes an assembly component (a sub-assembly of the project's assembly)
        names: list[str] = []  # new component names
        for i, part in enumerate(res.parts):  # each body
            stem = re.sub(r"[^\w-]+", "_", f"{res.name}_{i + 1}")  # file stem
            shape_res = io.ImportResult(res.format, stem, part.shape, [part], units=res.units)  # one body
            params = io.store_import(shape_res, self._imports_dir(), stem)  # keep
            comp = asm.Component(self.assembly.unique_name(re.sub(r"[^\w-]+", "-", part.name).strip("-") or f"Part-{i + 1}"), params["file"])  # at the origin: the file already holds world positions
            self.assembly.components.append(comp)  # keep
            names.append(comp.name)  # remember
            group = part.path.rpartition("/")[0]  # the part's place in the file's assembly tree, without its own name
            if group:  # nested
                self.group_paths[comp.name] = group  # keep the hierarchy
            if part.colour:  # file colour
                self.appearance[comp.name] = part.colour  # use it
        if not self._refresh_assembly():  # failed to load
            for n in names:  # undo
                self.assembly.components = [c for c in self.assembly.components if c.name != n]  # drop
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self.import_groups[res.name] = names  # sub-assembly record
        self._save_refs()  # save
        from .cad_appearance import FILE as APPEARANCE_FILE, save as save_appearance  # colour file
        save_appearance(self.ctx.project.path(APPEARANCE_FILE), self.appearance)  # keep colours
        self._after_assembly_change(f"Imported {res.name}: {len(names)} components")  # save and redraw
        return True  # done

    def import_dxf(self, path, units: str | None = None, layers: list | None = None) -> Sketch | None:  # DXF outlines -> a new sketch on the Top plane
        try:  # file problems are reported
            res = io.read_dxf(Path(path), units, layers)  # read
        except (ftr.FeatureError, OSError) as exc:  # bad file
            self.ctx.report("Error", f"CAD: Import {Path(path).name}: {exc}", "cad")  # Problems tab
            return None  # failed
        for w in res.warnings:  # notes
            self.ctx.report("Warning", f"CAD: Import {Path(path).name}: {w}", "cad")  # Problems tab
        if not res.entities:  # nothing
            return None  # nothing to add
        sketch = io.dxf_to_sketch(res, self._free_name(f"DXF {Path(path).stem}", {s.name for s in self.sketches}))  # sketch
        self.sketches.append(sketch)  # keep
        self._save_sketches()  # save
        self._refresh_tree()  # show
        self.ctx.log(f"Imported {Path(path).name}: {len(sketch.entities)} sketch entities, unit {res.units} ({res.unit_source}), layers {res.layers}.")  # console
        return sketch  # new sketch

    # ---- export ----------------------------------------------------------------------------
    def _export_shapes(self) -> list:  # [(name, placed shape, colour)] of what the view shows: the assembly, else the part, else the chassis
        if self.assembly.components and self._asm_placed:  # assembly
            return [(c.name, self._asm_placed[c.name], self.appearance.get(c.name, ""), self.group_paths.get(c.name, "")) for c in self.assembly.components if c.name in self._asm_placed]  # components with their group
        if self.part_shape is not None:  # feature part
            return [("Part", self.part_shape, self.appearance.get("part", ""), "")]  # one body
        if self.result is not None:  # chassis
            return [("Chassis", cad.occt_read_step(Path(self.result.step)), self.appearance.get("chassis", ""), "")]  # one body
        return []  # nothing

    def export_file_tool(self) -> bool:  # ribbon Files > Export file
        dlg = ExportDialog(self, str(self.ctx.project.path("cad/export.step")))  # form
        if not dlg.exec():  # cancelled
            return False  # nothing
        v = dlg.values()  # chosen
        return self.export_to(v["path"], v["units"])  # write

    def export_to(self, path, units: str = "mm") -> bool:  # write the model to a file; the format comes from the suffix
        parts = self._export_shapes()  # what to write
        if not parts:  # nothing built
            self.ctx.report("Warning", "CAD: Export: nothing to export yet. Build a part or insert components first.", "cad")  # explain
            return False  # stop
        path = Path(path)  # accept strings
        try:  # file problems are reported
            if path.suffix.lower() in (".step", ".stp") and len(parts) > 1:  # keep names, colours and structure
                top, rows = path.stem, [(n, s, c, g) for n, s, c, g in parts]  # the root of the saved tree
                roots = {g.split("/")[0] for _n, _s, _c, g in rows}  # first group names
                if len(roots) == 1 and "" not in roots:  # an imported assembly: its root group is the file's own top assembly, written as the root again
                    top = roots.pop()  # keep its name
                    rows = [(n, s, c, g.partition("/")[2]) for n, s, c, g in rows]  # one level up
                io.write_step_assembly(rows, path, units, top_name=top)  # assembly STEP, groups kept
            elif path.suffix.lower() in (".3mf", ".obj") and len(parts) > 1:  # one object per component, with its colour
                (io.write_3mf if path.suffix.lower() == ".3mf" else io.write_obj)([(n, s, c) for n, s, c, _g in parts], path, units)  # assembly 3MF or OBJ + MTL
            else:  # one shape
                whole = parts[0][1] if len(parts) == 1 else io.compound([s for _n, s, _c, _g in parts])  # compound for IGES, STL or BREP
                colour, faces = (parts[0][2], self._export_face_colours(whole)) if len(parts) == 1 else ("", {})  # colours for OBJ and 3MF
                io.export_shape(whole, path, units, colour=colour, face_colours=faces)  # write
        except (ftr.FeatureError, OSError) as exc:  # failed
            self.ctx.report("Error", f"CAD: Export {path.name}: {exc}", "cad")  # Problems tab
            return False  # failed
        self.ctx.log(f"Exported {path} ({len(parts)} body/bodies, unit {units}).")  # console
        return True  # done

    def _export_face_colours(self, shape) -> dict:  # {face index: colour} of the coloured faces the part took over from imported files (none when the user coloured the whole part)
        if shape is not self.part_shape or "part" in self.appearance:  # not the feature part, or one colour for all of it
            return {}  # none
        groups = io.colour_groups(shape, self._imported_colour_map())  # colour -> faces
        return {i: c for c, idx in groups.items() for i in idx}  # per face

    def export_sketch_dxf(self, name: str, path, units: str = "mm") -> bool:  # a sketch as DXF (mm unless told)
        sketch = next((s for s in self.sketches if s.name == name), None)  # find
        if sketch is None:  # unknown
            self.ctx.report("Warning", f"CAD: Export DXF: no sketch called '{name}'.", "cad")  # explain
            return False  # stop
        n = io.sketch_to_dxf(sketch, Path(path), units)  # write
        self.ctx.log(f"Exported sketch '{name}' to {path} ({n} entities).")  # console
        return True  # done

    def export_face_dxf(self, path, units: str = "mm") -> bool:  # the picked flat face of the part as DXF
        faces = [p for p in self.view.selection if p.kind == "face" and p.key == "part"]  # picked faces
        topo = self._topos.get("part")  # numbering
        if not faces or topo is None:  # nothing picked
            self.ctx.report("Warning", "CAD: Export DXF of a face: click one flat face of the part first.", "cad")  # explain
            return False  # stop
        try:  # curved face
            n = io.face_to_dxf(topo.face_shapes[faces[0].index], Path(path), units)  # write
        except ftr.FeatureError as exc:  # not flat
            self.ctx.report("Error", f"CAD: {exc}", "cad")  # Problems tab
            return False  # failed
        self.ctx.log(f"Exported the picked face to {path} ({n} entities).")  # console
        return True  # done

    def export_dxf_tool(self) -> bool:  # ribbon: DXF of the picked face, else of the open or first sketch
        if any(p.kind == "face" and p.key == "part" for p in self.view.selection):  # a face is picked
            name, _ = QFileDialog.getSaveFileName(self, "Export face as DXF", "", "DXF (*.dxf)")  # ask
            return bool(name) and self.export_face_dxf(name)  # write
        if not self.sketches:  # nothing to write
            self.ctx.report("Warning", "CAD: Export DXF: click a flat face or draw a sketch first.", "cad")  # explain
            return False  # stop
        sketch = self.sketch_view.sketch or self.sketches[-1]  # current sketch
        name, _ = QFileDialog.getSaveFileName(self, "Export sketch as DXF", f"{sketch.name}.dxf", "DXF (*.dxf)")  # ask
        return bool(name) and self.export_sketch_dxf(sketch.name, name)  # write

    # ---- drawing imported bodies -------------------------------------------------------------
    def _imported_colour_map(self) -> list:  # colours stored by imported bodies of the current history
        out: list = []  # result
        for f in self._effective():  # built features
            if f.kind == "imported" and not f.suppressed:  # an import
                out += io.load_colour_map(f.p)  # its colours
        return out  # entries

    def _draw_imported_colours(self, pm, offset) -> bool:  # draw the part with the colours of its imported faces; False when it has none (the caller draws it plain)
        if "part" in self.appearance or self.part_shape is None:  # the user picked a colour for the part, or nothing to show
            return False  # plain
        cmap = self._imported_colour_map()  # file colours
        if not cmap:  # none
            return False  # plain
        groups = io.colour_groups(self.part_shape, cmap)  # colour -> faces
        if not groups:  # nothing matched
            return False  # plain
        face_colour = {i: c for c, idx in groups.items() for i in idx}  # face -> colour
        default = self.colour_of("part", "#9AA4B1")  # uncoloured faces
        buckets: dict[str, list[int]] = {}  # colour -> triangle numbers
        for t, fi in enumerate(pm.tri_face):  # each triangle
            buckets.setdefault(face_colour.get(fi, default), []).append(t)  # group
        first = True  # edge lines go with the first body only
        for colour, tris in buckets.items():  # one body per colour; picking still works because each keeps the face numbers
            sub = pk.PickMesh(pm.topology, [pm.triangles[t] for t in tris], [pm.tri_face[t] for t in tris], pm.edge_lines if first else [])  # picks
            self.view.add_body(sub.triangles, colour, offset, key="part", pick=sub)  # draw
            first = False  # done
        return True  # drawn

    def _draw_ref_meshes(self) -> None:  # reference meshes
        for m in self.ref_meshes:  # each
            path = self.ctx.project.path(m["file"])  # file
            if path.exists():  # present
                self.view.add_body(cad.read_stl(path), m.get("colour") or "#8FB8DE", key=f"ref:{m['name']}")  # blue-grey: reference only

    # ---- recognition and editing -----------------------------------------------------------
    def recognize_features(self) -> list:  # find holes, fillets, bosses, pockets and flat faces in the current part
        if self.part_shape is None:  # nothing
            self.ctx.report("Warning", "CAD: Recognise features: build or import a part first.", "cad")  # explain
            self.recognized = []  # none
            return []  # empty
        self.recognized = rec.recognize(self.part_shape, self._topos.get("part"))  # same face numbering as picking
        return self.recognized  # list

    def recognize_tool(self) -> bool:  # ribbon Files > Recognise features
        if not self.recognize_features():  # nothing found
            return False  # stop
        self._recognize_dialog = RecognizeDialog(self, self)  # panel
        self._recognize_dialog.show()  # non-modal so the view stays usable
        return True  # shown

    def select_recognized(self, i: int) -> None:  # highlight the faces of a recognised feature in the 3D view
        self.view.selection = [pk.Pick("part", "face", k) for k in self.recognized[i].faces]  # picks
        self.view.selection_changed.emit()  # tell listeners
        self.view.update()  # repaint

    def edit_hole(self, i: int, op: str, **values) -> bool:  # resize, move or delete a recognised hole: a 'hole_edit' step in the history
        f = self.recognized[i]  # recognised feature
        if f.kind != "hole":  # only holes can be edited
            self.ctx.report("Warning", f"CAD: {f.label} cannot be edited yet (only holes can).", "cad")  # explain
            return False  # stop
        lo, hi = f.params["p_low"], f.params["p_high"]  # axis ends
        mid = [(lo[k] + hi[k]) / 2 for k in range(3)]  # a point on the axis
        params = {"op": op, "x": mid[0], "y": mid[1], "z": mid[2], "d_old": f.params["d"]}  # which hole
        params.update({k: float(v) for k, v in values.items()})  # new size or shift
        feature = ftr.Feature("hole_edit", self._free_name(f"Hole {op}", {g.name for g in self.features}), params)  # step
        return self._append_features([feature], feature.name)  # build

    def edit_recognized(self, i: int, op: str, **values) -> bool:  # resize, move or delete a recognised fillet, boss or pocket: a 'feature_edit' step in the history
        f = self.recognized[i]  # recognised feature
        if f.kind not in ("fillet", "boss", "pocket") or not f.editable:  # not supported
            self.ctx.report("Warning", f"CAD: {f.label} cannot be edited (fillets with one straight round face, bosses standing on a flat face and pockets can).", "cad")  # explain
            return False  # stop
        pt = {"fillet": f.params.get("mid"), "boss": f.params.get("centre"), "pocket": f.params.get("centre")}[f.kind]  # reference point
        old = {"fillet": ("r_old", f.params.get("radius")), "boss": ("d_old", f.params.get("d")), "pocket": ("depth_old", f.params.get("depth"))}[f.kind]  # size that identifies it
        params = {"target": f.kind, "op": op, "x": pt[0], "y": pt[1], "z": pt[2], old[0]: old[1]}  # which one
        params.update({k: float(v) for k, v in values.items()})  # new size or shift
        feature = ftr.Feature("feature_edit", self._free_name(f"{f.kind.capitalize()} {op}", {g.name for g in self.features}), params)  # step
        return self._append_features([feature], feature.name)  # build

    def edit_interop_feature(self, index: int) -> bool:  # double-click on an imported or hole-edit row
        f = self.features[index]  # feature
        if f.kind == "hole_edit" and f.p.get("op") != "delete":  # has a number to change
            d, ok = QInputDialog.getDouble(self, "Hole edit", "New diameter (mm)", float(f.p.get("d_new", f.p["d_old"])), 0.01, 1000.0, 3)  # ask
            if ok:  # given
                old = f.p  # keep for undo
                f.p = dict(old, d_new=d)  # try
                if not self._rebuild_part():  # does not build
                    f.p = old  # restore
                    self._rebuild_part(quiet=True)  # shape
                    return False  # failed
                self._after_part_change(f.name)  # save and redraw
                return True  # done
        else:  # imported body: show where it came from
            self.ctx.log(f"{f.name}: imported from {f.p.get('source', '?')} ({f.p.get('format', '?')}), unit {f.p.get('units', 'mm')}; file {f.p.get('file')}.")  # console
        return False  # nothing changed

    # ---- checking and healing ----------------------------------------------------------------
    def check_part(self) -> io.HealthReport | None:  # BRepCheck, open edges, tolerance and small edges of the current part
        if self.part_shape is None:  # nothing
            self.ctx.report("Warning", "CAD: Check: build or import a part first.", "cad")  # explain
            return None  # none
        r = io.check(self.part_shape)  # report
        self.ctx.log(f"Check: {'valid' if r.valid else 'NOT valid'}, {r.solids} solid(s), {r.faces} faces, {r.edges} edges, {r.free_edges} open edges, largest tolerance {r.max_tolerance:.3g} mm, volume {r.volume_mm3 / 1000:.3f} cm³.")  # console
        for m in r.messages:  # findings
            self.ctx.report("Warning", f"CAD: Check: {m}", "cad")  # Problems tab
        self.last_health = r  # for tests
        return r  # report

    def heal_imported(self, name: str = "", sew_tol: float | None = None, unify: bool = False) -> io.HealthReport | None:  # heal the stored shape of an imported body (the first one when no name is given) and rebuild
        f = next((g for g in self.features if g.kind == "imported" and (not name or g.name == name)), None)  # the feature
        if f is None:  # none
            self.ctx.report("Warning", "CAD: Heal: the history has no imported body. Parts built here need no healing.", "cad")  # explain
            return None  # nothing
        try:  # file problems are reported
            healed, report = io.heal_shape(io.load_imported(f.p), sew_tol, unify)  # fix
            stem = re.sub(r"(_healed)+$", "", Path(f.p["file"]).stem) + "_healed"  # new file
            res = io.ImportResult(f.p.get("format", "BREP"), stem, healed, [io.Part(stem, healed)], units=f.p.get("units", "mm"))  # record
            params = io.store_import(res, self._imports_dir(), stem)  # keep
        except (ftr.FeatureError, OSError) as exc:  # failed
            self.ctx.report("Error", f"CAD: Heal: {exc}", "cad")  # Problems tab
            return None  # failed
        old = dict(f.p)  # for undo
        f.p.update({"file": params["file"], "colours": f.p.get("colours", "")})  # point at the healed file (colours of the old file still match by position)
        if not self._rebuild_part():  # does not build
            f.p = old  # restore
            self._rebuild_part(quiet=True)  # shape
            return None  # failed
        self._after_part_change(f"Healed {f.name}")  # save and redraw
        self.ctx.log("Heal: " + "; ".join(report.fixes) + ". " + " ".join(report.messages))  # console
        return report  # result

    def check_tool(self) -> None:  # ribbon Files > Check and heal
        r = self.check_part()  # check first
        if r is not None and (not r.valid or r.free_edges) and any(f.kind == "imported" for f in self.features):  # needs work
            self.heal_imported()  # fix it

    # ---- design library -----------------------------------------------------------------------
    def library_tool(self) -> None:  # ribbon Files > Design library
        self._library_dialog = LibraryDialog(self, self)  # panel
        self._library_dialog.show()  # non-modal

    def save_part_to_library(self, name: str, description: str = "", tags=()) -> lib.Entry | None:  # the current part as a reusable body
        try:  # clear errors
            return lib.save_part(self.part_shape, name, description, tags, self.library_root, self.appearance.get("part", ""))  # save
        except ftr.FeatureError as exc:  # nothing to save
            self.ctx.report("Warning", f"CAD: Design library: {exc}", "cad")  # explain
            return None  # failed

    def save_features_to_library(self, name: str, description: str = "", tags=(), indices: list | None = None) -> lib.Entry | None:  # chosen steps of the history (default all) as a feature set
        feats = [self.features[i] for i in (indices if indices is not None else range(len(self.features)))]  # steps
        self._sync_sketches()  # current sketches inside them
        try:  # clear errors
            return lib.save_features([ftr.Feature.from_dict(f.to_dict()) for f in feats], name, description, tags, self.library_root)  # save (imported bodies are copied into the entry)
        except ftr.FeatureError as exc:  # missing body file or empty
            self.ctx.report("Warning", f"CAD: Design library: {exc}", "cad")  # explain
            return None  # failed

    def save_assembly_to_library(self, name: str, description: str = "", tags=()) -> lib.Entry | None:  # the current assembly
        if not self.assembly.components:  # nothing
            self.ctx.report("Warning", "CAD: Design library: the assembly is empty.", "cad")  # explain
            return None  # failed
        parts = []  # (name, shape or None, source, placement, colour)
        for c in self.assembly.components:  # each
            placement = {k: getattr(c, k) for k in ("x", "y", "z", "rx", "ry", "rz")}  # where
            shape = None if c.source.startswith("fastener:") else self._asm_local.get(c.name)  # library fasteners are rebuilt from their key
            parts.append((c.name, shape, c.source, placement, self.appearance.get(c.name, "")))  # record
        mates = [{"kind": m.kind, "a": m.a, "b": m.b, "gap": m.gap} for m in self.assembly.mates]  # mates
        try:  # clear errors
            return lib.save_assembly(parts, mates, name, description, tags, self.library_root)  # save
        except ftr.FeatureError as exc:  # failed
            self.ctx.report("Warning", f"CAD: Design library: {exc}", "cad")  # explain
            return None  # failed

    def insert_library(self, entry_id: str, as_: str = "", x: float = 0.0, y: float = 0.0, z: float = 0.0, scale: float = 1.0) -> bool:  # put an entry into the model; as_: part -> 'component' (default when something exists) or 'feature'; features -> steps; assembly -> components; scale: uniform factor about the entry's origin (1 = the saved size)
        if scale <= 0:  # nonsense
            self.ctx.report("Error", "CAD: Design library: the scale must be greater than zero.", "cad")  # explain
            return False  # stop
        try:  # missing or damaged entry
            e = lib.get(entry_id, self.library_root)  # entry
            if e.kind == "features":  # steps
                return self._insert_feature_set(e, scale)  # append
            if e.kind == "assembly":  # components
                return self._insert_library_assembly(e, x, y, z, scale)  # add
            shape, colour = lib.load_part(e)  # a body
            shape = io.scale_shape(shape, scale)  # chosen size
        except (ftr.FeatureError, OSError, ValueError, KeyError) as exc:  # failed
            self.ctx.report("Error", f"CAD: Design library: {exc}", "cad")  # Problems tab
            return False  # failed
        as_ = as_ or ("component" if (self.part_shape is not None or self.assembly.components) else "feature")  # default meaning
        stem = f"lib_{e.id}"  # file stem
        res = io.ImportResult("BREP", stem, shape, [io.Part(stem, shape)])  # record
        params = io.store_import(res, self._imports_dir(), self._free_name(stem, {Path(c.source).stem for c in self.assembly.components} | {Path(f.p.get("file", "")).stem for f in self.features}))  # copy into the project
        if as_ == "feature":  # an imported body in the history
            params["source"] = e.name  # name
            return self._append_features([ftr.Feature("imported", self._free_name(f"Library {e.name}", {f.name for f in self.features}), params)], f"Inserted {e.name}")  # build
        comp = asm.Component(self.assembly.unique_name(re.sub(r"[^\w-]+", "-", e.name).strip("-") or "Part"), params["file"], x, y, z)  # component
        self.assembly.components.append(comp)  # keep
        if colour:  # saved colour
            self.appearance[comp.name] = colour  # use
        if not self._refresh_assembly():  # failed
            self.assembly.components.remove(comp)  # undo
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self._after_assembly_change(f"Inserted {e.name} from the library as {comp.name}")  # save and redraw
        return True  # done

    def _insert_library_assembly(self, e, x: float, y: float, z: float, scale: float = 1.0) -> bool:  # components and mates of an assembly entry; scale grows the geometry and the placements (fastener components keep their standard size)
        comps, mates = lib.load_assembly(e)  # data
        mapping: dict[str, str] = {}  # old name -> new name
        added: list = []  # new components
        for c in comps:  # each
            pl = dict(c["placement"])  # saved position
            for k in ("x", "y", "z"):  # distances grow with the scale
                pl[k] = pl.get(k, 0.0) * scale  # scaled
            if c.get("shape") is not None:  # real geometry: copy into the project
                c["shape"] = io.scale_shape(c["shape"], scale)  # chosen size
                stem = self._free_name(f"lib_{e.id}_{len(added)}", {Path(k.source).stem for k in self.assembly.components})  # file stem
                source = io.store_import(io.ImportResult("BREP", stem, c["shape"], [io.Part(stem, c["shape"])]), self._imports_dir(), stem)["file"]  # copy
            else:  # rebuilt from its key
                source = c["source"]  # key
            comp = asm.Component(self.assembly.unique_name(c["name"]), source, pl.get("x", 0.0) + x, pl.get("y", 0.0) + y, pl.get("z", 0.0) + z, pl.get("rx", 0.0), pl.get("ry", 0.0), pl.get("rz", 0.0))  # new component
            mapping[c["name"]] = comp.name  # remember
            self.assembly.components.append(comp)  # keep
            added.append(comp)  # remember
            if c.get("colour"):  # colour
                self.appearance[comp.name] = c["colour"]  # use
        n_mates = len(self.assembly.mates)  # for undo
        for m in mates:  # each saved mate
            if m["a"] in mapping and m["b"] in mapping:  # both present
                self.assembly.mates.append(asm.Mate(m["kind"], mapping[m["a"]], mapping[m["b"]], m.get("gap", 0.0)))  # mate
        if not self._refresh_assembly():  # failed
            for comp in added:  # undo
                self.assembly.components.remove(comp)  # drop
            del self.assembly.mates[n_mates:]  # drop mates
            self._refresh_assembly(quiet=True)  # restore
            return False  # failed
        self.import_groups[e.name] = [c.name for c in added]  # sub-assembly record
        self._save_refs()  # save
        self._after_assembly_change(f"Inserted {e.name} from the library ({len(added)} components)")  # save and redraw
        return True  # done

    def _insert_feature_set(self, e, scale: float = 1.0) -> bool:  # append the steps of a feature-set entry
        steps = lib.load_features(e)  # records
        if abs(scale - 1.0) > 1e-12:  # a scaled feature set cannot stay parametric: build it alone and insert the scaled body
            try:  # needs to build on its own
                body = io.scale_shape(ftr.build(steps), scale)  # the whole set, scaled
            except ftr.FeatureError as exc:  # needs an existing body
                self.ctx.report("Error", f"CAD: Design library: '{e.name}' cannot be scaled because it does not build on its own ({exc}). Insert it at 1:1.", "cad")  # explain
                return False  # stop
            stem = self._free_name(f"lib_{e.id}", {Path(f.p.get("file", "")).stem for f in self.features})  # file stem
            params = io.store_import(io.ImportResult("BREP", stem, body, [io.Part(stem, body)]), self._imports_dir(), stem)  # copy into the project
            params["source"] = f"{e.name} x{scale:g}"  # name
            return self._append_features([ftr.Feature("imported", self._free_name(f"Library {e.name}", {f.name for f in self.features}), params)], f"Inserted {e.name} scaled x{scale:g}")  # build
        for s in steps:  # bodies stored in the entry become project files
            if s.kind == "imported" and s.p.get("library_body"):  # a stored body
                stem = self._free_name(f"lib_{e.id}_body", {Path(f.p.get("file", "")).stem for f in self.features})  # file stem
                dest = self._imports_dir()  # project folder
                shutil.copyfile(s.p["file"], dest / f"{stem}.brep")  # geometry
                colours = s.p.get("colours")  # colour map
                if colours and Path(colours).exists():  # present
                    shutil.copyfile(colours, dest / f"{stem}.colours.json")  # colours
                s.p["file"] = f"{io.IMPORT_DIR}/{stem}.brep"  # now a project file
                s.p["colours"] = f"{io.IMPORT_DIR}/{stem}.colours.json" if colours and Path(colours).exists() else ""  # colours
                s.p.pop("library_body", None)  # done
        taken = {f.name for f in self.features}  # names in use
        rename: dict[str, str] = {}  # old -> new
        for s in steps:  # unique names
            new = self._free_name(s.name, taken)  # free
            rename[s.name] = new  # remember
            taken.add(new)  # used
            s.name = new  # set
        for s in steps:  # patterns refer to earlier steps by name
            if s.p.get("source") in rename:  # a step of this set
                s.p["source"] = rename[s.p["source"]]  # follow
        known = {sk.name for sk in self.sketches}  # sketches of the project
        for s in steps:  # sketches travel inside the steps; keep them in the project too
            for key in ("sketch", "sketch_b"):  # both slots
                data = s.p.get(key)  # stored sketch
                if data and s.p.get(key + "_name") and s.p[key + "_name"] not in known:  # not yet here
                    self.sketches.append(Sketch.from_dict(data))  # add
                    known.add(s.p[key + "_name"])  # now known
        self._save_sketches()  # save
        return self._append_features(steps, f"Inserted {e.name} from the library")  # build

    # ---- drag and drop -----------------------------------------------------------------------
    def eventFilter(self, obj, event):  # drops on the 3D view: library entries and files
        from PySide6.QtCore import QEvent  # event types
        if obj is getattr(self, "view", None) and event.type() in (QEvent.DragEnter, QEvent.DragMove, QEvent.Drop):  # drag over the view
            md = event.mimeData()  # payload
            if md.hasFormat(LIB_MIME) or md.hasUrls():  # ours
                if event.type() == QEvent.Drop:  # let go
                    self.handle_drop(md)  # act
                event.acceptProposedAction()  # allow
                return True  # handled
        return super().eventFilter(obj, event)  # others

    def handle_drop(self, md) -> int:  # act on dropped data; returns how many things were inserted or imported
        n = 0  # count
        if md.hasFormat(LIB_MIME):  # library entry
            n += bool(self.insert_library(bytes(md.data(LIB_MIME)).decode("utf-8")))  # insert
        for url in md.urls() if md.hasUrls() else []:  # files
            p = url.toLocalFile()  # path
            if p.lower().endswith(".dxf"):  # drawing
                n += self.import_dxf(p) is not None  # sketch
            elif Path(p).suffix.lower() in io.IMPORT_FORMATS:  # 3D file
                n += self.import_path(p) is not None  # body
            elif p:  # unknown
                self.ctx.report("Warning", f"CAD: Cannot import {Path(p).name}: use STEP, IGES, BREP, STL, OBJ, 3MF or DXF.", "cad")  # explain
        return n  # count


def _write_triangles_stl(tris: list, path: Path) -> None:  # binary STL from triangles (for reference meshes)
    import struct  # packing
    data = bytearray(b"Axiom reference mesh".ljust(80, b" ") + struct.pack("<I", len(tris)))  # header
    for t in tris:  # each
        n = io._cross(io._sub(t[1], t[0]), io._sub(t[2], t[0]))  # normal
        ln = (io._dot(n, n) ** 0.5) or 1.0  # length
        data += struct.pack("<12fH", n[0] / ln, n[1] / ln, n[2] / ln, *t[0], *t[1], *t[2], 0)  # triangle
    path.write_bytes(bytes(data))  # write
