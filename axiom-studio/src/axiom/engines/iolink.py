"""IO-Link: device process-data descriptions, decoding/encoding and a virtual 8-port master.

Device descriptions are a small subset of an IODD (process data fields only). Real IODD XML files
can be read with read_iodd(). Limits: no ISDU parameter access, no events, no real master yet
(real masters are usually reached over Modbus TCP, OPC UA or their own REST interface).
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

import struct  # floats
import xml.etree.ElementTree as ET  # IODD reading
from dataclasses import dataclass, field  # records
from typing import Any  # generic values


@dataclass  # one process data field
class PdField:  # a value inside the process data
    name: str  # field name, for example Distance
    bit_offset: int  # offset from the least significant bit of the whole process data
    bit_length: int  # width in bits
    type: str = "UInteger"  # UInteger, Integer, Boolean, Float32
    gradient: float = 1.0  # engineering value = raw * gradient + offset
    offset: float = 0.0  # engineering offset
    unit: str = ""  # unit text


@dataclass  # one device type
class DeviceDescription:  # what a sensor or actuator sends and receives
    name: str  # product name
    vendor_id: int = 0  # IO-Link vendor id
    device_id: int = 0  # IO-Link device id
    pd_in_bits: int = 0  # process data in (device -> master) length
    pd_out_bits: int = 0  # process data out (master -> device) length
    pd_in: list[PdField] = field(default_factory=list)  # input fields
    pd_out: list[PdField] = field(default_factory=list)  # output fields


def decode(desc_fields: list[PdField], total_bits: int, data: bytes) -> dict[str, Any]:  # process data bytes -> values
    raw = int.from_bytes(data[: (total_bits + 7) // 8], "big")  # whole PD as one number (IO-Link is big-endian)
    out: dict[str, Any] = {}  # values
    for f in desc_fields:  # each field
        v = raw >> f.bit_offset & ((1 << f.bit_length) - 1)  # raw bits
        if f.type == "Boolean":  # bit
            out[f.name] = bool(v)  # bool
        elif f.type == "Integer":  # signed
            if v >= 1 << (f.bit_length - 1):  # negative
                v -= 1 << f.bit_length  # two's complement
            out[f.name] = v * f.gradient + f.offset if (f.gradient != 1.0 or f.offset) else v  # scaled
        elif f.type == "Float32":  # float
            out[f.name] = struct.unpack(">f", v.to_bytes(4, "big"))[0]  # float
        else:  # unsigned
            out[f.name] = v * f.gradient + f.offset if (f.gradient != 1.0 or f.offset) else v  # scaled
    return out  # values


def encode(desc_fields: list[PdField], total_bits: int, values: dict[str, Any]) -> bytes:  # values -> process data bytes
    raw = 0  # whole PD
    for f in desc_fields:  # each field
        if f.name not in values:  # not given
            continue  # leave zero
        v = values[f.name]  # value
        if f.type == "Boolean":  # bit
            bits = 1 if v else 0  # 0 or 1
        elif f.type == "Float32":  # float
            bits = int.from_bytes(struct.pack(">f", float(v)), "big")  # IEEE bits
        else:  # integer
            bits = int(round((v - f.offset) / f.gradient)) & ((1 << f.bit_length) - 1)  # raw value
        raw |= bits << f.bit_offset  # place it
    return raw.to_bytes((total_bits + 7) // 8, "big")  # bytes


# Generic example devices (no vendor products are copied; numbers are typical, not from a datasheet)
DISTANCE_SENSOR = DeviceDescription(  # optical distance sensor with two switch points
    "Generic laser distance sensor", 0, 1, 32, 0,  # identity and lengths
    [PdField("Distance", 16, 16, "UInteger", 0.1, 0.0, "mm"), PdField("Quality", 8, 8, "UInteger"),  # value and signal quality
     PdField("SSC1", 0, 1, "Boolean"), PdField("SSC2", 1, 1, "Boolean")],  # switch points
)  # end device
PHOTO_EYE = DeviceDescription(  # through-beam photo-eye with a contamination warning
    "Generic photo-eye", 0, 2, 8, 0,  # identity and lengths
    [PdField("Blocked", 0, 1, "Boolean"), PdField("Dirty", 1, 1, "Boolean"), PdField("Level", 2, 6, "UInteger")],  # fields
)  # end device
VALVE_TERMINAL = DeviceDescription(  # 8-coil valve island
    "Generic 8-coil valve terminal", 0, 3, 8, 8,  # identity and lengths
    [PdField("Pressure_OK", 0, 1, "Boolean")],  # input
    [PdField(f"Coil{i}", i, 1, "Boolean") for i in range(8)],  # one bit per coil
)  # end device


@dataclass  # one master port
class Port:  # pin 4 of an M12 socket
    number: int  # 1 to 8
    mode: str = "inactive"  # inactive, DI, DO, IOLINK
    device: DeviceDescription | None = None  # device in IO-Link mode
    pd_in: bytes = b""  # last input data
    pd_out: bytes = b""  # data to send
    pin4: bool = False  # level in DI/DO mode


class VirtualMaster:  # simulated IO-Link master with 8 ports
    """Ports carry SIO digital levels or IO-Link process data; maps into PLC words."""  # class purpose

    def __init__(self, name: str = "IOL_Master_1", ports: int = 8) -> None:  # empty master
        self.name = name  # device name
        self.ports = [Port(i + 1) for i in range(ports)]  # ports 1..n

    def port(self, n: int) -> Port:  # get a port by number
        return self.ports[n - 1]  # list index

    def plug(self, n: int, device: DeviceDescription) -> None:  # connect an IO-Link device
        p = self.port(n)  # the port
        p.mode, p.device = "IOLINK", device  # IO-Link mode
        p.pd_in = bytes((device.pd_in_bits + 7) // 8)  # zero input data
        p.pd_out = bytes((device.pd_out_bits + 7) // 8)  # zero output data

    def device_sends(self, n: int, values: dict[str, Any]) -> None:  # simulated device updates its inputs
        p = self.port(n)  # the port
        p.pd_in = encode(p.device.pd_in, p.device.pd_in_bits, values)  # new data

    def read(self, n: int) -> dict[str, Any]:  # decoded inputs of a port
        p = self.port(n)  # the port
        if p.mode == "DI":  # digital input
            return {"DI": p.pin4}  # level
        if p.mode != "IOLINK" or p.device is None:  # nothing to read
            return {}  # empty
        return decode(p.device.pd_in, p.device.pd_in_bits, p.pd_in)  # values

    def write(self, n: int, values: dict[str, Any]) -> None:  # PLC writes outputs to a port
        p = self.port(n)  # the port
        if p.mode == "DO":  # digital output
            p.pin4 = bool(values.get("DO", False))  # level
        elif p.mode == "IOLINK" and p.device is not None:  # process data out
            p.pd_out = encode(p.device.pd_out, p.device.pd_out_bits, values)  # bytes

    def plc_words(self) -> list[int]:  # input process data as 16-bit words for %IW (2 words per port)
        out = []  # words
        for p in self.ports:  # each port
            data = (p.pd_in if p.mode == "IOLINK" else bytes([int(p.pin4)])).ljust(4, b"\x00")[:4]  # 4 bytes per port
            out += [int.from_bytes(data[0:2], "big"), int.from_bytes(data[2:4], "big")]  # two words
        return out  # 16 words for 8 ports


def read_iodd(xml_text: str) -> DeviceDescription:  # read process data from a real IODD file
    root = ET.fromstring(xml_text)  # parse
    def local(tag: str) -> str:  # tag without namespace
        return tag.split("}")[-1]  # local name
    ident = next((e for e in root.iter() if local(e.tag) == "DeviceIdentity"), None)  # identity element
    name = ident.get("deviceName", ident.get("deviceId", "IODD device")) if ident is not None else "IODD device"  # name (may be a text id)
    desc = DeviceDescription(name, int(ident.get("vendorId", 0)) if ident is not None else 0, int(ident.get("deviceId", 0)) if ident is not None else 0)  # identity
    for pd in root.iter():  # find ProcessDataIn / ProcessDataOut
        kind = local(pd.tag)  # tag name
        if kind not in ("ProcessDataIn", "ProcessDataOut"):  # other element
            continue  # skip
        bits = int(pd.get("bitLength", 0))  # length
        fields = []  # fields
        for item in pd.iter():  # record items
            if local(item.tag) != "RecordItem":  # other element
                continue  # skip
            dt = next((c for c in item if local(c.tag) == "SimpleDatatype"), None)  # data type
            xtype = (dt.get("{http://www.w3.org/2001/XMLSchema-instance}type", "") if dt is not None else "")  # xsi:type
            typ = {"BooleanT": "Boolean", "IntegerT": "Integer", "Float32T": "Float32"}.get(xtype, "UInteger")  # our type
            length = 1 if typ == "Boolean" else 32 if typ == "Float32" else int(dt.get("bitLength", 8)) if dt is not None else 8  # width
            fields.append(PdField(f"Item{item.get('subindex')}", int(item.get("bitOffset", 0)), length, typ))  # field (name ids need the text table)
        if not fields and bits:  # simple type without records
            fields.append(PdField("Value", 0, bits, "UInteger"))  # whole PD
        if kind == "ProcessDataIn":  # inputs
            desc.pd_in_bits, desc.pd_in = bits, fields  # store
        else:  # outputs
            desc.pd_out_bits, desc.pd_out = bits, fields  # store
    return desc  # device
