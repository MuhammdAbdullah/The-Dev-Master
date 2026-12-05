"""Hardware Link workspace: connect the factory scene to a real PLC or I/O module.

Modes: Simulation only, Hardware-in-the-loop (a real PLC controls the simulated factory) and
Monitor (read a real machine, never write). Protocols: Modbus TCP server (the PLC polls Axiom),
Modbus TCP/RTU client, Siemens S7 (Snap7), OPC UA, EtherNet/IP and a built-in fake device.
The I/O mapping table joins each scene signal to its device address, its PLC address and its
place in the electrical drawing. Best-effort network timing; the simulated E-stop is logic only.
Tested against fakes, local Modbus/S7/OPC UA servers and a local OpenPLC runtime, not real PLCs yet.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

from typing import Any  # loose typing for values

from PySide6.QtCore import Qt, QTimer  # constants and timer
from PySide6.QtGui import QColor  # cell colours
from PySide6.QtWidgets import (QButtonGroup, QCheckBox, QComboBox, QDoubleSpinBox, QFormLayout,  # widgets
                               QGroupBox, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit,  # more widgets
                               QPushButton, QRadioButton, QSpinBox, QTableWidget,  # more widgets
                               QTableWidgetItem, QTreeWidgetItem, QWidget)  # more widgets

from ..engines import hw_link  # link engine
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .factory_cell import session_for  # shared PLC/factory session

STATE_STYLE = {  # banner colours by state (text also says the state, so colour is never the only cue)
    "disconnected": ("#262B33", "#E6E9EF"),  # grey: simulation only
    "connected": ("#14532D", "#DCFCE7"),  # green: linked
    "lost": ("#7F1D1D", "#FEE2E2"),  # red: link lost, safe values in use
}  # end of styles

COLUMNS = ["On", "Tag", "Direction", "Type", "Device address", "PLC address", "Electrical ref", "Safe value", "Live value"]  # table columns
EDITABLE = {0, 4, 7}  # enabled, device address and safe value can be edited


def banner_text(link: hw_link.HardwareLink) -> str:  # one line that always says mode and state in words
    mode = hw_link.MODE_TITLES.get(link.mode, link.mode)  # mode name
    state = {"disconnected": "NOT CONNECTED", "connected": "CONNECTED", "lost": "LINK LOST (safe values)"}.get(link.state, link.state.upper())  # state words
    return f"{mode}  |  {state}  |  {link.message}"  # banner line


class LinkBadge(QWidget):  # small status + Disconnect button for any toolbar (Factory, PLC, Hardware Link)
    """Always visible; the Disconnect button is enabled whenever real hardware is linked."""  # class purpose

    def __init__(self, session: Any, parent: QWidget | None = None) -> None:  # build
        super().__init__(parent)  # Qt setup
        self.session = session  # shared session
        row = QHBoxLayout(self)  # layout
        row.setContentsMargins(0, 0, 0, 0)  # tight
        self.label = QLabel()  # status words
        row.addWidget(self.label)  # add
        self.button = QPushButton("Disconnect")  # the always-visible Disconnect
        self.button.setStyleSheet("QPushButton{background:#B91C1C;color:white;font-weight:bold;padding:2px 10px}QPushButton:disabled{background:#4B5563;color:#9CA3AF}")  # red
        self.button.setToolTip("Disconnect real hardware: safe sensor values are sent first, then the link closes")  # help
        self.button.clicked.connect(self.disconnect)  # action
        row.addWidget(self.button)  # add
        session.link.listeners.append(lambda _l: self.refresh())  # follow state changes
        self.refresh()  # first fill

    def disconnect(self) -> None:  # button
        self.session.disconnect_hardware()  # safe values, close, scene back to simulation
        self.refresh()  # update

    def refresh(self) -> None:  # update words and button
        link = self.session.link  # link
        words = {"disconnected": "HW: simulation only", "connected": f"HW: {hw_link.MODE_TITLES.get(link.mode, link.mode)}", "lost": "HW: LINK LOST"}.get(link.state, link.state)  # short words
        bg, fg = STATE_STYLE.get(link.state, STATE_STYLE["disconnected"])  # colours
        self.label.setText(words)  # text
        self.label.setStyleSheet(f"background:{bg};color:{fg};padding:2px 8px;border-radius:3px")  # style
        self.button.setEnabled(link.active)  # usable when linked


class IoMapTable(QTableWidget):  # the I/O mapping table, reused by the PLC and electrical workspaces
    """One row per shared signal: device address, PLC address and electrical reference side by side."""  # class purpose

    def __init__(self, session: Any, editable: bool = True) -> None:  # build
        super().__init__(0, len(COLUMNS))  # columns
        self.session = session  # shared session
        self.editable = editable  # edits allowed here?
        self.setHorizontalHeaderLabels(COLUMNS)  # headers
        self.verticalHeader().setVisible(False)  # no row numbers
        self.horizontalHeader().setStretchLastSection(True)  # fill
        self._filling = False  # guard against edit signals while filling
        self.itemChanged.connect(self._edited)  # edits back to the map

    def fill(self) -> None:  # rebuild every row from the session map
        self._filling = True  # guard
        pts = self.session.link.io_map.points  # rows
        self.setRowCount(len(pts))  # size
        for r, p in enumerate(pts):  # each row
            on = QTableWidgetItem()  # enabled check box
            on.setFlags(Qt.ItemIsUserCheckable | Qt.ItemIsEnabled if self.editable else Qt.ItemIsEnabled)  # checkable when editable
            on.setCheckState(Qt.Checked if p.enabled else Qt.Unchecked)  # state
            self.setItem(r, 0, on)  # set
            safe = "" if p.safe is None else str(p.safe)  # safe value text (blank = FALSE / 0)
            cells = [p.tag, "PLC input (sensor)" if p.direction == "sensor" else "PLC output (actuator)", p.type, p.address, p.plc_address, p.wiring, safe, ""]  # texts
            for c, text in enumerate(cells, start=1):  # each cell
                item = QTableWidgetItem(text)  # cell
                if c not in EDITABLE or not self.editable:  # read-only cells
                    item.setFlags(item.flags() & ~Qt.ItemIsEditable)  # lock
                self.setItem(r, c, item)  # set
        self._filling = False  # done
        self.resizeColumnsToContents()  # full electrical references and addresses
        self.update_live()  # live column

    def update_live(self) -> None:  # live values column (blank while not linked)
        values = self.session.link.values if self.session.link.active else {}  # live values only when linked
        self._filling = True  # guard
        for r, p in enumerate(self.session.link.io_map.points):  # each row
            item = self.item(r, 8)  # live cell
            if item is None:  # not filled yet
                continue  # skip
            v = values.get(p.tag)  # value
            item.setText("" if v is None else str(v))  # text
            item.setForeground(QColor("#4ADE80") if v is True or (isinstance(v, int) and not isinstance(v, bool) and v) else QColor("#A9B1BF"))  # bright when on
        self._filling = False  # done

    def _edited(self, item: QTableWidgetItem) -> None:  # table edit -> mapping
        if self._filling or not self.editable:  # our own fill
            return  # ignore
        pts = self.session.link.io_map.points  # rows
        if item.row() >= len(pts):  # out of range
            return  # ignore
        p = pts[item.row()]  # row
        if item.column() == 0:  # enabled
            p.enabled = item.checkState() == Qt.Checked  # store
        elif item.column() == 4:  # device address
            p.address = item.text().strip()  # store
        elif item.column() == 7:  # safe value
            text = item.text().strip()  # text
            if not text:  # blank
                p.safe = None  # FALSE / 0
            elif p.type == "BOOL":  # boolean
                p.safe = text.lower() in ("1", "true", "on", "yes")  # parse
            else:  # number
                try:  # parse
                    p.safe = int(float(text))  # integer value
                except ValueError:  # not a number
                    p.safe = None  # fall back to 0


class Workspace(WorkspaceWidget):  # the Hardware Link workspace
    """Tree: protocols. Canvas: status banner, mode, actions and the I/O table. Inspector: settings, limits, log."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.session = session_for(self.ctx.project)  # shared session (same link object as Factory and PLC)
        self.link = self.session.link  # hardware link
        self._build_tree()  # protocol list
        self._build_canvas()  # banner, modes, table
        self._build_inspector()  # settings and log
        self.link.listeners.append(lambda _l: self.refresh())  # follow state changes
        stop = getattr(self.ctx, "stop_all", None)  # top-bar STOP ALL event, if this build has it
        if stop is not None and hasattr(stop, "connect"):  # a Qt signal
            stop.connect(self.session.disconnect_hardware)  # STOP ALL also disconnects hardware
        self.timer = QTimer(self)  # live refresh
        self.timer.timeout.connect(self._tick)  # handler
        self.timer.start(200)  # five times a second
        self.load_settings()  # fill the forms from the endpoint
        self.refresh()  # first fill

    # ---- layout ---------------------------------------------------------------
    def _build_tree(self) -> None:  # protocols on the left
        self.tree.setHeaderLabel("Connection type")  # header
        groups = {"server": QTreeWidgetItem(["The PLC polls Axiom"]), "client": QTreeWidgetItem(["Axiom polls the device"])}  # by role
        for g in groups.values():  # each group
            self.tree.addTopLevelItem(g)  # add
        for p in hw_link.PROTOCOLS:  # each protocol
            item = QTreeWidgetItem([p.title])  # row
            item.setData(0, Qt.UserRole, p.id)  # id
            groups.get(p.role, groups["client"]).addChild(item)  # under its role
        self.tree.expandAll()  # open
        self.tree.itemClicked.connect(lambda it, _c: it.data(0, Qt.UserRole) and self.set_protocol(it.data(0, Qt.UserRole)))  # pick

    def _build_canvas(self) -> None:  # centre: banner, mode, actions, table
        self.banner = QLabel()  # big status line
        self.banner.setWordWrap(True)  # wrap long messages
        self.canvas_layout.addWidget(self.banner)  # top
        modes = QHBoxLayout()  # mode row
        modes.addWidget(QLabel("Mode"))  # label
        self.mode_group = QButtonGroup(self)  # exclusive
        self.mode_buttons: dict[str, QRadioButton] = {}  # by mode id
        for m in hw_link.MODES:  # each mode
            b = QRadioButton(hw_link.MODE_TITLES[m])  # button
            self.mode_group.addButton(b)  # exclusive
            self.mode_buttons[m] = b  # keep
            modes.addWidget(b)  # add
        self.mode_buttons["sim"].setChecked(True)  # default
        modes.addStretch(1)  # push left
        self.canvas_layout.addLayout(modes)  # add
        acts = QHBoxLayout()  # action row
        self.test_btn = QPushButton("Test connection")  # read-only test
        self.test_btn.clicked.connect(self.test_connection)  # action
        self.connect_btn = QPushButton("Connect")  # connect in the chosen mode
        self.connect_btn.clicked.connect(self.connect_link)  # action
        self.badge = LinkBadge(self.session)  # status + always-visible red Disconnect
        self.rebuild_btn = QPushButton("Rebuild map")  # fresh map from scene, PLC tags and drawing
        self.rebuild_btn.clicked.connect(self.rebuild_map)  # action
        self.save_btn = QPushButton("Save")  # write mapping and settings
        self.save_btn.clicked.connect(self.save)  # action
        for w in (self.test_btn, self.connect_btn, self.rebuild_btn, self.save_btn):  # left group
            acts.addWidget(w)  # add
        acts.addStretch(1)  # gap
        acts.addWidget(self.badge)  # Disconnect on the right, always visible
        self.canvas_layout.addLayout(acts)  # add
        self.table = IoMapTable(self.session)  # I/O mapping table
        self.canvas_layout.addWidget(QLabel("I/O mapping: scene signal, real device address, PLC address and electrical drawing reference"))  # title
        self.canvas_layout.addWidget(self.table, 1)  # fill
        self.unmapped = QLabel()  # signals the hardware will not see
        self.unmapped.setWordWrap(True)  # wrap
        self.canvas_layout.addWidget(self.unmapped)  # under the table

    def _build_inspector(self) -> None:  # right: settings form, limits, log
        box = QGroupBox("Connection settings")  # settings
        form = QFormLayout(box)  # form
        self.proto = QComboBox()  # protocol picker
        for p in hw_link.PROTOCOLS:  # each protocol
            self.proto.addItem(p.title, p.id)  # entry
        self.proto.currentIndexChanged.connect(lambda _i: self.set_protocol(self.proto.currentData()))  # pick
        form.addRow("Protocol", self.proto)  # row
        self.host = QLineEdit()  # IP or host
        self.port = QSpinBox()  # TCP port
        self.port.setRange(0, 65535)  # range
        self.unit = QSpinBox()  # Modbus unit id
        self.unit.setRange(0, 255)  # range
        self.rack = QSpinBox()  # S7 rack
        self.rack.setRange(0, 7)  # range
        self.slot = QSpinBox()  # S7 slot
        self.slot.setRange(0, 31)  # range
        self.serial = QLineEdit()  # COM port
        self.baud = QComboBox()  # serial speed
        for b in (9600, 19200, 38400, 57600, 115200):  # common speeds
            self.baud.addItem(str(b), b)  # entry
        self.url = QLineEdit()  # OPC UA endpoint
        self.path = QLineEdit()  # EtherNet/IP path
        self.timeout = QDoubleSpinBox()  # link-loss timeout
        self.timeout.setRange(0.1, 10.0)  # range
        self.timeout.setSuffix(" s")  # unit
        self.rows = {"host": ("IP address / host", self.host), "port": ("Port (0 = usual)", self.port), "unit": ("Unit id", self.unit),  # field rows
                     "rack": ("Rack", self.rack), "slot": ("Slot", self.slot), "serial": ("Serial port", self.serial),  # more rows
                     "baud": ("Baud", self.baud), "url": ("OPC UA endpoint", self.url), "path": ("EtherNet/IP path", self.path),  # more rows
                     "timeout_s": ("Link-loss timeout", self.timeout)}  # last row
        self.form = form  # keep for show/hide
        for key, (title, w) in self.rows.items():  # each field
            form.addRow(title, w)  # add
        self.hint = QLabel()  # address format hint and protocol note
        self.hint.setWordWrap(True)  # wrap
        form.addRow(self.hint)  # under the fields
        self.inspector_layout.addWidget(box)  # add
        limits = QLabel(hw_link.LIMITS)  # honest limits
        limits.setWordWrap(True)  # wrap
        limits.setStyleSheet("color:#FBBF24")  # amber note
        self.inspector_layout.addWidget(limits)  # add
        self.result = QLabel()  # last test result
        self.result.setWordWrap(True)  # wrap
        self.inspector_layout.addWidget(self.result)  # add
        self.inspector_layout.addWidget(QLabel("Event log"))  # title
        self.log = QPlainTextEdit()  # log
        self.log.setReadOnly(True)  # read only
        self.inspector_layout.addWidget(self.log, 1)  # fill

    # ---- settings ---------------------------------------------------------------
    FIELDS = {  # which settings each protocol needs
        "modbus_server": ("host", "port", "unit", "timeout_s"), "modbus_tcp": ("host", "port", "unit", "timeout_s"),  # Modbus TCP
        "modbus_rtu": ("serial", "baud", "unit", "timeout_s"), "s7": ("host", "port", "rack", "slot", "timeout_s"),  # RTU and S7
        "opcua": ("url", "timeout_s"), "enip": ("path", "timeout_s"), "fake": ("timeout_s",),  # OPC UA, EtherNet/IP, fake
    }  # end of fields

    def load_settings(self) -> None:  # endpoint -> form
        ep = self.link.endpoint  # settings
        self.proto.blockSignals(True)  # no rebuild while loading
        self.proto.setCurrentIndex(max(0, self.proto.findData(ep.protocol)))  # protocol
        self.proto.blockSignals(False)  # signals back
        self.host.setText(ep.host)  # host
        self.port.setValue(ep.port)  # port
        self.unit.setValue(ep.unit)  # unit
        self.rack.setValue(ep.rack)  # rack
        self.slot.setValue(ep.slot)  # slot
        self.serial.setText(ep.serial)  # COM port
        self.baud.setCurrentIndex(max(0, self.baud.findData(ep.baud)))  # baud
        self.url.setText(ep.url)  # OPC UA
        self.path.setText(ep.path)  # EtherNet/IP
        self.timeout.setValue(ep.timeout_s)  # timeout
        self._show_fields()  # only the fields this protocol uses

    def apply_settings(self) -> hw_link.Endpoint:  # form -> endpoint (never while connected)
        if self.link.active:  # linked
            return self.link.endpoint  # unchanged
        self.link.endpoint = hw_link.Endpoint(self.proto.currentData(), self.host.text().strip(), self.port.value(), self.unit.value(),  # new settings
                                              self.rack.value(), self.slot.value(), self.serial.text().strip(), int(self.baud.currentData()),  # more
                                              self.url.text().strip(), self.path.text().strip(), self.timeout.value())  # last
        return self.link.endpoint  # settings

    def _show_fields(self) -> None:  # show only the rows the protocol needs
        pid = self.proto.currentData()  # protocol id
        need = self.FIELDS.get(pid, ())  # fields
        for key, (_title, w) in self.rows.items():  # each row
            self.form.setRowVisible(w, key in need)  # show or hide
        p = hw_link.protocol(pid)  # protocol
        self.hint.setText(f"Addresses: {p.address_hint}\n{p.note}")  # hint

    def set_protocol(self, pid: str) -> None:  # protocol picked (tree or combo)
        if self.link.active:  # never switch while linked
            self.result.setText("Disconnect first to change the protocol.")  # say why
            self.load_settings()  # put the picker back
            return  # unchanged
        if self.proto.currentData() != pid:  # combo out of step
            self.proto.blockSignals(True)  # quiet
            self.proto.setCurrentIndex(max(0, self.proto.findData(pid)))  # select
            self.proto.blockSignals(False)  # signals back
        self._show_fields()  # fields
        self.apply_settings()  # endpoint
        if self.link.io_map.protocol != pid:  # addresses are per protocol
            self.link.io_map = self.session.default_io_map(pid)  # fresh addresses in this protocol's format
        self.table.fill()  # table

    # ---- actions ------------------------------------------------------------------
    def chosen_mode(self) -> str:  # selected radio
        return next(m for m, b in self.mode_buttons.items() if b.isChecked())  # mode id

    def test_connection(self) -> hw_link.TestResult:  # read every mapped point once, write nothing
        self.apply_settings()  # latest settings
        res = self.link.test()  # test
        self.result.setText(("OK: " if res.ok else "FAILED: ") + res.message)  # show
        self.result.setStyleSheet("color:#4ADE80" if res.ok else "color:#F87171")  # green or red (words say it too)
        self.refresh()  # log
        return res  # for tests

    def connect_link(self) -> bool:  # Connect in the chosen mode
        mode = self.chosen_mode()  # mode
        if mode == "sim":  # simulation only
            self.session.disconnect_hardware()  # make sure nothing is linked
            return True  # done
        self.apply_settings()  # latest settings
        try:  # open
            self.link.connect(mode)  # HIL or Monitor
        except hw_link.LinkError as err:  # failed
            self.result.setText(f"FAILED: {err}")  # show
            self.result.setStyleSheet("color:#F87171")  # red
            self.refresh()  # banner
            return False  # failed
        self.result.setText("Connected. Press Run in the Factory scene to let the hardware drive it." if mode == "hil" else "Connected read-only. Live values update below; the Factory scene follows the machine when running.")  # next step
        self.result.setStyleSheet("color:#4ADE80")  # green
        self.refresh()  # banner
        return True  # linked

    def rebuild_map(self) -> None:  # fresh map from the scene, the PLC tags and the electrical drawing
        if self.link.active:  # never while linked
            self.result.setText("Disconnect first to rebuild the map.")  # say why
            return  # unchanged
        self.link.io_map = self.session.default_io_map(self.proto.currentData())  # rebuild
        self.table.fill()  # table

    def save(self) -> None:  # mapping and settings to the project
        self.apply_settings()  # latest settings
        path = self.session.save_io_map()  # write
        self.result.setText(f"Saved {path.name} and the connection settings.")  # say so
        self.result.setStyleSheet("")  # plain

    # ---- live ---------------------------------------------------------------------------
    def _tick(self) -> None:  # live refresh
        if self.link.mode == "monitor" and self.link.active and self.session.cosim is None:  # Monitor without a running scene
            self.link.poll()  # read the machine (never writes)
        self.table.update_live()  # live column
        self.badge.refresh()  # badge
        self._banner()  # banner

    def _banner(self) -> None:  # status banner
        bg, fg = STATE_STYLE.get(self.link.state, STATE_STYLE["disconnected"])  # colours
        self.banner.setText(banner_text(self.link))  # words
        self.banner.setStyleSheet(f"background:{bg};color:{fg};padding:8px;font-weight:bold;border-radius:4px")  # style

    def refresh(self) -> None:  # everything from the link
        self.connect_btn.setEnabled(not self.link.active)  # one link at a time
        self.test_btn.setEnabled(True)  # always allowed (read only)
        for b in self.mode_buttons.values():  # modes
            b.setEnabled(not self.link.active)  # fixed while linked
        if self.link.active:  # show the live mode
            self.mode_buttons[self.link.mode].setChecked(True)  # mode
        if self.table.rowCount() != len(self.link.io_map.points):  # map changed
            self.table.fill()  # rebuild
        mapped = {p.tag for p in self.link.io_map.points if p.enabled and p.address}  # tags with an address
        missing = sorted({t for t, *_ in self.session.scene.tag_list()} - mapped)  # tags the hardware will not see
        self.unmapped.setText(("Not on the hardware (stay simulated or at rest): " + ", ".join(missing)) if missing else "Every scene signal is mapped.")  # note
        self.log.setPlainText("\n".join(self.link.log[-200:]))  # log
        self.badge.refresh()  # badge
        self._banner()  # banner
