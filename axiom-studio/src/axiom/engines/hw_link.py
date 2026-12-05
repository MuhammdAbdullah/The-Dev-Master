"""Hardware link: connect the simulated factory to a real PLC or I/O module, or watch a real machine.

Three modes:
  * Simulation only: Axiom's own PLC simulator drives the scene; nothing leaves the PC.
  * Hardware-in-the-loop (HIL): a real PLC controls the simulated factory. Every cycle Axiom sends
    the simulated sensor values to the PLC and reads the PLC's outputs back to drive the actuators.
  * Monitor: Axiom only reads a real machine (never writes) and shows the values and the 3D scene.

Drivers (all open source): Modbus TCP server (Axiom is a virtual remote I/O that the PLC polls,
like a Modbus I/O module), Modbus TCP and RTU clients, Siemens S7 (python-snap7), OPC UA client
(asyncua), EtherNet/IP to Logix controllers (pycomm3), and a fake device for tests.

Safety and limits: if the link drops, the simulated actuators go to their safe values at once
(belts stop, valves off) and Axiom keeps trying to reconnect; Disconnect also sends the sensors'
safe values first (for example the E-stop chain reads open). The real PLC must still handle a
communication loss in its own program and hardware; Axiom cannot make a real machine safe. The
E-stop here is simulated logic only, never a safety function. Timing is best effort over Ethernet
or serial and is not deterministic. Nothing here is certified.
"""  # module purpose, modes, limits

from __future__ import annotations  # allow modern type hints

import json  # mapping file
import re  # address parsing
import time  # timing, latency
from dataclasses import asdict, dataclass, field  # records
from pathlib import Path  # file paths
from typing import Any, Callable  # generic values

from . import modbus  # Modbus tables, server, clients, RTU frames

IO_MAP_FILE = "factory/io_map.json"  # where the mapping lives in the project folder
MODES = ("sim", "hil", "monitor")  # link modes
MODE_TITLES = {"sim": "Simulation only", "hil": "Hardware-in-the-loop", "monitor": "Monitor (read only)"}  # names shown
LIMITS = ("Best-effort timing over the network, not deterministic. On link loss the simulated actuators go to their safe values; "  # first part
          "the real PLC must handle communication loss itself. E-stop is simulated logic only. Not a safety function; not certified.")  # second part


@dataclass(frozen=True)  # one protocol choice
class Protocol:  # a way to reach real hardware
    id: str  # short id
    title: str  # name shown
    role: str  # "server": the PLC polls Axiom; "client": Axiom polls the device
    default_port: int  # usual port (0 = serial)
    address_hint: str  # how device addresses are written
    note: str  # plain limits


PROTOCOLS: tuple[Protocol, ...] = (  # every driver, in menu order
    Protocol("modbus_server", "Modbus TCP server (Axiom as remote I/O)", "server", 502, "DI n, IR n (sensors); CO n, HR n (actuators)",  # remote I/O
             "The PLC reads sensors and writes actuators as if Axiom were a Modbus I/O module. Link loss = the PLC stopped polling for longer than the timeout."),  # note
    Protocol("modbus_tcp", "Modbus TCP client", "client", 502, "CO n, HR n (write); DI n, CO n, IR n, HR n (read)", "Axiom polls a Modbus TCP server (PLC or I/O module)."),  # TCP client
    Protocol("modbus_rtu", "Modbus RTU client (RS-485)", "client", 0, "CO n, HR n (write); DI n, CO n, IR n, HR n (read)", "Serial port through pyserial; half-duplex adapters must switch direction themselves."),  # RTU
    Protocol("s7", "Siemens S7 (Snap7)", "client", 102, "I0.0, Q0.0, M10.1, IW64, DB1.DBX0.0", "S7-1200/1500 need PUT/GET allowed and non-optimised DBs. Writing to the I area is overwritten by the real input scan: use M or DB areas for HIL."),  # Siemens
    Protocol("opcua", "OPC UA client", "client", 4840, "ns=2;s=PLC.Tag", "asyncua client, security None only so far."),  # OPC UA
    Protocol("enip", "EtherNet/IP (Logix tags)", "client", 44818, "tag name, e.g. Conveyor_Run", "pycomm3; ControlLogix, CompactLogix and Micro800 tags by name."),  # EtherNet/IP
    Protocol("fake", "Fake device (testing)", "client", 0, "any name", "In-memory device for trying the mapping without hardware."),  # fake
)  # end protocols


def protocol(pid: str) -> Protocol:  # look up a protocol
    for p in PROTOCOLS:  # each protocol
        if p.id == pid:  # match
            return p  # found
    raise KeyError(pid)  # unknown


class LinkError(RuntimeError):  # any link failure, with a plain message
    """Raised when the device cannot be reached or refuses a request."""  # class purpose


# ======================================================================
# I/O mapping table
# ======================================================================


