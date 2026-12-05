"""Part builder: from a part number or datasheet to symbol, footprint, 3D body, SPICE model and driver stub (no Qt needed)."""  # module purpose

from __future__ import annotations  # allow modern type hints

import json  # part record
import re  # datasheet text search
from dataclasses import asdict, dataclass, field  # simple records
from pathlib import Path  # file paths

from . import step_writer as sw  # STEP bodies

LIMITS = ("Values are read from the datasheet text or decoded from the part number and may be wrong; each one shows its source. "  # part 1
          "Footprints follow simplified IPC-7351 nominal rules: compare them with the datasheet land pattern before ordering boards. "  # part 2
          "3D bodies are simple blocks. SPICE models are pin-level behaviour stubs (supply current and input loading), not the real part.")  # part 3


# ---- records ---------------------------------------------------------------------------
@dataclass  # plain record
class Value:  # one extracted value the user must be able to check
    key: str  # what it is, for example "supply_max_v"
    value: str  # the value as text
    confidence: str = "low"  # high, medium or low
    source: str = ""  # where it came from: "datasheet p.3", "part number", "Axiom table"
    evidence: str = ""  # the text it was read from
    confirmed: bool = False  # the user checked it

    @property  # derived
    def flagged(self) -> bool:  # needs the user's attention
        return not self.confirmed and self.confidence != "high"  # uncertain and unchecked


@dataclass  # plain record
class Pin:  # one pin
    number: str  # pad number, "1"
    name: str  # signal name, "VDD"
    type: str = "passive"  # KiCad electrical type


@dataclass  # plain record
class PartSpec:  # everything known about one part
    part_number: str  # as typed by the user
    values: dict[str, Value] = field(default_factory=dict)  # extracted values by key
    pins: list[Pin] = field(default_factory=list)  # pin table
    pins_source: str = ""  # where the pin table came from
    pins_confirmed: bool = False  # the user checked the pin table

    def get(self, key: str, default: str = "") -> str:  # value text or default
        v = self.values.get(key)  # look it up
        return v.value if v else default  # text

    def put(self, key: str, value: str, confidence: str, source: str, evidence: str = "") -> None:  # keep the best value for a key
        order = {"low": 0, "medium": 1, "high": 2}  # confidence ranking
        old = self.values.get(key)  # existing value
        if old is None or order[confidence] > order[old.confidence]:  # better or first
            self.values[key] = Value(key, value, confidence, source, evidence[:160])  # store

    def flagged(self) -> list[str]:  # keys the user still has to confirm
        out = [k for k, v in self.values.items() if v.flagged]  # uncertain values
        if self.pins and not self.pins_confirmed:  # pin table not checked
            out.append("pins")  # needs checking
        return out  # list

    def to_json(self) -> str:  # saved part record
        return json.dumps({"part_number": self.part_number, "values": {k: asdict(v) for k, v in self.values.items()},  # values
                           "pins": [asdict(p) for p in self.pins], "pins_source": self.pins_source, "pins_confirmed": self.pins_confirmed}, indent=1)  # pins

    @classmethod  # alternative constructor
    def from_json(cls, text: str) -> "PartSpec":  # read a saved record
        d = json.loads(text)  # parse
        spec = cls(d["part_number"], {k: Value(**v) for k, v in d.get("values", {}).items()},  # values
                   [Pin(**p) for p in d.get("pins", [])], d.get("pins_source", ""), d.get("pins_confirmed", False))  # pins
        return spec  # record


# ---- package families (nominal sizes; flagged as medium confidence) ---------------------
PACKAGES = {  # family: body length x width x height (mm), pitch, lead span tip-to-tip, lead length, lead width
    "SOIC": dict(body=(4.9, 3.9, 1.5), pitch=1.27, span=6.0, lead=1.04, lw=0.42),  # small outline
    "SOP": dict(body=(5.0, 4.4, 1.5), pitch=1.27, span=6.2, lead=0.8, lw=0.4),  # SOP
    "TSSOP": dict(body=(5.0, 4.4, 1.1), pitch=0.65, span=6.4, lead=0.6, lw=0.25),  # thin shrink SO
    "HTSSOP": dict(body=(5.0, 4.4, 1.1), pitch=0.65, span=6.4, lead=0.6, lw=0.25, ep=(3.4, 3.0)),  # with exposed pad
    "SSOP": dict(body=(6.2, 5.3, 1.75), pitch=0.65, span=7.8, lead=0.75, lw=0.3),  # shrink SO
    "MSOP": dict(body=(3.0, 3.0, 1.1), pitch=0.65, span=4.9, lead=0.55, lw=0.3),  # micro SO
    "SOT-23": dict(body=(2.9, 1.6, 1.1), pitch=0.95, span=2.8, lead=0.45, lw=0.4),  # SOT-23 family
    "QFN": dict(body=(5.0, 5.0, 0.9), pitch=0.5, lead=0.4, lw=0.25),  # quad flat no-lead
    "UFQFPN": dict(body=(7.0, 7.0, 0.55), pitch=0.5, lead=0.4, lw=0.25, ep=(5.6, 5.6)),  # ST UFQFPN
    "DFN": dict(body=(3.0, 3.0, 0.9), pitch=0.5, lead=0.4, lw=0.25),  # dual flat no-lead
    "LGA": dict(body=(3.0, 2.5, 0.91), pitch=0.5, lead=0.35, lw=0.25),  # land grid (pads on the edges)
    "LQFP": dict(body=(7.0, 7.0, 1.4), pitch=0.5, span=9.0, lead=0.6, lw=0.22),  # low-profile quad flat
    "TQFP": dict(body=(7.0, 7.0, 1.0), pitch=0.5, span=9.0, lead=0.6, lw=0.22),  # thin quad flat
    "DIP": dict(body=(9.27, 6.35, 3.3), pitch=2.54, span=7.62, lead=0.0, lw=0.46),  # through hole
    "CHIP": dict(body=(1.6, 0.8, 0.45), pitch=0.0),  # two-terminal chip (size from the code)
    "THT": dict(body=(10.0, 6.0, 7.0), pitch=2.54),  # generic through-hole module
}  # end packages
CHIP_SIZES = {"0402": (1.0, 0.5), "0603": (1.6, 0.8), "0805": (2.0, 1.25), "1206": (3.2, 1.6), "1210": (3.2, 2.5)}  # imperial code -> L x W mm
PKG_RE = re.compile(r"\b(HTSSOP|TSSOP|SSOP|MSOP|SOIC|SOP|SOT-?23|UFQFPN|VFQFPN|QFN|DFN|LGA|LQFP|TQFP|PDIP|DIP)[\s-]?(\d{1,3})?(?:-(\d))?", re.I)  # package words

