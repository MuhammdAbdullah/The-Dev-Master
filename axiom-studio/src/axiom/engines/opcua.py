"""OPC UA server that publishes PLC tags (counts and states for SCADA or MES).

Uses asyncua (LGPL-3.0, pure Python) so it runs in the cloud tests and on Windows. open62541
(MPL-2.0, C) can replace it later for speed; the address space below stays the same.
Limits: no security policies (None only) and no historical access yet.
"""  # module purpose and limits

from __future__ import annotations  # allow modern type hints

from dataclasses import dataclass  # records
from typing import Any  # generic values

NAMESPACE = "urn:axiom-studio:plc"  # namespace URI for PLC tags


@dataclass  # one published variable
class UaNode:  # how a tag appears in OPC UA
    path: str  # PLC tag path, for example Count or Main.State
    node_id: str  # string NodeId, for example ns=2;s=PLC_1.Count
    browse_name: str  # name shown in the client's tree
    type: str  # IEC type
    writable: bool  # clients may write it


def address_space(plc_name: str, tags: list[Any], writable: set[str] | None = None) -> list[UaNode]:  # tags -> OPC UA nodes
    writable = {w.upper() for w in (writable or set())}  # case-insensitive
    out = []  # nodes
    for t in tags:  # each PLC tag (Tag records)
        out.append(UaNode(t.name, f"ns=2;s={plc_name}.{t.name}", t.name, t.type, t.name.upper() in writable))  # node
    return out  # list


_UA_TYPES = {"BOOL": "Boolean", "INT": "Int16", "DINT": "Int32", "SINT": "SByte", "UINT": "UInt16", "UDINT": "UInt32",  # IEC -> UA
             "USINT": "Byte", "BYTE": "Byte", "WORD": "UInt16", "DWORD": "UInt32", "REAL": "Float", "LREAL": "Double",  # more
             "TIME": "Int64", "STRING": "String", "LINT": "Int64"}  # more


def ua_variant_type(iec_type: str) -> str:  # IEC type -> OPC UA built-in type name
    return _UA_TYPES.get(iec_type.upper(), "Double")  # fallback Double


class OpcUaServer:  # publishes PLC tags while the simulation or real PLC runs
    """start(), publish(values) after each scan, poll_writes() returns client writes."""  # class purpose

    def __init__(self, plc_name: str, nodes: list[UaNode], endpoint: str = "opc.tcp://127.0.0.1:4840/axiom/") -> None:  # settings
        self.plc_name = plc_name  # folder name
        self.nodes = nodes  # what to publish
        self.endpoint = endpoint  # URL
        self.server = None  # asyncua sync server once started
        self._vars: dict[str, Any] = {}  # path -> asyncua node
        self._last: dict[str, Any] = {}  # last value we published

    def start(self) -> "OpcUaServer":  # start serving
        try:  # optional library
            from asyncua import ua  # types
            from asyncua.sync import Server  # blocking wrapper
        except ImportError:  # missing
            raise RuntimeError("asyncua is not installed (pip install asyncua)") from None  # report
        self.server = Server()  # new server
        self.server.set_endpoint(self.endpoint)  # URL
        self.server.set_server_name("Axiom Studio PLC (simulation)")  # name clients see
        self.server.set_security_policy([ua.SecurityPolicyType.NoSecurity])  # no security yet (limit)
        idx = self.server.register_namespace(NAMESPACE)  # our namespace
        folder = self.server.nodes.objects.add_folder(f"ns={idx};s={self.plc_name}", self.plc_name)  # PLC folder
        for n in self.nodes:  # each tag
            vtype = getattr(ua.VariantType, ua_variant_type(n.type))  # UA type
            default = False if n.type == "BOOL" else ("" if n.type == "STRING" else 0)  # first value
            var = folder.add_variable(f"ns={idx};s={self.plc_name}.{n.browse_name}", n.browse_name, ua.Variant(default, vtype))  # node
            if n.writable:  # clients may write
                var.set_writable()  # allow it
            self._vars[n.path] = (var, vtype)  # remember
            self._last[n.path] = default  # remember
        self.server.start()  # listen
        return self  # chain

    def stop(self) -> None:  # stop serving
        if self.server is not None:  # running
            self.server.stop()  # stop
            self.server = None  # forget

    def publish(self, values: dict[str, Any]) -> None:  # push PLC values to OPC UA
        from asyncua import ua  # types
        for path, (var, vtype) in self._vars.items():  # each node
            if path in values and values[path] != self._last.get(path):  # changed
                v = values[path]  # value
                v = float(v) if vtype in (ua.VariantType.Float, ua.VariantType.Double) else v  # floats for REAL
                var.write_value(ua.Variant(v, vtype))  # publish
                self._last[path] = values[path]  # remember

    def poll_writes(self) -> dict[str, Any]:  # values clients wrote since the last publish
        out = {}  # changes
        for path, (var, _) in self._vars.items():  # each node
            v = var.read_value()  # current server value
            if v != self._last.get(path):  # changed by a client
                out[path] = v  # report
                self._last[path] = v  # accept it
        return out  # changes