@dataclass  # one mapped signal
class IoPoint:  # one row of the I/O mapping table
    tag: str  # scene / PLC tag name (the shared signal)
    direction: str  # "sensor" (field to PLC) or "actuator" (PLC to field)
    type: str = "BOOL"  # BOOL or INT
    address: str = ""  # address on the real device for the chosen protocol
    plc_address: str = ""  # IEC address in the Axiom PLC project (%IX0.0 ...)
    wiring: str = ""  # where it is in the electrical drawing (device:terminal, wire number)
    safe: Any = None  # value used on link loss and disconnect (None = FALSE / 0)
    enabled: bool = True  # included in the exchange

    def safe_value(self) -> Any:  # safe value in the right type
        if self.safe is None:  # not set
            return False if self.type == "BOOL" else 0  # off
        return bool(self.safe) if self.type == "BOOL" else int(self.safe)  # typed


@dataclass  # the whole table
class IoMap:  # every mapped signal for one protocol
    protocol: str = "modbus_server"  # protocol id the addresses are written for
    points: list[IoPoint] = field(default_factory=list)  # rows

    def sensors(self) -> list[IoPoint]:  # rows going to the PLC
        return [p for p in self.points if p.direction == "sensor" and p.enabled and p.address]  # enabled sensors

    def actuators(self) -> list[IoPoint]:  # rows coming from the PLC
        return [p for p in self.points if p.direction == "actuator" and p.enabled and p.address]  # enabled actuators

    def point(self, tag: str) -> IoPoint | None:  # row by tag
        return next((p for p in self.points if p.tag == tag), None)  # found or None

    def to_dict(self) -> dict:  # JSON-ready
        return {"format": "axiom-io-map", "version": 1, "protocol": self.protocol, "points": [asdict(p) for p in self.points]}  # data

    @classmethod  # alternative constructor
    def from_dict(cls, data: dict) -> "IoMap":  # rebuild
        return cls(data.get("protocol", "modbus_server"), [IoPoint(**p) for p in data.get("points", [])])  # map

    def save(self, path: Path) -> Path:  # write
        path = Path(path)  # accept strings
        path.parent.mkdir(parents=True, exist_ok=True)  # folder
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")  # JSON
        return path  # where

    @classmethod  # alternative constructor
    def load(cls, path: Path) -> "IoMap":  # read
        return cls.from_dict(json.loads(Path(path).read_text(encoding="utf-8")))  # map


_IEC = re.compile(r"%([IQM])([XW])(\d+)(?:\.(\d+))?$", re.I)  # IEC address


def device_address(proto: str, direction: str, plc_address: str, typ: str, index: int) -> str:  # suggested device address for one point
    m = _IEC.match(plc_address or "")  # IEC parts
    if proto == "modbus_server":  # Factory I/O-style remote I/O tables, numbered in order
        if direction == "sensor":  # field to PLC
            return f"DI {index}" if typ == "BOOL" else f"IR {index}"  # discrete inputs or input registers
        return f"CO {index}" if typ == "BOOL" else f"HR {index}"  # coils or holding registers
    if proto in ("modbus_tcp", "modbus_rtu"):  # Axiom polls a Modbus device
        if direction == "sensor":  # Axiom writes the sensor values
            return f"CO {index}" if typ == "BOOL" else f"HR {100 + index}"  # coils or holding registers
        return f"CO {100 + index}" if typ == "BOOL" else f"HR {200 + index}"  # read back
    if proto == "s7":  # Siemens addresses
        if direction == "sensor":  # memory bits and words (I area is overwritten by the input scan)
            return f"M{100 + index // 8}.{index % 8}" if typ == "BOOL" else f"MW{200 + 2 * index}"  # marker area
        if m and m.group(1).upper() == "Q":  # same output address as the program
            return f"Q{m.group(3)}.{m.group(4) or 0}" if m.group(2).upper() == "X" else f"QW{int(m.group(3)) * 2}"  # output area
        return f"Q{index // 8}.{index % 8}" if typ == "BOOL" else f"QW{2 * index}"  # in order
    if proto == "opcua":  # node ids by name
        return ""  # filled from the tag name by the driver's prefix
    return ""  # EtherNet/IP and fake: the tag name itself (filled below)


def build_io_map(proto: str, scene_tags: list[tuple[str, str, str, str]], plc_tags: dict[str, tuple[str, str]], wiring_refs: dict[str, str] | None = None, opcua_prefix: str = "ns=2;s=") -> IoMap:  # default mapping
    """scene_tags: Scene.tag_list() rows; plc_tags: name -> (address, type); wiring_refs: tag -> drawing reference."""  # inputs
    wiring_refs = wiring_refs or {}  # none
    m = IoMap(proto)  # empty
    counters = {("sensor", "BOOL"): 0, ("sensor", "INT"): 0, ("actuator", "BOOL"): 0, ("actuator", "INT"): 0}  # running numbers per table
    seen: set[str] = set()  # one row per tag
    for tag, direction, _part, _role in scene_tags:  # each scene tag
        if tag in seen:  # already mapped (a tag can appear twice)
            continue  # skip
        seen.add(tag)  # remember
        d = "sensor" if direction == "to PLC" else "actuator"  # direction
        addr, typ = plc_tags.get(tag, ("", "BOOL"))  # PLC side
        typ = "BOOL" if typ == "BOOL" else "INT"  # two classes
        n = counters[(d, typ)]  # number in its table
        counters[(d, typ)] = n + 1  # next
        dev = device_address(proto, d, addr, typ, n)  # suggestion
        if proto == "opcua":  # by name
            dev = f"{opcua_prefix}{tag}"  # node id
        elif proto in ("enip", "fake"):  # by name
            dev = tag  # tag name
        safe = None  # FALSE / 0
        m.points.append(IoPoint(tag, d, typ, dev, addr, wiring_refs.get(tag, ""), safe))  # row
    return m  # mapping