# ---- built-in table for common parts (the buggy's parts and classics). Medium confidence: check the datasheet. ----
KNOWN: dict[str, dict] = {  # part number prefix -> data
    "VL53L1X": dict(desc="Time-of-flight distance sensor, up to 4 m", mfr="STMicroelectronics", package="LGA-12", body=(4.9, 2.5, 1.56), supply=("2.6", "3.5"),  # sensor
                    iface="I2C", addr="0x29", id_reg=("0x010F", "0xEACC", 16), kicad_fp="Sensor_Distance:ST_VL53L1x", iq_ma="16",  # bus and id
                    pins="1 AVDDVCSEL power_in,2 AVSSVCSEL power_in,3 GND power_in,4 GND2 power_in,5 XSHUT input,6 GND3 power_in,7 GPIO1 output,8 DNC no_connect,9 SDA bidirectional,10 SCL input,11 AVDD power_in,12 GND4 power_in"),  # pins
    "ICM-42688-P": dict(desc="6-axis IMU (accelerometer + gyroscope)", mfr="TDK InvenSense", package="LGA-14", body=(3.0, 2.5, 0.91), pitch=0.5, supply=("1.71", "3.6"),  # IMU
                        iface="I2C/SPI", addr="0x68", id_reg=("0x75", "0x47", 8), kicad_fp="Package_LGA:LGA-14_3x2.5mm_P0.5mm", iq_ma="0.88",  # bus and id
                        pins="1 AP_SDO/AD0 bidirectional,2 RESV no_connect,3 RESV no_connect,4 INT1 output,5 VDDIO power_in,6 GND power_in,7 RESV no_connect,8 VDD power_in,9 INT2/FSYNC bidirectional,10 RESV no_connect,11 RESV no_connect,12 AP_CS input,13 AP_SCL input,14 AP_SDA bidirectional"),  # pins
    "DRV8833": dict(desc="Dual H-bridge motor driver, 1.5 A RMS per bridge", mfr="Texas Instruments", package="HTSSOP-16", supply=("2.7", "10.8"), iface="PWM", iq_ma="1.7",  # driver
                    kicad_fp="Package_SO:HTSSOP-16-1EP_4.4x5mm_P0.65mm_EP3.4x5mm",  # footprint
                    pins="1 nSLEEP input,2 AOUT1 output,3 AISEN passive,4 AOUT2 output,5 BOUT2 output,6 BISEN passive,7 BOUT1 output,8 nFAULT open_collector,9 BIN1 input,10 BIN2 input,11 VCP passive,12 VM power_in,13 GND power_in,14 VINT power_out,15 AIN2 input,16 AIN1 input,17 GND_EP power_in"),  # pins (exposed pad is ground)
    "TCRT5000": dict(desc="Reflective optical sensor (IR LED + phototransistor)", mfr="Vishay", package="THT-4", body=(10.2, 5.8, 7.0), supply=("0", "5"), iface="Analog",  # sensor
                     kicad_fp="OptoDevice:Vishay_TCRT5000", iq_ma="20",  # footprint and LED current
                     pins="1 C passive,2 E passive,3 A passive,4 K passive"),  # pins (numbering differs between datasheet drawings: check)
    "AP2112K": dict(desc="600 mA low-dropout regulator", mfr="Diodes Inc.", package="SOT-23-5", supply=("2.5", "6.0"), iface="Power", iq_ma="0.055",  # LDO
                    kicad_fp="Package_TO_SOT_SMD:SOT-23-5", pins="1 VIN power_in,2 GND power_in,3 EN input,4 NC no_connect,5 VOUT power_out"),  # pins
    "BME280": dict(desc="Humidity, pressure and temperature sensor", mfr="Bosch Sensortec", package="LGA-8", body=(2.5, 2.5, 0.93), supply=("1.71", "3.6"),  # sensor
                   iface="I2C/SPI", addr="0x76", id_reg=("0xD0", "0x60", 8), iq_ma="0.0036",  # bus and id
                   pins="1 GND power_in,2 CSB input,3 SDI bidirectional,4 SCK input,5 SDO bidirectional,6 VDDIO power_in,7 GND power_in,8 VDD power_in"),  # pins
    "NE555": dict(desc="Timer", mfr="Texas Instruments", package="DIP-8", supply=("4.5", "16"), iface="GPIO", iq_ma="3",  # timer
                  pins="1 GND power_in,2 TRIG input,3 OUT output,4 RESET input,5 CONT input,6 THRES input,7 DISCH open_collector,8 VCC power_in"),  # pins
    "LM358": dict(desc="Dual operational amplifier", mfr="Texas Instruments", package="SOIC-8", supply=("3", "32"), iface="Analog", iq_ma="0.7",  # op-amp
                  pins="1 OUT1 output,2 IN1- input,3 IN1+ input,4 GND power_in,5 IN2+ input,6 IN2- input,7 OUT2 output,8 VCC power_in"),  # pins
}  # end table
STM32_PINS = {"F": 20, "G": 28, "K": 32, "T": 36, "S": 44, "C": 48, "R": 64, "M": 80, "V": 100, "Q": 132, "Z": 144, "A": 169, "I": 176, "B": 208, "N": 216}  # pin-count letter
STM32_PKG = {"P": "TSSOP", "T": "LQFP", "U": "UFQFPN", "H": "BGA", "I": "UFBGA", "Y": "WLCSP"}  # package letter


