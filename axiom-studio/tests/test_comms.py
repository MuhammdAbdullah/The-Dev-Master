"""Tests of PLC brand drivers, Modbus, OPC UA and IO-Link (loopback servers only, no real PLC)."""  # module purpose

import socket  # fake PLC servers
import struct  # frames
import threading  # server threads

import pytest  # test framework

from axiom.engines import iolink, modbus, plc_drivers  # code under test
from axiom.engines.plc_project import PlcProject, PouSource, Tag  # PLC project
from axiom.engines.plc_runtime import PlcRuntime  # simulator


# ---- Modbus -----------------------------------------------------------------

def test_crc16_known_value():  # CRC from the Modbus specification example
    assert modbus.crc16(bytes([0x01, 0x03, 0x00, 0x00, 0x00, 0x0A])) == 0xCDC5  # known CRC (sent as C5 CD)


def test_modbus_tcp_round_trip():  # real TCP sockets on localhost
    store = modbus.DataStore()  # tables
    store.input[3] = 1234  # an input register
    store.discrete[9] = True  # a discrete input
    srv = modbus.ModbusTcpServer(store, port=0).start()  # free port
    try:  # always stop the server
        c = modbus.ModbusTcpClient("127.0.0.1", srv.port).connect()  # client
        c.write_register(5, 42)  # FC6
        c.write_registers(10, [1, 2, 3])  # FC16
        c.write_coil(7, True)  # FC5
        c.write_coils(20, [True, False, True])  # FC15
        assert c.read_holding(5, 1) == [42]  # FC3
        assert c.read_holding(10, 3) == [1, 2, 3]  # FC3 several
        assert c.read_input(3, 1) == [1234]  # FC4
        assert c.read_coils(20, 3) == [True, False, True]  # FC1
        assert c.read_discrete(9, 1) == [True]  # FC2
        with pytest.raises(modbus.ModbusError) as err:  # out of range
            c.read_holding(5000, 1)  # beyond the table
        assert err.value.code == 2  # illegal data address
        c.close()  # done
    finally:  # cleanup
        srv.stop()  # stop


def test_modbus_rtu_bus_and_crc_error():  # simulated RS-485
    bus = modbus.RtuBus()  # bus
    slave = modbus.DataStore()  # motor driver tables
    slave.holding[0] = 1500  # MOTOR_RPM
    bus.attach(2, slave)  # unit 2
    m = modbus.RtuMaster(bus, 2)  # master
    assert m.read_holding(0, 1) == [1500]  # read
    m.write_register(1, 750)  # speed set point
    assert slave.holding[1] == 750  # arrived
    bad = bytearray(modbus.rtu_frame(2, bytes([3, 0, 0, 0, 1])))  # valid frame
    bad[-1] ^= 0xFF  # break the CRC
    assert bus.transact(bytes(bad)) is None and bus.errors == 1  # slave stays silent
    with pytest.raises(modbus.ModbusError):  # nobody at unit 9
        modbus.RtuMaster(bus, 9).read_holding(0, 1)  # timeout


def test_plc_modbus_bridge_openplc_map():  # %QX -> coils, %MW -> holding 1024+
    p = PlcProject()  # project
    p.add_tag(Tag("Run", "BOOL", "%QX0.2"))  # output bit
    p.add_tag(Tag("Speed", "INT", "%MW0"))  # memory word written by the HMI
    p.add_tag(Tag("Shown", "INT", "%QW1"))  # output word
    p.pous.append(PouSource("Main", body="Run := TRUE; Shown := Speed * 2;"))  # program
    rt = PlcRuntime(p)  # simulator
    assert rt.start().ok  # compiles
    store = modbus.DataStore()  # tables
    bridge = modbus.PlcModbusBridge(rt, store)  # link
    store.handle(struct.pack(">BHH", modbus.WRITE_REGISTER, 1024, 300))  # HMI writes Speed
    rt.scan()  # one scan
    bridge.sync()  # image -> tables
    assert store.coils[2] is True  # Run on coil 2
    assert store.holding[1] == 600  # Shown on holding 1
    assert modbus.address_for("holding", 1024) == "%MW0"  # map both ways
    assert modbus.modbus_for("%IX1.3") == ("discrete", 11)  # bit numbering


