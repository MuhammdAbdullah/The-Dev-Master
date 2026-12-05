"""Logic analyser engine: sigrok protocol decoders through sigrok-cli, plus built-in UART, I2C and SPI decoders."""  # module purpose

from __future__ import annotations  # allow modern type hints

import glob  # Windows install folders
import re  # parse sigrok-cli output
import shutil  # find programs
import subprocess  # run sigrok-cli
import sys  # platform check
import tempfile  # capture files
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths

from .discovery import bundled_root  # bundled engines folder

DECODE_LIMITS = ("Decoded from ideal logic levels sampled at the capture rate: no analog ringing, glitches shorter "  # honesty text
                 "than one sample are missed, timing resolution is one sample.")  # resolution note


@dataclass  # plain record
class Annotation:  # one decoded item (a byte, START, ACK, ...)
    start: float  # seconds
    end: float  # seconds
    text: str  # what was decoded
    decoder: str  # uart, i2c, spi, can, ...
    value: int | None = None  # byte value if any


@dataclass  # plain record
class DigitalCapture:  # up to 16 logic channels sampled at one rate
    samplerate: float  # samples per second
    channels: dict[str, list[int]] = field(default_factory=dict)  # channel name -> 0/1 samples

    def add(self, name: str, samples: list[int]) -> None:  # add or replace a channel
        if len(self.channels) >= 16 and name not in self.channels:  # 16-channel instrument
            raise ValueError("The logic analyser has 16 channels.")  # refuse a 17th
        self.channels[name] = [1 if s else 0 for s in samples]  # store as 0/1

    def length(self) -> int:  # samples per channel
        return max((len(v) for v in self.channels.values()), default=0)  # longest channel

    def edges(self, name: str) -> list[float]:  # times of every transition on one channel
        s = self.channels[name]  # samples
        return [i / self.samplerate for i in range(1, len(s)) if s[i] != s[i - 1]]  # transition times


def digitise(t: list[float], v: list, samplerate: float, threshold: float = 1.65, hysteresis: float = 0.1) -> list[int]:  # analog -> logic
    if not t:  # no data
        return []  # empty
    n = int((t[-1] - t[0]) * samplerate) + 1  # number of samples
    out, j, state = [], 1, None  # output, segment index, logic level
    for k in range(n):  # each sample time
        tk = t[0] + k / samplerate  # sample time
        while j < len(t) - 1 and t[j] < tk:  # find the segment
            j += 1  # next segment
        a, b = t[j - 1], t[min(j, len(t) - 1)]  # segment ends
        va = v[j - 1].real if isinstance(v[j - 1], complex) else v[j - 1]  # left value
        vb_raw = v[min(j, len(v) - 1)]  # right value
        vb = vb_raw.real if isinstance(vb_raw, complex) else vb_raw  # real
        val = va + (vb - va) * ((tk - a) / (b - a) if b != a else 0.0)  # interpolated voltage
        if state is None:  # first sample
            state = 1 if val >= threshold else 0  # plain threshold
        elif state == 0 and val > threshold + hysteresis / 2:  # rising past the upper band
            state = 1  # high
        elif state == 1 and val < threshold - hysteresis / 2:  # falling past the lower band
            state = 0  # low
        out.append(state)  # store
    return out  # logic samples


# ----------------------------------------------------------------------------- built-in decoders (always available)


def decode_uart(samples: list[int], samplerate: float, baud: float, bits: int = 8, parity: str = "none",  # UART frame settings
                stop_bits: float = 1, invert: bool = False) -> list[Annotation]:  # idle-high unless inverted
    s = [1 - x for x in samples] if invert else samples  # normalise to idle high
    spb = samplerate / baud  # samples per bit
    out = []  # decoded bytes
    i = 1  # sample index
    while i < len(s):  # scan for start bits
        if s[i - 1] == 1 and s[i] == 0:  # falling edge: start bit
            mid = i + spb / 2  # middle of the start bit
            if int(mid) >= len(s) or s[int(mid)] != 0:  # glitch, not a start bit
                i += 1  # keep scanning
                continue  # next sample
            value = 0  # byte being built
            for b in range(bits):  # each data bit, LSB first
                pos = int(mid + (b + 1) * spb)  # middle of the bit
                if pos >= len(s):  # ran out of samples
                    return out  # partial frame dropped
                value |= s[pos] << b  # set the bit
            nxt = bits + 1  # bit index after the data
            text = f"{value:02X}"  # hex text
            if parity != "none":  # parity bit present
                pos = int(mid + nxt * spb)  # its middle
                p = s[pos] if pos < len(s) else 0  # its value
                ones = bin(value).count("1") + p  # count ones including parity
                ok = (ones % 2 == 0) if parity == "even" else (ones % 2 == 1)  # check
                text += "" if ok else " parity error"  # flag errors
                nxt += 1  # stop bit follows
            pos = int(mid + nxt * spb)  # middle of the stop bit
            if pos < len(s) and s[pos] != 1:  # stop bit must be high
                text += " framing error"  # flag it
            start = (i) / samplerate  # frame start time
            end = (mid + (nxt + stop_bits - 0.5) * spb) / samplerate  # frame end time
            out.append(Annotation(start, end, text, "uart", value))  # store
            i = int(mid + (nxt + stop_bits - 0.5) * spb)  # skip to the end of the frame
        i += 1  # next sample
    return out  # all bytes


