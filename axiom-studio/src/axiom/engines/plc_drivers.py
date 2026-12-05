"""Live tag links to big-brand PLCs: Siemens (Snap7), Allen-Bradley (pycomm3/libplctag),
Mitsubishi (MC protocol 3E binary) and Omron (FINS/TCP).

These read and write tags while the real PLC runs. None of them downloads programs: Siemens,
Rockwell, Mitsubishi and Omron keep program download inside their own paid software, so
Axiom says so and exports PLCopen XML instead. Nothing here is tested against a real PLC yet.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import re  # address parsing
import socket  # TCP connections for MC and FINS
import struct  # binary frames
from dataclasses import dataclass  # records
from typing import Any  # generic values

from .plc_runtime import target  # target notes


class DownloadNotSupported(Exception):  # program download refused with the reason
    pass  # message carries the reason


class DriverMissing(Exception):  # an optional Python driver is not installed
    pass  # message carries the package name


class PlcConnection:  # common interface for every brand
    """read(address) / write(address, value); download_program() explains why it is not possible."""  # class purpose

    target_id = ""  # matching plc_runtime target

    def connect(self) -> None:  # open the link
        raise NotImplementedError  # subclasses

    def close(self) -> None:  # close the link
        pass  # subclasses

    def read(self, address: str) -> Any:  # read one tag
        raise NotImplementedError  # subclasses

    def write(self, address: str, value: Any) -> None:  # write one tag
        raise NotImplementedError  # subclasses

    def read_many(self, addresses: list[str]) -> dict[str, Any]:  # read several tags
        return {a: self.read(a) for a in addresses}  # one by one (drivers may batch)

    def download_program(self, *_: Any) -> None:  # program download
        raise DownloadNotSupported(target(self.target_id).note)  # honest reason

    def __enter__(self) -> "PlcConnection":  # with-statement support
        self.connect()  # open
        return self  # self

    def __exit__(self, *exc: Any) -> None:  # with-statement end
        self.close()  # close


# ======================================================================
# Siemens S7 (Snap7)
# ======================================================================


@dataclass(frozen=True)  # parsed S7 address
class S7Address:  # DB1.DBX0.0, M10.1, IW0 ...
    area: str  # DB, I, Q, M
    db: int  # DB number (0 when not a DB)
    byte: int  # start byte
    bit: int  # bit number for BOOL
    type: str  # BOOL, BYTE, WORD, INT, DWORD, DINT, REAL


_S7_DB = re.compile(r"^DB(\d+)\.DB([XBWD])(\d+)(?:\.(\d))?(?::(INT|DINT|REAL|WORD|DWORD|BYTE))?$")  # DB1.DBW2:INT
_S7_PLAIN = re.compile(r"^([IEQAM])([BWD]?)(\d+)(?:\.(\d))?(?::(INT|DINT|REAL|WORD|DWORD|BYTE))?$")  # M10.1, MW10, IW0


def parse_s7_address(text: str) -> S7Address:  # turn S7 text into an address
    t = text.strip().upper().replace(" ", "")  # normalise
    m = _S7_DB.match(t)  # data block?
    if m:  # DB address
        db, size, byte, bit, typ = m.groups()  # parts
        return _s7_finish("DB", int(db), size, int(byte), bit, typ, text)  # finished
    m = _S7_PLAIN.match(t)  # I/Q/M address
    if m:  # plain area
        area, size, byte, bit, typ = m.groups()  # parts
        area = {"E": "I", "A": "Q"}.get(area, area)  # German mnemonics (E = input, A = output)
        return _s7_finish(area, 0, size or "X", int(byte), bit, typ, text)  # finished
    raise ValueError(f"{text} is not an S7 address (examples: DB1.DBX0.0, DB1.DBW2, M10.1, MW10, I0.0, QW0)")  # report


def _s7_finish(area: str, db: int, size: str, byte: int, bit: str | None, typ: str | None, text: str) -> S7Address:  # size -> type
    if size == "X":  # bit
        if bit is None:  # bit number missing
            raise ValueError(f"{text}: bit addresses need a bit number, for example M10.1")  # report
        return S7Address(area, db, byte, int(bit), "BOOL")  # BOOL
    if bit is not None:  # bit number on a byte/word
        raise ValueError(f"{text}: only bit addresses have a bit number")  # report
    default = {"B": "BYTE", "W": "INT", "D": "DINT"}[size]  # default type per size
    if typ and _S7_SIZE[typ] != _S7_SIZE[default]:  # type does not fit the size
        raise ValueError(f"{text}: {typ} does not fit a {size} address")  # report
    return S7Address(area, db, byte, 0, typ or default)  # address


_S7_SIZE = {"BOOL": 1, "BYTE": 1, "WORD": 2, "INT": 2, "DWORD": 4, "DINT": 4, "REAL": 4}  # bytes per type
_S7_FMT = {"BYTE": ">B", "WORD": ">H", "INT": ">h", "DWORD": ">I", "DINT": ">i", "REAL": ">f"}  # big-endian formats


def s7_decode(addr: S7Address, data: bytes) -> Any:  # bytes from the PLC -> value
    if addr.type == "BOOL":  # bit
        return bool(data[0] >> addr.bit & 1)  # one bit
    return struct.unpack(_S7_FMT[addr.type], bytes(data[: _S7_SIZE[addr.type]]))[0]  # number


def s7_encode(addr: S7Address, value: Any, current: bytes = b"\x00") -> bytes:  # value -> bytes for the PLC
    if addr.type == "BOOL":  # bit: change one bit of the current byte
        b = current[0]  # current byte
        b = b | (1 << addr.bit) if value else b & ~(1 << addr.bit)  # set or clear
        return bytes([b & 0xFF])  # one byte
    return struct.pack(_S7_FMT[addr.type], float(value) if addr.type == "REAL" else int(value))  # packed


class SiemensS7(PlcConnection):  # Siemens S7 over ISO-on-TCP through Snap7
    """Uses python-snap7 (MIT, wraps the LGPL Snap7 library)."""  # class purpose

    target_id = "s7"  # target

    def __init__(self, host: str, rack: int = 0, slot: int = 1, port: int = 102) -> None:  # settings
        self.host, self.rack, self.slot, self.port = host, rack, slot, port  # store
        self.client = None  # snap7 client once connected

    def connect(self) -> None:  # open the link
        try:  # optional driver
            import snap7  # python-snap7
        except ImportError:  # not installed
            raise DriverMissing("python-snap7 is not installed (pip install python-snap7)") from None  # report
        self.client = snap7.client.Client()  # new client
        self.client.connect(self.host, self.rack, self.slot, self.port)  # connect

    def close(self) -> None:  # close the link
        if self.client is not None:  # connected
            self.client.disconnect()  # disconnect
            self.client = None  # forget

    def _area(self, a: S7Address):  # snap7 area enum
        from snap7.type import Area  # area codes
        return {"DB": Area.DB, "I": Area.PE, "Q": Area.PA, "M": Area.MK}[a.area]  # by letter

    def read(self, address: str) -> Any:  # read one tag
        a = parse_s7_address(address)  # parse
        data = self.client.read_area(self._area(a), a.db, a.byte, _S7_SIZE[a.type])  # bytes
        return s7_decode(a, data)  # value

    def write(self, address: str, value: Any) -> None:  # write one tag
        a = parse_s7_address(address)  # parse
        current = self.client.read_area(self._area(a), a.db, a.byte, 1) if a.type == "BOOL" else b"\x00"  # keep other bits
        self.client.write_area(self._area(a), a.db, a.byte, bytearray(s7_encode(a, value, bytes(current))))  # write


# ======================================================================
# Allen-Bradley (pycomm3, or libplctag through its Python wrapper)
# ======================================================================


class AllenBradley(PlcConnection):  # ControlLogix / CompactLogix / Micro800 over EtherNet/IP
    """Uses pycomm3 (MIT). Tags are read by their symbolic names, for example Conveyor.Speed."""  # class purpose

    target_id = "logix"  # target

    def __init__(self, path: str, micro800: bool = False) -> None:  # path is "IP" or "IP/slot"
        self.path = path  # connection path
        self.micro800 = micro800  # Micro800 has no backplane slot
        self.drv = None  # driver once connected

    def connect(self) -> None:  # open the link
        try:  # optional driver
            from pycomm3 import LogixDriver  # pycomm3
        except ImportError:  # not installed
            raise DriverMissing("pycomm3 is not installed (pip install pycomm3)") from None  # report
        self.drv = LogixDriver(self.path, init_tags=True)  # driver
        self.drv.open()  # connect

    def close(self) -> None:  # close the link
        if self.drv is not None:  # connected
            self.drv.close()  # disconnect
            self.drv = None  # forget

    def read(self, address: str) -> Any:  # read one tag by name
        tag = self.drv.read(address)  # read
        if tag.error:  # failed
            raise IOError(f"{address}: {tag.error}")  # report
        return tag.value  # value

    def write(self, address: str, value: Any) -> None:  # write one tag by name
        tag = self.drv.write((address, value))  # write
        if tag.error:  # failed
            raise IOError(f"{address}: {tag.error}")  # report


# ======================================================================
# Mitsubishi MC protocol, 3E frame, binary (iQ-R, Q, L, iQ-F)
# ======================================================================

MC_DEVICES = {  # device letter -> (device code, is_bit, hex numbering)
    "X": (0x9C, True, True), "Y": (0x9D, True, True), "M": (0x90, True, False), "L": (0x92, True, False),  # bit devices
    "B": (0xA0, True, True), "SM": (0x91, True, False), "D": (0xA8, False, False), "W": (0xB4, False, True),  # more
    "R": (0xAF, False, False), "SD": (0xA9, False, False), "TN": (0xC2, False, False), "CN": (0xC5, False, False),  # words
}  # end devices
_MC_ADDR = re.compile(r"^(SM|SD|TN|CN|[XYMLBDWR])([0-9A-F]+)$")  # D100, X1A, M10


def parse_mc_address(text: str) -> tuple[str, int]:  # "D100" -> ("D", 100); "X1A" -> ("X", 26)
    m = _MC_ADDR.match(text.strip().upper())  # parse
    if not m:  # bad text
        raise ValueError(f"{text} is not a Mitsubishi device (examples: D100, M10, X1A, Y0, W10)")  # report
    dev, num = m.groups()  # parts
    hexnum = MC_DEVICES[dev][2]  # X, Y, B, W use hexadecimal numbers
    if not hexnum and not num.isdigit():  # letters in a decimal device
        raise ValueError(f"{text}: {dev} numbers are decimal")  # report
    return dev, int(num, 16 if hexnum else 10)  # device and number


def mc_read_request(dev: str, number: int, count: int, monitor: int = 0x0010) -> bytes:  # 3E batch read frame
    code, is_bit, _ = MC_DEVICES[dev]  # device info
    body = struct.pack("<HHH", monitor, 0x0401, 0x0001 if is_bit else 0x0000)  # timer, command, subcommand
    body += number.to_bytes(3, "little") + bytes([code]) + struct.pack("<H", count)  # device and count
    head = struct.pack("<HBBHB", 0x0050, 0x00, 0xFF, 0x03FF, 0x00)  # subheader 5000, network, PC, module, station
    return head + struct.pack("<H", len(body)) + body  # length then body


def mc_write_request(dev: str, number: int, values: list[int], monitor: int = 0x0010) -> bytes:  # 3E batch write frame
    code, is_bit, _ = MC_DEVICES[dev]  # device info
    body = struct.pack("<HHH", monitor, 0x1401, 0x0001 if is_bit else 0x0000)  # timer, command, subcommand
    body += number.to_bytes(3, "little") + bytes([code]) + struct.pack("<H", len(values))  # device and count
    if is_bit:  # bits packed two per byte (high nibble first)
        packed = bytearray()  # data
        for i in range(0, len(values), 2):  # pairs
            hi = 0x10 if values[i] else 0  # first bit
            lo = 0x01 if i + 1 < len(values) and values[i + 1] else 0  # second bit
            packed.append(hi | lo)  # one byte
        body += bytes(packed)  # add
    else:  # words
        body += b"".join(struct.pack("<h", int(v)) for v in values)  # 16-bit words
    head = struct.pack("<HBBHB", 0x0050, 0x00, 0xFF, 0x03FF, 0x00)  # header
    return head + struct.pack("<H", len(body)) + body  # frame


def mc_parse_response(frame: bytes, dev: str, count: int) -> list[int]:  # 3E response -> values
    if len(frame) < 11 or frame[0:2] != b"\xd0\x00":  # not a 3E response
        raise IOError("Not an MC protocol 3E response")  # report
    end_code = struct.unpack("<H", frame[9:11])[0]  # completion code
    if end_code != 0:  # PLC refused
        raise IOError(f"PLC returned MC end code 0x{end_code:04X}")  # report
    data = frame[11:]  # values
    if MC_DEVICES[dev][1]:  # bits, two per byte
        out = []  # values
        for b in data:  # each byte
            out += [b >> 4 & 1, b & 1]  # two bits
        return out[:count]  # trimmed
    return [struct.unpack("<h", data[i:i + 2])[0] for i in range(0, 2 * count, 2)]  # words


def _recv_exact(sock: socket.socket, n: int) -> bytes:  # read exactly n bytes
    buf = b""  # collected
    while len(buf) < n:  # until enough
        chunk = sock.recv(n - len(buf))  # read
        if not chunk:  # closed
            raise IOError("Connection closed by the PLC")  # report
        buf += chunk  # add
    return buf  # bytes


class Mitsubishi(PlcConnection):  # MC protocol 3E binary over TCP
    """Own implementation of the public MC protocol (same frames as pymcprotocol)."""  # class purpose

    target_id = "melsec"  # target

    def __init__(self, host: str, port: int = 5007, timeout: float = 2.0) -> None:  # settings
        self.host, self.port, self.timeout = host, port, timeout  # store
        self.sock: socket.socket | None = None  # TCP socket

    def connect(self) -> None:  # open TCP
        self.sock = socket.create_connection((self.host, self.port), self.timeout)  # connect

    def close(self) -> None:  # close TCP
        if self.sock:  # open
            self.sock.close()  # close
            self.sock = None  # forget

    def _exchange(self, frame: bytes) -> bytes:  # send a request, get the response
        self.sock.sendall(frame)  # send
        head = _recv_exact(self.sock, 9)  # subheader to data length
        length = struct.unpack("<H", head[7:9])[0]  # remaining bytes
        return head + _recv_exact(self.sock, length)  # whole frame

    def read_devices(self, address: str, count: int = 1) -> list[int]:  # batch read
        dev, num = parse_mc_address(address)  # parse
        return mc_parse_response(self._exchange(mc_read_request(dev, num, count)), dev, count)  # values

    def read(self, address: str) -> Any:  # read one device
        dev, _ = parse_mc_address(address)  # parse
        v = self.read_devices(address, 1)[0]  # value
        return bool(v) if MC_DEVICES[dev][1] else v  # bool for bit devices

    def write(self, address: str, value: Any) -> None:  # write one device
        dev, num = parse_mc_address(address)  # parse
        reply = self._exchange(mc_write_request(dev, num, [int(value)]))  # send
        mc_parse_response(reply, dev, 0)  # check the end code


# ======================================================================
# Omron FINS over TCP (CJ, CP, CS, NJ/NX with FINS enabled)
# ======================================================================

FINS_AREAS = {  # area letter -> (word code, bit code)
    "CIO": (0xB0, 0x30), "W": (0xB1, 0x31), "H": (0xB2, 0x32), "A": (0xB3, 0x33), "D": (0x82, 0x02),  # memory areas
}  # end areas
_FINS_ADDR = re.compile(r"^(CIO|W|H|A|D|DM)(\d+)(?:\.(\d{1,2}))?$")  # D100, CIO0.05, W10.3


def parse_fins_address(text: str) -> tuple[str, int, int | None]:  # "D100" -> ("D", 100, None)
    m = _FINS_ADDR.match(text.strip().upper())  # parse
    if not m:  # bad text
        raise ValueError(f"{text} is not an Omron address (examples: D100, CIO0.05, W10.3, H5)")  # report
    area, word, bit = m.groups()  # parts
    area = "D" if area == "DM" else area  # DM is D
    if bit is not None and int(bit) > 15:  # bit range
        raise ValueError(f"{text}: bit must be 0 to 15")  # report
    return area, int(word), int(bit) if bit is not None else None  # parts


def fins_command(mrc_src: bytes, data: bytes, server_node: int, client_node: int, sid: int) -> bytes:  # FINS/TCP frame
    fins = bytes([0x80, 0x00, 0x02, 0x00, server_node, 0x00, 0x00, client_node, 0x00, sid & 0xFF]) + mrc_src + data  # FINS header + command
    return b"FINS" + struct.pack(">III", len(fins) + 8, 2, 0) + fins  # TCP header (command 2 = frame send)


def fins_read_request(address: str, count: int, server_node: int, client_node: int, sid: int = 1) -> bytes:  # memory area read
    area, word, bit = parse_fins_address(address)  # parse
    code = FINS_AREAS[area][1 if bit is not None else 0]  # area code
    data = bytes([code]) + struct.pack(">H", word) + bytes([bit or 0]) + struct.pack(">H", count)  # area, address, count
    return fins_command(b"\x01\x01", data, server_node, client_node, sid)  # frame


def fins_write_request(address: str, values: list[int], server_node: int, client_node: int, sid: int = 1) -> bytes:  # memory area write
    area, word, bit = parse_fins_address(address)  # parse
    code = FINS_AREAS[area][1 if bit is not None else 0]  # area code
    payload = bytes(1 if v else 0 for v in values) if bit is not None else b"".join(struct.pack(">H", int(v) & 0xFFFF) for v in values)  # bits or words
    data = bytes([code]) + struct.pack(">H", word) + bytes([bit or 0]) + struct.pack(">H", len(values)) + payload  # request data
    return fins_command(b"\x01\x02", data, server_node, client_node, sid)  # frame


class Omron(PlcConnection):  # FINS/TCP client
    """Own implementation of the public FINS/TCP protocol."""  # class purpose

    target_id = "omron"  # target

    def __init__(self, host: str, port: int = 9600, timeout: float = 2.0) -> None:  # settings
        self.host, self.port, self.timeout = host, port, timeout  # store
        self.sock: socket.socket | None = None  # TCP socket
        self.client_node = 0  # node numbers from the handshake
        self.server_node = 0  # PLC node
        self.sid = 0  # service id counter

    def connect(self) -> None:  # open TCP and exchange node addresses
        self.sock = socket.create_connection((self.host, self.port), self.timeout)  # connect
        self.sock.sendall(b"FINS" + struct.pack(">IIII", 12, 0, 0, 0))  # node address request (client node 0 = auto)
        reply = _recv_exact(self.sock, 24)  # node address response
        if reply[:4] != b"FINS" or struct.unpack(">I", reply[12:16])[0] != 0:  # bad or refused
            raise IOError("PLC refused the FINS/TCP connection")  # report
        self.client_node = struct.unpack(">I", reply[16:20])[0] & 0xFF  # our node
        self.server_node = struct.unpack(">I", reply[20:24])[0] & 0xFF  # PLC node

    def close(self) -> None:  # close TCP
        if self.sock:  # open
            self.sock.close()  # close
            self.sock = None  # forget

    def _exchange(self, frame: bytes) -> bytes:  # send and return the FINS response data after the end code
        self.sock.sendall(frame)  # send
        head = _recv_exact(self.sock, 16)  # TCP header
        length = struct.unpack(">I", head[4:8])[0]  # length after the first 8 bytes
        body = _recv_exact(self.sock, length - 8)  # rest
        if struct.unpack(">I", head[12:16])[0] != 0:  # TCP-level error
            raise IOError("FINS/TCP error from the PLC")  # report
        end = struct.unpack(">H", body[12:14])[0]  # FINS end code (after 10-byte header + MRC/SRC)
        if end & 0x7FFF and end != 0x0040:  # error (0x0040 is a non-fatal warning)
            raise IOError(f"PLC returned FINS end code 0x{end:04X}")  # report
        return body[14:]  # data

    def read(self, address: str) -> Any:  # read one word or bit
        self.sid += 1  # next service id
        _, _, bit = parse_fins_address(address)  # bit or word
        data = self._exchange(fins_read_request(address, 1, self.server_node, self.client_node, self.sid))  # request
        return bool(data[0]) if bit is not None else struct.unpack(">h", data[:2])[0]  # value

    def write(self, address: str, value: Any) -> None:  # write one word or bit
        self.sid += 1  # next service id
        self._exchange(fins_write_request(address, [int(value)], self.server_node, self.client_node, self.sid))  # request


DRIVERS = {"s7": SiemensS7, "logix": AllenBradley, "melsec": Mitsubishi, "omron": Omron}  # target id -> driver class