# ---- Siemens S7 against a real Snap7 server ----------------------------------

def test_s7_address_parser():  # address text -> parts
    a = plc_drivers.parse_s7_address("DB1.DBX4.3")  # bit in a DB
    assert (a.area, a.db, a.byte, a.bit, a.type) == ("DB", 1, 4, 3, "BOOL")  # parsed
    assert plc_drivers.parse_s7_address("MW10").type == "INT"  # word default INT
    assert plc_drivers.parse_s7_address("DB2.DBD0:REAL").type == "REAL"  # typed
    assert plc_drivers.parse_s7_address("E0.1").area == "I"  # German mnemonic
    with pytest.raises(ValueError):  # bit missing
        plc_drivers.parse_s7_address("M10")  # needs .bit
    with pytest.raises(ValueError):  # REAL does not fit a word
        plc_drivers.parse_s7_address("MW0:REAL")  # wrong size


def _free_port() -> int:  # find a free TCP port
    with socket.socket() as s:  # temporary socket
        s.bind(("127.0.0.1", 0))  # any port
        return s.getsockname()[1]  # its number


def test_s7_live_tags_with_snap7_server():  # python-snap7 client against its own server
    snap7 = pytest.importorskip("snap7")  # skipped (and reported) when not installed
    from snap7.type import SrvArea  # server areas
    import ctypes  # shared memory for the server
    db1 = (ctypes.c_uint8 * 16)()  # DB1, 16 bytes
    mk = (ctypes.c_uint8 * 32)()  # merker area
    srv = snap7.server.Server()  # server
    srv.register_area(SrvArea.DB, 1, db1)  # expose DB1
    srv.register_area(SrvArea.MK, 0, mk)  # expose M
    port = _free_port()  # free port (102 needs admin rights)
    srv.start(tcp_port=port)  # start
    try:  # always stop
        with plc_drivers.SiemensS7("127.0.0.1", 0, 1, port) as plc:  # connect
            plc.write("DB1.DBW2", -1234)  # INT
            plc.write("DB1.DBD4:REAL", 12.5)  # REAL
            plc.write("M3.5", True)  # bit
            assert plc.read("DB1.DBW2") == -1234  # read back
            assert plc.read("DB1.DBD4:REAL") == 12.5  # read back
            assert plc.read("M3.5") is True and plc.read("M3.4") is False  # only one bit changed
            with pytest.raises(plc_drivers.DownloadNotSupported):  # honest refusal
                plc.download_program(b"")  # not possible
    finally:  # cleanup
        srv.stop()  # stop
        srv.destroy()  # free


# ---- Mitsubishi MC protocol against a fake PLC -----------------------------

def _serve_once(handler) -> int:  # run a one-connection TCP server; returns its port
    s = socket.socket()  # listening socket
    s.bind(("127.0.0.1", 0))  # free port
    s.listen(1)  # one client

    def run():  # thread body
        conn, _ = s.accept()  # client
        with conn:  # close when done
            handler(conn)  # talk
        s.close()  # stop listening

    threading.Thread(target=run, daemon=True).start()  # background
    return s.getsockname()[1]  # port


def test_mc_protocol_frames_and_exchange():  # 3E binary read and write of D registers
    req = plc_drivers.mc_read_request("D", 100, 2)  # read D100..D101
    assert req[:2] == b"\x50\x00" and req[11:13] == b"\x01\x04" and req[15:18] == (100).to_bytes(3, "little") and req[18] == 0xA8  # header, command, device
    memory = {100: 7, 101: -3}  # fake D registers

    def plc(conn):  # fake PLC
        for _ in range(2):  # two requests
            head = conn.recv(9)  # header
            body = conn.recv(struct.unpack("<H", head[7:9])[0])  # body
            cmd = struct.unpack("<H", body[2:4])[0]  # command
            start = int.from_bytes(body[6:9], "little")  # device number
            count = struct.unpack("<H", body[10:12])[0]  # count
            if cmd == 0x1401:  # write
                memory[start] = struct.unpack("<h", body[12:14])[0]  # store
                data = b""  # no data
            else:  # read
                data = b"".join(struct.pack("<h", memory.get(start + i, 0)) for i in range(count))  # words
            resp = b"\xd0\x00\x00\xff\xff\x03\x00" + struct.pack("<H", len(data) + 2) + b"\x00\x00" + data  # response
            conn.sendall(resp)  # send

    port = _serve_once(plc)  # start fake PLC
    with plc_drivers.Mitsubishi("127.0.0.1", port) as m:  # connect
        m.write("D102", 55)  # write
        assert m.read_devices("D100", 3) == [7, -3, 55]  # read three
    assert plc_drivers.parse_mc_address("X1A") == ("X", 26)  # hex numbering for X


