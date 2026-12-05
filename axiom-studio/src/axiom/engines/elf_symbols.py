"""Read global variables (name, address, size) from a firmware ELF file without any toolchain, for the live watch."""  # module purpose

from __future__ import annotations  # allow modern type hints

import struct  # binary fields
from dataclasses import dataclass  # simple record
from pathlib import Path  # file paths


@dataclass(frozen=True)  # plain, hashable record
class Symbol:  # one global or static variable in RAM
    name: str  # C name
    address: int  # where it lives
    size: int  # bytes


def read_symbols(elf: Path) -> list[Symbol]:  # data objects (STT_OBJECT) from the ELF symbol table
    data = Path(elf).read_bytes()  # whole file (firmware ELFs are small)
    if data[:4] != b"\x7fELF":  # not an ELF file
        raise ValueError(f"{elf} is not an ELF file")  # refuse
    if data[4] != 1:  # 1 = 32-bit; every Cortex-M ELF is 32-bit
        raise ValueError("Only 32-bit ELF files (Cortex-M) are supported")  # refuse
    end = "<" if data[5] == 1 else ">"  # byte order
    shoff = struct.unpack_from(end + "I", data, 0x20)[0]  # section header table offset
    shentsize, shnum = struct.unpack_from(end + "HH", data, 0x2E)  # entry size and count
    sections = [struct.unpack_from(end + "IIIIIIIIII", data, shoff + i * shentsize) for i in range(shnum)]  # every section header
    out: list[Symbol] = []  # result
    for sh in sections:  # look for symbol tables
        sh_type, sh_offset, sh_size, sh_link, sh_entsize = sh[1], sh[4], sh[5], sh[6], sh[9]  # fields we need
        if sh_type != 2 or not sh_entsize:  # 2 = SHT_SYMTAB
            continue  # not a symbol table
        strtab = sections[sh_link]  # linked string table
        str_off = strtab[4]  # its offset
        for i in range(sh_size // sh_entsize):  # each symbol
            name_off, value, size, info, _other, shndx = struct.unpack_from(end + "IIIBBH", data, sh_offset + i * sh_entsize)  # Elf32_Sym
            if info & 0xF != 1 or size == 0 or shndx == 0:  # keep defined objects (STT_OBJECT) with a size
                continue  # functions, sections, files and undefined symbols are skipped
            stop = data.index(b"\x00", str_off + name_off)  # end of the name
            name = data[str_off + name_off:stop].decode(errors="replace")  # the name
            out.append(Symbol(name, value, size))  # keep it
    return sorted(set(out), key=lambda s: s.name)  # unique, by name


def ram_symbols(symbols: list[Symbol], ram_start: int = 0x20000000, ram_end: int = 0x20100000) -> list[Symbol]:  # only variables in SRAM (live-watchable)
    return [s for s in symbols if ram_start <= s.address < ram_end]  # filter