def wiring_references(wiring) -> dict[str, str]:  # signal name -> "device:terminal (wire n) ... PLC point" from the electrical drawing
    refs: dict[str, list[str]] = {}  # collected
    for w in wiring.wires.values():  # each wire
        if not w.signal:  # unnamed
            continue  # skip
        a, b = wiring.devices.get(w.a_dev), wiring.devices.get(w.b_dev)  # ends
        text = f"{a.tag if a else '?'}:{w.a_term} - {b.tag if b else '?'}:{w.b_term}" + (f" (wire {w.number})" if w.number else "")  # one wire
        refs.setdefault(w.signal, []).append(text)  # keep
    return {k: "; ".join(v) for k, v in refs.items()}  # joined


def openplc_slave_address(point: IoPoint) -> str:  # where OpenPLC puts a slave device's data (first slave device only)
    table, i = parse_modbus(point.address)  # Axiom remote I/O address
    if table == "DI":  # discrete input -> %IX100.0 onwards
        return f"%IX{100 + i // 8}.{i % 8}"  # bit
    if table == "CO":  # coil -> %QX100.0 onwards
        return f"%QX{100 + i // 8}.{i % 8}"  # bit
    if table == "IR":  # input register -> %IW100 onwards
        return f"%IW{100 + i}"  # word
    return f"%QW{100 + i}"  # holding register (write) -> %QW100 onwards


def remap_for_openplc_hil(project: Any, io_map: IoMap) -> Any:  # copy of the PLC program whose I/O comes from Axiom's remote I/O through OpenPLC's slave-device polling
    from .plc_project import PlcProject  # project type
    copy = PlcProject.from_dict(json.loads(json.dumps(project.to_dict())))  # deep copy
    by_tag = {p.tag: p for p in io_map.points if p.enabled and p.address}  # mapped rows
    for t in copy.tags:  # each tag
        pt = by_tag.get(t.name)  # mapped?
        if pt is not None:  # yes: its address moves to the slave-device area
            t.address = openplc_slave_address(pt)  # %IX100.x, %QX100.x, %IW100+, %QW100+
    return copy  # program for the HIL run


def io_sizes(io_map: IoMap) -> dict[str, int]:  # table sizes the PLC must poll (highest index + 1)
    size = {"DI": 0, "CO": 0, "IR": 0, "HR": 0}  # per table
    for p in io_map.points:  # each row
        if p.enabled and p.address:  # mapped
            table, i = parse_modbus(p.address)  # where
            size[table] = max(size[table], i + 1)  # extent
    return size  # sizes


# ======================================================================
# Drivers: one small class per protocol, same three calls
# ======================================================================


class Driver:  # common interface
    """connect(), close(), read(points) -> {tag: value}, write({point: value})."""  # class purpose

    read_only = False  # Monitor mode wraps drivers so writes raise

    def connect(self) -> None:  # open
        pass  # nothing

    def close(self) -> None:  # close
        pass  # nothing

    def read(self, points: list[IoPoint]) -> dict[str, Any]:  # values by tag
        raise NotImplementedError  # per driver

    def write(self, values: list[tuple[IoPoint, Any]]) -> None:  # send values
        raise NotImplementedError  # per driver

    def alive(self) -> bool:  # still connected (server drivers check polling)
        return True  # assume yes


_MB = re.compile(r"(DI|CO|IR|HR)\s*(\d+)$", re.I)  # Modbus address text


def parse_modbus(text: str) -> tuple[str, int]:  # "DI 3" -> ("DI", 3)
    m = _MB.match(text.strip())  # parse
    if not m:  # bad
        raise LinkError(f"Not a Modbus address: {text!r} (use DI n, CO n, IR n or HR n)")  # report
    return m.group(1).upper(), int(m.group(2))  # table and index


class _WatchedStore(modbus.DataStore):  # data store that remembers when a client last asked something
    def __init__(self, size: int = 2048) -> None:  # tables
        super().__init__(size)  # base
        self.last_request = 0.0  # monotonic time of the last request (0 = never)
        self.requests = 0  # request count

    def handle(self, pdu: bytes) -> bytes:  # one request
        self.last_request = time.monotonic()  # timestamp
        self.requests += 1  # count
        return super().handle(pdu)  # answer


