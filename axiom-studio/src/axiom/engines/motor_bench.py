"""Motor test panel engine: drive real motors over a serial line with a safe ramp, a current limit, a board-side watchdog and STOP ALL.

Line protocol (host -> board): "M <name> <duty>" duty -100..100, "L <name> <mA>" current limit, "S" stop all, "H" heartbeat.
Board -> host: "OK", "ERR <text>", telemetry "T <name> duty=<d> rpm=<r> ma=<i> ticks=<n>", fault "F <name> <reason>".
"""  # module purpose

from __future__ import annotations  # allow modern type hints

import math  # motor model
import re  # telemetry lines
import time  # timestamps
from dataclasses import dataclass, field  # simple records
from typing import Protocol  # transport interface

LIMITS = ("Software ramp, current limit and STOP ALL run on this PC and in the generated board code. They are test aids, not a safety function: "  # part 1
          "a USB cable can be pulled or a PC can freeze. Keep the wheels off the ground for first tests and have a hardware power switch within reach.")  # part 2

_TELEMETRY = re.compile(r"^T\s+(\S+)\s+(.*)$")  # "T left duty=40 rpm=120 ma=310 ticks=5000"
_KV = re.compile(r"(\w+)=(-?\d+(?:\.\d+)?)")  # key=value pairs


class Transport(Protocol):  # anything that carries protocol lines (serial port, fake board)
    def write_line(self, line: str) -> None: ...  # send one line (no newline needed)
    def read_lines(self) -> list[str]: ...  # every complete line received since the last call (never blocks)
    def close(self) -> None: ...  # release the port


class SerialTransport:  # protocol lines over a real serial / USB CDC port
    def __init__(self, port: str, baud: int = 115200) -> None:  # open the port (only after the user presses Connect)
        import serial  # pyserial, imported only when used
        self.port = serial.serial_for_url(port, baudrate=baud, timeout=0, write_timeout=0.5)  # non-blocking reads
        self._buf = b""  # partial line

    def write_line(self, line: str) -> None:  # send
        self.port.write((line + "\n").encode("ascii"))  # ASCII line

    def read_lines(self) -> list[str]:  # drain what has arrived
        self._buf += self.port.read(self.port.in_waiting or 0)  # bytes waiting
        *lines, self._buf = self._buf.split(b"\n")  # complete lines and the rest
        return [l.decode("ascii", "replace").strip() for l in lines if l.strip()]  # text lines

    def close(self) -> None:  # close
        self.port.close()  # release


@dataclass  # plain record
class FakeMotor:  # one motor on the fake board: a small DC motor with gearbox and encoder
    name: str  # motor name
    supply_v: float = 6.0  # battery voltage
    resistance: float = 2.5  # winding resistance (ohm)
    no_load_rpm: float = 300.0  # output shaft speed at full voltage
    time_constant_s: float = 0.12  # spin-up time constant
    ticks_per_rev: int = 1400  # encoder counts per output revolution (placeholder N20 100:1, 14 CPR x 1)
    noload_ma: float = 40.0  # friction current
    duty: float = 0.0  # applied duty (-100..100)
    rpm: float = 0.0  # speed
    ticks: float = 0.0  # encoder count
    ma: float = 0.0  # current
    stalled: bool = False  # tests can jam the wheel
    limit_ma: float = 1000.0  # board-side current limit

    def step(self, dt: float) -> None:  # advance the model
        target = 0.0 if self.stalled else self.no_load_rpm * self.duty / 100.0  # steady speed
        self.rpm += (target - self.rpm) * (1 - math.exp(-dt / self.time_constant_s))  # first-order response
        back_emf = self.supply_v * self.rpm / self.no_load_rpm  # generated voltage
        self.ma = abs(self.supply_v * self.duty / 100.0 - back_emf) / self.resistance * 1000.0 + (self.noload_ma if self.duty else 0.0)  # winding current
        self.ticks += self.rpm / 60.0 * self.ticks_per_rev * dt  # encoder counts