def _apply_known(spec: PartSpec, key: str, data: dict) -> None:  # copy a table entry into the spec
    src = f"Axiom table ({key})"  # source label
    spec.put("description", data["desc"], "medium", src)  # description
    spec.put("manufacturer", data["mfr"], "medium", src)  # manufacturer
    spec.put("package", data["package"], "medium", src)  # package
    if data.get("body"):  # body size known
        spec.put("body_mm", "x".join(f"{v:g}" for v in data["body"]), "medium", src)  # L x W x H
    if data.get("pitch"):  # pitch known
        spec.put("pitch_mm", f"{data['pitch']:g}", "medium", src)  # pitch
    spec.put("supply_min_v", data["supply"][0], "medium", src)  # supply min
    spec.put("supply_max_v", data["supply"][1], "medium", src)  # supply max
    spec.put("interface", data["iface"], "medium", src)  # interface
    if data.get("addr"):  # I2C address
        spec.put("i2c_address", data["addr"], "medium", src)  # 7-bit address
    if data.get("id_reg"):  # identity register
        spec.put("id_register", f"{data['id_reg'][0]}={data['id_reg'][1]}/{data['id_reg'][2]}", "medium", src)  # reg=value/width
    if data.get("kicad_fp"):  # KiCad library footprint exists
        spec.put("kicad_footprint", data["kicad_fp"], "medium", src)  # use the reviewed library footprint
    if data.get("iq_ma"):  # supply current
        spec.put("supply_current_ma", data["iq_ma"], "medium", src)  # typical current
    if not spec.pins:  # no pin table yet
        spec.pins = [Pin(*p.split(" ", 2)) for p in data["pins"].split(",")]  # parse "1 NAME type"
        spec.pins_source = src  # remember where from


def from_part_number(pn: str) -> PartSpec:  # decode what the part number alone tells us
    spec = PartSpec(pn.strip())  # new record
    up = spec.part_number.upper()  # compare in capitals
    for key, data in KNOWN.items():  # built-in table
        if up.startswith(key.upper()):  # match
            _apply_known(spec, key, data)  # copy values
            break  # one match is enough
    m = re.match(r"STM32([A-Z]\d{1,3}[A-Z]?\d?)([A-Z])([0-9A-Z])([A-Z])(\d)", up)  # STM32 + line + pins + flash + package + temp
    if m:  # an STM32
        pins, pkg = STM32_PINS.get(m.group(2)), STM32_PKG.get(m.group(4))  # decode letters
        spec.put("manufacturer", "STMicroelectronics", "high", "part number")  # vendor
        spec.put("description", f"STM32{m.group(1)} microcontroller", "high", "part number")  # family
        if pins and pkg:  # both decoded
            spec.put("package", f"{pkg}-{pins}", "high", "part number (ST naming rules)", up)  # package
            if pkg in ("LQFP", "UFQFPN"):  # body sizes by pin count
                body = {32: 7.0, 48: 7.0, 64: 10.0, 100: 14.0, 144: 20.0}.get(pins, 7.0) if pkg == "LQFP" else {20: 3.0, 28: 4.0, 32: 5.0, 36: 6.0, 48: 7.0}.get(pins, 7.0)  # body edge
                spec.put("body_mm", f"{body:g}x{body:g}x{1.4 if pkg == 'LQFP' else 0.55:g}", "medium", "ST package table")  # size
                spec.put("pitch_mm", "0.5" if pins >= 32 or pkg == "LQFP" else "0.5", "medium", "ST package table")  # pitch
        spec.put("supply_min_v", "1.7", "low", "typical for STM32 (check datasheet)")  # supply min
        spec.put("supply_max_v", "3.6", "low", "typical for STM32 (check datasheet)")  # supply max
        spec.put("interface", "MCU", "high", "part number")  # it is the MCU
        if not spec.pins:  # pin names need the datasheet
            spec.pins_source = "needs datasheet (or KiCad MCU_ST library symbol)"  # honest
    chip = re.search(r"(?<!\d)(0402|0603|0805|1206|1210)(?!\d)", up)  # passive size code
    if chip and not spec.values.get("package"):  # a chip passive
        spec.put("package", f"CHIP-{chip.group(1)}", "medium", "part number", up)  # package
        kind = "C" if up.startswith(("GRM", "CL", "C0", "CC")) else "R"  # rough guess of resistor or capacitor
        spec.put("component", kind, "low", "part number prefix")  # guess
        if not spec.pins:  # two terminals
            spec.pins = [Pin("1", "1", "passive"), Pin("2", "2", "passive")]  # pins
            spec.pins_source = "two-terminal part"  # source
            spec.pins_confirmed = True  # nothing to check
    pk = PKG_RE.search(up)  # package written in the part number
    if pk and "package" not in spec.values:  # not known yet
        spec.put("package", _norm_pkg(pk), "medium", "part number", up)  # use it
    return spec  # what we know


def _norm_pkg(m: re.Match) -> str:  # normalise a package match to FAMILY-N
    fam = m.group(1).upper().replace("SOT23", "SOT-23").replace("PDIP", "DIP").replace("VFQFPN", "QFN")  # family
    return f"{fam}-{m.group(2)}" + (f"-{m.group(3)}" if m.group(3) else "") if m.group(2) else fam  # with pin count


# ---- datasheet reading -------------------------------------------------------------------
def pdf_pages(path: Path) -> list[str]:  # text of each page (needs pypdf, bundled)
    from pypdf import PdfReader  # PDF reader, imported only when used
    reader = PdfReader(str(path))  # open it
    pages = [(p.extract_text() or "") for p in reader.pages]  # text per page
    if not any(t.strip() for t in pages):  # scanned PDF with no text layer
        raise ValueError("This PDF has no text layer (scanned). Text recognition (OCR) is not built in yet; type the values instead.")  # honest
    return pages  # page texts


DASHES = str.maketrans({"\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-", "\u2212": "-", "\u00d7": "x"})  # typographic dashes and times sign

TYPE_WORDS = [("ground", "power_in"), ("gnd", "power_in"), ("supply", "power_in"), ("power", "power_in"), ("open drain", "open_collector"),  # description words, part 1
              ("open-drain", "open_collector"), ("no connect", "no_connect"), ("not connected", "no_connect"), ("reserved", "no_connect"),  # part 2
              ("bidirectional", "bidirectional"), ("i/o", "bidirectional"), ("output", "output"), ("input", "input")]  # part 3


def _pin_type(name: str, desc: str) -> str:  # guess a KiCad pin type from the name and description
    n, d = name.upper(), desc.lower()  # normalise
    if n.startswith(("VDD", "VCC", "VIN", "AVDD", "VM", "VBAT", "VS")):  # supply names
        return "power_in"  # supply
    if n.startswith(("GND", "VSS", "AGND", "PGND")):  # ground names
        return "power_in"  # ground
    if n in ("NC", "DNC", "RESV"):  # not connected
        return "no_connect"  # nothing
    for word, kind in TYPE_WORDS:  # description words
        if word in d:  # found
            return kind  # use it
    return "passive"  # unknown: passive is the safe KiCad default