class ModbusServerDriver(Driver):  # Axiom as a Modbus TCP remote I/O; the PLC polls it
    """Sensors go into discrete inputs / input registers; actuators come from coils / holding registers."""  # class purpose

    def __init__(self, host: str = "0.0.0.0", port: int = 502, timeout_s: float = 1.0) -> None:  # settings
        self.host, self.port, self.timeout_s = host, port, timeout_s  # store
        self.store = _WatchedStore()  # tables
        self.server: modbus.ModbusTcpServer | None = None  # running server
        self.started = 0.0  # start time

    def connect(self) -> None:  # start serving
        try:  # port may be taken or need admin rights (502 on Linux)
            self.server = modbus.ModbusTcpServer(self.store, self.host, self.port).start()  # serve
        except OSError as err:  # bind failed
            raise LinkError(f"Cannot open Modbus TCP port {self.port}: {err}") from err  # report
        self.port = self.server.port  # actual port (0 = free one)
        self.started = time.monotonic()  # start time

    def close(self) -> None:  # stop serving
        if self.server is not None:  # running
            self.server.stop()  # stop
            self.server = None  # forget

    def alive(self) -> bool:  # the PLC is still polling
        last = self.store.last_request or self.started  # last sign of life
        return time.monotonic() - last <= self.timeout_s  # within the timeout

    def polled(self) -> bool:  # has any client asked yet
        return self.store.requests > 0  # yes/no

    def read(self, points: list[IoPoint]) -> dict[str, Any]:  # actuator values the PLC wrote
        out: dict[str, Any] = {}  # result
        with self.store.lock:  # consistent snapshot
            for p in points:  # each point
                table, i = parse_modbus(p.address)  # where
                if table == "CO":  # coil
                    out[p.tag] = self.store.coils[i]  # bit
                elif table == "HR":  # holding register
                    out[p.tag] = _signed(self.store.holding[i])  # word
                elif table == "DI":  # our own discrete input (echo)
                    out[p.tag] = self.store.discrete[i]  # bit
                else:  # input register (echo)
                    out[p.tag] = _signed(self.store.input[i])  # word
        return out  # values

    def write(self, values: list[tuple[IoPoint, Any]]) -> None:  # sensor values for the PLC to read
        with self.store.lock:  # consistent update
            for p, v in values:  # each value
                table, i = parse_modbus(p.address)  # where
                if table == "DI":  # discrete input
                    self.store.discrete[i] = bool(v)  # bit
                elif table == "IR":  # input register
                    self.store.input[i] = int(v) & 0xFFFF  # word
                elif table == "CO":  # coil (allowed: some PLCs read coils)
                    self.store.coils[i] = bool(v)  # bit
                else:  # holding register
                    self.store.holding[i] = int(v) & 0xFFFF  # word


def _signed(v: int) -> int:  # 16-bit register -> signed INT
    return v - 65536 if v >= 32768 else v  # two's complement


class ModbusClientDriver(Driver):  # Axiom polls a Modbus device (TCP or an RTU master)
    """Writes sensors to coils / holding registers and reads actuators from any table."""  # class purpose

    def __init__(self, client: Any) -> None:  # ModbusTcpClient or RtuMaster
        self.client = client  # transport
        self.tcp = isinstance(client, modbus.ModbusTcpClient)  # needs connect/close

    def connect(self) -> None:  # open TCP
        if self.tcp:  # TCP needs a socket
            try:  # network errors
                self.client.connect()  # open
            except OSError as err:  # refused, timeout
                raise LinkError(f"Cannot reach the Modbus device at {self.client.host}:{self.client.port}: {err}") from err  # report

    def close(self) -> None:  # close TCP
        if self.tcp:  # TCP
            self.client.close()  # close

    def read(self, points: list[IoPoint]) -> dict[str, Any]:  # one request per point (simple and robust; blocks later)
        out: dict[str, Any] = {}  # result
        c = self.client  # transport
        try:  # transport errors
            for p in points:  # each point
                table, i = parse_modbus(p.address)  # where
                if table == "DI":  # discrete input
                    out[p.tag] = modbus.ModbusTcpClient.read_discrete(c, i, 1)[0]  # bit
                elif table == "CO":  # coil
                    out[p.tag] = modbus.ModbusTcpClient.read_coils(c, i, 1)[0]  # bit
                elif table == "IR":  # input register
                    out[p.tag] = _signed(modbus.ModbusTcpClient.read_input(c, i, 1)[0])  # word
                else:  # holding register
                    out[p.tag] = _signed(modbus.ModbusTcpClient.read_holding(c, i, 1)[0])  # word
        except (OSError, modbus.ModbusError, AttributeError) as err:  # lost
            raise LinkError(f"Modbus read failed: {err}") from err  # report
        return out  # values

    def write(self, values: list[tuple[IoPoint, Any]]) -> None:  # sensors to the device
        c = self.client  # transport
        try:  # transport errors
            for p, v in values:  # each value
                table, i = parse_modbus(p.address)  # where
                if table == "CO":  # coil
                    modbus.ModbusTcpClient.write_coil(c, i, bool(v))  # bit
                elif table == "HR":  # holding register
                    modbus.ModbusTcpClient.write_register(c, i, int(v) & 0xFFFF)  # word
                else:  # read-only tables
                    raise LinkError(f"{p.tag}: {p.address} is read-only on a Modbus device; use CO or HR for values Axiom sends")  # report
        except (OSError, modbus.ModbusError, AttributeError) as err:  # lost
            raise LinkError(f"Modbus write failed: {err}") from err  # report


