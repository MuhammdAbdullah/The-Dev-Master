"""Circuit and PCB workspace: Axiom's own schematic and board editors on KiCad files (layout and workflow follow Altium Designer; no names, logos or icons copied).

Left: Projects, Components and Navigator panels. Centre: document tabs (Schematic, PCB, 3D, Pin map) with an active bar.
Right: Properties and Roadmap. Bottom: Messages (ERC, DRC and change-order results). Files stay KiCad files.
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import datetime  # message times
import shutil  # copy files into the project
from pathlib import Path  # file paths

from PySide6.QtCore import Qt, QTimer  # flags and timers
from PySide6.QtGui import QAction, QColor  # menu actions and colours
from PySide6.QtWidgets import (QAbstractItemView, QCheckBox, QComboBox, QCompleter, QDialog, QDialogButtonBox, QDoubleSpinBox,  # widgets
                               QFileDialog, QFormLayout, QHBoxLayout, QLabel, QLineEdit, QListWidget, QListWidgetItem,  # more widgets
                               QMenuBar, QPushButton, QSplitter, QTabBar, QTableWidget, QTableWidgetItem, QTabWidget,  # more widgets
                               QToolButton, QTreeWidget, QTreeWidgetItem, QVBoxLayout, QWidget)  # more widgets

from ..core.model import Part, Signal, new_id  # shared model records
from ..core.navigation import SelectionItem  # selection
from ..core.undo import Command  # undo steps
from ..engines import kicad  # kicad-cli adapter
from ..engines.eda import board3d  # 3D view and STEP
from ..engines.eda import examples  # ready-made example designs
from ..engines.eda.board import Board, Footprint, Rules, Track, Via, Zone  # board engine
from ..engines.eda.library import default_library  # parts library
from ..engines.eda.schematic import NetLabel, SchSymbol, Schematic, Wire  # schematic engine
from ..ui.mesh_view import MeshView  # shaded 3D view
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from . import pcb_roadmap as rm  # what works and what is planned
from .pcb_board_view import LAYER_COLOURS, LAYER_TITLES, BoardView  # board canvas
from .pcb_sch_view import SchematicView  # schematic canvas
from .pcb_edit import PcbEditMixin  # copy, paste, find and replace, printing
from .pcb_sim import SchematicSimMixin  # simulate straight from the schematic

STATUS_COLOUR = {rm.DONE: "#2E9E44", rm.PARTIAL: "#C98A00", rm.PLANNED: "#8A9099"}  # roadmap colours
ACCURACY = "Checks and routing are Axiom's own engineering aids, not a sign-off. Always run the fabricator's DRC before ordering boards."  # honest limits line


class _Edit(Command):  # undo step that swaps whole document snapshots
    """The first redo is skipped because the change is already on screen."""  # class purpose

    def __init__(self, name: str, apply) -> None:  # apply(snapshot) restores a state
        self._first = True  # skip the first redo
        self._apply = apply  # restore function
        super().__init__(name, self._redo, self._undo, "pcb")  # wire do/undo

    def set_states(self, before, after) -> "_Edit":  # remember both states
        self.before, self.after = before, after  # snapshots
        return self  # chain

    def _redo(self) -> None:  # redo
        if self._first:  # change is already applied
            self._first = False  # next time for real
            return  # nothing to do
        self._apply(self.after)  # restore the later state

    def _undo(self) -> None:  # undo
        self._apply(self.before)  # restore the earlier state


class Workspace(SchematicSimMixin, PcbEditMixin, WorkspaceWidget):  # Circuit and PCB
    """Projects / Components / Navigator left, document tabs centre, Properties and Roadmap right, Messages bottom."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.lib = default_library()  # shared parts library
        self.sch = Schematic(self.lib)  # schematic being edited
        self.pcb = Board(self.lib)  # board being edited
        self.messages_rows: list[tuple] = []  # (class, document, rule, message, at)
        self._save_timer = QTimer(self)  # saves shortly after each edit
        self._save_timer.setSingleShot(True)  # once
        self._save_timer.setInterval(400)  # ms
        self._save_timer.timeout.connect(self.save_files)  # write KiCad files
        self._dirty = set()  # which documents need saving
        self._build_left()  # Projects, Components, Navigator
        self._build_centre()  # menus, toolbars, tabs, messages
        self._build_right()  # Properties and Roadmap
        self.ctx.live_pins.connect(self._live_pins)  # debugger pin levels
        self.ctx.project.model.changed.connect(lambda *_: self._refresh_pin_map())  # model changes
        self.live: dict[str, tuple[int, int]] = {}  # latest pin levels
        self._load_saved_files()  # open the project's KiCad files
        self._refresh_panels()  # fill the panels

    # ================================================================ layout
    def _build_left(self) -> None:  # Projects | Components | Navigator
        self.left = QTabWidget()  # left panel tabs
        self.left.setObjectName("PcbLeftPanels")  # name for tests
        self.splitter.insertWidget(0, self.left)  # replace the skeleton tree position
        self.tree.setHeaderLabel("Projects")  # project tree
        self.tree.itemDoubleClicked.connect(self._project_double)  # open documents
        self.left.addTab(self.tree, "Projects")  # first tab
        comp = QWidget()  # Components panel
        lay = QVBoxLayout(comp)  # layout
        lay.setContentsMargins(4, 4, 4, 4)  # tight
        self.lib_combo = QComboBox()  # library picker
        self.lib_combo.addItems(["All libraries"] + self.lib.libraries())  # names
        self.comp_search = QLineEdit()  # search box
        self.comp_search.setPlaceholderText("Search parts (name, value, description)")  # hint
        self.comp_list = QListWidget()  # results
        self.comp_info = QLabel("")  # description and footprint
        self.comp_info.setWordWrap(True)  # wrap
        self.comp_preview = SchematicView(Schematic(self.lib))  # small preview of the symbol
        self.comp_preview.show_grid = False  # no grid
        self.comp_preview.setMinimumHeight(140)  # room
        self.comp_preview.setInteractive(False)  # display only
        place = QPushButton("Place")  # place button
        place.clicked.connect(self.place_selected_component)  # start placing
        for w in (self.lib_combo, self.comp_search, self.comp_list, self.comp_preview, self.comp_info, place):  # add them
            lay.addWidget(w)  # in order
        self.lib_combo.currentIndexChanged.connect(lambda _i: self._fill_components())  # refill
        self.comp_search.textChanged.connect(lambda _t: self._fill_components())  # refill
        self.comp_list.currentItemChanged.connect(lambda cur, _prev: self._component_chosen(cur))  # show details
        self.comp_list.itemDoubleClicked.connect(lambda _it: self.place_selected_component())  # double-click places
        self.left.addTab(comp, "Components")  # second tab
        nav = QWidget()  # Navigator panel
        nl = QVBoxLayout(nav)  # layout
        nl.setContentsMargins(4, 4, 4, 4)  # tight
        nl.addWidget(QLabel("Components"))  # heading
        self.sch_table = QTableWidget(0, 4)  # parts in the design
        self.sch_table.setHorizontalHeaderLabels(["Designator", "Comment", "Footprint", "Library"])  # familiar column names
        self.sch_table.setEditTriggers(QAbstractItemView.NoEditTriggers)  # read-only
        self.sch_table.setSelectionBehavior(QAbstractItemView.SelectRows)  # whole rows
        self.sch_table.cellClicked.connect(lambda r, _c: self.cross_probe(self.sch_table.item(r, 0).text()))  # select in both documents
        nl.addWidget(self.sch_table, 2)  # add it
        nl.addWidget(QLabel("Nets"))  # heading
        self.net_list = QListWidget()  # nets
        self.net_list.itemClicked.connect(lambda it: self.highlight_net(it.data(Qt.UserRole)))  # highlight
        nl.addWidget(self.net_list, 1)  # add it
        self.left.addTab(nav, "Navigator")  # third tab
        self.splitter.setSizes([280, 900, 300])  # starting widths

    def _build_centre(self) -> None:  # menus, toolbar, document tabs, messages
        self.menu = QMenuBar()  # menu bar inside the workspace (familiar menu names)
        self.menu.setNativeMenuBar(False)  # keep it in the window on every OS
        self.canvas_layout.addWidget(self.menu)  # top of the canvas
        self.actions: dict[str, QAction] = {}  # by name, for tests and greying
        menus = {  # menu -> [(label, method or None when planned, key hint)]
            "File": [("New KiCad project", "new_project", ""), ("Open example: LED driver", "open_example", ""), ("Open schematic...", "import_sch", ""), ("Open board...", "import_pcb", ""), ("Save documents", "save_files", "Ctrl+S"), (None, None, ""), ("Export Gerbers and drill (KiCad)", "export_gerbers", ""), ("Export STEP", "export_step", "")],  # file
            "Edit": [("Delete", "delete_selection", "Del"), ("Rotate selection", "rotate_selection", "Space"), ("Find similar objects", None, "Shift+F"), ("Rubber stamp", None, "Ctrl+R")],  # edit
            "View": [("Fit document", "sch_fit_document", "V, D"), ("Fit all objects / fit board", "board_fit", "V, F"), ("2D layout", "view_2d", "2"), ("3D layout", "view_3d", "3"), ("Single layer mode", "single_layer", "Shift+S"), ("Next layer", "next_signal_layer", "*")],  # view
            "Project": [("Compile (ERC and sync parts)", "compile_project", ""), ("Write model changes back to schematic", "write_back", "")],  # project
            "Place": [("Part", "place_part", "P, P"), ("Wire", "place_wire", "P, W"), ("Net label", "place_net_label", "P, N"), ("Power port", "place_power_port", "P, O"), ("No-connect flag", "place_no_connect", ""), ("Bus", None, "P, B"), ("Text string", None, "P, T"), (None, None, ""), ("Interactive routing (PCB)", "interactive_route", "Ctrl+W"), ("Via (PCB)", "place_via", "P, V"), ("Polygon pour (PCB)", "place_polygon", ""), ("Component on board (PCB)", "place_component", "P, C")],  # place
            "Design": [("Update PCB from schematic", "update_pcb", ""), ("Board shape: redefine as rectangle", "redefine_board_shape", ""), ("Layer stack: 2 layers", "stack_2", ""), ("Layer stack: 4 layers", "stack_4", ""), ("Rules...", "show_rules", ""), ("Send schematic to Circuit simulation", "simulate", "")],  # design
            "Simulate": [("Run simulation (from this schematic)", "sim_run", "F9"), ("Edit simulation command...", "sim_edit_command", ""), ("Probe (click a wire or part)", "sim_probe", ""), ("Show values on the sheet", "sim_toggle_values", ""), ("Clear results", "sim_clear", ""), (None, None, ""), ("Open in Circuit simulation (netlist, .step, Monte Carlo)", "simulate", "")],  # LTspice-style run from the sheet
            "Tools": [("Annotate schematics", "annotate", "T, A, A"), ("Reset and renumber all", "annotate_reset", ""), ("Electrical rules check", "run_erc", ""), ("Design rule check", "run_drc", "T, D"), ("Repour all pours", "repour", ""), ("Pour GND on bottom layer", "pour_gnd", ""), ("Measure distance", "measure", "Ctrl+M"), ("Push board to Mechanical CAD", "push_to_cad", "")],  # tools
            "Route": [("Interactive routing", "interactive_route", "Ctrl+W"), ("Auto-route selected or all connections", "active_route", "Shift+A"), ("Push and shove", None, ""), ("Differential pairs", None, ""), ("Length tuning", None, "")],  # route
            "Reports": [("Bill of materials", "show_bom", ""), ("Netlist", "show_netlist", "")],  # reports
        }  # end menus
        for title, entries in menus.items():  # each menu
            m = self.menu.addMenu(title)  # menu
            for label, method, key in entries:  # each entry
                if label is None:  # separator
                    m.addSeparator()  # line
                    continue  # next
                text = f"{label}\t{key}" if key else label  # key shown on the right like the familiar tool
                act = QAction(text if method else f"{label} (planned)", self)  # action (keys come from the shared shortcut list)
                if method:  # works
                    act.triggered.connect(lambda _c=False, n=method: getattr(self, n)())  # call it
                else:  # planned
                    act.setEnabled(False)  # greyed
                    act.setToolTip("Planned: see the Roadmap pane")  # why
                m.addAction(act)  # add it
                self.actions[label] = act  # remember
        bar = QHBoxLayout()  # standard toolbar
        bar.setSpacing(4)  # tight
        for text, method, tip in (("Compile", "compile_project", "ERC and part sync"), ("ERC", "run_erc", "Electrical rules check"), ("Update PCB", "update_pcb", "Bring parts and nets to the board"), ("DRC", "run_drc", "Design rule check"), ("Auto-route", "active_route", "Route all connections"), ("Run sim", "sim_run", "Simulate this schematic with ngspice and write the results on it (F9)"), ("Probe", "sim_probe", "Click a wire for its voltage or a part for its current"), ("BOM", "show_bom", "Bill of materials"), ("Push to CAD", "push_to_cad", "STEP and outline to Mechanical CAD")):  # buttons
            b = QPushButton(text)  # button
            b.setToolTip(tip)  # hover text
            b.clicked.connect(lambda _c=False, n=method: getattr(self, n)())  # wire it
            bar.addWidget(b)  # add it
        bar.addStretch(1)  # push left
        self.canvas_layout.addLayout(bar)  # under the menus
        vsplit = QSplitter(Qt.Vertical)  # documents above, messages below
        self.canvas_layout.addWidget(vsplit, 1)  # fill
        self.tabs = QTabWidget()  # document tabs
        self.tabs.setDocumentMode(True)  # flat tabs like document tabs
        self.schematic = SchematicView(self.sch)  # schematic canvas
        self.schematic.on_commit = lambda n, b, a: self._record("sch", n, b, a)  # undo and save
        self.board = BoardView(self.pcb)  # board canvas (name kept for the shortcut adapters)
        self.board.on_commit = lambda n, b, a: self._record("pcb", n, b, a)  # undo and save
        for view in (self.schematic, self.board):  # shared signals
            view.cursor_moved.connect(self._cursor)  # status bar
            view.message.connect(self._status_text)  # hints
            view.selection_changed.connect(self._show_properties)  # properties panel
            view.changed.connect(lambda _n: self._refresh_panels())  # panels follow edits
        self.tabs.addTab(self._doc_page(self._build_sim_pane(), self._sch_active_bar(), None), "Schematic")  # schematic tab (sheet over the simulation plot pane)
        self.tabs.addTab(self._doc_page(self.board, self._pcb_active_bar(), self._layer_tabs()), "PCB")  # board tab
        self.view3d = MeshView()  # 3D board
        self.view3d.hint = "3D board (part bodies are boxes; KiCad's STEP export adds real 3D models). Drag to orbit, wheel to zoom."  # honest hint
        self.tabs.addTab(self.view3d, "3D")  # 3D tab
        self.pin_table = QTableWidget(0, 5)  # MCU pin map from the shared model
        self.pin_table.setHorizontalHeaderLabels(["MCU", "Pin", "Signal", "Function", "Live"])  # columns
        self.tabs.addTab(self.pin_table, "Pin map")  # pin map tab
        self.tabs.currentChanged.connect(self._tab_changed)  # 3D refresh and shortcut context
        vsplit.addWidget(self.tabs)  # top
        self.messages = QTableWidget(0, 5)  # Messages panel
        self.messages.setHorizontalHeaderLabels(["Class", "Document", "Source", "Message", "Time"])  # familiar columns
        self.messages.setEditTriggers(QAbstractItemView.NoEditTriggers)  # read-only
        self.messages.setSelectionBehavior(QAbstractItemView.SelectRows)  # rows
        self.messages.horizontalHeader().setStretchLastSection(False)  # fixed widths
        self.messages.setColumnWidth(3, 520)  # wide message column
        self.messages.cellDoubleClicked.connect(self._message_double)  # jump to the place
        vsplit.addWidget(self.messages)  # bottom
        vsplit.setSizes([620, 150])  # heights
        self.status = QLabel("Engine: Axiom editors on KiCad files. " + ACCURACY)  # status line
        self.status.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.status)  # bottom line

    def _doc_page(self, view, active_bar: QWidget, bottom: QWidget | None) -> QWidget:  # one document tab: active bar, canvas, layer tabs
        page = QWidget()  # container
        lay = QVBoxLayout(page)  # layout
        lay.setContentsMargins(0, 0, 0, 0)  # no margins
        lay.setSpacing(0)  # tight
        row = QHBoxLayout()  # centre the active bar like the familiar floating bar
        row.addStretch(1)  # left space
        row.addWidget(active_bar)  # bar
        row.addStretch(1)  # right space
        lay.addLayout(row)  # top
        lay.addWidget(view, 1)  # canvas
        if bottom is not None:  # layer tabs
            lay.addWidget(bottom)  # bottom
        return page  # finished

    def _bar(self, entries) -> QWidget:  # compact row of tool buttons
        w = QWidget()  # container
        w.setObjectName("ActiveBar")  # style hook
        lay = QHBoxLayout(w)  # layout
        lay.setContentsMargins(4, 2, 4, 2)  # tight
        lay.setSpacing(2)  # tight
        for text, tip, slot in entries:  # each button
            b = QToolButton()  # button
            b.setText(text)  # short label
            b.setToolTip(tip)  # full name and key
            b.clicked.connect(slot)  # wire it
            lay.addWidget(b)  # add
        return w  # bar

    def _sch_active_bar(self) -> QWidget:  # schematic active bar
        return self._bar([("Select", "Select and move", lambda: self.schematic.set_tool("select")), ("Part", "Place part (P, P)", self.place_part), ("Wire", "Place wire (P, W)", self.place_wire), ("Net label", "Place net label (P, N)", self.place_net_label), ("GND", "Ground port (P, O)", lambda: self.place_power_port("power:GND")), ("VCC", "Supply port: +3V3", lambda: self.place_power_port("power:+3V3")), ("No-ERC ×", "No-connect flag", self.place_no_connect), ("Annotate", "Annotate (T, A, A)", self.annotate)])  # buttons

    def _pcb_active_bar(self) -> QWidget:  # board active bar
        return self._bar([("Select", "Select and move", lambda: self.board.set_tool("select")), ("Route", "Interactive routing (Ctrl+W)", self.interactive_route), ("Via", "Place via (P, V)", self.place_via), ("Pour", "Polygon pour", self.place_polygon), ("Shape", "Redefine board shape", self.redefine_board_shape), ("Measure", "Measure (Ctrl+M)", self.measure), ("Auto", "Auto-route (Shift+A)", self.active_route)])  # buttons

    def _layer_tabs(self) -> QWidget:  # coloured layer tabs at the bottom of the board, like the familiar tool
        self.layer_bar = QTabBar()  # tabs
        self.layer_bar.setObjectName("LayerTabs")  # name for tests
        self.layer_bar.setExpanding(False)  # natural widths
        self._fill_layer_tabs()  # fill
        self.layer_bar.currentChanged.connect(self._layer_tab_changed)  # switch layer
        return self.layer_bar  # widget

    def _fill_layer_tabs(self) -> None:  # one tab per copper layer plus overlays and outline
        self.layer_bar.blockSignals(True)  # no switching while filling
        while self.layer_bar.count():  # clear
            self.layer_bar.removeTab(0)  # remove
        self.layer_ids = list(self.pcb.copper) + ["F.SilkS", "B.SilkS", "Edge.Cuts"]  # tab order
        for i, lid in enumerate(self.layer_ids):  # each layer
            self.layer_bar.addTab(f"■ {LAYER_TITLES.get(lid, lid)}")  # colour square and name
            self.layer_bar.setTabTextColor(i, QColor(LAYER_COLOURS.get(lid, "#C0C0C0")))  # layer colour
        self.layer_bar.setCurrentIndex(self.layer_ids.index(self.board.layer) if self.board.layer in self.layer_ids else 0)  # current
        self.layer_bar.blockSignals(False)  # back on

    def _build_right(self) -> None:  # Properties | Roadmap
        right = QTabWidget()  # tabs
        right.setObjectName("PcbRightPanels")  # name for tests
        idx = self.splitter.indexOf(self.inspector)  # where the skeleton inspector is
        self.splitter.insertWidget(idx, right)  # put the tabs there
        right.addTab(self.inspector, "Properties")  # properties first
        self.props_host = QWidget()  # rebuilt on every selection
        self.props_form = QFormLayout(self.props_host)  # form
        self.inspector_layout.addWidget(self.props_host)  # under the title
        roadmap = QTreeWidget()  # roadmap pane
        roadmap.setHeaderLabels(["Capability", "Status"])  # columns
        groups: dict[str, QTreeWidgetItem] = {}  # area -> node
        for item in rm.ROADMAP:  # each capability
            node = groups.get(item.area) or QTreeWidgetItem(roadmap, [item.area, ""])  # group node
            groups[item.area] = node  # remember
            row = QTreeWidgetItem(node, [item.name, item.status.capitalize()])  # row
            row.setForeground(1, QColor(STATUS_COLOUR[item.status]))  # colour
            row.setToolTip(0, item.note or item.name)  # details
            row.setToolTip(1, item.note or item.status)  # details
        roadmap.expandAll()  # open
        roadmap.setColumnWidth(0, 210)  # readable
        self.roadmap_tree = roadmap  # for tests
        right.addTab(roadmap, "Roadmap")  # second tab
        self.right_tabs = right  # remember
        self._show_properties([])  # document properties

    # ================================================================ shortcut hooks and contexts
    def shortcut_context(self) -> str:  # schematic keys on the Schematic tab, board keys on the PCB and 3D tabs
        return {"Schematic": "schematic", "PCB": "board", "3D": "board"}.get(self.tabs.tabText(self.tabs.currentIndex()), "editor")  # live context

    def _tab_changed(self, _i: int) -> None:  # document tab changed
        if self.tabs.tabText(self.tabs.currentIndex()) == "3D":  # 3D view shown
            self._refresh_3d()  # rebuild it
        self.shortcut_context_changed.emit()  # schematic and board have their own keys

    def show_tab(self, title: str) -> None:  # switch document tab by title
        for i in range(self.tabs.count()):  # each tab
            if self.tabs.tabText(i) == title:  # match
                self.tabs.setCurrentIndex(i)  # show it
                return  # done

    # schematic commands (keys from the shared shortcut list call these)
    def place_part(self) -> None:  # P, P: open Components and place the chosen part
        self.show_tab("Schematic")  # schematic
        self.left.setCurrentIndex(1)  # Components panel
        if self.comp_list.currentItem() is None and self.comp_list.count():  # nothing chosen yet
            self.comp_list.setCurrentRow(0)  # first part
        self.place_selected_component()  # start placing

    def place_wire(self) -> None:  # P, W
        self.show_tab("Schematic")  # schematic
        self.schematic.set_tool("wire")  # wire tool

    def place_net_label(self) -> None:  # P, N
        self.show_tab("Schematic")  # schematic
        self.schematic.set_tool("label")  # label tool

    def place_power_port(self, lib_id: str = "power:GND") -> None:  # P, O
        self.show_tab("Schematic")  # schematic
        self.schematic.start_power(lib_id)  # power tool

    def place_no_connect(self) -> None:  # no-connect flag
        self.show_tab("Schematic")  # schematic
        self.schematic.set_tool("noconnect")  # flag tool

    def annotate(self) -> None:  # T, A, A
        self.schematic.begin()  # undo step
        changes = self.sch.annotate()  # number parts
        self.schematic.commit("Annotate")  # record
        self._log(f"Annotated {len(changes)} part(s)")  # console

    def annotate_reset(self) -> None:  # Tools > Reset and renumber all
        self.schematic.begin()  # undo step
        changes = self.sch.annotate(reset=True)  # renumber
        self.schematic.commit("Renumber all")  # record
        self._log(f"Renumbered {len(changes)} part(s)")  # console

    def sch_fit_document(self) -> None:  # V, D
        self.schematic.fit_document()  # whole sheet

    def sch_fit_all(self) -> None:  # V, F on the schematic
        self.schematic.fit_all()  # every item

    def sch_zoom_in(self) -> None:  # PgUp
        self.schematic.zoom(1.25)  # in

    def sch_zoom_out(self) -> None:  # PgDn
        self.schematic.zoom(0.8)  # out

    # board commands
    def interactive_route(self) -> None:  # Ctrl+W
        self.show_tab("PCB")  # board
        self.board.start_route()  # routing tool

    def place_via(self) -> None:  # P, V
        self.show_tab("PCB")  # board
        self.board.set_tool("via")  # via tool

    def place_polygon(self) -> None:  # polygon pour tool
        self.show_tab("PCB")  # board
        self.board.set_tool("pour")  # pour tool

    def place_component(self) -> None:  # P, C: bring parts over from the schematic (the familiar flow places from the schematic)
        self.update_pcb()  # change order

    def redefine_board_shape(self) -> None:  # Design > Board shape
        self.show_tab("PCB")  # board
        self.board.set_tool("outline")  # drag a rectangle

    def measure(self) -> None:  # Ctrl+M
        self.show_tab("PCB")  # board
        self.board.set_tool("measure")  # measure tool

    def board_fit(self) -> None:  # V, F
        if self.shortcut_context() == "schematic":  # on the schematic
            self.schematic.fit_all()  # fit its items
        else:  # board
            self.board.fit_board()  # fit the board

    def view_2d(self) -> None:  # 2
        self.show_tab("PCB")  # board

    def view_3d(self) -> None:  # 3
        self.show_tab("3D")  # 3D view

    def single_layer(self) -> None:  # Shift+S
        self.board.toggle_single_layer()  # flip

    def next_signal_layer(self) -> None:  # *
        self.board.next_signal_layer()  # next copper layer
        self._fill_layer_tabs()  # tabs follow

    def select_connected(self) -> None:  # Ctrl+H: highlight the net of the selected copper
        sel = self.board.selected[0] if self.board.selected else None  # first selected item
        net = getattr(sel, "net", None) or (sel.pads[0].net if isinstance(sel, Footprint) and sel.pads else None)  # its net
        if net:  # found
            self.highlight_net(net)  # show it

    def active_route(self) -> None:  # Shift+A: route the selected parts' connections, or all
        self.show_tab("PCB")  # board
        nets = sorted({p.net for f in self.board.selected if isinstance(f, Footprint) for p in f.pads if p.net}) or None  # nets of selected parts
        done, failed = self.board.auto_route(nets)  # route
        self._log(f"Auto-route: {done} routed, {failed} not routable with the current rules. Engine: Axiom grid router (no push and shove).")  # console

    def delete_selection(self) -> None:  # Delete on the current document
        (self.schematic if self.shortcut_context() == "schematic" else self.board).delete_selection()  # forward

    def rotate_selection(self) -> None:  # Space on the current document
        if self.shortcut_context() == "schematic":  # schematic
            self.schematic.rotate_ghost(True)  # rotate selection
        else:  # board
            self.board.rotate_selection(90)  # rotate parts

    # ================================================================ documents and files
    def _paths(self) -> tuple[Path, Path]:  # schematic and board paths in the project
        m = self.ctx.project.model  # model
        name = (m.name or "board").lower().replace(" ", "_")  # base name
        sch = m.files.get("kicad_sch") or f"pcb/{name}.kicad_sch"  # schematic
        pcb = m.files.get("kicad_pcb") or f"pcb/{Path(sch).stem}.kicad_pcb"  # board
        return self.ctx.project.path(sch), self.ctx.project.path(pcb)  # absolute paths

    def _load_saved_files(self) -> None:  # open the project's KiCad files, or start empty documents
        sch_path, pcb_path = self._paths()  # where they live
        if sch_path.exists():  # schematic saved
            try:  # files from other tools can be odd
                self._set_sch(Schematic.load(sch_path, self.lib))  # open it
            except Exception as exc:  # unreadable
                self._message("Error", sch_path.name, "open", f"Could not open: {exc}")  # explain
        if pcb_path.exists():  # board saved
            try:  # may fail
                self._set_pcb(Board.load(pcb_path, self.lib))  # open it
            except Exception as exc:  # unreadable
                self._message("Error", pcb_path.name, "open", f"Could not open: {exc}")  # explain
        elif not self.pcb.edges:  # new board: default outline like the familiar tool's new board
            self.pcb.set_rect_outline(0, 0, 100, 80)  # 100 x 80 mm
            self.board.refresh()  # draw
        self.schematic.fit_document()  # show the sheet
        self.board.fit_board()  # show the board

    def _set_sch(self, doc: Schematic) -> None:  # swap the schematic document
        self.sch = doc  # keep it
        self.schematic.doc = doc  # canvas uses it
        self.schematic.selected = []  # nothing selected
        self.sim_result = None  # old results belong to the old sheet
        self.schematic.sim_voltages, self.schematic.sim_currents = {}, {}  # no stale values on the new sheet
        self.schematic.rebuild()  # draw

    def _set_pcb(self, b: Board) -> None:  # swap the board document
        self.pcb = b  # keep it
        self.board.board = b  # canvas uses it
        self.board.selected = []  # nothing selected
        self.board._fp_lines.clear()  # new drawings
        self.board.width = b.rules.track_width  # default width
        if self.board.layer not in b.copper:  # layer gone
            self.board.layer = b.copper[0]  # top
        self.board.visible |= set(b.copper)  # show its layers
        self._fill_layer_tabs()  # tabs
        self.board.refresh()  # draw

    def _record(self, doc: str, name: str, before, after) -> None:  # an edit happened: undo step and save soon
        target = self.sch if doc == "sch" else self.pcb  # document

        def apply(state) -> None:  # restore a state (undo or redo)
            target.restore(state)  # put it back
            if doc == "sch":  # schematic
                self.schematic.selected = []  # old objects are gone
                self.schematic.rebuild()  # redraw
            else:  # board
                self.board.selected = []  # old objects are gone
                self.board.refresh()  # redraw
            self._dirty.add(doc)  # save it
            self._save_timer.start()  # soon
            self._refresh_panels()  # panels

        self.ctx.project.undo.push(_Edit(name if doc == "sch" else f"PCB: {name}", apply).set_states(before, after))  # one undo step (Ctrl+Z works across the app)
        self.ctx.project.dirty = True  # unsaved project
        self._dirty.add(doc)  # needs saving
        self._save_timer.start()  # save soon

    def save_files(self) -> None:  # write the KiCad files (every edit is saved within a moment, so other workspaces stay live)
        self._save_timer.stop()  # no double save
        sch_path, pcb_path = self._paths()  # paths
        m = self.ctx.project.model  # model
        if "sch" in self._dirty or not sch_path.exists() and self.sch.symbols:  # schematic changed
            self.sch.save(sch_path)  # write it
            m.files["kicad_sch"] = self._rel(sch_path)  # remember it
            self.sync_model()  # parts and signals for BOM and other workspaces
        if "pcb" in self._dirty:  # board changed
            self.pcb.save(pcb_path)  # write it (and the rules into the .kicad_pro)
            m.files["kicad_pcb"] = self._rel(pcb_path)  # remember it
        pro = sch_path.with_suffix(".kicad_pro")  # KiCad project file
        if not pro.exists() and self._dirty:  # first save
            pro.write_text('{"meta": {"filename": "%s", "version": 1}}' % pro.name, encoding="utf-8")  # minimal project
            m.files["kicad_pro"] = self._rel(pro)  # remember it
        self._dirty.clear()  # saved

    def _rel(self, path: Path) -> str:  # path relative to the project folder
        try:  # inside the project
            return Path(path).resolve().relative_to(self.ctx.project.folder.resolve()).as_posix()  # relative
        except ValueError:  # outside
            return str(path)  # absolute

    def sync_model(self) -> int:  # schematic parts and named nets -> shared project model (no undo: it follows the schematic)
        m = self.ctx.project.model  # model
        changed = 0  # count
        for sym in self.sch.parts():  # each real part
            if sym.ref.endswith("?"):  # not numbered yet
                continue  # skip
            part = next((p for p in m.parts.values() if p.kicad_uuid == sym.uuid), None) or m.part_by_designator(sym.ref)  # existing part
            if part is None:  # new
                m.add_part(Part(new_id("part"), sym.ref, sym.value, sym.footprint, kicad_uuid=sym.uuid, props={"lib_id": sym.lib_id}))  # add it
                changed += 1  # count
            elif (part.designator, part.value, part.footprint) != (sym.ref, sym.value, sym.footprint):  # edited
                part.designator, part.value, part.footprint, part.kicad_uuid = sym.ref, sym.value, sym.footprint, sym.uuid  # update
                part.props["lib_id"] = sym.lib_id  # library id
                m.changed.emit("part", part.id)  # tell listeners
                changed += 1  # count
        for lab in self.sch.labels:  # named nets become shared signals
            if not m.signal_by_name(lab.text):  # new name
                m.add_signal(Signal(new_id("sig"), lab.text, "digital"))  # add it
                changed += 1  # count
        return changed  # number of changes

    def new_project(self) -> None:  # File > New KiCad project: empty schematic and a 100 x 80 mm board
        self._set_sch(Schematic(self.lib))  # empty sheet
        b = Board(self.lib)  # empty board
        b.set_rect_outline(0, 0, 100, 80)  # default outline
        self._set_pcb(b)  # use it
        self._dirty |= {"sch", "pcb"}  # save both
        self.save_files()  # write them
        self._refresh_panels()  # panels
        self._log("New KiCad project created (schematic and 100 x 80 mm board)")  # console

    def open_example(self, name: str = "led_driver") -> None:  # File > Open example: a small finished schematic with its board placed (not routed)
        sch = getattr(examples, name)(self.lib)  # build the sheet
        board = examples.led_driver_board(sch, self.lib)  # board with the parts placed
        self._set_sch(sch)  # show the sheet
        self._set_pcb(board)  # show the board
        self._dirty |= {"sch", "pcb"}  # save both
        self.save_files()  # write the KiCad files
        self._refresh_panels()  # panels
        self._log(f"Example opened: {examples.EXAMPLES.get(name, name)}. Route it with Ctrl+W, or Route > Auto-route.")  # console

    def _project_copy(self, src: str) -> Path:  # copy an outside file (and its project file) into the project's pcb folder
        src_path = Path(src)  # chosen file
        dest = self.ctx.project.path("pcb") / src_path.name  # destination
        if src_path.resolve() != dest.resolve():  # not already there
            dest.parent.mkdir(parents=True, exist_ok=True)  # make the folder
            shutil.copy2(src_path, dest)  # copy it
            pro = src_path.with_suffix(".kicad_pro")  # rules live here
            if pro.exists() and not dest.with_suffix(".kicad_pro").exists():  # not copied yet
                shutil.copy2(pro, dest.with_suffix(".kicad_pro"))  # copy it too
        return dest  # project copy

    def import_sch(self, path: str | None = None) -> None:  # File > Open schematic
        path = path or QFileDialog.getOpenFileName(self, "Open KiCad schematic", "", "KiCad schematic (*.kicad_sch)")[0]  # pick a file
        if not path:  # cancelled
            return  # nothing
        dest = self._project_copy(path)  # copy into the project
        self._set_sch(Schematic.load(dest, self.lib))  # open it
        self.ctx.project.model.files["kicad_sch"] = self._rel(dest)  # remember it
        self.ctx.project.dirty = True  # unsaved project
        n = self.sync_model()  # parts into the model
        self.show_tab("Schematic")  # show it
        self.schematic.fit_all()  # zoom to it
        self._refresh_panels()  # panels
        self._log(f"Opened {dest.name}: {len(self.sch.parts())} parts, {len(self.sch.nets())} nets ({n} model changes)")  # console

    def import_pcb(self, path: str | None = None) -> None:  # File > Open board
        path = path or QFileDialog.getOpenFileName(self, "Open KiCad board", "", "KiCad board (*.kicad_pcb)")[0]  # pick a file
        if not path:  # cancelled
            return  # nothing
        dest = self._project_copy(path)  # copy into the project
        self._set_pcb(Board.load(dest, self.lib))  # open it
        self.ctx.project.model.files["kicad_pcb"] = self._rel(dest)  # remember it
        self.ctx.project.dirty = True  # unsaved project
        self.show_tab("PCB")  # show it
        self.board.fit_board()  # zoom to it
        self._refresh_panels()  # panels
        x0, y0, x1, y1 = self.pcb.bounds()  # size
        self._log(f"Board {dest.name}: {len(self.pcb.footprints)} footprints, {len(self.pcb.copper)} copper layers, {x1 - x0:.1f} x {y1 - y0:.1f} mm")  # console

    # ================================================================ checks
    def run_erc(self) -> list:  # electrical rules check (Axiom's own, plus KiCad's when kicad-cli 8+ is installed)
        self._clear_messages("ERC")  # old results
        found = self.sch.erc()  # own check
        doc = Path(self._paths()[0]).name  # document name
        for v in found:  # each violation
            self._message(v.severity.capitalize(), doc, f"ERC {v.rule}", v.message, v.at)  # Messages panel
            self.ctx.report(v.severity.capitalize(), f"ERC: {v.message}", "pcb")  # Problems dock
        self._kicad_check("erc")  # second opinion when possible
        self._log(f"ERC: {len([v for v in found if v.severity == 'error'])} error(s), {len([v for v in found if v.severity == 'warning'])} warning(s). Engine: Axiom ERC (KiCad-style rules).")  # console
        self.messages.scrollToBottom()  # show the newest
        return found  # results

    def run_drc(self) -> list:  # design rules check
        self._clear_messages("DRC")  # old results
        self.pcb.fill_zones()  # pours up to date first (like the familiar tool's repour before DRC)
        found = self.pcb.drc()  # own check
        doc = Path(self._paths()[1]).name  # document name
        for d in found:  # each result
            self._message(d.severity.capitalize(), doc, f"DRC {d.rule}", d.message, d.at)  # Messages panel
            self.ctx.report(d.severity.capitalize(), f"DRC: {d.message}", "pcb")  # Problems dock
        self.board.drc_markers = [d.at for d in found if d.at and d.rule != "unrouted"]  # green markers
        self.board.refresh()  # draw them
        self._kicad_check("drc")  # second opinion when possible
        self._log(f"DRC: {len(found)} item(s). Engine: Axiom DRC (Shapely geometry). {ACCURACY}")  # console
        return found  # results

    def _kicad_check(self, kind: str) -> None:  # KiCad's own ERC/DRC (kicad-cli 8 or newer)
        cli = kicad.KiCadCli(self.ctx.settings.engine_paths.get("kicad-cli"))  # adapter
        if not cli.available:  # not installed
            return  # own check only
        self.save_files()  # files up to date
        path = self._paths()[0 if kind == "erc" else 1]  # document
        if not path.exists():  # nothing saved yet
            return  # skip
        out = self.ctx.project.path(f"runs/{kind}.json")  # report path
        try:  # older kicad-cli has no erc/drc command
            getattr(cli, kind)(path, out)  # run it
            for severity, text in kicad.parse_check_report(out):  # each item
                self._message(severity.capitalize(), path.name, f"KiCad {kind.upper()}", text)  # Messages panel
        except Exception as exc:  # missing command or failure
            reason = str(exc).splitlines()[0][:120] if str(exc) else type(exc).__name__  # first line of the error
            if "positional arguments" in reason or "Usage:" in str(exc):  # KiCad 7 command line has no erc/drc
                reason = "this kicad-cli is older than KiCad 8 and has no command-line check"  # plain reason
            self._message("Info", path.name, f"KiCad {kind.upper()}", f"KiCad's own {kind.upper()} did not run ({reason}); Axiom's check above still applies.")  # explain

    def compile_project(self) -> None:  # Project > Compile: ERC and part sync (familiar compile step)
        self.save_files()  # write files
        n = self.sync_model()  # parts into the model
        self.run_erc()  # check
        self._log(f"Compiled: {len(self.sch.parts())} parts, {len(self.sch.nets())} nets, {n} model changes")  # console

    # ================================================================ links
    def update_pcb(self, confirm: bool = True) -> list:  # Design > Update PCB document (engineering change order)
        changes = self.pcb.update_from_schematic(self.sch, apply=False)  # preview
        if not changes:  # nothing to do
            self._log("Board already matches the schematic")  # console
            return []  # nothing
        if confirm and not self._confirm_eco(changes):  # user said no
            return []  # nothing applied
        self.board.begin()  # undo step
        applied = self.pcb.update_from_schematic(self.sch, apply=True)  # apply
        self.board.commit("Update PCB from schematic")  # record
        self._clear_messages("ECO")  # old results
        for c in applied:  # list them
            self._message("Info" if c.action != "skip" else "Warning", Path(self._paths()[1]).name, f"ECO {c.action}", f"{c.target}: {c.detail}")  # Messages panel
        self.show_tab("PCB")  # show the board
        self.board.fit(None)  # show the new parts beside the board
        self._log(f"Update PCB: {len([c for c in applied if c.action == 'add'])} added, {len([c for c in applied if c.action == 'update'])} updated, {len([c for c in applied if c.action == 'remove'])} removed")  # console
        return applied  # changes

    def _confirm_eco(self, changes) -> bool:  # engineering change order dialog (familiar Validate / Execute step)
        dlg = QDialog(self)  # dialog
        dlg.setWindowTitle("Engineering change order")  # title
        lay = QVBoxLayout(dlg)  # layout
        table = QTableWidget(len(changes), 3)  # changes
        table.setHorizontalHeaderLabels(["Action", "Affected", "Detail"])  # columns
        for r, c in enumerate(changes):  # each change
            for col, text in enumerate((c.action, c.target, c.detail)):  # cells
                table.setItem(r, col, QTableWidgetItem(text))  # cell
        table.resizeColumnsToContents()  # fit
        lay.addWidget(table)  # add
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)  # buttons
        buttons.button(QDialogButtonBox.Ok).setText("Execute changes")  # familiar wording
        buttons.accepted.connect(dlg.accept)  # ok
        buttons.rejected.connect(dlg.reject)  # cancel
        lay.addWidget(buttons)  # add
        dlg.resize(700, 400)  # size
        return dlg.exec() == QDialog.Accepted  # answer

    def simulate(self) -> str:  # Design > Simulate: send the schematic to Circuit simulation
        text, skipped = self.sch.spice(f"{self.ctx.project.model.name or 'Axiom'} schematic", ".op\n.tran 10u 10m")  # netlist
        from .circuit_sim import circuit_session  # shared circuit
        session = circuit_session(self.ctx)  # session
        session.netlist = text  # store
        session.changed.emit()  # tell instruments
        win = self.window()  # main window
        page = getattr(win, "pages", {}).get("sim") if win is not None else None  # simulation page if built
        if page is not None and hasattr(page, "set_netlist"):  # page exists
            page.set_netlist(text)  # show it there
        note = f" Not simulated (no model): {', '.join(skipped)}." if skipped else ""  # honest note
        self._log(f"Schematic sent to Circuit simulation ({len(self.sch.parts()) - len(skipped)} parts).{note}")  # console
        if skipped:  # tell the user in Messages too
            self._message("Warning", "Simulation", "SPICE", f"No simulation model for {', '.join(skipped)}; add Sim.Device/Sim.Params fields or a model to include them.")  # message
        self.ctx.open_in.emit("sim")  # switch to the simulation workspace
        return text  # netlist (for tests)

    def show_bom(self) -> list[dict]:  # Reports > Bill of materials
        rows = self.sch.bom()  # grouped rows
        self._clear_messages("BOM")  # old rows
        for r in rows:  # list them in Messages (Documents workspace has the full BOM tools)
            self._message("Info", "BOM", "BOM", f"{r['qty']} x {r['value']}  {r['footprint'] or '(no footprint)'}  [{', '.join(r['refs'])}]")  # row
        self._log(f"BOM: {len(rows)} line(s), {sum(r['qty'] for r in rows)} part(s). Open Documents and manufacturing for the full BOM, pick-and-place and drawings.")  # console
        return rows  # rows

    def show_netlist(self) -> dict:  # Reports > Netlist
        nl = self.sch.netlist()  # nets
        self._clear_messages("NET")  # old rows
        for name, pins in nl.items():  # each net
            self._message("Info", "Netlist", "NET", f"{name}: {' '.join(f'{r}.{p}' for r, p in pins)}")  # row
        return nl  # nets

    def push_to_cad(self) -> Path | None:  # Tools > Push board to Mechanical CAD
        self._dirty.add("pcb")  # make sure the board file is current (CAD reads the outline from it)
        self.save_files()  # write
        out = self.ctx.project.path("cad/board.step")  # STEP path
        cli = kicad.KiCadCli(self.ctx.settings.engine_paths.get("kicad-cli"))  # KiCad gives real 3D models
        engine = "Axiom STEP writer (board and part boxes)"  # default engine
        try:  # KiCad first when installed
            if cli.available:  # installed
                cli.step(self._paths()[1], out)  # full STEP
                engine = "KiCad (kicad-cli) STEP export"  # engine used
            else:  # not installed
                board3d.export_step(self.pcb, out, "PCB")  # own STEP
        except Exception as exc:  # KiCad failed: fall back
            board3d.export_step(self.pcb, out, "PCB")  # own STEP
            self._message("Warning", "CAD", "STEP", f"KiCad STEP export failed ({str(exc).splitlines()[0][:100]}); used Axiom's simple STEP instead")  # explain
        m = self.ctx.project.model  # model
        m.files["board_step"] = self._rel(out)  # CAD picks it up
        m.changed.emit("files", "board_step")  # tell listeners
        self._log(f"Board pushed to Mechanical CAD: {out.name}. Engine: {engine}.")  # console
        return out  # file

    def export_step(self) -> Path | None:  # File > Export STEP
        return self.push_to_cad()  # same output

    def export_gerbers(self) -> None:  # File > Export Gerbers (needs KiCad)
        self.save_files()  # current files
        try:  # may fail
            out = kicad.KiCadCli(self.ctx.settings.engine_paths.get("kicad-cli")).gerbers(self._paths()[1], self.ctx.project.path("runs/gerbers"))  # export
            self._log(f"Gerbers and drill files written to {out}. Engine: KiCad (kicad-cli).")  # console
        except Exception as exc:  # any failure
            self.ctx.report("Error", f"Gerber export needs KiCad's kicad-cli: {exc}", "pcb")  # Problems

    def write_back(self) -> None:  # model changes (renamed signals, values) back into the schematic file
        self.save_files()  # current file first
        rel = self.ctx.project.model.files.get("kicad_sch")  # schematic path
        if not rel:  # none yet
            self.ctx.report("Warning", "No schematic in this project yet", "pcb")  # explain
            return  # nothing
        changes = kicad.export_to_schematic(self.ctx.project, self.ctx.project.path(rel))  # write back
        kicad.remember_label_names(self.ctx.project)  # new baseline
        self._set_sch(Schematic.load(self.ctx.project.path(rel), self.lib))  # reload
        self._log(f"Wrote {len(changes)} change(s) to {rel}: " + "; ".join(changes[:10]))  # console

    def repour(self) -> None:  # Tools > Repour
        self.board.repour()  # fill again

    def pour_gnd(self) -> None:  # Tools > Pour GND on the bottom layer
        self.show_tab("PCB")  # board
        self.board.pour_board("GND", self.pcb.copper[-1])  # whole board

    def stack_2(self) -> None:  # 2 copper layers
        self._set_stack(2)  # change

    def stack_4(self) -> None:  # 4 copper layers
        self._set_stack(4)  # change

    def _set_stack(self, n: int) -> None:  # change the copper layer count
        self.board.begin()  # undo step
        self.pcb.copper = ["F.Cu", "B.Cu"] if n == 2 else ["F.Cu", "In1.Cu", "In2.Cu", "B.Cu"]  # stack
        self.pcb.tracks = [t for t in self.pcb.tracks if t.layer in self.pcb.copper]  # drop tracks on removed layers
        self.pcb.zones = [z for z in self.pcb.zones if z.layer in self.pcb.copper]  # drop pours on removed layers
        self.board.visible |= set(self.pcb.copper)  # show them
        self.board.commit(f"{n}-layer stack")  # record
        self._fill_layer_tabs()  # tabs

    def show_rules(self) -> None:  # Design > Rules: show the rules in the Properties panel
        self.board.selected = []  # nothing selected
        self.show_tab("PCB")  # board
        self._show_properties([])  # board properties include the rules
        self.right_tabs.setCurrentIndex(0)  # Properties tab

    def cross_probe(self, ref: str) -> None:  # select a part in both documents
        a = self.schematic.select_ref(ref)  # schematic
        b = self.board.select_ref(ref)  # board
        self.ctx.project.selection.set([SelectionItem("part", ref, ref)])  # app-wide selection
        if not a and not b:  # nowhere
            self._status_text(f"{ref} not found")  # explain

    def highlight_net(self, net: str | None) -> None:  # show a net in both documents
        self.schematic.highlight_net = net  # schematic
        self.schematic.rebuild()  # redraw
        kicad_name = next((n.kicad_name for n in self.sch.nets() if n.name == net), net)  # board uses KiCad names
        self.board.highlight_net = kicad_name  # board
        self.board.item.update()  # redraw

    def activated(self, carried: SelectionItem | None) -> None:  # arrived with a carried selection
        if carried and carried.kind == "part":  # a part was carried
            self.cross_probe(carried.label)  # show it

    # ================================================================ panels
    def _refresh_panels(self) -> None:  # project tree, components and nets lists, pin map
        sch_path, pcb_path = self._paths()  # documents
        self.tree.clear()  # project tree
        root = QTreeWidgetItem(self.tree, [sch_path.with_suffix(".kicad_pro").name])  # project
        src = QTreeWidgetItem(root, ["Source Documents"])  # documents
        QTreeWidgetItem(src, [sch_path.name]).setData(0, Qt.UserRole, "Schematic")  # schematic
        QTreeWidgetItem(src, [pcb_path.name]).setData(0, Qt.UserRole, "PCB")  # board
        libs = QTreeWidgetItem(root, ["Libraries"])  # libraries
        QTreeWidgetItem(libs, ["Axiom built-in parts and footprints"])  # built-in
        QTreeWidgetItem(libs, [f"KiCad libraries ({len(self.lib.libraries()) - 2} symbol libraries)" if self.lib.kicad_available else "KiCad libraries not found (install KiCad for the full library)"])  # KiCad
        self.tree.expandAll()  # open
        parts = self.sch.parts()  # parts
        self.sch_table.setRowCount(0)  # clear
        for s in parts:  # each part
            r = self.sch_table.rowCount()  # next row
            self.sch_table.insertRow(r)  # add
            for c, text in enumerate((s.ref, s.value, s.footprint, s.lib_id)):  # cells
                self.sch_table.setItem(r, c, QTableWidgetItem(text))  # cell
        self.net_list.clear()  # nets
        for n in self.sch.nets():  # each net
            if len(n.pins) < 2 and not n.named:  # skip unconnected pins
                continue  # next
            it = QListWidgetItem(f"{n.name}  ({len(n.pins)})")  # name and pin count
            it.setData(Qt.UserRole, n.name)  # net name
            self.net_list.addItem(it)  # add
        if self.comp_list.count() == 0:  # first fill
            self._fill_components()  # components
        self._refresh_pin_map()  # pins
        if self.tabs.tabText(self.tabs.currentIndex()) == "3D":  # 3D visible
            self._refresh_3d()  # rebuild

    def _fill_components(self) -> None:  # Components panel list
        lib = self.lib_combo.currentText()  # chosen library
        text = self.comp_search.text().strip()  # search
        if text:  # search everywhere (or in one library)
            ids = [i for i in self.lib.search(text) if lib == "All libraries" or i.startswith(lib + ":")]  # matches
        elif lib == "All libraries":  # browse built-ins first
            ids = [f"Axiom:{n}" for n in self.lib.names("Axiom")] + [f"power:{n}" for n in self.lib.names("power")]  # built-ins
        else:  # one library
            ids = [f"{lib}:{n}" for n in self.lib.names(lib)]  # its parts
        self.comp_list.clear()  # clear
        for i in ids[:500]:  # limit
            self.comp_list.addItem(i)  # add

    def _component_chosen(self, item) -> None:  # show details and preview of a part
        if item is None:  # nothing
            return  # done
        sym = self.lib.symbol(item.text())  # parse it
        if sym is None:  # unknown
            self.comp_info.setText("Not found")  # explain
            return  # done
        self.comp_info.setText(f"{sym.description or sym.lib_id}\nFootprint: {sym.props.get('Footprint') or '(choose one in Properties)'}\nPins: {len(sym.pins)}")  # details
        doc = Schematic(self.lib)  # scratch sheet
        doc.place(sym.lib_id, 0, 0)  # the part
        self.comp_preview.doc = doc  # show it
        self.comp_preview.rebuild()  # draw
        self.comp_preview.fit_all()  # zoom

    def place_selected_component(self) -> bool:  # Place button / double-click
        item = self.comp_list.currentItem()  # chosen part
        if item is None:  # nothing chosen
            self._status_text("Choose a part in the Components panel first")  # explain
            return False  # nothing
        self.show_tab("Schematic")  # schematic
        return self.schematic.start_place(item.text())  # ghost follows the pointer

    def _refresh_pin_map(self) -> None:  # MCU pin map from the shared model (live levels while debugging)
        m = self.ctx.project.model  # model
        self.pin_table.setRowCount(0)  # clear
        for pin in sorted(m.pins, key=lambda p: p.pin):  # each assignment
            part, sig = m.parts.get(pin.part_id), m.signals.get(pin.signal_id)  # MCU and signal
            r = self.pin_table.rowCount()  # next row
            self.pin_table.insertRow(r)  # add
            live = self.live.get(sig.name) if sig else None  # live level
            live_text = f"{'● HIGH' if live[0] else '○ low'}" if live else ""  # shape plus word
            for c, text in enumerate((part.designator if part else "?", pin.pin, sig.name if sig else "?", pin.function, live_text)):  # cells
                self.pin_table.setItem(r, c, QTableWidgetItem(text))  # cell

    def _live_pins(self, states: dict) -> None:  # debugger read new pin levels
        self.live = dict(states)  # keep them
        self._refresh_pin_map()  # redraw

    def _refresh_3d(self) -> None:  # rebuild the 3D board
        self.view3d.clear()  # empty
        for tris, colour in board3d.board_meshes(self.pcb):  # each group
            if tris:  # something to draw
                self.view3d.add_body(tris, colour)  # add it

    def _project_double(self, item: QTreeWidgetItem) -> None:  # open a document from the Projects panel
        tab = item.data(0, Qt.UserRole)  # tab name
        if tab:  # a document
            self.show_tab(tab)  # show it

    def _layer_tab_changed(self, i: int) -> None:  # bottom layer tab clicked
        if 0 <= i < len(self.layer_ids):  # valid
            lid = self.layer_ids[i]  # layer
            if lid.endswith(".Cu"):  # copper: becomes the current layer
                self.board.set_layer(lid)  # switch
            else:  # overlays and outline: toggle visibility
                self.board.visible ^= {lid}  # flip
                self.board.refresh()  # repaint

    # ================================================================ properties
    def _show_properties(self, items: list) -> None:  # fill the Properties panel for the selection (or the document)
        while self.props_form.rowCount():  # clear old rows
            self.props_form.removeRow(0)  # remove
        it = items[0] if items else None  # first item
        if isinstance(it, SchSymbol):  # a schematic part
            self._sym_props(it)  # its fields
        elif isinstance(it, NetLabel):  # a label
            self._edit_row("Net name", it.text, lambda v: self._sch_set(lambda: setattr(it, "text", v), "Rename label"))  # name
        elif isinstance(it, str):  # the label being placed (Tab)
            self._edit_row("Net name", it, lambda v: setattr(self.schematic, "label_text", v))  # next label name
        elif isinstance(it, Wire):  # a wire
            net = self.sch.net_at(it.a)  # its net
            self.props_form.addRow("Net", QLabel(net.name if net else "-"))  # read-only
        elif isinstance(it, Footprint):  # a board part
            self._fp_props(it)  # its fields
        elif isinstance(it, Track):  # a track
            self._num_row("Width (mm)", it.width, lambda v: self._pcb_set(lambda: setattr(it, "width", v), "Track width"))  # width
            self.props_form.addRow("Layer", QLabel(LAYER_TITLES.get(it.layer, it.layer)))  # layer
            self.props_form.addRow("Net", QLabel(it.net or "-"))  # net
        elif isinstance(it, Via):  # a via
            self._num_row("Diameter (mm)", it.size, lambda v: self._pcb_set(lambda: setattr(it, "size", v), "Via size"))  # size
            self._num_row("Hole (mm)", it.drill, lambda v: self._pcb_set(lambda: setattr(it, "drill", v), "Via drill"))  # drill
            self.props_form.addRow("Net", QLabel(it.net or "-"))  # net
        elif isinstance(it, Zone):  # a pour
            self._edit_row("Net", it.net, lambda v: self._pcb_set(lambda: (setattr(it, "net", v), self.pcb.fill_zones()), "Pour net"))  # net
            self._num_row("Clearance (mm)", it.clearance, lambda v: self._pcb_set(lambda: (setattr(it, "clearance", v), self.pcb.fill_zones()), "Pour clearance"))  # gap
            self._num_row("Priority", it.priority, lambda v: self._pcb_set(lambda: (setattr(it, "priority", int(v)), self.pcb.fill_zones()), "Pour priority"), 0, 10, 0)  # order
            self.props_form.addRow("Layer", QLabel(LAYER_TITLES.get(it.layer, it.layer)))  # layer
        elif it == "route":  # routing properties (Tab while routing)
            self._num_row("Track width (mm)", self.board.width, lambda v: setattr(self.board, "width", v))  # width
            mode = QComboBox()  # conflict mode
            mode.addItems(["walkaround", "stop", "ignore"])  # modes
            mode.setCurrentText(self.board.conflict)  # current
            mode.currentTextChanged.connect(lambda t: setattr(self.board, "conflict", t))  # change
            self.props_form.addRow("Conflict mode", mode)  # row
        elif self.shortcut_context() == "board":  # nothing selected on the board: rules
            self._rules_props()  # rules
        else:  # nothing selected on the schematic: sheet
            paper = QComboBox()  # sheet size
            paper.addItems(["A4", "A3", "A2"])  # sizes
            paper.setCurrentText(self.sch.paper)  # current
            paper.currentTextChanged.connect(lambda t: self._sch_set(lambda: setattr(self.sch, "paper", t), "Sheet size"))  # change
            self.props_form.addRow("Sheet size", paper)  # row
            self._edit_row("Title", self.sch.title, lambda v: self._sch_set(lambda: setattr(self.sch, "title", v), "Title"))  # title
            self.props_form.addRow("Grid", QLabel(f"{self.schematic.grid} mm (50 mil)"))  # grid

    def _sym_props(self, s: SchSymbol) -> None:  # schematic part fields
        ghost = s is self.schematic.ghost_sym  # the part being placed
        apply = (lambda f: f()) if ghost else (lambda f, n="Edit part": self._sch_set(f, n))  # ghosts change directly
        self._edit_row("Designator", s.ref, lambda v: apply(lambda: s.set("Reference", v)))  # reference
        self._edit_row("Comment", s.value, lambda v: apply(lambda: s.set("Value", v)))  # value (familiar name)
        fp = self._edit_row("Footprint", s.footprint, lambda v: apply(lambda: s.set("Footprint", v)))  # footprint
        names = [f"{lib}:{n}" for lib in self.lib.footprint_libraries() if lib in ("Resistor_SMD", "Capacitor_SMD", "LED_SMD", "Inductor_SMD", "Diode_SMD", "Package_TO_SOT_SMD", "Package_SO", "Connector_PinHeader_2.54mm", "Package_DFN_QFN", "Package_QFP", "MountingHole") for n in self.lib.footprint_names(lib)]  # common footprints for completion
        comp = QCompleter(names, fp)  # completion
        comp.setCaseSensitivity(Qt.CaseInsensitive)  # any case
        comp.setFilterMode(Qt.MatchContains)  # anywhere in the name
        fp.setCompleter(comp)  # attach
        self.props_form.addRow("Library", QLabel(s.lib_id))  # library id
        rot = QComboBox()  # rotation
        rot.addItems(["0", "90", "180", "270"])  # angles
        rot.setCurrentText(str(int(s.rot)))  # current
        rot.currentTextChanged.connect(lambda t: apply(lambda: [self.sch.rotate(s) for _ in range(((int(t) - int(s.rot)) // 90) % 4)]))  # turn to the angle
        self.props_form.addRow("Rotation", rot)  # row
        bom = QCheckBox("In BOM")  # flag
        bom.setChecked(s.in_bom)  # current
        bom.toggled.connect(lambda v: apply(lambda: setattr(s, "in_bom", v)))  # change
        self.props_form.addRow("", bom)  # row
        dnp = QCheckBox("Do not populate")  # flag
        dnp.setChecked(s.dnp)  # current
        dnp.toggled.connect(lambda v: apply(lambda: setattr(s, "dnp", v)))  # change
        self.props_form.addRow("", dnp)  # row

    def _fp_props(self, f: Footprint) -> None:  # board part fields
        self.props_form.addRow("Designator", QLabel(f.ref))  # from the schematic
        self.props_form.addRow("Comment", QLabel(f.value))  # from the schematic
        self.props_form.addRow("Footprint", QLabel(f.lib_id))  # footprint
        self._num_row("X (mm)", f.x, lambda v: self._pcb_set(lambda: setattr(f, "x", v), "Move"), -1000, 1000)  # x
        self._num_row("Y (mm)", f.y, lambda v: self._pcb_set(lambda: setattr(f, "y", v), "Move"), -1000, 1000)  # y
        self._num_row("Rotation", f.rot, lambda v: self._pcb_set(lambda: self.pcb.rotate(f, (v - f.rot) % 360), "Rotate"), 0, 359, 0)  # angle
        side = QComboBox()  # side
        side.addItems(["Top", "Bottom"])  # sides
        side.setCurrentIndex(0 if f.layer == "F.Cu" else 1)  # current
        side.currentIndexChanged.connect(lambda i: self._pcb_set(lambda: self.pcb.flip(f) if (i == 1) != (f.layer == "B.Cu") else None, "Flip"))  # flip
        self.props_form.addRow("Layer", side)  # row
        lock = QCheckBox("Locked")  # flag
        lock.setChecked(f.locked)  # current
        lock.toggled.connect(lambda v: self._pcb_set(lambda: setattr(f, "locked", v), "Lock"))  # change
        self.props_form.addRow("", lock)  # row

    def _rules_props(self) -> None:  # board design rules (saved in the .kicad_pro like KiCad)
        r: Rules = self.pcb.rules  # rules
        for label, attr in (("Clearance (mm)", "clearance"), ("Track width (mm)", "track_width"), ("Min track width (mm)", "min_track_width"), ("Via diameter (mm)", "via_size"), ("Via hole (mm)", "via_drill"), ("Min via ring (mm)", "min_via_annular"), ("Min hole (mm)", "min_hole"), ("Board edge clearance (mm)", "edge_clearance")):  # each rule
            self._num_row(label, getattr(r, attr), lambda v, a=attr: self._pcb_set(lambda: setattr(r, a, v), "Rules"))  # row
        self.props_form.addRow("Copper layers", QLabel(", ".join(LAYER_TITLES.get(l, l) for l in self.pcb.copper)))  # stack
        x0, y0, x1, y1 = self.pcb.bounds()  # size
        self.props_form.addRow("Board size", QLabel(f"{x1 - x0:.1f} x {y1 - y0:.1f} mm, {self.pcb.thickness} mm thick"))  # size
        note = QLabel(ACCURACY)  # limits
        note.setWordWrap(True)  # wrap
        self.props_form.addRow(note)  # row

    def _edit_row(self, label: str, value: str, on_done) -> QLineEdit:  # one text property
        e = QLineEdit(value)  # editor
        e.editingFinished.connect(lambda: on_done(e.text()) if e.text() != value else None)  # apply on Enter or focus out
        self.props_form.addRow(label, e)  # row
        return e  # editor

    def _num_row(self, label: str, value: float, on_done, lo: float = 0.0, hi: float = 100.0, decimals: int = 3) -> QDoubleSpinBox:  # one number property
        sp = QDoubleSpinBox()  # editor
        sp.setRange(lo, hi)  # range
        sp.setDecimals(decimals)  # precision
        sp.setValue(value)  # current
        sp.editingFinished.connect(lambda: on_done(sp.value()) if abs(sp.value() - value) > 1e-9 else None)  # apply
        self.props_form.addRow(label, sp)  # row
        return sp  # editor

    def _sch_set(self, change, name: str) -> None:  # one schematic property change as an undo step
        self.schematic.begin()  # before
        change()  # change it
        self.schematic.commit(name)  # record and redraw

    def _pcb_set(self, change, name: str) -> None:  # one board property change as an undo step
        self.board.begin()  # before
        change()  # change it
        self.board.commit(name)  # record and redraw

    # ================================================================ messages and status
    def _message(self, cls: str, doc: str, source: str, text: str, at=None) -> None:  # one row in the Messages panel
        r = self.messages.rowCount()  # next row
        self.messages.insertRow(r)  # add
        for c, value in enumerate((cls, doc, source, text, datetime.datetime.now().strftime("%H:%M:%S"))):  # cells
            item = QTableWidgetItem(value)  # cell
            if c == 0:  # class column colour
                item.setForeground(QColor("#E5484D" if cls == "Error" else "#F8C46A" if cls == "Warning" else "#A9B1BF"))  # colour
            self.messages.setItem(r, c, item)  # cell
        self.messages.item(r, 0).setData(Qt.UserRole, at)  # place to jump to
        self.messages_rows.append((cls, doc, source, text, at))  # keep it

    def _clear_messages(self, prefix: str) -> None:  # remove rows of one kind (ERC, DRC, ECO, BOM)
        for r in reversed(range(self.messages.rowCount())):  # bottom up
            src = self.messages.item(r, 2).text() if self.messages.item(r, 2) else ""  # source
            if src.startswith(prefix) or src.startswith(f"KiCad {prefix}"):  # same kind
                self.messages.removeRow(r)  # remove
        self.messages_rows = [m for m in self.messages_rows if not (m[2].startswith(prefix) or m[2].startswith(f"KiCad {prefix}"))]  # keep the rest

    def _message_double(self, row: int, _col: int) -> None:  # jump to a message's place
        at = self.messages.item(row, 0).data(Qt.UserRole)  # place
        src = self.messages.item(row, 2).text()  # source
        if not at:  # no place
            return  # nothing
        if src.startswith("ERC"):  # schematic
            self.show_tab("Schematic")  # tab
            self.schematic.centre_on_mm(*at)  # go there
        else:  # board
            self.show_tab("PCB")  # tab
            self.board.centre_on_mm(*at)  # go there

    def _cursor(self, x: float, y: float) -> None:  # status bar position
        grid = self.schematic.grid if self.shortcut_context() == "schematic" else self.board.grid  # grid
        layer = "" if self.shortcut_context() == "schematic" else f"   Layer: {LAYER_TITLES.get(self.board.layer)}"  # layer
        self.status.setText(f"X: {x:.2f} mm   Y: {y:.2f} mm   Grid: {grid} mm{layer}")  # text

    def _status_text(self, text: str) -> None:  # tool hints
        self.status.setText(text)  # show

    def _log(self, text: str) -> None:  # console line
        self.ctx.log(text)  # Console dock