def read_datasheet(pages: list[str], spec: PartSpec | None = None) -> PartSpec:  # extract values from datasheet text
    spec = spec or PartSpec("")  # start or add to a spec
    for n, text in enumerate(pages, start=1):  # each page
        src = f"datasheet p.{n}"  # source label
        text = text.translate(DASHES)  # unify dashes and multiplication signs
        flat = " ".join(text.split())  # one line
        for m in PKG_RE.finditer(flat):  # package names
            if m.group(2):  # with a pin count (more specific)
                spec.put("package", _norm_pkg(m), "medium", src, flat[max(0, m.start() - 40):m.end() + 40])  # keep it
                break  # first good one per page
        m = re.search(r"(\d+(?:\.\d+)?)\s*(?:mm)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*(?:mm)?\s*[x×]\s*(\d+(?:\.\d+)?)\s*mm", flat)  # L x W x H mm
        if m:  # found
            spec.put("body_mm", f"{float(m.group(1)):g}x{float(m.group(2)):g}x{float(m.group(3)):g}", "medium", src, m.group(0))  # size
        m = re.search(r"(\d+(?:\.\d+)?)\s*mm\s*pitch|pitch[:\s]+(\d+(?:\.\d+)?)\s*mm", flat, re.I)  # pitch
        if m:  # found
            spec.put("pitch_mm", f"{float(m.group(1) or m.group(2)):g}", "medium", src, m.group(0))  # pitch
        m = re.search(r"(?:supply|VDD|VCC|operating)[^.]{0,60}?(\d+(?:\.\d+)?)\s*V?\s*(?:to|–|-|~)\s*(\d+(?:\.\d+)?)\s*V", flat, re.I)  # supply range
        if m:  # found
            lo, hi = float(m.group(1)), float(m.group(2))  # numbers
            if 0 <= lo < hi <= 60:  # sensible range
                spec.put("supply_min_v", f"{lo:g}", "medium", src, m.group(0))  # min
                spec.put("supply_max_v", f"{hi:g}", "medium", src, m.group(0))  # max
        ifaces = [name for name, rx in (("I2C", r"\bI\s?[2²]\s?C\b"), ("SPI", r"\bSPI\b"), ("UART", r"\bUART\b")) if re.search(rx, flat)]  # buses mentioned
        if ifaces:  # found
            spec.put("interface", "/".join(ifaces), "low", src, ", ".join(ifaces))  # low: mentioned is not the same as supported
        m = re.search(r"(?:slave |device |I\s?[2²]\s?C )?address[^.]{0,40}?(0x[0-9A-Fa-f]{2})", flat, re.I)  # I2C address
        if m:  # found
            spec.put("i2c_address", m.group(1).lower(), "medium", src, m.group(0))  # address
        rows = []  # pin table rows on this page
        if re.search(r"\bpin\b", flat, re.I):  # page talks about pins
            for line in text.splitlines():  # each original line
                pm = re.match(r"^\s*(\d{1,3})\s+([A-Z][A-Za-z0-9_/#+\-]{0,15})\s+(.{3,})$", line)  # "1 VDD Power supply"
                if pm:  # looks like a pin row
                    rows.append(Pin(pm.group(1), pm.group(2), _pin_type(pm.group(2), pm.group(3))))  # pin
        nums = [int(p.number) for p in rows]  # pin numbers
        if len(rows) >= 3 and nums == list(range(1, len(rows) + 1)) and len(rows) > len(spec.pins):  # a clean, numbered table
            spec.pins, spec.pins_source, spec.pins_confirmed = rows, src, False  # keep it (needs checking)
    if spec.pins and "pin_count" not in spec.values:  # count from the table
        spec.put("pin_count", str(len(spec.pins)), "medium", spec.pins_source)  # count
    return spec  # what we found


# ---- footprint ---------------------------------------------------------------------------
@dataclass  # plain record
class Pad:  # one pad in mm
    number: str  # pad number
    x: float  # centre x
    y: float  # centre y
    w: float  # size x
    h: float  # size y
    drill: float = 0.0  # drill for through-hole pads


def _family(package: str) -> tuple[str, int]:  # "TSSOP-16" -> ("TSSOP", 16)
    m = re.match(r"([A-Z]+(?:-23)?)-?(\d+)?", package.upper().replace("SOT23", "SOT-23"))  # split
    if not m:  # unknown
        return "", 0  # nothing
    fam = m.group(1)  # family
    pins = int(m.group(2)) if m.group(2) else 0  # count
    if fam == "SOT-23":  # SOT-23-5 style
        tail = re.search(r"SOT-23-(\d)", package.upper())  # pin count after the family
        pins = int(tail.group(1)) if tail else 3  # default 3
    return fam, pins  # result