def decode_i2c(scl: list[int], sda: list[int], samplerate: float) -> list[Annotation]:  # I2C master traffic
    out = []  # decoded items
    n = min(len(scl), len(sda))  # common length
    bits: list[int] = []  # bits of the current byte
    byte_start = 0.0  # time of the byte's first bit
    first = True  # next byte is an address
    active = False  # inside a transaction
    for i in range(1, n):  # each sample
        t = i / samplerate  # time
        if scl[i] == 1 and scl[i - 1] == 1 and sda[i - 1] == 1 and sda[i] == 0:  # SDA falls while SCL high: START
            out.append(Annotation(t, t, "Start" if not active else "Repeated start", "i2c"))  # mark it
            active, first, bits = True, True, []  # new transaction
            continue  # next sample
        if scl[i] == 1 and scl[i - 1] == 1 and sda[i - 1] == 0 and sda[i] == 1 and active:  # SDA rises while SCL high: STOP
            out.append(Annotation(t, t, "Stop", "i2c"))  # mark it
            active, bits = False, []  # transaction over
            continue  # next sample
        if active and scl[i - 1] == 0 and scl[i] == 1:  # rising SCL: sample SDA
            if not bits:  # first bit of a byte
                byte_start = t  # remember the time
            bits.append(sda[i])  # store the bit
            if len(bits) == 9:  # 8 data bits + ACK
                value = int("".join(str(b) for b in bits[:8]), 2)  # MSB first
                ack = "ACK" if bits[8] == 0 else "NACK"  # ninth bit
                if first:  # address byte
                    text = f"Address {value >> 1:02X} {'read' if value & 1 else 'write'} {ack}"  # 7-bit address and direction
                    first = False  # data bytes follow
                else:  # data byte
                    text = f"Data {value:02X} {ack}"  # data
                out.append(Annotation(byte_start, t, text, "i2c", value))  # store
                bits = []  # next byte
    return out  # all items


def decode_spi(clk: list[int], mosi: list[int], miso: list[int] | None, cs: list[int] | None, samplerate: float,  # SPI lines
               cpol: int = 0, cpha: int = 0, msb_first: bool = True, word: int = 8) -> list[Annotation]:  # SPI mode settings
    out = []  # decoded words
    n = len(clk)  # samples
    sample_rising = (cpol == 0 and cpha == 0) or (cpol == 1 and cpha == 1)  # which edge samples data
    bits_o: list[int] = []  # MOSI bits
    bits_i: list[int] = []  # MISO bits
    t0 = 0.0  # word start time
    for i in range(1, n):  # each sample
        if cs is not None and cs[i] == 1:  # chip select inactive (active low)
            bits_o, bits_i = [], []  # reset the word
            continue  # ignore the clock
        edge_up = clk[i - 1] == 0 and clk[i] == 1  # rising clock
        edge_dn = clk[i - 1] == 1 and clk[i] == 0  # falling clock
        if (edge_up and sample_rising) or (edge_dn and not sample_rising):  # sampling edge
            if not bits_o:  # first bit
                t0 = i / samplerate  # word start
            bits_o.append(mosi[i])  # MOSI bit
            bits_i.append(miso[i] if miso is not None else 0)  # MISO bit
            if len(bits_o) == word:  # word complete
                order = bits_o if msb_first else bits_o[::-1]  # bit order
                order_i = bits_i if msb_first else bits_i[::-1]  # bit order
                vo = int("".join(map(str, order)), 2)  # MOSI value
                vi = int("".join(map(str, order_i)), 2)  # MISO value
                text = f"MOSI {vo:02X}" + (f" MISO {vi:02X}" if miso is not None else "")  # text
                out.append(Annotation(t0, i / samplerate, text, "spi", vo))  # store
                bits_o, bits_i = [], []  # next word
    return out  # all words


# ----------------------------------------------------------------------------- sigrok-cli (every sigrok decoder, including CAN)


def find_sigrok() -> str | None:  # sigrok-cli path or None
    for hit in bundled_root().glob("sigrok*/bin/sigrok-cli*"):  # bundled copy first
        if hit.is_file():  # real file
            return str(hit)  # use it
    found = shutil.which("sigrok-cli")  # PATH
    if found:  # on PATH
        return found  # use it
    if sys.platform == "win32":  # usual install folder
        hits = glob.glob(r"C:\Program Files*\sigrok\sigrok-cli\sigrok-cli.exe")  # Windows installer layout
        if hits:  # found
            return hits[0]  # use it
    return None  # not installed


