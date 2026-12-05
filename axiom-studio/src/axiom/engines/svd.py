"""Peripheral registers: read CMSIS-SVD files (the vendor's register description) and decode live register values into named fields."""  # module purpose

from __future__ import annotations  # allow modern type hints

import xml.etree.ElementTree as ET  # SVD is XML
from dataclasses import dataclass, field  # simple records
from pathlib import Path  # file paths


@dataclass  # plain record
class Field:  # bit field inside a register
    name: str  # for example MODER6
    offset: int  # first bit
    width: int  # number of bits
    description: str = ""  # text from the SVD

    def extract(self, value: int) -> int:  # this field's bits from a register value
        return (value >> self.offset) & ((1 << self.width) - 1)  # shift and mask


@dataclass  # plain record
class Register:  # one memory-mapped register
    name: str  # for example IDR
    offset: int  # from the peripheral base
    size: int = 32  # bits
    description: str = ""  # text
    fields: list[Field] = field(default_factory=list)  # bit fields


@dataclass  # plain record
class Peripheral:  # one peripheral block
    name: str  # for example GPIOA
    base: int  # base address
    description: str = ""  # text
    registers: list[Register] = field(default_factory=list)  # its registers

    def address_of(self, reg: str) -> int:  # absolute address of a register
        r = next(r for r in self.registers if r.name == reg)  # find it
        return self.base + r.offset  # base + offset


def _int(text: str | None, default: int = 0) -> int:  # SVD numbers: decimal, 0x hex or #binary
    if text is None:  # missing
        return default  # default
    t = text.strip().lower()  # tidy
    if t.startswith("#"):  # binary
        return int(t[1:].replace("x", "0"), 2)  # don't-care bits as 0
    return int(t, 0)  # decimal or hex


def _fields(reg_el: ET.Element) -> list[Field]:  # fields of one register element
    out = []  # result
    for f in reg_el.findall("./fields/field"):  # each field
        if f.find("bitOffset") is not None:  # offset + width form
            off, width = _int(f.findtext("bitOffset")), _int(f.findtext("bitWidth"), 1)  # numbers
        elif f.find("lsb") is not None:  # lsb/msb form
            off = _int(f.findtext("lsb"))  # low bit
            width = _int(f.findtext("msb")) - off + 1  # width
        else:  # [msb:lsb] form
            msb, lsb = (f.findtext("bitRange") or "[0:0]").strip("[]").split(":")  # range text
            off, width = int(lsb), int(msb) - int(lsb) + 1  # numbers
        out.append(Field(f.findtext("name", ""), off, width, " ".join((f.findtext("description") or "").split())))  # one field
    return out  # fields


def parse_svd(path: Path) -> list[Peripheral]:  # every peripheral in an SVD file (derivedFrom resolved)
    root = ET.parse(path).getroot()  # XML tree
    elements = {p.findtext("name"): p for p in root.findall("./peripherals/peripheral")}  # by name
    out = []  # result
    for name, el in elements.items():  # each peripheral
        src = elements.get(el.get("derivedFrom", ""), el)  # registers come from the parent when derived
        regs = []  # registers
        for r in src.findall("./registers/register"):  # each register (clusters and arrays are skipped for now)
            regs.append(Register(r.findtext("name", ""), _int(r.findtext("addressOffset")), _int(r.findtext("size"), 32), " ".join((r.findtext("description") or "").split()), _fields(r)))  # one register
        out.append(Peripheral(name or "", _int(el.findtext("baseAddress")), " ".join((el.findtext("description") or src.findtext("description") or "").split()), regs))  # one peripheral
    return out  # all peripherals


def _gpio(name: str, base: int) -> Peripheral:  # one STM32F4 GPIO port (RM0383 section 8.4)
    pins = range(16)  # 16 pins per port
    return Peripheral(name, base, "General-purpose I/O", [  # registers
        Register("MODER", 0x00, 32, "Mode: 00 input, 01 output, 10 alternate, 11 analog", [Field(f"MODER{i}", 2 * i, 2) for i in pins]),  # mode
        Register("OTYPER", 0x04, 32, "Output type: 0 push-pull, 1 open-drain", [Field(f"OT{i}", i, 1) for i in pins]),  # output type
        Register("OSPEEDR", 0x08, 32, "Output speed", [Field(f"OSPEEDR{i}", 2 * i, 2) for i in pins]),  # speed
        Register("PUPDR", 0x0C, 32, "Pull-up/pull-down: 00 none, 01 up, 10 down", [Field(f"PUPDR{i}", 2 * i, 2) for i in pins]),  # pulls
        Register("IDR", 0x10, 32, "Input data (pin levels)", [Field(f"IDR{i}", i, 1) for i in pins]),  # inputs
        Register("ODR", 0x14, 32, "Output data", [Field(f"ODR{i}", i, 1) for i in pins]),  # outputs
        Register("AFRL", 0x20, 32, "Alternate function, pins 0-7", [Field(f"AFRL{i}", 4 * i, 4) for i in range(8)]),  # AF low
        Register("AFRH", 0x24, 32, "Alternate function, pins 8-15", [Field(f"AFRH{i + 8}", 4 * i, 4) for i in range(8)]),  # AF high
    ])  # end port