def make_pads(spec: PartSpec) -> tuple[list[Pad], tuple[float, float], str]:  # pads, body (L, W) and footprint kind
    package = spec.get("package")  # package text
    fam, n = _family(package)  # family and count
    if fam == "CHIP" or package.upper().startswith("CHIP"):  # two-terminal chip
        code = package.split("-")[-1]  # size code
        l, w = CHIP_SIZES.get(code, (1.6, 0.8))  # body
        pw, ph = max(0.5, l * 0.45), w * 1.1  # pad size (simplified IPC level B)
        return [Pad("1", -(l / 2) + pw / 2 - 0.1 * l, 0, pw, ph), Pad("2", (l / 2) - pw / 2 + 0.1 * l, 0, pw, ph)], (l, w), "smd"  # two pads
    n = n or len(spec.pins) or int(spec.get("pin_count", "0") or 0)  # pin count from the table if needed
    if not fam or n == 0:  # cannot build
        raise ValueError(f"Cannot build a footprint for package '{package or 'unknown'}': give the package and pin count")  # honest
    d = dict(PACKAGES.get(fam, PACKAGES["QFN"]))  # family defaults
    if spec.get("pitch_mm"):  # pitch from the datasheet
        d["pitch"] = float(spec.get("pitch_mm"))  # use it
    body = d["body"]  # nominal body
    if spec.get("body_mm"):  # size from the datasheet or table
        parts = [float(v) for v in spec.get("body_mm").split("x")]  # numbers
        body = (parts[0], parts[1], parts[2] if len(parts) > 2 else body[2])  # use them
    p = d["pitch"]  # pitch
    pads: list[Pad] = []  # result
    if fam in ("SOIC", "SOP", "TSSOP", "HTSSOP", "SSOP", "MSOP"):  # dual-row gull wing
        per = n // 2  # pins per side
        plen = d["lead"] + 0.55 + 0.25  # lead + toe + heel fillets
        cx = d["span"] / 2 + 0.55 - plen / 2  # pad centre from the body centre
        pw = min(d["lw"] + 0.15, p - 0.2)  # pad width with side fillet, keeps a 0.2 mm gap
        for i in range(per):  # left column, top to bottom (pin 1 top-left)
            pads.append(Pad(str(i + 1), -cx, (i - (per - 1) / 2) * p, plen, pw))  # left pad
        for i in range(per):  # right column, bottom to top
            pads.append(Pad(str(per + i + 1), cx, ((per - 1) / 2 - i) * p, plen, pw))  # right pad
        if d.get("ep"):  # exposed pad
            pads.append(Pad(str(n + 1), 0, 0, d["ep"][1], d["ep"][0]))  # thermal pad
        return pads, (body[1], body[0]), "smd"  # body width across x
    if fam == "SOT-23":  # SOT-23-3/5/6
        cy, pl, pw = 1.1, 1.06, 0.6  # pad row offset and size
        if n == 3:  # three pins
            return [Pad("1", -0.95, cy, pw, pl), Pad("2", 0.95, cy, pw, pl), Pad("3", 0, -cy, pw, pl)], (2.9, 1.6), "smd"  # pads
        bottom = [Pad(str(i + 1), (i - 1) * 0.95, cy, pw, pl) for i in range(3)]  # pins 1-3 left to right
        top = [Pad(str(4 + i), (1 - i * (2 if n == 5 else 1)) * 0.95, -cy, pw, pl) for i in range(n - 3)]  # 4.. right to left
        return bottom + top, (2.9, 1.6), "smd"  # pads
    if fam in ("QFN", "UFQFPN", "LGA", "LQFP", "TQFP", "DFN"):  # quad or dual flat
        sides = 2 if fam == "DFN" else 4  # rows of pads
        if fam in ("LQFP", "TQFP"):  # leaded quad
            plen = d["lead"] + 0.55 + 0.25  # fillets
            c = d.get("span", body[0] + 2.0) / 2 + 0.55 - plen / 2  # centre offset
            pw = min(d["lw"] + 0.08, p - 0.2)  # pad width
        else:  # no-lead
            plen = d["lead"] + (0.05 if fam == "LGA" else 0.3)  # toe fillet (none for LGA)
            c = body[0] / 2 - d["lead"] / 2 + (0.0 if fam == "LGA" else 0.15)  # centre offset
            pw = min(d["lw"] + 0.05, p - 0.2)  # pad width
        cx = body[0] / 2 - d["lead"] / 2 if fam in ("LGA", "DFN") else c  # x offset of the left/right rows
        cy = body[1] / 2 - d["lead"] / 2 if fam == "LGA" else c + (body[1] - body[0]) / 2  # y offset of the top/bottom rows
        base, extra = divmod(n, sides)  # pins per side and leftovers
        counts = [base + (extra > i) for i in range(sides)]  # left, (bottom), right, (top): leftovers go to the first sides
        k = 1  # pad counter
        for i in range(counts[0]):  # left side, top to bottom
            pads.append(Pad(str(k), -cx, (i - (counts[0] - 1) / 2) * p, plen, pw)); k += 1  # left pad
        if sides == 4:  # bottom side, left to right
            for i in range(counts[1]):  # each pad
                pads.append(Pad(str(k), (i - (counts[1] - 1) / 2) * p, cy, pw, plen)); k += 1  # bottom pad
        right = counts[2] if sides == 4 else counts[1]  # right side count
        for i in range(right):  # right side, bottom to top
            pads.append(Pad(str(k), cx, ((right - 1) / 2 - i) * p, plen, pw)); k += 1  # right pad
        if sides == 4:  # top side, right to left
            for i in range(counts[3]):  # each pad
                pads.append(Pad(str(k), ((counts[3] - 1) / 2 - i) * p, -cy, pw, plen)); k += 1  # top pad
        if d.get("ep") or "EP" in package.upper():  # exposed pad
            ep = d.get("ep", (body[0] * 0.6, body[1] * 0.6))  # size
            pads.append(Pad(str(k), 0, 0, ep[0], ep[1]))  # thermal pad
        return pads, (body[0], body[1]), "smd"  # result
    if fam in ("DIP", "PDIP", "THT"):  # through hole
        per = max(1, n // 2)  # per row
        row = d.get("span", 7.62) if fam != "THT" else 2.54 * 2  # row spacing
        for i in range(per):  # left row, top to bottom
            pads.append(Pad(str(i + 1), -row / 2, (i - (per - 1) / 2) * 2.54, 1.6, 1.6, 0.8))  # left pad
        for i in range(n - per):  # right row, bottom to top
            pads.append(Pad(str(per + i + 1), row / 2, ((per - 1) / 2 - i) * 2.54, 1.6, 1.6, 0.8))  # right pad
        return pads, (body[1], body[0]), "tht"  # result
    raise ValueError(f"Package family {fam} is not supported yet")  # honest


def footprint_name(spec: PartSpec) -> str:  # file-safe footprint name
    return re.sub(r"[^A-Za-z0-9_.-]", "_", f"{spec.part_number}_{spec.get('package', 'PKG')}")  # name


def kicad_mod(spec: PartSpec, model_path: str = "") -> str:  # KiCad 8 footprint text
    pads, (bw, bh), kind = make_pads(spec)  # pads and body
    name = footprint_name(spec)  # name
    note = "UNCONFIRMED values: " + ", ".join(spec.flagged()) if spec.flagged() else "values confirmed by the user"  # status in the description
    xs = [abs(p.x) + p.w / 2 for p in pads] + [bw / 2]  # extent x
    ys = [abs(p.y) + p.h / 2 for p in pads] + [bh / 2]  # extent y
    cx, cy = max(xs) + 0.25, max(ys) + 0.25  # courtyard with 0.25 mm clearance
    out = [f'(footprint "{name}" (version 20240108) (generator "axiom_studio") (layer "F.Cu")',  # header
           f'  (descr "Generated by Axiom Studio Part builder from {spec.get("package")}. {note}. Compare with the datasheet land pattern.")',  # description
           f'  (attr {"smd" if kind == "smd" else "through_hole"})',  # attribute
           f'  (property "Reference" "REF**" (at 0 {-cy - 1:.3f} 0) (layer "F.SilkS") (effects (font (size 1 1) (thickness 0.15))))',  # reference
           f'  (property "Value" "{spec.part_number}" (at 0 {cy + 1:.3f} 0) (layer "F.Fab") (effects (font (size 1 1) (thickness 0.15))))']  # value
    for x1, y1, x2, y2 in ((-bw / 2, -bh / 2, bw / 2, -bh / 2), (bw / 2, -bh / 2, bw / 2, bh / 2), (bw / 2, bh / 2, -bw / 2, bh / 2), (-bw / 2, bh / 2, -bw / 2, -bh / 2)):  # body outline
        out.append(f'  (fp_line (start {x1:.3f} {y1:.3f}) (end {x2:.3f} {y2:.3f}) (stroke (width 0.1) (type solid)) (layer "F.Fab"))')  # fab outline
    out.append(f'  (fp_rect (start {-cx:.3f} {-cy:.3f}) (end {cx:.3f} {cy:.3f}) (stroke (width 0.05) (type solid)) (fill none) (layer "F.CrtYd"))')  # courtyard
    p1 = next((p for p in pads if p.number == "1"), pads[0])  # pin 1
    out.append(f'  (fp_circle (center {p1.x - p1.w / 2 - 0.4 if p1.x < 0 else p1.x:.3f} {p1.y:.3f}) (end {p1.x - p1.w / 2 - 0.3 if p1.x < 0 else p1.x + 0.1:.3f} {p1.y:.3f}) (stroke (width 0.12) (type solid)) (fill solid) (layer "F.SilkS"))')  # pin-1 dot
    for p in pads:  # each pad
        if p.drill:  # through hole
            shape = "rect" if p.number == "1" else "circle"  # square pin 1
            out.append(f'  (pad "{p.number}" thru_hole {shape} (at {p.x:.4f} {p.y:.4f}) (size {p.w:.4f} {p.h:.4f}) (drill {p.drill:.3f}) (layers "*.Cu" "*.Mask"))')  # THT pad
        else:  # surface mount
            out.append(f'  (pad "{p.number}" smd roundrect (at {p.x:.4f} {p.y:.4f}) (size {p.w:.4f} {p.h:.4f}) (layers "F.Cu" "F.Paste" "F.Mask") (roundrect_rratio 0.25))')  # SMD pad
    if model_path:  # 3D model
        out.append(f'  (model "{model_path}" (offset (xyz 0 0 0)) (scale (xyz 1 1 1)) (rotate (xyz 0 0 0)))')  # link it
    out.append(")")  # end
    return "\n".join(out) + "\n"  # text


# ---- schematic symbol --------------------------------------------------------------------
def kicad_sym(spec: PartSpec, footprint_id: str) -> str:  # KiCad 8 symbol library text with one symbol
    name = re.sub(r"[^A-Za-z0-9_.-]", "_", spec.part_number)  # symbol name
    pins = spec.pins or [Pin(str(i + 1), f"P{i + 1}") for i in range(int(spec.get("pin_count", "2") or 2))]  # pins or placeholders
    left = [p for p in pins if p.type in ("power_in", "input") and not p.name.upper().startswith(("GND", "VSS", "AVSS"))]  # left: supplies and inputs
    bottom = [p for p in pins if p.name.upper().startswith(("GND", "VSS", "AVSS"))]  # bottom: grounds
    right = [p for p in pins if p not in left and p not in bottom]  # right: everything else
    g = 2.54  # grid
    rows = max(len(left), len(right), 1)  # body height in pins
    longest = max((len(p.name) for p in pins), default=4)  # longest name
    half_w = max(5.08, round((longest * 1.27 + 2.54) / g) * g)  # half width on the grid
    top = (rows + 1) * g / 2 + g  # body top
    bot = -top  # body bottom
    ref = "R" if spec.get("component") == "R" else "C" if spec.get("component") == "C" else "U"  # reference letter

    def pin(p: Pin, x: float, y: float, angle: int) -> str:  # one pin
        nm = p.name.replace('"', "'")  # safe name
        return (f'      (pin {p.type} line (at {x:.2f} {y:.2f} {angle}) (length 2.54) '  # placement
                f'(name "{nm}" (effects (font (size 1.27 1.27)))) (number "{p.number}" (effects (font (size 1.27 1.27)))))')  # labels

    body = []  # pin lines
    for i, p in enumerate(left):  # left pins, top down
        body.append(pin(p, -half_w - g, top - g - (i + 1) * g, 0))  # points right
    for i, p in enumerate(right):  # right pins, top down
        body.append(pin(p, half_w + g, top - g - (i + 1) * g, 180))  # points left
    for i, p in enumerate(bottom):  # ground pins along the bottom
        body.append(pin(p, (i - (len(bottom) - 1) / 2) * g, bot - g, 90))  # points up
    status = "UNCONFIRMED: " + ", ".join(spec.flagged()) if spec.flagged() else "confirmed"  # status
    lines = ['(kicad_symbol_lib (version 20231120) (generator "axiom_studio")',  # header
             f'  (symbol "{name}" (pin_names (offset 1.016)) (exclude_from_sim no) (in_bom yes) (on_board yes)',  # symbol head
             f'    (property "Reference" "{ref}" (at 0 {top + 1.27:.2f} 0) (effects (font (size 1.27 1.27))))',  # reference
             f'    (property "Value" "{spec.part_number}" (at 0 {bot - 3.81 - (g if bottom else 0):.2f} 0) (effects (font (size 1.27 1.27))))',  # value
             f'    (property "Footprint" "{footprint_id}" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))',  # footprint
             f'    (property "Datasheet" "" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))',  # datasheet
             f'    (property "Description" "{spec.get("description", spec.part_number)} (Axiom Part builder, {status})" (at 0 0 0) (effects (font (size 1.27 1.27)) (hide yes)))',  # description
             f'    (symbol "{name}_0_1"',  # body unit
             f'      (rectangle (start {-half_w:.2f} {top:.2f}) (end {half_w:.2f} {bot:.2f}) (stroke (width 0.254) (type default)) (fill (type background)))',  # body
             "    )",  # end body
             f'    (symbol "{name}_1_1"', *body, "    )",  # pins
             "  )", ")"]  # end
    return "\n".join(lines) + "\n"  # text


# ---- 3D body -----------------------------------------------------------------------------
def body_solids(spec: PartSpec) -> list[sw.Solid]:  # package body plus pads as thin blocks (mm, board top at z=0)
    pads, (bw, bh), kind = make_pads(spec)  # layout
    height = float(spec.get("body_mm", "0x0x1").split("x")[-1] or 1)  # body height
    stand = 0.1 if kind == "smd" else 0.5  # stand-off above the board
    solids = [sw.box("body", (bw, bh, height), (-bw / 2, -bh / 2, stand))]  # body block
    for p in pads:  # each pad gets a lead block (pads are mirrored to KiCad's y-down by negating y)
        lw, lh = p.w * 0.8, p.h * 0.8  # lead smaller than the pad
        if kind == "tht":  # through-hole pin
            solids.append(sw.box(f"pin{p.number}", (0.5, 0.5, 3.5 + stand), (p.x - 0.25, -p.y - 0.25, -3.0)))  # pin down through the board
        else:  # SMD lead or terminal
            solids.append(sw.box(f"lead{p.number}", (lw, lh, 0.2), (p.x - lw / 2, -p.y - lh / 2, 0.0)))  # flat lead
    return solids  # solids


# ---- SPICE model -------------------------------------------------------------------------
def spice_model(spec: PartSpec, value: str = "") -> str:  # ngspice subcircuit (behaviour stub)
    name = re.sub(r"[^A-Za-z0-9_]", "_", spec.part_number).upper()  # subcircuit name
    if spec.get("component") in ("R", "C"):  # simple passive
        kind = spec.get("component")  # R or C
        return (f"* {spec.part_number}: ideal {kind}. Value must be set by the user.\n"  # header
                f".subckt {name} 1 2 params: val={value or ('1k' if kind == 'R' else '100n')}\n{kind}1 1 2 {{val}}\n.ends {name}\n")  # model
    pins = spec.pins or [Pin("1", "P1"), Pin("2", "P2")]  # pins
    nodes = " ".join(re.sub(r"[^A-Za-z0-9_]", "_", p.name) + f"_{p.number}" for p in pins)  # node names keep pin order
    supplies = [p for p in pins if p.type == "power_in" and not p.name.upper().startswith(("GND", "VSS", "AVSS"))]  # supply pins
    grounds = [p for p in pins if p.name.upper().startswith(("GND", "VSS", "AVSS"))]  # ground pins
    gnd = (re.sub(r"[^A-Za-z0-9_]", "_", grounds[0].name) + f"_{grounds[0].number}") if grounds else "0"  # reference node
    iq = float(spec.get("supply_current_ma", "1") or 1)  # supply current in mA
    lines = [f"* {spec.part_number} behaviour stub generated by Axiom Studio Part builder.",  # header
             "* Models only: supply current draw, 1 Meg input loading and ground ties. No internal function.",  # honest
             f"* Supply current {iq:g} mA from: {spec.values['supply_current_ma'].source if 'supply_current_ma' in spec.values else 'placeholder 1 mA (not from the datasheet)'}",  # source
             f".subckt {name} {nodes}"]  # head
    for p in supplies:  # each supply pin draws current
        node = re.sub(r"[^A-Za-z0-9_]", "_", p.name) + f"_{p.number}"  # node
        lines.append(f"I_{node} {node} {gnd} {iq / max(1, len(supplies)):g}m")  # current sink
    for p in pins:  # loads on signal pins
        node = re.sub(r"[^A-Za-z0-9_]", "_", p.name) + f"_{p.number}"  # node
        if p.type in ("input", "bidirectional", "open_collector") and node != gnd:  # signal pins
            lines.append(f"R_{node} {node} {gnd} 1Meg")  # input loading
        if p in grounds[1:]:  # other grounds tie to the first
            lines.append(f"R_{node} {node} {gnd} 0.01")  # tie
    lines.append(f".ends {name}")  # end
    return "\n".join(lines) + "\n"  # text


# ---- firmware driver stub ----------------------------------------------------------------
def driver_files(spec: PartSpec) -> dict[str, str]:  # C header and source using the STM32 HAL (adapt for other MCUs)
    base = re.sub(r"[^a-z0-9]", "_", spec.part_number.lower()).strip("_")  # file and function prefix
    up = base.upper()  # macro prefix
    iface = spec.get("interface", "GPIO").upper()  # bus
    addr = spec.get("i2c_address", "0x00")  # 7-bit address
    reg, expect, width = "0x00", "0x00", 8  # identity check defaults
    if spec.get("id_register"):  # known identity register "reg=value/width"
        r, rest = spec.get("id_register").split("=")  # split
        expect, w = rest.split("/")  # value and width
        reg, width = r, int(w)  # store
    flagged = spec.flagged()  # unchecked values
    warn = f"/* WARNING: unconfirmed values ({', '.join(flagged)}). Check them in Part builder before trusting this driver. */\n" if flagged else ""  # banner
    h = [f"/* {spec.part_number} driver stub generated by Axiom Studio Part builder. Interface: {iface}. */", warn.rstrip("\n"),  # header comment
         f"#ifndef {up}_H  /* include guard */", f"#define {up}_H  /* include guard */",  # guard
         "#include <stdint.h>  /* fixed-width integers */", '#include "main.h"  /* STM32 HAL handles (generated by Firmware) */']  # includes
    c = [f"/* {spec.part_number} driver stub. Fill in the register map from the datasheet. */", warn.rstrip("\n"),  # header comment
         f'#include "{base}.h"  /* own header */']  # include
    if "I2C" in iface:  # I2C device
        h += [f"#define {up}_I2C_ADDR ({addr} << 1)  /* 7-bit address {addr} shifted for the HAL */",  # address
              f"#define {up}_ID_REG {reg}  /* identity register */", f"#define {up}_ID_VALUE {expect}  /* expected identity */",  # identity
              f"HAL_StatusTypeDef {base}_read(I2C_HandleTypeDef *bus, uint16_t reg, uint8_t *data, uint16_t len);  /* read registers */",  # read
              f"HAL_StatusTypeDef {base}_write(I2C_HandleTypeDef *bus, uint16_t reg, const uint8_t *data, uint16_t len);  /* write registers */",  # write
              f"int {base}_init(I2C_HandleTypeDef *bus);  /* 0 when the identity matches */"]  # init
        size = "I2C_MEMADD_SIZE_16BIT" if width == 16 or int(reg, 16) > 0xFF else "I2C_MEMADD_SIZE_8BIT"  # register address width
        c += [f"HAL_StatusTypeDef {base}_read(I2C_HandleTypeDef *bus, uint16_t reg, uint8_t *data, uint16_t len) {{  /* read registers */",  # function
              f"    return HAL_I2C_Mem_Read(bus, {up}_I2C_ADDR, reg, {size}, data, len, 100);  /* 100 ms timeout */", "}  /* end read */",  # body
              f"HAL_StatusTypeDef {base}_write(I2C_HandleTypeDef *bus, uint16_t reg, const uint8_t *data, uint16_t len) {{  /* write registers */",  # function
              f"    return HAL_I2C_Mem_Write(bus, {up}_I2C_ADDR, reg, {size}, (uint8_t *)data, len, 100);  /* 100 ms timeout */", "}  /* end write */",  # body
              f"int {base}_init(I2C_HandleTypeDef *bus) {{  /* check the part answers */",  # function
              f"    uint8_t id[2] = {{0, 0}};  /* identity bytes */",  # buffer
              f"    if ({base}_read(bus, {up}_ID_REG, id, {2 if width == 16 else 1}) != HAL_OK) return -1;  /* no answer on the bus */",  # read
              f"    uint16_t got = {'(uint16_t)((id[0] << 8) | id[1])' if width == 16 else 'id[0]'};  /* assemble the value */",  # value
              f"    return got == {up}_ID_VALUE ? 0 : -2;  /* -2: wrong part or wrong address */", "}  /* end init */"]  # compare
    elif "SPI" in iface:  # SPI device
        h += [f"HAL_StatusTypeDef {base}_read(SPI_HandleTypeDef *bus, uint8_t reg, uint8_t *data, uint16_t len);  /* read registers */"]  # read
        c += [f"HAL_StatusTypeDef {base}_read(SPI_HandleTypeDef *bus, uint8_t reg, uint8_t *data, uint16_t len) {{  /* read registers */",  # function
              "    uint8_t cmd = reg | 0x80;  /* read bit (check the datasheet) */",  # command
              f"    HAL_GPIO_WritePin({up}_CS_GPIO_Port, {up}_CS_Pin, GPIO_PIN_RESET);  /* select (CS pin named in Firmware) */",  # select
              "    HAL_StatusTypeDef st = HAL_SPI_Transmit(bus, &cmd, 1, 100);  /* send the register */",  # send
              "    if (st == HAL_OK) st = HAL_SPI_Receive(bus, data, len, 100);  /* read the data */",  # receive
              f"    HAL_GPIO_WritePin({up}_CS_GPIO_Port, {up}_CS_Pin, GPIO_PIN_SET);  /* deselect */", "    return st;  /* status */", "}  /* end read */"]  # end
    elif "ANALOG" in iface:  # analog output sensor
        h += [f"uint16_t {base}_read_raw(ADC_HandleTypeDef *adc);  /* one ADC conversion */"]  # prototype
        c += [f"uint16_t {base}_read_raw(ADC_HandleTypeDef *adc) {{  /* one ADC conversion */",  # function
              "    HAL_ADC_Start(adc);  /* start */", "    HAL_ADC_PollForConversion(adc, 10);  /* wait up to 10 ms */",  # convert
              "    uint16_t v = (uint16_t)HAL_ADC_GetValue(adc);  /* result */", "    HAL_ADC_Stop(adc);  /* stop */", "    return v;  /* raw counts */", "}  /* end read */"]  # end
    else:  # GPIO/PWM part
        h += [f"void {base}_set(uint8_t channel, int16_t value);  /* drive the part (fill in from the datasheet) */"]  # prototype
        c += [f"void {base}_set(uint8_t channel, int16_t value) {{  /* drive the part */",  # function
              "    (void)channel; (void)value;  /* TODO: map channels to pins/timers in Firmware */", "}  /* end set */"]  # stub
    h += [f"#endif  /* {up}_H */", ""]  # end guard
    return {f"{base}.h": "\n".join(l for l in h if l) + "\n", f"{base}.c": "\n".join(l for l in c if l) + "\n"}  # two files


# ---- write everything --------------------------------------------------------------------
def build_all(spec: PartSpec, folder: Path) -> dict[str, Path]:  # write every output into folder
    folder = Path(folder)  # accept strings
    folder.mkdir(parents=True, exist_ok=True)  # make it
    out: dict[str, Path] = {}  # role -> file
    lib_fp = spec.get("kicad_footprint")  # reviewed KiCad library footprint, if any
    fname = footprint_name(spec)  # generated footprint name
    step_path = folder / f"{fname}.step"  # 3D model
    try:  # footprint and body need a package
        sw.write_step(step_path, spec.part_number, body_solids(spec))  # 3D body
        out["step"] = step_path  # keep
        pretty = folder / "axiom_parts.pretty"  # footprint library folder
        pretty.mkdir(exist_ok=True)  # make it
        fp_file = pretty / f"{fname}.kicad_mod"  # footprint file
        fp_file.write_text(kicad_mod(spec, f"${{KIPRJMOD}}/parts/{folder.name}/{step_path.name}"), encoding="utf-8")  # write it
        out["footprint"] = fp_file  # keep
    except ValueError as exc:  # package unknown
        out["footprint_error"] = Path(str(exc))  # report the reason (not a file)
    fp_id = lib_fp or f"axiom_parts:{fname}"  # footprint used by the symbol
    sym = folder / f"{folder.name}.kicad_sym"  # symbol library
    sym.write_text(kicad_sym(spec, fp_id), encoding="utf-8")  # write it
    out["symbol"] = sym  # keep
    lib = folder / f"{folder.name}.lib"  # SPICE model
    lib.write_text(spice_model(spec), encoding="utf-8")  # write it
    out["spice"] = lib  # keep
    for fn, text in driver_files(spec).items():  # driver files
        (folder / fn).write_text(text, encoding="utf-8")  # write
        out["driver_" + fn.rsplit(".", 1)[1]] = folder / fn  # keep
    rec = folder / "part.json"  # record with values and their sources
    rec.write_text(spec.to_json(), encoding="utf-8")  # write
    out["record"] = rec  # keep
    return out  # files