def write_binary(capture: DigitalCapture, path: Path) -> list[str]:  # write sigrok's raw binary input; returns channel order
    names = list(capture.channels)  # channel order: bit 0 = first channel
    unit = 1 if len(names) <= 8 else 2  # bytes per sample
    n = capture.length()  # samples
    data = bytearray()  # file content
    for k in range(n):  # each sample
        word = 0  # packed bits
        for bit, name in enumerate(names):  # each channel
            ch = capture.channels[name]  # its samples
            if k < len(ch) and ch[k]:  # high
                word |= 1 << bit  # set the bit
        data += word.to_bytes(unit, "little")  # append
    path.write_bytes(bytes(data))  # write
    return names  # channel order


def sigrok_decode(capture: DigitalCapture, decoder: str, pins: dict[str, str], options: dict[str, str] | None = None,  # run one decoder
                  annotation: str | None = None, exe: str | None = None) -> list[Annotation]:  # optional annotation row
    exe = exe or find_sigrok()  # program
    if not exe:  # missing
        raise RuntimeError("sigrok-cli not found. Built-in UART, I2C and SPI decoders still work.")  # honest error
    tmp = Path(tempfile.mkdtemp(prefix="axiom-la-"))  # scratch folder
    names = write_binary(capture, tmp / "capture.bin")  # write the capture
    unit = 8 if len(names) <= 8 else 16  # channel count in the file
    spec = [decoder]  # decoder spec "uart:rx=0:baudrate=9600"
    for pin, chan in pins.items():  # map decoder pins to capture channels
        spec.append(f"{pin}={names.index(chan)}")  # sigrok binary channels are numbered
    for k, v in (options or {}).items():  # decoder options
        spec.append(f"{k}={v}")  # add
    cmd = [exe, "-I", f"binary:numchannels={unit}:samplerate={int(capture.samplerate)}", "-i", str(tmp / "capture.bin"),  # input
           "-P", ":".join(spec), "--protocol-decoder-samplenum"]  # decoder with sample numbers
    if annotation:  # only one annotation row
        cmd += ["-A", f"{decoder}={annotation}"]  # filter
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=120,  # run it
                          creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))  # no console window on Windows
    shutil.rmtree(tmp, ignore_errors=True)  # tidy up
    if proc.returncode != 0:  # failed
        raise RuntimeError(f"sigrok-cli failed (exit code {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip() or 'no message'}")  # pass the error on
    out = []  # annotations
    for line in proc.stdout.splitlines():  # "20904-21738 uart-1: 41"
        m = re.match(r"(\d+)-(\d+)\s+([\w-]+?)-\d+:\s*(.*)", line.strip())  # parse
        if not m:  # other text
            continue  # skip
        a, b, dec, text = int(m.group(1)), int(m.group(2)), m.group(3), m.group(4)  # fields
        value = int(text, 16) if re.fullmatch(r"[0-9A-Fa-f]{1,4}", text) else None  # plain hex value
        out.append(Annotation(a / capture.samplerate, b / capture.samplerate, text, dec, value))  # store
    return out  # decoded items


def decode(capture: DigitalCapture, protocol: str, pins: dict[str, str], options: dict | None = None,  # one entry point for the UI
           prefer_sigrok: bool = True) -> tuple[list[Annotation], str]:  # returns (annotations, engine label)
    options = dict(options or {})  # copy
    exe = find_sigrok() if prefer_sigrok else None  # use sigrok when installed
    if exe:  # sigrok path: any decoder
        ann_row = {"uart": "rx-data" if "rx" in pins else "tx-data"}.get(protocol)  # data row only for UART
        return sigrok_decode(capture, protocol, pins, {k: str(v) for k, v in options.items()}, ann_row, exe), "sigrok decoders (libsigrokdecode)"  # done
    sr = capture.samplerate  # sample rate
    ch = capture.channels  # channel data
    if protocol == "uart":  # built-in UART
        line = ch[pins.get("rx") or pins["tx"]]  # data line
        return decode_uart(line, sr, float(options.get("baudrate", 115200)), int(options.get("data_bits", 8)),  # decode
                           str(options.get("parity", "none"))), "Axiom built-in UART decoder"  # label
    if protocol == "i2c":  # built-in I2C
        return decode_i2c(ch[pins["scl"]], ch[pins["sda"]], sr), "Axiom built-in I2C decoder"  # decode
    if protocol == "spi":  # built-in SPI
        return decode_spi(ch[pins["clk"]], ch[pins["mosi"]], ch.get(pins.get("miso", "")), ch.get(pins.get("cs", "")), sr,  # decode
                          int(options.get("cpol", 0)), int(options.get("cpha", 0))), "Axiom built-in SPI decoder"  # label
    raise RuntimeError(f"The {protocol} decoder needs sigrok-cli, which is not installed.")  # CAN and others need sigrok
