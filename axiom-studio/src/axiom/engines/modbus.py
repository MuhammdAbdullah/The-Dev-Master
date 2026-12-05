"""Modbus TCP and RTU: frame codec, data store, server and client.

Pure Python so it runs the same in tests and on Windows. The address map follows OpenPLC:
coils = %QX, discrete inputs = %IX, input registers = %IW, holding registers = %QW (0-1023)
then %MW (from 1024). libmodbus can replace the transport later without changing this map.
Limits: no Modbus ASCII; the RTU serial port itself needs pyserial (optional).
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import socket  # TCP
import socketserver  # simple threaded server
import struct  # binary frames
import threading  # server thread and locks
from typing import Any, Callable  # type hints

# Function codes
READ_COILS, READ_DISCRETE, READ_HOLDING, READ_INPUT = 1, 2, 3, 4  # read functions
WRITE_COIL, WRITE_REGISTER, WRITE_COILS, WRITE_REGISTERS = 5, 6, 15, 16  # write functions
EXCEPTIONS = {1: "illegal function", 2: "illegal data address", 3: "illegal data value", 4: "server device failure"}  # exception names
HOLDING_MEMORY_BASE = 1024  # holding registers from here map to %MW


class ModbusError(Exception):  # exception response or bad frame
    def __init__(self, message: str, code: int = 0) -> None:  # build
        super().__init__(message)  # text
        self.code = code  # Modbus exception code (0 if not from the device)


# ======================================================================
# CRC and frames
# ======================================================================


def crc16(data: bytes) -> int:  # Modbus RTU CRC (polynomial 0xA001)
    crc = 0xFFFF  # start value
    for b in data:  # each byte
        crc ^= b  # mix in
        for _ in range(8):  # each bit
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1  # shift and xor
    return crc  # result (send low byte first)


def rtu_frame(unit: int, pdu: bytes) -> bytes:  # unit + PDU + CRC
    body = bytes([unit]) + pdu  # address and PDU
    return body + struct.pack("<H", crc16(body))  # CRC low byte first


def rtu_unframe(frame: bytes) -> tuple[int, bytes]:  # check CRC and split
    if len(frame) < 4:  # too short
        raise ModbusError("RTU frame too short")  # report
    if struct.unpack("<H", frame[-2:])[0] != crc16(frame[:-2]):  # bad CRC
        raise ModbusError("RTU CRC error")  # report
    return frame[0], frame[1:-2]  # unit and PDU


def tcp_frame(tid: int, unit: int, pdu: bytes) -> bytes:  # MBAP header + PDU
    return struct.pack(">HHHB", tid & 0xFFFF, 0, len(pdu) + 1, unit) + pdu  # header then PDU


def pack_bits(bits: list[bool]) -> bytes:  # bits -> bytes, LSB first
    out = bytearray((len(bits) + 7) // 8)  # space
    for i, b in enumerate(bits):  # each bit
        if b:  # set
            out[i // 8] |= 1 << (i % 8)  # set it
    return bytes(out)  # packed


def unpack_bits(data: bytes, count: int) -> list[bool]:  # bytes -> bits
    return [bool(data[i // 8] >> (i % 8) & 1) for i in range(count)]  # each bit


# ======================================================================
# Data store and request handling
# ======================================================================


class DataStore:  # the four Modbus tables
    """Coils, discrete inputs, holding and input registers, with change callbacks."""  # class purpose

    def __init__(self, size: int = 2048) -> None:  # empty tables
        self.size = size  # entries per table
        self.coils = [False] * size  # read/write bits
        self.discrete = [False] * size  # read-only bits
        self.holding = [0] * size  # read/write words
        self.input = [0] * size  # read-only words
        self.lock = threading.Lock()  # server thread safety
        self.on_write: list[Callable[[str, int, int], None]] = []  # callbacks(table, start, count) after a client write

    def _check(self, start: int, count: int, limit: int) -> None:  # address range check
        if count < 1 or count > limit or start < 0 or start + count > self.size:  # outside
            raise ModbusError("illegal data address", 2)  # Modbus exception 2

    def handle(self, pdu: bytes) -> bytes:  # one request PDU -> response PDU
        fc = pdu[0]  # function code
        try:  # turn errors into exception responses
            with self.lock:  # one request at a time
                return self._handle(fc, pdu)  # normal response
        except ModbusError as err:  # Modbus exception
            return bytes([fc | 0x80, err.code or 4])  # exception response
        except (struct.error, IndexError):  # malformed request
            return bytes([fc | 0x80, 3])  # illegal data value

    def _handle(self, fc: int, pdu: bytes) -> bytes:  # the real work
        if fc in (READ_COILS, READ_DISCRETE):  # bit reads
            start, count = struct.unpack(">HH", pdu[1:5])  # range
            self._check(start, count, 2000)  # limits
            table = self.coils if fc == READ_COILS else self.discrete  # which table
            data = pack_bits(table[start:start + count])  # packed bits
            return bytes([fc, len(data)]) + data  # response
        if fc in (READ_HOLDING, READ_INPUT):  # register reads
            start, count = struct.unpack(">HH", pdu[1:5])  # range
            self._check(start, count, 125)  # limits
            table = self.holding if fc == READ_HOLDING else self.input  # which table
            data = b"".join(struct.pack(">H", v & 0xFFFF) for v in table[start:start + count])  # words
            return bytes([fc, len(data)]) + data  # response
        if fc == WRITE_COIL:  # single coil
            addr, value = struct.unpack(">HH", pdu[1:5])  # address and value
            if value not in (0x0000, 0xFF00):  # only two legal values
                raise ModbusError("illegal data value", 3)  # report
            self._check(addr, 1, 1)  # range
            self.coils[addr] = value == 0xFF00  # store
            self._notify("coils", addr, 1)  # tell listeners
            return pdu[:5]  # echo
        if fc == WRITE_REGISTER:  # single register
            addr, value = struct.unpack(">HH", pdu[1:5])  # address and value
            self._check(addr, 1, 1)  # range
            self.holding[addr] = value  # store
            self._notify("holding", addr, 1)  # tell listeners
            return pdu[:5]  # echo
        if fc == WRITE_COILS:  # several coils
            start, count, nbytes = struct.unpack(">HHB", pdu[1:6])  # header
            self._check(start, count, 1968)  # limits
            bits = unpack_bits(pdu[6:6 + nbytes], count)  # values
            self.coils[start:start + count] = bits  # store
            self._notify("coils", start, count)  # tell listeners
            return pdu[:5]  # echo start and count
        if fc == WRITE_REGISTERS:  # several registers
            start, count, nbytes = struct.unpack(">HHB", pdu[1:6])  # header
            self._check(start, count, 123)  # limits
            words = list(struct.unpack(f">{count}H", pdu[6:6 + 2 * count]))  # values
            self.holding[start:start + count] = words  # store
            self._notify("holding", start, count)  # tell listeners
            return pdu[:5]  # echo start and count
        raise ModbusError("illegal function", 1)  # unsupported function

    def _notify(self, table: str, start: int, count: int) -> None:  # call write listeners
        for fn in list(self.on_write):  # each listener
            fn(table, start, count)  # tell it


# ======================================================================
# PLC process image <-> Modbus tables (OpenPLC map)
# ======================================================================


def address_for(table: str, index: int) -> str:  # Modbus table entry -> IEC address
    if table == "coils":  # coils
        return f"%QX{index // 8}.{index % 8}"  # output bit
    if table == "discrete":  # discrete inputs
        return f"%IX{index // 8}.{index % 8}"  # input bit
    if table == "input":  # input registers
        return f"%IW{index}"  # input word
    if index >= HOLDING_MEMORY_BASE:  # holding registers above the base
        return f"%MW{index - HOLDING_MEMORY_BASE}"  # memory word
    return f"%QW{index}"  # output word


def modbus_for(addr: str) -> tuple[str, int]:  # IEC address -> (table, index)
    a = addr.upper()  # normalise
    if a.startswith("%QX") or a.startswith("%IX"):  # bits
        major, minor = a[3:].split(".")  # byte and bit
        return ("coils" if a[1] == "Q" else "discrete"), int(major) * 8 + int(minor)  # table and index
    if a.startswith("%IW"):  # input word
        return "input", int(a[3:])  # table and index
    if a.startswith("%QW"):  # output word
        return "holding", int(a[3:])  # table and index
    if a.startswith("%MW"):  # memory word
        return "holding", HOLDING_MEMORY_BASE + int(a[3:])  # table and index
    raise ValueError(f"{addr} has no Modbus mapping (use %IX, %QX, %IW, %QW or %MW)")  # report


class PlcModbusBridge:  # keeps a DataStore and a PLC process image in step
    """Server side of a PLC: clients see outputs and may write holding registers and coils."""  # class purpose

    def __init__(self, runtime: Any, store: DataStore) -> None:  # link runtime and tables
        self.runtime = runtime  # PlcRuntime
        self.store = store  # Modbus tables
        store.on_write.append(self._client_wrote)  # client writes reach the PLC

    def _client_wrote(self, table: str, start: int, count: int) -> None:  # client changed coils or holding registers
        for i in range(start, start + count):  # each entry
            addr = address_for(table, i)  # IEC address
            value = self.store.coils[i] if table == "coils" else self.store.holding[i]  # new value
            if addr.startswith("%MW") or addr.startswith("%QW") or addr.startswith("%QX"):  # writable from outside
                self.runtime.image[addr] = value if table == "coils" else _signed(value)  # into the image

    def sync(self) -> None:  # copy the image into the tables (call after each scan)
        with self.store.lock:  # thread safety
            for addr, value in list(self.runtime.image.items()):  # each image entry
                try:  # skip addresses without a mapping
                    table, idx = modbus_for(addr)  # where it goes
                except ValueError:  # %MX, %MD ...
                    continue  # skip
                if idx >= self.store.size:  # beyond the table
                    continue  # skip
                if table in ("coils", "discrete"):  # bits
                    getattr(self.store, table)[idx] = bool(value)  # store
                else:  # words
                    getattr(self.store, table)[idx] = int(value) & 0xFFFF  # store


def _signed(v: int) -> int:  # 16-bit word to signed INT
    return v - 0x10000 if v >= 0x8000 else v  # two's complement


# ======================================================================
# TCP server and client
# ======================================================================


class _TcpHandler(socketserver.BaseRequestHandler):  # one client connection
    def handle(self) -> None:  # serve requests until the client closes
        store: DataStore = self.server.store  # tables
        unit_id = self.server.unit_id  # our unit id (0 accepts any)
        while True:  # each request
            try:  # stop on disconnect
                head = _recv(self.request, 7)  # MBAP header
            except (IOError, OSError):  # closed
                return  # done
            tid, proto, length, unit = struct.unpack(">HHHB", head)  # header fields
            pdu = _recv(self.request, length - 1)  # request PDU
            if proto != 0 or (unit_id and unit not in (unit_id, 0, 255)):  # not for us
                continue  # ignore
            self.request.sendall(tcp_frame(tid, unit, store.handle(pdu)))  # answer


class ModbusTcpServer:  # Modbus TCP server in a background thread
    """Serves a DataStore on host:port (port 0 picks a free one)."""  # class purpose

    def __init__(self, store: DataStore, host: str = "127.0.0.1", port: int = 502, unit_id: int = 0) -> None:  # settings
        socketserver.ThreadingTCPServer.allow_reuse_address = True  # quick restart
        self.server = socketserver.ThreadingTCPServer((host, port), _TcpHandler)  # server
        self.server.daemon_threads = True  # do not block exit
        self.server.store = store  # tables
        self.server.unit_id = unit_id  # unit id filter
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)  # thread

    @property  # bound port
    def port(self) -> int:  # actual port number
        return self.server.server_address[1]  # from the socket

    def start(self) -> "ModbusTcpServer":  # start serving
        self.thread.start()  # run
        return self  # chain

    def stop(self) -> None:  # stop serving
        self.server.shutdown()  # end loop
        self.server.server_close()  # close socket


def _recv(sock: socket.socket, n: int) -> bytes:  # read exactly n bytes
    buf = b""  # collected
    while len(buf) < n:  # until enough
        chunk = sock.recv(n - len(buf))  # read
        if not chunk:  # closed
            raise IOError("connection closed")  # report
        buf += chunk  # add
    return buf  # bytes


class ModbusTcpClient:  # Modbus TCP master
    """read_coils/read_holding/write_register ... raise ModbusError on exceptions."""  # class purpose

    def __init__(self, host: str, port: int = 502, unit: int = 1, timeout: float = 2.0) -> None:  # settings
        self.host, self.port, self.unit, self.timeout = host, port, unit, timeout  # store
        self.sock: socket.socket | None = None  # socket
        self.tid = 0  # transaction id

    def connect(self) -> "ModbusTcpClient":  # open TCP
        self.sock = socket.create_connection((self.host, self.port), self.timeout)  # connect
        return self  # chain

    def close(self) -> None:  # close TCP
        if self.sock:  # open
            self.sock.close()  # close
            self.sock = None  # forget

    def request(self, pdu: bytes) -> bytes:  # send a PDU, return the response PDU
        self.tid = (self.tid + 1) & 0xFFFF  # next transaction
        self.sock.sendall(tcp_frame(self.tid, self.unit, pdu))  # send
        tid, _, length, _ = struct.unpack(">HHHB", _recv(self.sock, 7))  # header
        resp = _recv(self.sock, length - 1)  # PDU
        if tid != self.tid:  # mismatch
            raise ModbusError("transaction id mismatch")  # report
        if resp[0] & 0x80:  # exception
            code = resp[1]  # exception code
            raise ModbusError(f"Modbus exception {code}: {EXCEPTIONS.get(code, 'unknown')}", code)  # report
        return resp  # normal response

    def read_coils(self, start: int, count: int) -> list[bool]:  # FC1
        r = self.request(struct.pack(">BHH", READ_COILS, start, count))  # request
        return unpack_bits(r[2:], count)  # bits

    def read_discrete(self, start: int, count: int) -> list[bool]:  # FC2
        r = self.request(struct.pack(">BHH", READ_DISCRETE, start, count))  # request
        return unpack_bits(r[2:], count)  # bits

    def read_holding(self, start: int, count: int) -> list[int]:  # FC3
        r = self.request(struct.pack(">BHH", READ_HOLDING, start, count))  # request
        return list(struct.unpack(f">{count}H", r[2:2 + 2 * count]))  # words

    def read_input(self, start: int, count: int) -> list[int]:  # FC4
        r = self.request(struct.pack(">BHH", READ_INPUT, start, count))  # request
        return list(struct.unpack(f">{count}H", r[2:2 + 2 * count]))  # words

    def write_coil(self, addr: int, value: bool) -> None:  # FC5
        self.request(struct.pack(">BHH", WRITE_COIL, addr, 0xFF00 if value else 0))  # request

    def write_register(self, addr: int, value: int) -> None:  # FC6
        self.request(struct.pack(">BHH", WRITE_REGISTER, addr, value & 0xFFFF))  # request

    def write_coils(self, start: int, values: list[bool]) -> None:  # FC15
        data = pack_bits(values)  # packed
        self.request(struct.pack(">BHHB", WRITE_COILS, start, len(values), len(data)) + data)  # request

    def write_registers(self, start: int, values: list[int]) -> None:  # FC16
        data = b"".join(struct.pack(">H", v & 0xFFFF) for v in values)  # words
        self.request(struct.pack(">BHHB", WRITE_REGISTERS, start, len(values), len(data)) + data)  # request


class RtuBus:  # Modbus RTU over a virtual RS-485 pair (in-process) for simulation
    """Delivers RTU frames to slave DataStores by unit id; models CRC checks and silence."""  # class purpose

    def __init__(self) -> None:  # empty bus
        self.slaves: dict[int, DataStore] = {}  # unit id -> tables
        self.frames = 0  # frames carried
        self.errors = 0  # CRC errors seen

    def attach(self, unit: int, store: DataStore) -> None:  # add a slave
        self.slaves[unit] = store  # store

    def transact(self, frame: bytes) -> bytes | None:  # master sends a frame, gets a reply frame (None = timeout)
        self.frames += 1  # count
        try:  # CRC check
            unit, pdu = rtu_unframe(frame)  # split
        except ModbusError:  # bad frame
            self.errors += 1  # count
            return None  # slaves stay silent
        store = self.slaves.get(unit)  # addressed slave
        if store is None:  # nobody there
            return None  # timeout
        return rtu_frame(unit, store.handle(pdu))  # reply


class RtuMaster:  # master side of an RtuBus
    """Same calls as ModbusTcpClient, over the simulated RS-485 bus."""  # class purpose

    def __init__(self, bus: RtuBus, unit: int) -> None:  # settings
        self.bus, self.unit = bus, unit  # store

    def request(self, pdu: bytes) -> bytes:  # one exchange
        reply = self.bus.transact(rtu_frame(self.unit, pdu))  # send
        if reply is None:  # no answer
            raise ModbusError(f"No reply from unit {self.unit} (timeout)")  # report
        _, resp = rtu_unframe(reply)  # check CRC
        if resp[0] & 0x80:  # exception
            raise ModbusError(f"Modbus exception {resp[1]}: {EXCEPTIONS.get(resp[1], 'unknown')}", resp[1])  # report
        return resp  # response PDU

    read_holding = ModbusTcpClient.read_holding  # same encoding
    read_input = ModbusTcpClient.read_input  # same encoding
    read_coils = ModbusTcpClient.read_coils  # same encoding
    write_register = ModbusTcpClient.write_register  # same encoding
    write_registers = ModbusTcpClient.write_registers  # same encoding
    write_coil = ModbusTcpClient.write_coil  # same encoding