class FakeMotorBoard:  # a pretend board that speaks the protocol, so everything is testable with no hardware
    """Behaves like the generated firmware: watchdog, current limit, telemetry at 20 Hz."""  # class purpose

    def __init__(self, names: tuple[str, ...] = ("left", "right"), watchdog_s: float = 0.5) -> None:  # two motors by default
        self.motors = {n: FakeMotor(n) for n in names}  # motors
        self.watchdog_s = watchdog_s  # stop if the host goes quiet this long
        self.clock = 0.0  # board time
        self.last_rx = 0.0  # time of the last host line
        self._out: list[str] = []  # lines waiting for the host
        self._next_tel = 0.0  # next telemetry time
        self.received: list[str] = []  # every host line (tests read it)

    def write_line(self, line: str) -> None:  # a line from the host
        self.received.append(line)  # log it
        self.last_rx = self.clock  # feed the watchdog
        parts = line.split()  # fields
        if not parts:  # empty
            return  # ignore
        if parts[0] == "S":  # stop all
            for m in self.motors.values():  # every motor
                m.duty = 0.0  # off
            self._out.append("OK")  # acknowledge
        elif parts[0] == "H":  # heartbeat
            pass  # watchdog already fed; no answer, to keep the line quiet
        elif parts[0] in ("M", "L") and len(parts) == 3 and parts[1] in self.motors:  # motor command
            m = self.motors[parts[1]]  # the motor
            if parts[0] == "M":  # duty
                m.duty = max(-100.0, min(100.0, float(parts[2])))  # clamp like the firmware
            else:  # current limit
                m.limit_ma = float(parts[2])  # store it
            self._out.append("OK")  # acknowledge
        else:  # anything else
            self._out.append(f"ERR unknown command: {line}")  # reject

    def advance(self, dt: float) -> None:  # run the board for dt seconds
        steps = max(1, int(dt / 0.005))  # 5 ms sub-steps
        for _ in range(steps):  # each sub-step
            self.clock += dt / steps  # time
            for m in self.motors.values():  # each motor
                m.step(dt / steps)  # model
                if m.duty and m.ma > m.limit_ma:  # board-side current limit
                    m.duty = 0.0  # cut it
                    self._out.append(f"F {m.name} overcurrent {m.ma:.0f}mA")  # report
            if self.clock - self.last_rx > self.watchdog_s and any(m.duty for m in self.motors.values()):  # host went quiet
                for m in self.motors.values():  # every motor
                    m.duty = 0.0  # stop
                self._out.append("F all watchdog")  # report
            if self.clock >= self._next_tel:  # telemetry due
                self._next_tel = self.clock + 0.05  # 20 Hz
                for m in self.motors.values():  # each motor
                    self._out.append(f"T {m.name} duty={m.duty:.0f} rpm={m.rpm:.1f} ma={m.ma:.0f} ticks={int(m.ticks)}")  # one line

    def read_lines(self) -> list[str]:  # hand lines to the host
        out, self._out = self._out, []  # take them all
        return out  # lines

    def close(self) -> None:  # nothing to release
        pass  # fake


@dataclass  # plain record
class Channel:  # one motor as the bench sees it
    name: str  # motor name
    target: float = 0.0  # duty the user asked for
    output: float = 0.0  # duty after the ramp (what was sent)
    limit_ma: float = 800.0  # current limit
    rpm: float = 0.0  # last measured speed
    ma: float = 0.0  # last measured current
    ticks: int = 0  # last encoder count
    history: list[tuple[float, float, float, float, int]] = field(default_factory=list)  # (t, duty sent, rpm, mA, ticks)


