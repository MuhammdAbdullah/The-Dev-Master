"""Unit systems for the Mechanical CAD workspace (no Qt needed).

The model is always stored in millimetres, grams and seconds. A unit system only changes what the
user types and reads in dialogs, the status bar and the mass label. Conversion is exact (inch = 25.4 mm,
pound = 453.59237 g).
"""  # module purpose

from __future__ import annotations  # modern hints

from dataclasses import dataclass  # records

MM_PER_INCH = 25.4  # exact
G_PER_LB = 453.59237  # exact (international avoirdupois pound)
LIMITS = "Display only: the part is always stored in mm. Angles stay in degrees. The chassis (RB-1) parameter panel, sketch canvas labels and exported drawings stay in mm."  # honest limits


@dataclass(frozen=True)  # fixed record
class UnitSystem:  # one named system
    name: str  # MMGS, IPS or CGS
    length: str  # length unit symbol
    mm_per_length: float  # millimetres in one length unit
    mass: str  # mass unit symbol
    g_per_mass: float  # grams in one mass unit
    time: str = "s"  # time unit symbol
    decimals: int = 3  # digits shown for lengths

    @property  # read-only helper
    def title(self) -> str:  # status bar text, for example "MMGS (mm, g, s)"
        return f"{self.name} ({self.length}, {self.mass}, {self.time})"  # text

    def to_display(self, mm: float) -> float:  # model mm -> shown length
        return mm / self.mm_per_length  # divide

    def from_display(self, value: float) -> float:  # typed length -> model mm
        return value * self.mm_per_length  # multiply

    def length_text(self, mm: float) -> str:  # "25.4 mm" or "1 in"
        return f"{self.to_display(mm):.{self.decimals}g} {self.length}"  # number with unit

    def mass_text(self, grams: float) -> str:  # "12.5 g" or "0.0276 lb"
        return f"{grams / self.g_per_mass:.4g} {self.mass}"  # number with unit

    def volume_text(self, mm3: float) -> str:  # volume in the system's cube unit
        if self.name == "IPS":  # cubic inch
            return f"{mm3 / MM_PER_INCH ** 3:.4g} in³"  # in^3
        return f"{mm3 / 1000.0:.4g} cm³"  # mm^3 -> cm^3 (MMGS and CGS)


SYSTEMS: dict[str, UnitSystem] = {  # the three supported systems
    "MMGS": UnitSystem("MMGS", "mm", 1.0, "g", 1.0),  # millimetre, gram, second
    "IPS": UnitSystem("IPS", "in", MM_PER_INCH, "lb", G_PER_LB, decimals=4),  # inch, pound, second
    "CGS": UnitSystem("CGS", "cm", 10.0, "g", 1.0),  # centimetre, gram, second
}  # end of systems

_current = SYSTEMS["MMGS"]  # what dialogs use right now (one workspace is edited at a time)


def get(name: str) -> UnitSystem:  # a system by name (unknown names fall back to MMGS)
    return SYSTEMS.get(name, SYSTEMS["MMGS"])  # lookup


def current() -> UnitSystem:  # the active system
    return _current  # active


def set_current(name: str) -> UnitSystem:  # switch the active system
    global _current  # module state
    _current = get(name)  # store
    return _current  # active