class SerialRtuBus:  # Modbus RTU over a real serial port (pyserial)
    """Same transact() as the simulated RtuBus, so RtuMaster works on both."""  # class purpose

    def __init__(self, port: str, baud: int = 19200, timeout_s: float = 0.5) -> None:  # settings
        self.port, self.baud, self.timeout_s = port, baud, timeout_s  # store
        self.ser = None  # pyserial port
        self.frames = 0  # frames sent

    def open(self) -> None:  # open the port
        try:  # pyserial may be missing or the port busy
            import serial  # pyserial
            self.ser = serial.Serial(self.port, self.baud, timeout=self.timeout_s)  # 8N1
        except Exception as err:  # any failure
            raise LinkError(f"Cannot open serial port {self.port}: {err}") from err  # report

    def close(self) -> None:  # close
        if self.ser is not None:  # open
            self.ser.close()  # close
            self.ser = None  # forget

    def transact(self, frame: bytes) -> bytes | None:  # send a frame, read the reply until silence
        if self.ser is None:  # not open
            return None  # timeout
        self.frames += 1  # count
        self.ser.reset_input_buffer()  # drop stale bytes
        self.ser.write(frame)  # send
        reply = self.ser.read(256)  # read until the timeout gap
        return reply or None  # reply or timeout


class S7Driver(Driver):  # Siemens S7 through python-snap7
    def __init__(self, host: str, rack: int = 0, slot: int = 1, port: int = 102) -> None:  # settings
        from .plc_drivers import SiemensS7  # existing Snap7 wrapper
        self.plc = SiemensS7(host, rack, slot, port)  # connection

    def connect(self) -> None:  # open
        try:  # Snap7 errors
            self.plc.connect()  # open
        except Exception as err:  # missing library or no PLC
            raise LinkError(f"Siemens S7: {err}") from err  # report

    def close(self) -> None:  # close
        try:  # ignore close errors
            self.plc.close()  # close
        except Exception:  # already closed
            pass  # fine

    def read(self, points: list[IoPoint]) -> dict[str, Any]:  # values
        try:  # Snap7 errors
            return {p.tag: self.plc.read(p.address) for p in points}  # one by one
        except Exception as err:  # lost
            raise LinkError(f"S7 read failed: {err}") from err  # report

    def write(self, values: list[tuple[IoPoint, Any]]) -> None:  # values
        try:  # Snap7 errors
            for p, v in values:  # each value
                self.plc.write(p.address, v)  # write
        except Exception as err:  # lost
            raise LinkError(f"S7 write failed: {err}") from err  # report


class OpcUaDriver(Driver):  # OPC UA client (asyncua sync wrapper)
    def __init__(self, url: str, timeout_s: float = 2.0) -> None:  # settings
        self.url, self.timeout_s = url, timeout_s  # store
        self.client = None  # asyncua client

    def connect(self) -> None:  # open
        try:  # library and network errors
            from asyncua.sync import Client  # sync client
            self.client = Client(self.url, timeout=self.timeout_s)  # client
            self.client.connect()  # open
        except Exception as err:  # failed
            self.client = None  # forget
            raise LinkError(f"OPC UA {self.url}: {err}") from err  # report

    def close(self) -> None:  # close
        if self.client is not None:  # open
            try:  # ignore close errors
                self.client.disconnect()  # close
            except Exception:  # already gone
                pass  # fine
            self.client = None  # forget

    def read(self, points: list[IoPoint]) -> dict[str, Any]:  # values
        try:  # network errors
            return {p.tag: self.client.get_node(p.address).read_value() for p in points}  # one by one
        except Exception as err:  # lost
            raise LinkError(f"OPC UA read failed: {err}") from err  # report

    def write(self, values: list[tuple[IoPoint, Any]]) -> None:  # values
        try:  # network errors
            from asyncua import ua  # types
            for p, v in values:  # each value
                vt = ua.VariantType.Boolean if p.type == "BOOL" else ua.VariantType.Int16  # type
                self.client.get_node(p.address).write_value(ua.DataValue(ua.Variant(bool(v) if p.type == "BOOL" else int(v), vt)))  # write
        except Exception as err:  # lost
            raise LinkError(f"OPC UA write failed: {err}") from err  # report


class EnipDriver(Driver):  # EtherNet/IP to Logix controllers through pycomm3
    def __init__(self, path: str, micro800: bool = False) -> None:  # settings
        from .plc_drivers import AllenBradley  # existing wrapper
        self.plc = AllenBradley(path, micro800)  # connection

    def connect(self) -> None:  # open
        try:  # library and network errors
            self.plc.connect()  # open
        except Exception as err:  # failed
            raise LinkError(f"EtherNet/IP: {err}") from err  # report

    def close(self) -> None:  # close
        try:  # ignore close errors
            self.plc.close()  # close
        except Exception:  # already closed
            pass  # fine

    def read(self, points: list[IoPoint]) -> dict[str, Any]:  # values
        try:  # errors
            return {p.tag: self.plc.read(p.address) for p in points}  # by tag name
        except Exception as err:  # lost
            raise LinkError(f"EtherNet/IP read failed: {err}") from err  # report

    def write(self, values: list[tuple[IoPoint, Any]]) -> None:  # values
        try:  # errors
            for p, v in values:  # each value
                self.plc.write(p.address, v)  # by tag name
        except Exception as err:  # lost
            raise LinkError(f"EtherNet/IP write failed: {err}") from err  # report