class MotorBench:  # the motor test panel's logic
    """Nothing moves until the user presses Arm; STOP ALL works in every state, even disconnected."""  # class purpose

    def __init__(self, names: tuple[str, ...] = ("left", "right"), ramp_pct_per_s: float = 50.0, max_duty: float = 60.0, limit_ma: float = 800.0) -> None:  # defaults are gentle
        self.channels = {n: Channel(n, limit_ma=limit_ma) for n in names}  # motors
        self.ramp_pct_per_s = ramp_pct_per_s  # how fast output follows target
        self.max_duty = max_duty  # duty cap
        self.transport: Transport | None = None  # connection
        self.armed = False  # motors may move only when armed
        self.fault = ""  # latched fault text; cleared only by the user
        self.log: list[str] = []  # events for the panel
        self.t = 0.0  # bench time
        self._last_hb = -1.0  # last heartbeat time
        self.acks = 0  # OK answers seen
        self.errors: list[str] = []  # ERR answers seen

    # ---- connection ------------------------------------------------------------
    def connect(self, transport: Transport) -> None:  # attach a port or the fake board
        self.transport = transport  # keep it
        self.armed = False  # connecting never arms
        self._say("Connected. Press Arm before any motor can move.")  # log

    def disconnect(self) -> None:  # stop everything and close
        self.stop_all("disconnect")  # motors off first
        if self.transport:  # open
            self.transport.close()  # close it
        self.transport = None  # forget it

    @property  # read-only helper
    def connected(self) -> bool:  # is a transport attached
        return self.transport is not None  # yes/no

    def _say(self, text: str) -> None:  # add to the event log
        self.log.append(f"{self.t:7.2f}s  {text}")  # timestamped
        del self.log[:-500]  # bounded

    def _send(self, line: str) -> None:  # send if connected
        if self.transport:  # open
            self.transport.write_line(line)  # send

    # ---- arming and limits -----------------------------------------------------
    def arm(self) -> None:  # user pressed Arm
        if not self.connected:  # nowhere to send
            raise RuntimeError("Connect to the board (or the fake board) first")  # clear message
        if self.fault:  # latched fault
            raise RuntimeError(f"Clear the fault first: {self.fault}")  # clear message
        for ch in self.channels.values():  # each motor
            self._send(f"L {ch.name} {int(ch.limit_ma)}")  # board-side limit too
        self.armed = True  # ready
        self._say(f"Armed. Ramp {self.ramp_pct_per_s:g} %/s, duty cap {self.max_duty:g} %, limits " + ", ".join(f"{c.name} {c.limit_ma:g} mA" for c in self.channels.values()))  # log

    def set_limit(self, name: str, ma: float) -> None:  # change one current limit
        self.channels[name].limit_ma = max(50.0, float(ma))  # sensible floor
        if self.armed:  # already armed: tell the board now
            self._send(f"L {name} {int(self.channels[name].limit_ma)}")  # board-side limit

    def set_target(self, name: str, duty: float) -> float:  # user moved a slider; returns the clamped target
        if not self.armed:  # not armed
            raise RuntimeError("Press Arm first; motors do not move while disarmed")  # clear message
        ch = self.channels[name]  # the motor
        ch.target = max(-self.max_duty, min(self.max_duty, float(duty)))  # clamp to the cap
        return ch.target  # clamped value

    # ---- STOP ALL --------------------------------------------------------------
    def stop_all(self, reason: str = "user") -> None:  # immediate stop, no ramp, works in every state
        for _ in range(2):  # send twice in case one line is lost
            self._send("S")  # stop all on the board
        for ch in self.channels.values():  # each motor
            ch.target = ch.output = 0.0  # zero
        was_armed = self.armed  # for the log
        self.armed = False  # must re-arm after a stop
        self._say(f"STOP ALL ({reason})" + ("" if was_armed else ", motors were already disarmed"))  # log

    def trip(self, text: str) -> None:  # latch a fault and stop
        self.fault = text  # latched
        self.stop_all(f"fault: {text}")  # stop

    def clear_fault(self) -> None:  # user acknowledged the fault
        self._say(f"Fault cleared by user: {self.fault}")  # log
        self.fault = ""  # clear

    # ---- running ---------------------------------------------------------------
    def tick(self, dt: float) -> None:  # call every 20-50 ms from the UI timer
        self.t += dt  # time
        if self.transport is not None and hasattr(self.transport, "advance"):  # fake board runs on the same clock
            self.transport.advance(dt)  # step it
        self._read()  # telemetry and answers
        if not self.armed:  # nothing else to do
            return  # idle
        if self.t - self._last_hb >= 0.2:  # heartbeat every 200 ms (board stops after 500 ms of silence)
            self._send("H")  # heartbeat
            self._last_hb = self.t  # remember
        step = self.ramp_pct_per_s * dt  # largest change this tick
        for ch in self.channels.values():  # each motor
            new = ch.output + max(-step, min(step, ch.target - ch.output))  # ramp toward the target
            if round(new) != round(ch.output):  # whole-percent change
                self._send(f"M {ch.name} {int(round(new))}")  # send it
            ch.output = new  # keep exact value

    def _read(self) -> None:  # handle lines from the board
        if not self.transport:  # not connected
            return  # nothing
        for line in self.transport.read_lines():  # each line
            if line == "OK":  # acknowledgement
                self.acks += 1  # count
            elif line.startswith("ERR"):  # rejected
                self.errors.append(line)  # keep
                self._say(f"Board: {line}")  # log
            elif line.startswith("F "):  # board-side fault
                if not self.fault:  # first report
                    self.trip(f"board reported {line[2:]}")  # latch and stop
            else:  # maybe telemetry
                m = _TELEMETRY.match(line)  # parse
                if m and m.group(1) in self.channels:  # a known motor
                    ch = self.channels[m.group(1)]  # it
                    kv = {k: float(v) for k, v in _KV.findall(m.group(2))}  # fields
                    ch.rpm, ch.ma, ch.ticks = kv.get("rpm", ch.rpm), kv.get("ma", ch.ma), int(kv.get("ticks", ch.ticks))  # store
                    ch.history.append((self.t, kv.get("duty", ch.output), ch.rpm, ch.ma, ch.ticks))  # keep for HIL comparison
                    del ch.history[:-10000]  # bounded
                    if self.armed and ch.ma > ch.limit_ma:  # host-side current limit
                        self.trip(f"{ch.name} current {ch.ma:.0f} mA over limit {ch.limit_ma:.0f} mA")  # latch and stop