def _timer(name: str, base: int) -> Peripheral:  # general-purpose timer TIM2-TIM5 (RM0383 section 13.4)
    return Peripheral(name, base, "General-purpose timer (PWM, encoder)", [  # registers
        Register("CR1", 0x00, 32, "Control 1", [Field("CEN", 0, 1, "Counter enable"), Field("DIR", 4, 1, "Direction (encoder mode)")]),  # control
        Register("SMCR", 0x08, 32, "Slave mode (encoder mode = 1, 2 or 3)", [Field("SMS", 0, 3)]),  # slave mode
        Register("CNT", 0x24, 32, "Counter (encoder ticks)", [Field("CNT", 0, 32)]),  # counter
        Register("PSC", 0x28, 32, "Prescaler", [Field("PSC", 0, 16)]),  # prescaler
        Register("ARR", 0x2C, 32, "Auto-reload (PWM period)", [Field("ARR", 0, 32)]),  # period
        Register("CCR1", 0x34, 32, "Compare 1 (PWM duty)", [Field("CCR1", 0, 32)]),  # duty 1
        Register("CCR2", 0x38, 32, "Compare 2 (PWM duty)", [Field("CCR2", 0, 32)]),  # duty 2
        Register("CCR3", 0x3C, 32, "Compare 3 (PWM duty)", [Field("CCR3", 0, 32)]),  # duty 3
        Register("CCR4", 0x40, 32, "Compare 4 (PWM duty)", [Field("CCR4", 0, 32)]),  # duty 4
    ])  # end timer


def builtin_stm32f4() -> list[Peripheral]:  # small built-in set for STM32F401/F411 used by RB-1 (full SVD files can be added from disk)
    return [  # peripherals
        _gpio("GPIOA", 0x40020000), _gpio("GPIOB", 0x40020400), _gpio("GPIOC", 0x40020800),  # ports A-C
        _timer("TIM2", 0x40000000), _timer("TIM3", 0x40000400), _timer("TIM4", 0x40000800),  # encoder and PWM timers
        Peripheral("RCC", 0x40023800, "Reset and clock control", [  # clocks
            Register("CR", 0x00, 32, "Clock control", [Field("HSION", 0, 1), Field("HSEON", 16, 1), Field("HSERDY", 17, 1), Field("PLLON", 24, 1), Field("PLLRDY", 25, 1)]),  # oscillators
            Register("CFGR", 0x08, 32, "Clock configuration", [Field("SW", 0, 2, "System clock switch"), Field("SWS", 2, 2, "System clock status")]),  # clock select
            Register("AHB1ENR", 0x30, 32, "AHB1 clock enable", [Field("GPIOAEN", 0, 1), Field("GPIOBEN", 1, 1), Field("GPIOCEN", 2, 1)]),  # GPIO clocks
            Register("APB1ENR", 0x40, 32, "APB1 clock enable", [Field("TIM2EN", 0, 1), Field("TIM3EN", 1, 1), Field("TIM4EN", 2, 1), Field("USART2EN", 17, 1), Field("I2C1EN", 21, 1)]),  # APB1 clocks
            Register("APB2ENR", 0x44, 32, "APB2 clock enable", [Field("USART1EN", 4, 1), Field("ADC1EN", 8, 1)]),  # APB2 clocks
        ]),  # end RCC
        Peripheral("USART2", 0x40004400, "USART (ST-LINK virtual COM port on Nucleo boards)", [  # serial
            Register("SR", 0x00, 32, "Status", [Field("RXNE", 5, 1), Field("TC", 6, 1), Field("TXE", 7, 1), Field("ORE", 3, 1, "Overrun")]),  # status
            Register("DR", 0x04, 32, "Data", [Field("DR", 0, 9)]),  # data
            Register("BRR", 0x08, 32, "Baud rate", [Field("DIV_Fraction", 0, 4), Field("DIV_Mantissa", 4, 12)]),  # baud
            Register("CR1", 0x0C, 32, "Control 1", [Field("RE", 2, 1), Field("TE", 3, 1), Field("UE", 13, 1)]),  # enable bits
        ]),  # end USART2
        Peripheral("ADC1", 0x40012000, "Analog-to-digital converter", [  # ADC
            Register("SR", 0x00, 32, "Status", [Field("EOC", 1, 1)]),  # status
            Register("CR2", 0x08, 32, "Control 2", [Field("ADON", 0, 1), Field("CONT", 1, 1)]),  # control
            Register("DR", 0x4C, 32, "Regular data", [Field("DATA", 0, 16)]),  # result
        ]),  # end ADC1
    ]  # end list


def decode(reg: Register, value: int) -> list[tuple[str, int, str]]:  # (field, value, description) rows for the view
    return [(f.name, f.extract(value), f.description) for f in reg.fields]  # every field


def peripherals_for(mcu: str, firmware_folder: Path | None = None) -> tuple[list[Peripheral], str]:  # SVD from the project if present, else built-in subset
    if firmware_folder is not None:  # look in the firmware folder first
        files = sorted(Path(firmware_folder).glob("*.svd"))  # user-provided SVD files
        if files:  # found one
            return parse_svd(files[0]), f"SVD file {files[0].name}"  # full description
    if mcu.upper().startswith(("STM32F4",)):  # built-in subset
        return builtin_stm32f4(), "built-in STM32F4 subset (GPIO A-C, TIM2-4, RCC, USART2, ADC1); add the vendor .svd file to firmware/ for every register"  # honest source
    return [], f"No register description for {mcu}; add its .svd file to the firmware folder"  # nothing
