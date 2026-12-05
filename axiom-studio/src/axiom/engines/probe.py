"""Debug probes: find ST-LINK / CMSIS-DAP / J-Link probes on USB and turn OpenOCD's log into plain advice when something goes wrong."""  # module purpose

from __future__ import annotations  # allow modern type hints

import re  # log patterns
from dataclasses import dataclass, field  # simple records
from typing import Callable, Iterable  # injectable USB lister

KNOWN_PROBES: dict[tuple[int, int], tuple[str, str]] = {  # (USB vendor id, product id) -> (probe type, model text)
    (0x0483, 0x3744): ("ST-LINK", "ST-LINK/V1"),  # oldest ST-LINK
    (0x0483, 0x3748): ("ST-LINK", "ST-LINK/V2"),  # stand-alone V2 dongle
    (0x0483, 0x374B): ("ST-LINK", "ST-LINK/V2-1 (Nucleo / Discovery)"),  # on-board V2-1 with virtual COM port
    (0x0483, 0x374A): ("ST-LINK", "ST-LINK/V2-1 (no mass storage)"),  # V2-1 variant
    (0x0483, 0x3752): ("ST-LINK", "ST-LINK/V2-1 (no mass storage)"),  # V2-1 variant
    (0x0483, 0x374E): ("ST-LINK", "STLINK-V3"),  # V3
    (0x0483, 0x374F): ("ST-LINK", "STLINK-V3 (with bridge)"),  # V3 with bridge
    (0x0483, 0x3753): ("ST-LINK", "STLINK-V3 (two COM ports)"),  # V3 variant
    (0x0483, 0x3754): ("ST-LINK", "STLINK-V3 (no mass storage)"),  # V3 variant
    (0x0D28, 0x0204): ("CMSIS-DAP", "Arm DAPLink"),  # DAPLink firmware (micro:bit, many NXP and other boards)
    (0x2E8A, 0x000C): ("CMSIS-DAP", "Raspberry Pi Debug Probe"),  # Pico-based debug probe
    (0x1FC9, 0x0090): ("CMSIS-DAP", "NXP MCU-Link"),  # NXP MCU-Link
    (0x1FC9, 0x0143): ("CMSIS-DAP", "NXP MCU-Link (CMSIS-DAP mode)"),  # MCU-Link variant
    (0xC251, 0xF001): ("CMSIS-DAP", "Keil ULINK-ME (CMSIS-DAP)"),  # ULINK in CMSIS-DAP mode
    (0x1366, 0x0101): ("J-Link", "SEGGER J-Link"),  # J-Link
    (0x1366, 0x0105): ("J-Link", "SEGGER J-Link (with COM port)"),  # J-Link with VCOM
    (0x1366, 0x1015): ("J-Link", "SEGGER J-Link OB"),  # on-board J-Link
    (0x1366, 0x1020): ("J-Link", "SEGGER J-Link OB (Microchip)"),  # Microchip boards with J-Link OB
}  # end table; names are only used to recognise hardware, never shown as branding


@dataclass  # plain record
class UsbDevice:  # one USB device the operating system reports
    vid: int  # vendor id
    pid: int  # product id
    serial: str = ""  # serial number (tells two probes apart)
    description: str = ""  # text from the driver
    port: str = ""  # virtual COM port of the probe, if it has one


@dataclass  # plain record
class ProbeInfo:  # one recognised debug probe
    kind: str  # ST-LINK, CMSIS-DAP or J-Link (matches openocd.PROBES)
    model: str  # model text, for example "ST-LINK/V2-1 (Nucleo / Discovery)"
    serial: str  # serial number, passed to OpenOCD to pick this probe
    com_port: str = ""  # its virtual COM port, so the comms monitor can open it


def _pyserial_devices() -> list[UsbDevice]:  # USB devices that have a COM port (pyserial)
    try:  # pyserial may be missing
        from serial.tools import list_ports  # port listing
    except ImportError:  # not installed
        return []  # nothing
    return [UsbDevice(p.vid, p.pid, p.serial_number or "", p.description or "", p.device) for p in list_ports.comports() if p.vid is not None]  # USB-backed ports only


def _pyusb_devices() -> list[UsbDevice]:  # every USB device (pyusb + libusb), finds probes without a COM port
    try:  # optional dependency
        import usb.core  # pyusb
        devs = list(usb.core.find(find_all=True))  # every device
    except Exception:  # pyusb or libusb missing, or no permission
        return []  # nothing
    out = []  # result
    for d in devs:  # each device
        serial = ""  # serial number, if readable
        try:  # reading strings needs permission
            serial = d.serial_number or ""  # string descriptor
        except Exception:  # no permission or no driver
            pass  # keep empty
        out.append(UsbDevice(d.idVendor, d.idProduct, serial))  # one row
    return out  # devices


def detect_probes(lister: Callable[[], Iterable[UsbDevice]] | None = None) -> list[ProbeInfo]:  # recognised probes on USB, one per serial number
    devices = list(lister()) if lister else _pyusb_devices() + _pyserial_devices()  # injected (tests) or real lists
    found: dict[str, ProbeInfo] = {}  # serial (or vid:pid) -> probe
    for d in devices:  # each device
        known = KNOWN_PROBES.get((d.vid, d.pid))  # recognised?
        if known is None:  # not a probe
            continue  # skip
        key = d.serial or f"{d.vid:04x}:{d.pid:04x}"  # identity
        info = found.setdefault(key, ProbeInfo(known[0], known[1], d.serial))  # merge the two lists
        if d.port and not info.com_port:  # this row knows the COM port
            info.com_port = d.port  # remember it
    return list(found.values())  # probes