def board_snippet() -> str:  # C code for the board side: protocol, watchdog, current limit, telemetry
    return "\n".join([  # one string
        "/* Generated by Axiom Studio: motor test protocol for the board. Adapt axiom_pwm_set, axiom_current_ma and axiom_ticks to your hardware. */",  # header
        "#include <stdio.h>   /* sscanf, snprintf */",  # include
        "#include <string.h>  /* strcmp */",  # include
        "#include <stdint.h>  /* fixed-size types */",  # include
        "#define AXIOM_MOTORS 2                       /* number of motors */",  # count
        "#define AXIOM_WATCHDOG_MS 500                /* stop if the PC is silent this long */",  # watchdog
        "static const char *axiom_names[AXIOM_MOTORS] = {\"left\", \"right\"};  /* names used on the line */",  # names
        "static int axiom_duty[AXIOM_MOTORS];         /* applied duty -100..100 */",  # duty
        "static int axiom_limit_ma[AXIOM_MOTORS] = {800, 800};  /* current limits */",  # limits
        "static uint32_t axiom_last_rx_ms;            /* time of the last line from the PC */",  # watchdog time
        "void axiom_pwm_set(int motor, int duty);     /* yours: set PWM and direction pins */",  # prototype
        "int axiom_current_ma(int motor);             /* yours: motor current from the shunt ADC */",  # prototype
        "int32_t axiom_ticks(int motor);              /* yours: encoder timer count */",  # prototype
        "float axiom_rpm(int motor);                  /* yours: speed from the encoder */",  # prototype
        "static void axiom_stop_all(void) { for (int i = 0; i < AXIOM_MOTORS; i++) { axiom_duty[i] = 0; axiom_pwm_set(i, 0); } }  /* every motor off */",  # stop
        "static int axiom_find(const char *n) { for (int i = 0; i < AXIOM_MOTORS; i++) if (!strcmp(n, axiom_names[i])) return i; return -1; }  /* name to index */",  # lookup
        "void axiom_line(char *line, uint32_t now_ms, void (*reply)(const char *)) {  /* call with each received line */",  # parser head
        "    char name[16]; int v; int i;             /* parsed fields */",  # locals
        "    axiom_last_rx_ms = now_ms;               /* feed the watchdog */",  # watchdog
        "    if (line[0] == 'S') { axiom_stop_all(); reply(\"OK\\n\"); return; }  /* STOP ALL first, before anything else */",  # stop
        "    if (line[0] == 'H') return;              /* heartbeat only */",  # heartbeat
        "    if (sscanf(line, \"M %15s %d\", name, &v) == 2 && (i = axiom_find(name)) >= 0) {  /* duty command */",  # duty
        "        if (v > 100) v = 100; if (v < -100) v = -100;  /* clamp */",  # clamp
        "        axiom_duty[i] = v; axiom_pwm_set(i, v); reply(\"OK\\n\"); return; }  /* apply */",  # apply
        "    if (sscanf(line, \"L %15s %d\", name, &v) == 2 && (i = axiom_find(name)) >= 0) { axiom_limit_ma[i] = v; reply(\"OK\\n\"); return; }  /* limit */",  # limit
        "    reply(\"ERR unknown\\n\");                /* anything else */",  # error
        "}  /* end axiom_line */",  # end
        "void axiom_poll(uint32_t now_ms, void (*reply)(const char *)) {  /* call every 1 ms from the main loop or a timer */",  # poll head
        "    static uint32_t next_tel;                /* next telemetry time */",  # local
        "    char buf[80];                            /* output line */",  # buffer
        "    int moving = 0;                          /* any motor on */",  # flag
        "    for (int i = 0; i < AXIOM_MOTORS; i++) {  /* each motor */",  # loop
        "        moving |= axiom_duty[i] != 0;        /* note it */",  # flag
        "        int ma = axiom_current_ma(i);        /* measure */",  # measure
        "        if (axiom_duty[i] && ma > axiom_limit_ma[i]) { axiom_duty[i] = 0; axiom_pwm_set(i, 0); snprintf(buf, sizeof buf, \"F %s overcurrent %dmA\\n\", axiom_names[i], ma); reply(buf); }  /* cut it */",  # limit
        "    }  /* end loop */",  # end
        "    if (moving && now_ms - axiom_last_rx_ms > AXIOM_WATCHDOG_MS) { axiom_stop_all(); reply(\"F all watchdog\\n\"); }  /* PC went quiet */",  # watchdog
        "    if ((int32_t)(now_ms - next_tel) >= 0) {  /* 20 Hz telemetry */",  # telemetry
        "        next_tel = now_ms + 50;              /* schedule next */",  # schedule
        "        for (int i = 0; i < AXIOM_MOTORS; i++) {  /* each motor */",  # loop
        "            snprintf(buf, sizeof buf, \"T %s duty=%d rpm=%d ma=%d ticks=%ld\\n\", axiom_names[i], axiom_duty[i], (int)axiom_rpm(i), axiom_current_ma(i), (long)axiom_ticks(i));  /* one line */",  # line
        "            reply(buf);                      /* send */",  # send
        "        }  /* end loop */",  # end
        "    }  /* end telemetry */",  # end
        "}  /* end axiom_poll */", ""])  # end


def now() -> float:  # wall clock for the UI timer
    return time.monotonic()  # seconds