class FakeDriver(Driver):  # in-memory device for tests and for trying a mapping
    """values holds the device memory by address; logic(values) can emulate a PLC; fail() simulates a cable pull."""  # class purpose

    def __init__(self, logic: Callable[[dict[str, Any]], None] | None = None) -> None:  # settings
        self.values: dict[str, Any] = {}  # device memory by address
        self.logic = logic  # optional emulated PLC program (runs on every read)
        self.broken = False  # cable pulled?
        self.writes = 0  # write calls
        self.connected = False  # open?

    def fail(self, broken: bool = True) -> None:  # pull or plug the cable
        self.broken = broken  # store

    def connect(self) -> None:  # open
        if self.broken:  # cable pulled
            raise LinkError("Fake device: no answer")  # report
        self.connected = True  # open

    def close(self) -> None:  # close
        self.connected = False  # closed

    def read(self, points: list[IoPoint]) -> dict[str, Any]:  # values
        if self.broken:  # cable pulled
            raise LinkError("Fake device: read timed out")  # report
        if self.logic is not None:  # emulated program
            self.logic(self.values)  # one scan
        return {p.tag: self.values.get(p.address, p.safe_value()) for p in points}  # values

    def write(self, values: list[tuple[IoPoint, Any]]) -> None:  # values
        if self.broken:  # cable pulled
            raise LinkError("Fake device: write timed out")  # report
        self.writes += 1  # count
        for p, v in values:  # each value
            self.values[p.address] = v  # store


class ReadOnly(Driver):  # Monitor mode: wraps a driver and refuses every write
    read_only = True  # flag

    def __init__(self, inner: Driver) -> None:  # wrap
        self.inner = inner  # real driver

    def connect(self) -> None:  # open
        self.inner.connect()  # pass through

    def close(self) -> None:  # close
        self.inner.close()  # pass through

    def read(self, points: list[IoPoint]) -> dict[str, Any]:  # read
        return self.inner.read(points)  # pass through

    def write(self, values: list[tuple[IoPoint, Any]]) -> None:  # refuse
        raise LinkError("Monitor mode never writes to the real machine")  # refused

    def alive(self) -> bool:  # pass through
        return self.inner.alive()  # state


@dataclass  # settings for one connection
class Endpoint:  # where the hardware is
    protocol: str = "modbus_server"  # protocol id
    host: str = "127.0.0.1"  # IP address or host name (server mode: address to listen on)
    port: int = 0  # 0 = the protocol's usual port
    unit: int = 1  # Modbus unit id
    rack: int = 0  # S7 rack
    slot: int = 1  # S7 slot
    serial: str = "COM3"  # serial port for Modbus RTU
    baud: int = 19200  # serial speed
    url: str = "opc.tcp://127.0.0.1:4840/"  # OPC UA endpoint
    path: str = "192.168.1.10"  # EtherNet/IP path ("IP" or "IP/slot")
    timeout_s: float = 1.0  # link-loss timeout

    def make_driver(self) -> Driver:  # the driver for these settings
        port = self.port or protocol(self.protocol).default_port  # port
        if self.protocol == "modbus_server":  # remote I/O
            return ModbusServerDriver(self.host, port, self.timeout_s)  # server
        if self.protocol == "modbus_tcp":  # TCP client
            return ModbusClientDriver(modbus.ModbusTcpClient(self.host, port, self.unit, self.timeout_s))  # client
        if self.protocol == "modbus_rtu":  # RTU client
            bus = SerialRtuBus(self.serial, self.baud, self.timeout_s)  # serial
            drv = ModbusClientDriver(modbus.RtuMaster(bus, self.unit))  # master
            drv.connect = bus.open  # type: ignore[method-assign]  # open the port on connect
            drv.close = bus.close  # type: ignore[method-assign]  # close the port
            return drv  # driver
        if self.protocol == "s7":  # Siemens
            return S7Driver(self.host, self.rack, self.slot, port)  # Snap7
        if self.protocol == "opcua":  # OPC UA
            return OpcUaDriver(self.url, self.timeout_s)  # client
        if self.protocol == "enip":  # EtherNet/IP
            return EnipDriver(self.path)  # pycomm3
        return FakeDriver()  # testing


# ======================================================================
# The link: modes, exchange, safe state, test, disconnect
# ======================================================================


@dataclass  # outcome of Test connection
class TestResult:  # what test() found
    ok: bool  # reachable and answering
    message: str  # plain words
    latency_ms: float = 0.0  # round trip of one read
    sample: dict[str, Any] = field(default_factory=dict)  # values read


