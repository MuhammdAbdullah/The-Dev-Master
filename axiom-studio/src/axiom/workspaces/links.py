"""System links and comms workspace: one map of shared and live links, plus the comms that carry them.

Shows every Link in the shared model (shared objects as solid lines, live data as dashed lines),
starts the Modbus TCP server for the touchscreen and the OPC UA server for SCADA/MES, shows the
Modbus RTU motor-driver link and an IO-Link master, and tests live tags on a real PLC brand.
Nothing here is tested against real hardware yet.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import math  # map layout

from PySide6.QtCore import QPointF, Qt  # geometry
from PySide6.QtGui import QColor, QPainter, QPen  # drawing
from PySide6.QtWidgets import (QComboBox, QGridLayout, QGroupBox, QHBoxLayout,  # widgets
                               QLabel, QLineEdit, QPushButton, QSpinBox,  # more
                               QTableWidget, QTableWidgetItem, QTreeWidgetItem, QWidget)  # more

from ..engines import iolink, opcua, plc_drivers  # comms engines
from ..ui.workspace_base import WorkspaceWidget  # skeleton
from .factory_cell import session_for  # shared session


class LinkMap(QWidget):  # circle of workspaces with link lines
    """Solid line = shared model object, dashed line = live data while running."""  # class purpose

    def __init__(self, ws: "Workspace") -> None:  # build
        super().__init__()  # Qt setup
        self.ws = ws  # owner
        self.setMinimumHeight(260)  # room

    def paintEvent(self, _ev) -> None:  # draw
        p = QPainter(self)  # painter
        p.setRenderHint(QPainter.Antialiasing)  # smooth
        p.fillRect(self.rect(), QColor("#15181E"))  # background
        links = list(self.ws.ctx.project.model.links.values())  # model links
        nodes = sorted({l.source.split(":")[0] for l in links} | {l.target.split(":")[0] for l in links})  # workspace names
        if not nodes:  # nothing yet
            p.setPen(QColor("#A9B1BF"))  # grey
            p.drawText(20, 30, "No links yet. Load the FC-1 template or add links from other workspaces.")  # hint
            return  # done
        cx, cy, r = self.width() / 2, self.height() / 2, min(self.width(), self.height()) / 2 - 40  # circle
        pos = {n: QPointF(cx + r * math.cos(2 * math.pi * i / len(nodes)), cy + r * math.sin(2 * math.pi * i / len(nodes))) for i, n in enumerate(nodes)}  # node positions
        for l in links:  # each link
            a, b = pos[l.source.split(":")[0]], pos[l.target.split(":")[0]]  # ends
            pen = QPen(QColor("#4CC9F0" if l.kind == "shared" else "#84CC16"), 2)  # colour by kind
            pen.setStyle(Qt.SolidLine if l.kind == "shared" else Qt.DashLine)  # solid or dashed (shape, not only colour)
            p.setPen(pen)  # set
            p.drawLine(a, b)  # line
        for n, pt in pos.items():  # each node
            p.setPen(QPen(QColor("#E6E9EF"), 1.5))  # outline
            p.setBrush(QColor("#262B33"))  # fill
            p.drawEllipse(pt, 30, 18)  # node
            p.drawText(pt + QPointF(-26, 5), n[:9])  # name
        p.setBrush(Qt.NoBrush)  # reset
        p.setPen(QColor("#A9B1BF"))  # legend colour
        p.drawText(10, self.height() - 10, "Solid: shared object (edit once, every view changes).  Dashed: live data while running.")  # legend
        p.end()  # done


class Workspace(WorkspaceWidget):  # the links and comms workspace
    """Map and link table in the centre; comms panels on the right; endpoints in the tree."""  # class purpose

    def build(self) -> None:  # fill the skeleton
        self.session = session_for(self.ctx.project)  # shared PLC session
        self.ctx.project.model.changed.connect(self._model_changed)  # refresh on link changes
        self.map = LinkMap(self)  # map
        self.canvas_layout.addWidget(self.map, 1)  # top of the canvas
        self.table = QTableWidget(0, 4)  # link table
        self.table.setHorizontalHeaderLabels(["From", "To", "Kind", "Carried by"])  # columns
        self.canvas_layout.addWidget(self.table, 1)  # under the map
        self.live = QTableWidget(0, 3)  # live values
        self.live.setHorizontalHeaderLabels(["Link", "Value", "Carrier"])  # columns
        self.canvas_layout.addWidget(QLabel("Live values (while the PLC simulator runs)"))  # title
        self.canvas_layout.addWidget(self.live, 1)  # add
        self._build_comms()  # right-hand panels
        self.refresh()  # first fill

    def _build_comms(self) -> None:  # inspector panels for each carrier
        mb = QGroupBox("Modbus TCP server (touchscreen, SCADA)")  # Modbus box
        g = QGridLayout(mb)  # layout
        self.mb_port = QSpinBox()  # port
        self.mb_port.setRange(1, 65535)  # valid ports
        self.mb_port.setValue(5020)  # 502 needs admin rights on many PCs
        self.mb_btn = QPushButton("Start")  # toggle
        self.mb_btn.clicked.connect(self.toggle_modbus)  # action
        self.mb_state = QLabel("Stopped. Map: coils %QX, discrete %IX, input reg. %IW, holding %QW, %MW from 1024.")  # state
        self.mb_state.setWordWrap(True)  # wrap
        g.addWidget(QLabel("Port"), 0, 0)  # label
        g.addWidget(self.mb_port, 0, 1)  # port
        g.addWidget(self.mb_btn, 0, 2)  # button
        g.addWidget(self.mb_state, 1, 0, 1, 3)  # state
        self.inspector_layout.addWidget(mb)  # add
        ua = QGroupBox("OPC UA server (counts and states)")  # OPC UA box
        g = QGridLayout(ua)  # layout
        self.ua_url = QLineEdit("opc.tcp://127.0.0.1:4840/axiom/")  # endpoint
        self.ua_btn = QPushButton("Start")  # toggle
        self.ua_btn.clicked.connect(self.toggle_opcua)  # action
        self.ua_state = QLabel("Stopped. Security: none (simulation only).")  # state
        self.ua_state.setWordWrap(True)  # wrap
        g.addWidget(self.ua_url, 0, 0)  # endpoint
        g.addWidget(self.ua_btn, 0, 1)  # button
        g.addWidget(self.ua_state, 1, 0, 1, 2)  # state
        self.inspector_layout.addWidget(ua)  # add
        rtu = QGroupBox("Modbus RTU (motor driver over RS-485)")  # RTU box
        self.rtu_state = QLabel("Simulated bus: driver unit 2, PLC reads MOTOR_RPM every 100 ms while running.")  # state
        self.rtu_state.setWordWrap(True)  # wrap
        QHBoxLayout(rtu).addWidget(self.rtu_state)  # layout
        self.inspector_layout.addWidget(rtu)  # add
        iol = QGroupBox("IO-Link master (virtual, 8 ports)")  # IO-Link box
        self.iol_master = iolink.VirtualMaster()  # master
        self.iol_master.plug(1, iolink.DISTANCE_SENSOR)  # example device
        self.iol_master.plug(2, iolink.PHOTO_EYE)  # example device
        self.iol_master.plug(3, iolink.VALVE_TERMINAL)  # example device
        self.iol_table = QTableWidget(8, 3)  # ports
        self.iol_table.setHorizontalHeaderLabels(["Port", "Mode", "Device"])  # columns
        for p in self.iol_master.ports:  # each port
            self.iol_table.setItem(p.number - 1, 0, QTableWidgetItem(str(p.number)))  # number
            self.iol_table.setItem(p.number - 1, 1, QTableWidgetItem(p.mode))  # mode
            self.iol_table.setItem(p.number - 1, 2, QTableWidgetItem(p.device.name if p.device else ""))  # device
        QHBoxLayout(iol).addWidget(self.iol_table)  # layout
        self.inspector_layout.addWidget(iol)  # add
        brand = QGroupBox("Real PLC live tags (Device Bridge)")  # brand box
        g = QGridLayout(brand)  # layout
        self.brand = QComboBox()  # brand picker
        for tid, cls in plc_drivers.DRIVERS.items():  # each driver
            self.brand.addItem(cls.__name__, tid)  # entry
        self.host = QLineEdit("192.168.0.1")  # address
        self.addr = QLineEdit("DB1.DBW0")  # tag address
        self.read_btn = QPushButton("Read once")  # test read (no writes from here)
        self.read_btn.clicked.connect(self.test_read)  # action
        self.brand_state = QLabel("Live tags only. Program download stays in the vendor's software.")  # state
        self.brand_state.setWordWrap(True)  # wrap
        for row, (lab, w) in enumerate((("Brand", self.brand), ("Address", self.host), ("Tag", self.addr))):  # rows
            g.addWidget(QLabel(lab), row, 0)  # label
            g.addWidget(w, row, 1)  # field
        g.addWidget(self.read_btn, 3, 1)  # button
        g.addWidget(self.brand_state, 4, 0, 1, 2)  # state
        self.inspector_layout.addWidget(brand)  # add

    def _model_changed(self, kind: str, _id: str) -> None:  # model listener
        if kind == "link":  # links changed
            self.refresh()  # redraw

    def refresh(self) -> None:  # fill tree, table and live values
        links = list(self.ctx.project.model.links.values())  # model links
        self.table.setRowCount(len(links))  # rows
        for r, l in enumerate(links):  # each link
            for c, v in enumerate((l.source, l.target, l.kind, l.carrier)):  # columns
                self.table.setItem(r, c, QTableWidgetItem(v))  # cell
        self.tree.clear()  # endpoints
        for carrier in ("Modbus TCP", "Modbus RTU", "OPC UA", "IO-Link", "Digital and analog I/O"):  # carriers
            node = QTreeWidgetItem(self.tree, [carrier])  # carrier node
            for l in links:  # links it carries
                if carrier.split()[0].lower() in l.carrier.lower():  # match
                    QTreeWidgetItem(node, [l.carrier.split(":")[0]])  # link name
        self.tree.expandAll()  # show
        self.update_live()  # values
        self.map.update()  # redraw

    def update_live(self) -> None:  # live values of the FC-1 links
        rt = self.session.runtime  # simulator
        rows = []  # (link, value, carrier)
        if rt.state == "running":  # online
            for tag, carrier in (("MOTOR_EN", "24 V digital"), ("SPEED_REF", "0-10 V analog"), ("MOTOR_RPM", "Modbus RTU"), ("Speed_Set", "Modbus TCP (%MW0 = holding 1024)"), ("Count_In", "OPC UA"), ("Count_Metal", "OPC UA"), ("Count_Good", "OPC UA")):  # FC-1 live links
                try:  # tag may be missing in other projects
                    rows.append((tag, str(rt.read(tag)), carrier))  # row
                except Exception:  # not in this program
                    continue  # skip
        self.live.setRowCount(len(rows))  # rows
        for r, row in enumerate(rows):  # each row
            for c, v in enumerate(row):  # columns
                self.live.setItem(r, c, QTableWidgetItem(v))  # cell

    def toggle_modbus(self) -> None:  # start or stop the Modbus TCP server
        if self.session.modbus_server is None:  # start
            try:  # port may be busy
                port = self.session.start_modbus(self.mb_port.value())  # serve
            except OSError as err:  # busy or not allowed
                self.mb_state.setText(f"Could not start: {err}")  # explain
                return  # stay stopped
            self.mb_btn.setText("Stop")  # toggle text
            self.mb_state.setText(f"Serving on 127.0.0.1:{port}. The touchscreen writes Speed_Set at holding register 1024.")  # state
            self.ctx.log(f"Modbus TCP server started on port {port}")  # console
        else:  # stop
            self.session.stop_modbus()  # stop
            self.mb_btn.setText("Start")  # toggle text
            self.mb_state.setText("Stopped.")  # state

    def toggle_opcua(self) -> None:  # start or stop the OPC UA server
        if self.session.opcua is None:  # start
            nodes = opcua.address_space(self.session.plc.name, self.session.plc.tags, writable={"Speed_Set"})  # address space
            try:  # library or port problems
                self.session.opcua = opcua.OpcUaServer(self.session.plc.name, nodes, self.ua_url.text().strip()).start()  # serve
            except Exception as err:  # missing asyncua or busy port
                self.ua_state.setText(f"Could not start: {err}")  # explain
                return  # stay stopped
            self.ua_btn.setText("Stop")  # toggle text
            self.ua_state.setText(f"Serving {len(nodes)} tags at {self.ua_url.text().strip()} (security: none).")  # state
        else:  # stop
            self.session.opcua.stop()  # stop
            self.session.opcua = None  # forget
            self.ua_btn.setText("Start")  # toggle text
            self.ua_state.setText("Stopped.")  # state

    def test_read(self) -> None:  # one read from a real PLC (never writes)
        cls = plc_drivers.DRIVERS[self.brand.currentData()]  # driver class
        try:  # network and driver problems are shown, not raised
            conn = cls(self.host.text().strip())  # connection
            with conn:  # connect and close
                value = conn.read(self.addr.text().strip())  # read
            self.brand_state.setText(f"{self.addr.text()} = {value}")  # show
        except Exception as err:  # anything
            self.brand_state.setText(f"Read failed: {err}")  # explain