NO_PROBE_FALLBACK = ("No debug probe was found. You can still build, debug on the virtual board (QEMU), "  # fallback text, part 1
                     "and use the comms monitor and motor test panel with the built-in fake board.")  # fallback text, part 2


@dataclass  # plain record
class Diagnosis:  # plain advice for one OpenOCD failure
    code: str  # short id, for tests and logs
    title: str  # one-line summary
    advice: list[str] = field(default_factory=list)  # what to try, in order
    log_line: str = ""  # the OpenOCD line that matched


_RULES: list[tuple[str, str, str, list[str]]] = [  # (regex, code, title, advice), first match wins
    (r"LIBUSB_ERROR_ACCESS|LIBUSB_ERROR_NOT_SUPPORTED|could not claim interface|libusb_open\(\) failed", "driver",  # USB driver problem
     "The probe is on USB but OpenOCD cannot open it (driver).",  # title
     ["Windows: install the probe's USB driver (ST-LINK: ST's driver package; CMSIS-DAP v1/J-Link: switch the device to WinUSB with Zadig, an open-source tool).",  # driver advice
      "Close any other program that is using the probe (another IDE, a second Axiom window, a running OpenOCD).",  # busy advice
      "Linux: add the probe's udev rules or run as a user in the plugdev group."]),  # linux advice
    (r"open failed|No ST-?LINK detected|unable to find a matching CMSIS-DAP device|No J-Link device found|no device found|Error: unable to open ftdi device|couldn't find a matching", "no_probe",  # probe missing
     "No debug probe found on USB.",  # title
     ["Plug the probe in with a data USB cable (some cables carry power only).",  # cable advice
      "Check that the probe type in the toolbar matches the probe you have (ST-LINK, CMSIS-DAP or J-Link).",  # type advice
      "If it is on a Nucleo/Discovery board, make sure the two ST-LINK jumpers (CN2) are fitted.",  # jumper advice
      NO_PROBE_FALLBACK]),  # fallback
    (r"[Tt]arget voltage may be too low|Target voltage:\s*0\.\d+|target voltage.*too low", "no_power",  # board not powered
     "The probe sees no (or too low) target voltage: the board is not powered.",  # title
     ["Power the board (battery or USB) and check the 3.3 V rail.",  # power advice
      "Connect the probe's VTref/VDD pin to the board's 3.3 V so the probe can sense it.",  # vref advice
      "Check the GND wire between probe and board."]),  # gnd advice
    (r"init mode failed|unable to connect to the target|Error connecting DP|cannot read IDR|Could not initialize the debug port|DAP init failed|Error: Failed to read memory at 0xe000ed00", "no_target",  # target not answering
     "The probe works but the microcontroller does not answer.",  # title
     ["Check SWDIO, SWCLK, GND and NRST wiring (short wires, under 20 cm).",  # wiring advice
      "Try 'Connect under reset' (holds NRST while connecting) if the firmware sleeps or reuses the SWD pins.",  # reset advice
      "Lower the SWD speed to 1000 kHz or less.",  # speed advice
      "Check BOOT0 is low and the chip is not held in reset."]),  # boot advice
    (r"Device Security Bit Set|read ?out protection|RDP level|flash write protected|stm32x unlock|Device is locked|is protected|device protected", "protected",  # flash locked
     "The chip's flash is read- or write-protected.",  # title
     ["Removing read protection erases the whole flash, so Axiom never does it by itself.",  # warning
      "If you accept losing the flash contents, run 'stm32f4x unlock 0' from the OpenOCD console, then power-cycle the board."]),  # how
    (r"couldn't bind .* to socket|Address already in use|bind.*failed", "port_busy",  # port taken
     "Another OpenOCD (or another program) already uses the debug ports.",  # title
     ["Stop the other debug session, or change the GDB/Tcl ports in Settings."]),  # advice
    (r"[Vv]erify [Ff]ailed|checksum mismatch|contents differ", "verify_failed",  # verify mismatch
     "The firmware was written but reading it back gave different bytes.",  # title
     ["Try again at a lower SWD speed.", "Check the board's supply is stable while flashing (motors off).",  # advice
      "If it keeps failing, the flash may be worn or protected."]),  # advice
    (r"Can't find .*\.cfg|couldn't open .*\.cfg", "scripts_missing",  # install problem
     "OpenOCD cannot find its configuration scripts.",  # title
     ["The Axiom installer ships them in engines\\openocd\\share\\openocd\\scripts; repair the install or set OpenOCD's path in Settings."]),  # advice
    (r"[Uu]nexpected idcode|UNEXPECTED idcode|Unknown flash device|flash size probe failed|wrong device", "wrong_target",  # wrong chip family
     "The chip on the board is not the one the project expects.",  # title
     ["Check the MCU part number in the firmware settings (it picks the OpenOCD target script)."]),  # advice
]  # end rules


def explain_openocd(log: str) -> Diagnosis:  # read an OpenOCD log and say what went wrong in plain words
    for pattern, code, title, advice in _RULES:  # each rule in priority order
        for line in log.splitlines():  # each log line
            if re.search(pattern, line):  # matches
                return Diagnosis(code, title, list(advice), line.strip())  # advice for it
    tail = [l for l in log.strip().splitlines() if l.strip()][-1:]  # last non-empty line
    return Diagnosis("unknown", "OpenOCD failed for a reason Axiom does not recognise.", ["Read the OpenOCD log in the Console; the last line is usually the cause."], tail[0] if tail else "")  # fallback


def format_diagnosis(d: Diagnosis) -> str:  # one text block for the Problems dock and message boxes
    lines = [d.title]  # summary
    lines += [f"  {i}. {a}" for i, a in enumerate(d.advice, 1)]  # numbered advice
    if d.log_line:  # matched line
        lines.append(f"  OpenOCD said: {d.log_line}")  # evidence
    return "\n".join(lines)  # block