# ---- Omron FINS against a fake PLC ------------------------------------------

def test_fins_handshake_and_read():  # node handshake then DM read
    def plc(conn):  # fake PLC
        conn.recv(20)  # node address request
        conn.sendall(b"FINS" + struct.pack(">IIIII", 16, 1, 0, 0x22, 0x01))  # client node 0x22, server node 1
        req = conn.recv(64)  # read request
        assert req[16 + 10:16 + 12] == b"\x01\x01" and req[16 + 12] == 0x82  # memory read of DM
        fins = bytes([0xC0, 0, 2, 0, 0x22, 0, 0, 1, 0, req[16 + 9]]) + b"\x01\x01\x00\x00" + struct.pack(">h", -5)  # response
        conn.sendall(b"FINS" + struct.pack(">III", len(fins) + 8, 2, 0) + fins)  # send

    port = _serve_once(plc)  # start fake PLC
    with plc_drivers.Omron("127.0.0.1", port) as o:  # connect
        assert (o.client_node, o.server_node) == (0x22, 1)  # handshake
        assert o.read("D100") == -5  # value


def test_allen_bradley_download_refused():  # honest limit even without a connection
    with pytest.raises(plc_drivers.DownloadNotSupported, match="vendor"):  # message names the reason
        plc_drivers.AllenBradley("192.0.2.1").download_program()  # refused


# ---- OPC UA -----------------------------------------------------------------

def test_opcua_publishes_and_accepts_writes():  # asyncua server and client on localhost
    pytest.importorskip("asyncua")  # skipped when not installed
    from asyncua.sync import Client  # client
    from axiom.engines import opcua  # code under test
    tags = [Tag("Count", "INT"), Tag("Running", "BOOL"), Tag("SpeedSet", "INT")]  # tags
    nodes = opcua.address_space("FC1", tags, writable={"SpeedSet"})  # nodes
    port = _free_port()  # free port
    srv = opcua.OpcUaServer("FC1", nodes, f"opc.tcp://127.0.0.1:{port}/axiom/").start()  # start
    try:  # always stop
        srv.publish({"Count": 7, "Running": True})  # push values
        with Client(f"opc.tcp://127.0.0.1:{port}/axiom/") as c:  # connect
            idx = c.get_namespace_index(opcua.NAMESPACE)  # namespace
            assert c.get_node(f"ns={idx};s=FC1.Count").read_value() == 7  # value arrived
            assert c.get_node(f"ns={idx};s=FC1.Running").read_value() is True  # bool arrived
            from asyncua import ua  # types
            c.get_node(f"ns={idx};s=FC1.SpeedSet").write_value(ua.Variant(900, ua.VariantType.Int16))  # client writes
        assert srv.poll_writes() == {"SpeedSet": 900}  # the PLC sees it
    finally:  # cleanup
        srv.stop()  # stop


# ---- IO-Link ----------------------------------------------------------------

def test_iolink_encode_decode_and_master():  # process data round trip
    d = iolink.DISTANCE_SENSOR  # example device
    data = iolink.encode(d.pd_in, d.pd_in_bits, {"Distance": 123.4, "Quality": 200, "SSC1": True})  # encode
    v = iolink.decode(d.pd_in, d.pd_in_bits, data)  # decode
    assert abs(v["Distance"] - 123.4) < 0.05 and v["Quality"] == 200 and v["SSC1"] and not v["SSC2"]  # same values
    m = iolink.VirtualMaster()  # 8 ports
    m.plug(2, iolink.PHOTO_EYE)  # photo-eye on port 2
    m.device_sends(2, {"Blocked": True, "Level": 40})  # device data
    assert m.read(2)["Blocked"] is True  # decoded
    assert len(m.plc_words()) == 16 and m.plc_words()[2] != 0  # mapped to PLC words