class HardwareLink:  # one link between the scene and real hardware
    """Owns the driver, the mode and the state; exchange() is called every cycle in HIL; poll() in Monitor."""  # class purpose

    __test__ = False  # not a pytest class

    def __init__(self, endpoint: Endpoint | None = None, io_map: IoMap | None = None, driver: Driver | None = None) -> None:  # set up
        self.endpoint = endpoint or Endpoint()  # settings
        self.io_map = io_map or IoMap(self.endpoint.protocol)  # mapping
        self.mode = "sim"  # sim, hil, monitor
        self.state = "disconnected"  # disconnected, connected, lost
        self.message = "Simulation only: no hardware connected."  # last status text
        self.driver: Driver | None = driver  # injected driver (tests) or made on connect
        self._injected = driver is not None  # keep injected drivers on reconnect
        self.values: dict[str, Any] = {}  # last values read or written, by tag
        self.cycles = 0  # exchanges done
        self.errors = 0  # failed exchanges
        self.last_ok = 0.0  # monotonic time of the last good exchange
        self.lost_since = 0.0  # when the link dropped
        self.retry_s = 1.0  # reconnect interval
        self._next_retry = 0.0  # next reconnect attempt
        self.listeners: list[Callable[["HardwareLink"], None]] = []  # called when the state changes
        self.log: list[str] = []  # plain event log

    # ---- state helpers ----------------------------------------------------
    def _set(self, state: str, message: str) -> None:  # change state and tell listeners
        changed = state != self.state  # really changed?
        self.state, self.message = state, message  # store
        self.log.append(f"{time.strftime('%H:%M:%S')} {message}")  # log
        if changed:  # tell views
            for fn in list(self.listeners):  # each listener
                fn(self)  # call

    @property  # connected in HIL or Monitor
    def active(self) -> bool:  # connected or trying to reconnect
        return self.state in ("connected", "lost")  # active

    def safe_actuators(self) -> dict[str, Any]:  # actuator values used while the link is down
        return {p.tag: p.safe_value() for p in self.io_map.points if p.direction == "actuator"}  # safe values

    def _driver(self) -> Driver:  # the driver for the current mode
        if self.driver is None or not self._injected:  # make one from the settings
            self.driver = self.endpoint.make_driver()  # driver
        return self.driver  # driver

    # ---- connect, test, disconnect ----------------------------------------
    def connect(self, mode: str) -> None:  # start HIL or Monitor
        if mode not in ("hil", "monitor"):  # simulation needs no link
            raise ValueError("connect() is for Hardware-in-the-loop or Monitor mode")  # misuse
        self.disconnect()  # one link at a time
        drv = self._driver()  # driver
        if mode == "monitor" and not isinstance(drv, ReadOnly):  # never write in Monitor
            drv = ReadOnly(drv)  # wrap
        self.driver = drv  # store
        self.mode = mode  # store
        try:  # open
            drv.connect()  # open
        except LinkError as err:  # failed
            self.mode = "sim"  # back to simulation
            self._unwrap()  # drop the wrapper
            self._set("disconnected", f"Could not connect: {err}")  # report
            raise  # caller shows it
        self.last_ok = time.monotonic()  # fresh
        self.cycles = self.errors = 0  # counters
        self._set("connected", f"Connected ({MODE_TITLES[mode]}) through {protocol(self.endpoint.protocol).title}")  # report

    def _unwrap(self) -> None:  # remove the Monitor wrapper from an injected driver
        if isinstance(self.driver, ReadOnly):  # wrapped
            self.driver = self.driver.inner  # original

    def disconnect(self) -> None:  # always safe to call; sends safe sensor values first in HIL
        if self.driver is not None and self.state != "disconnected":  # something open
            if self.mode == "hil" and self.state == "connected":  # tell the PLC the field is now safe (e.g. E-stop chain open)
                try:  # best effort
                    self.driver.write([(p, p.safe_value()) for p in self.io_map.sensors()])  # safe sensor values
                except LinkError:  # link already gone
                    pass  # nothing more to do
            try:  # close quietly
                self.driver.close()  # close
            except Exception:  # already closed
                pass  # fine
        self._unwrap()  # original driver back
        if self.state != "disconnected" or self.mode != "sim":  # was linked
            self.mode = "sim"  # simulation only
            self._set("disconnected", "Disconnected: simulation only. Safe values were sent where possible.")  # report

    def test(self) -> TestResult:  # open, read every mapped point once, close (never writes)
        drv = self.driver if (self._injected or self.state == "connected") else self.endpoint.make_driver()  # the open link, or a separate one
        if isinstance(drv, ReadOnly):  # Monitor wrapper already on
            drv = drv.inner  # unwrap (the test wraps again)
        ro = ReadOnly(drv)  # never write during a test
        t0 = time.perf_counter()  # start
        opened = False  # did we open it
        try:  # any failure is a plain result
            if self.state != "connected":  # open unless already in use
                ro.connect()  # open
                opened = True  # remember
            if isinstance(drv, ModbusServerDriver):  # server: we cannot read the PLC, only wait for it to poll
                deadline = time.monotonic() + self.endpoint.timeout_s * 3  # give the PLC a few cycles
                while time.monotonic() < deadline and not drv.polled():  # wait for a request
                    time.sleep(0.02)  # wait
                ms = (time.perf_counter() - t0) * 1000  # elapsed
                if drv.polled():  # a client asked
                    return TestResult(True, f"Listening on port {drv.port}; a PLC is polling ({drv.store.requests} requests).", ms)  # ok
                return TestResult(False, f"Listening on port {drv.port}, but no PLC polled within {self.endpoint.timeout_s * 3:.1f} s. Check the PLC's Modbus client settings and firewall.", ms)  # not yet
            pts = [p for p in self.io_map.points if p.enabled and p.address]  # everything mapped
            sample = ro.read(pts[:64])  # one read of up to 64 points
            ms = (time.perf_counter() - t0) * 1000  # round trip
            return TestResult(True, f"Connected and read {len(sample)} points in {ms:.0f} ms.", ms, sample)  # ok
        except (LinkError, KeyError, ValueError) as err:  # failed
            return TestResult(False, str(err), (time.perf_counter() - t0) * 1000)  # report
        finally:  # close what we opened
            if opened:  # opened here
                try:  # quietly
                    ro.close()  # close
                except Exception:  # already closed
                    pass  # fine

    # ---- cyclic exchange --------------------------------------------------
    def exchange(self, scene_tags: dict[str, Any]) -> dict[str, Any]:  # HIL: sensors out, actuators in; returns actuator values (safe ones when lost)
        if self.mode != "hil" or self.driver is None or self.state == "disconnected":  # not linked
            return {}  # nothing
        now = time.monotonic()  # time
        if self.state == "lost":  # try again now and then
            if now < self._next_retry:  # not yet
                return self.safe_actuators()  # keep the scene safe
            self._next_retry = now + self.retry_s  # next try
            if not isinstance(self.driver, ModbusServerDriver):  # clients reconnect; a server just waits for the PLC to poll again
                try:  # reconnect
                    self.driver.close()  # tidy
                    self.driver.connect()  # reopen
                except LinkError:  # still down
                    return self.safe_actuators()  # stay safe
        try:  # one exchange
            self.driver.write([(p, scene_tags.get(p.tag, p.safe_value())) for p in self.io_map.sensors()])  # sensors to the PLC
            got = self.driver.read(self.io_map.actuators())  # actuators from the PLC
            if not self.driver.alive():  # server mode: PLC stopped polling
                raise LinkError(f"The PLC stopped polling for more than {self.endpoint.timeout_s:.1f} s")  # treat as lost
        except LinkError as err:  # link dropped
            self.errors += 1  # count
            if self.state != "lost":  # first failure
                self.lost_since = now  # time
                self._next_retry = now + self.retry_s  # first retry
                self._set("lost", f"LINK LOST: {err}. Actuators set to their safe values; reconnecting every {self.retry_s:.0f} s.")  # report
            return self.safe_actuators()  # safe state
        self.cycles += 1  # count
        self.last_ok = now  # fresh
        if self.state == "lost":  # came back
            self._set("connected", f"Link restored after {now - self.lost_since:.1f} s")  # report
        self.values.update(scene_tags)  # remember what we sent
        self.values.update(got)  # and what we got
        return got  # actuator values

    def poll(self) -> dict[str, Any]:  # Monitor: read everything once
        if self.mode != "monitor" or self.driver is None or self.state == "disconnected":  # not monitoring
            return {}  # nothing
        try:  # one read
            got = self.driver.read([p for p in self.io_map.points if p.enabled and p.address])  # all points
        except LinkError as err:  # dropped
            self.errors += 1  # count
            if self.state != "lost":  # first failure
                self._set("lost", f"LINK LOST: {err}. Showing the last values; reconnecting.")  # report
            try:  # reconnect quietly
                self.driver.close()  # tidy
                self.driver.connect()  # reopen
            except LinkError:  # still down
                pass  # next poll tries again
            return {}  # nothing new
        self.cycles += 1  # count
        if self.state == "lost":  # came back
            self._set("connected", "Link restored")  # report
        self.values.update(got)  # remember
        return got  # values


class LinkCoSim:  # the scene driven by real hardware instead of Axiom's PLC simulator
    """HIL: sensors go to the real PLC and its outputs drive the actuators. Monitor: real values are only read and shown."""  # class purpose

    def __init__(self, scene: Any, link: HardwareLink, tick_ms: int = 10, cycle_ms: int = 20) -> None:  # set up
        self.scene = scene  # factory scene
        self.link = link  # hardware link
        self.tick_ms = tick_ms  # scene step (ms)
        self.every = max(1, cycle_ms // tick_ms)  # ticks per exchange
        self.n = 0  # tick counter
        mapped = {p.tag for p in link.io_map.points if p.enabled and p.address}  # tags with an address
        self.unmapped = sorted({t for t, *_ in scene.tag_list()} - mapped)  # tags the hardware will not see
        self.extra: list = []  # same hook as CoSim

    def tick(self) -> bool:  # one scene step (and an exchange every few steps)
        if self.n % self.every == 0:  # exchange cycle
            if self.link.mode == "hil":  # real PLC in control
                sensors = {p.tag: self.scene.tags.get(p.tag, p.safe_value()) for p in self.link.io_map.sensors()}  # simulated sensors
                self.scene.tags.update(self.link.exchange(sensors))  # actuators from the PLC (or safe values)
            elif self.link.mode == "monitor":  # read only
                got = self.link.poll()  # real values
                acts = {p.tag for p in self.link.io_map.points if p.direction == "actuator"}  # actuator tags
                self.scene.tags.update({k: v for k, v in got.items() if k in acts})  # real outputs move the 3D scene (digital twin)
        self.n += 1  # count
        self.scene.step(self.tick_ms / 1000.0)  # move the scene
        for fn in self.extra:  # extras
            fn(self, self.tick_ms / 1000.0)  # run
        return True  # keeps running even when the link is lost (safe values)

    def run(self, seconds: float) -> None:  # run for a while
        for _ in range(int(round(seconds * 1000 / self.tick_ms))):  # each tick
            self.tick()  # step
