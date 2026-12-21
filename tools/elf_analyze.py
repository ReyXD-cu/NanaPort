#!/usr/bin/env python3
"""Análisis básico de ejecutables ELF de PS2 (EE ELF32, MIPS R5900).

No modifica el binario. Extrae cabecera, segmentos de programa, secciones,
``.comment``, ``.reginfo`` ($gp), símbolos si existen y un resumen de strings.
Pensado para el ELF principal ``SLPM_659.14`` (Metrowerks CodeWarrior,
efectivamente stripped), pero funciona con cualquier ELF32.

Ejemplos:
    python tools/elf_analyze.py extracted/SLPM_659.14
    python tools/elf_analyze.py extracted/SLPM_659.14 --json out/elf.json
    python tools/elf_analyze.py extracted/SLPM_659.14 --strings-out out/strings.txt
    python tools/elf_analyze.py extracted/SLPM_659.14 --interesting
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import struct
from dataclasses import asdict, dataclass, field
from pathlib import Path

ET_EXEC = 2
PT_LOAD = 1
SHT_PROGBITS = 1
SHT_SYMTAB = 2
SHT_STRTAB = 3
SHT_NOBITS = 8

INTERESTING_RE = re.compile(
    rb"[A-Za-z0-9_./\\:-]{4,}\.(?:nkp|nkt|nkf|rws|pss|irx|bin|cnf|cg)\b|"
    rb"(?:sce|Sce|PsII|libcdvd|libpad|libsnd|mcman|MCSERV|RWAV|RWAB|A-\d\d-\d\d)[A-Za-z0-9_./\\-]*",
    re.IGNORECASE,
)


class ElfError(Exception):
    """Error de formato ELF."""


@dataclass
class Phdr:
    index: int
    p_type: int
    offset: int
    vaddr: int
    paddr: int
    filesz: int
    memsz: int
    flags: int
    align: int


@dataclass
class Shdr:
    index: int
    name: str
    sh_type: int
    flags: int
    addr: int
    offset: int
    size: int
    link: int
    info: int
    addralign: int
    entsize: int


@dataclass
class ElfSummary:
    path: str
    file_size: int
    sha256: str
    elf_class: int
    little_endian: bool
    e_type: int
    e_machine: int
    e_flags: int
    entry: int
    program_headers: list[Phdr] = field(default_factory=list)
    sections: list[Shdr] = field(default_factory=list)
    comments: list[str] = field(default_factory=list)
    gp_value: int | None = None
    symbols: int = 0
    symbol_names: list[str] = field(default_factory=list)
    strings_count: int = 0
    interesting_strings: list[str] = field(default_factory=list)
    jal_count: int = 0
    jr_ra_count: int = 0
    frame_setup_count: int = 0


def _read_cstr(blob: bytes, offset: int) -> str:
    if not (0 <= offset < len(blob)):
        return ""
    end = blob.find(b"\x00", offset)
    if end < 0:
        end = len(blob)
    return blob[offset:end].decode("latin-1", errors="replace")


def parse_elf(path: Path) -> ElfSummary:
    data = path.read_bytes()
    if len(data) < 52 or data[:4] != b"\x7fELF":
        raise ElfError("no es un ELF")
    elf_class, data_enc = data[4], data[5]
    if elf_class != 1:
        raise ElfError("solo se admite ELF32")
    if data_enc not in (1, 2):
        raise ElfError("endianness ELF inválida")
    endian = "<" if data_enc == 1 else ">"
    (e_type, e_machine, _e_version, e_entry, e_phoff, e_shoff, e_flags,
     e_ehsize, e_phentsize, e_phnum, e_shentsize, e_shnum, e_shstrndx) = struct.unpack_from(
        endian + "HHIIIIIHHHHHH", data, 16)

    summary = ElfSummary(
        path=str(path), file_size=len(data), sha256=hashlib.sha256(data).hexdigest(),
        elf_class=elf_class, little_endian=data_enc == 1, e_type=e_type,
        e_machine=e_machine, e_flags=e_flags, entry=e_entry,
    )

    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + 32 > len(data):
            raise ElfError("program header fuera de rango")
        p_type, p_offset, p_vaddr, p_paddr, p_filesz, p_memsz, p_flags, p_align = struct.unpack_from(
            endian + "8I", data, off)
        summary.program_headers.append(Phdr(i, p_type, p_offset, p_vaddr, p_paddr,
                                            p_filesz, p_memsz, p_flags, p_align))

    raw_sections: list[tuple[int, int, int, int, int, int, int, int, int, int]] = []
    for i in range(e_shnum):
        off = e_shoff + i * e_shentsize
        if off + 40 > len(data):
            raise ElfError("section header fuera de rango")
        fields = struct.unpack_from(endian + "10I", data, off)
        raw_sections.append(fields)

    shstr = b""
    if 0 <= e_shstrndx < len(raw_sections):
        _, _, _, _, sh_off, sh_size = raw_sections[e_shstrndx][:6]
        shstr = data[sh_off:sh_off + sh_size]

    for i, (sh_name, sh_type, sh_flags, sh_addr, sh_offset, sh_size, sh_link, sh_info,
            sh_addralign, sh_entsize) in enumerate(raw_sections):
        name = _read_cstr(shstr, sh_name)
        sh = Shdr(i, name, sh_type, sh_flags, sh_addr, sh_offset, sh_size,
                  sh_link, sh_info, sh_addralign, sh_entsize)
        summary.sections.append(sh)
        if sh_type != SHT_NOBITS and sh_size:
            blob = data[sh_offset:sh_offset + sh_size]
            if name == ".comment":
                summary.comments = [c.decode("latin-1", errors="replace")
                                    for c in blob.split(b"\x00") if c.strip()]
            if name == ".reginfo" and sh_size >= 24:
                gp = struct.unpack_from(endian + "I", blob, 20)[0]
                summary.gp_value = gp
        if sh_type == SHT_SYMTAB and sh_size:
            entsize = sh_entsize or 16
            summary.symbols = sh_size // entsize
            if 0 <= sh_link < len(raw_sections):
                str_off = raw_sections[sh_link][4]
                str_size = raw_sections[sh_link][5]
                strtab = data[str_off:str_off + str_size]
                for j in range(summary.symbols):
                    soff = sh_offset + j * entsize
                    if soff + 16 > len(data):
                        break
                    st_name = struct.unpack_from(endian + "I", data, soff)[0]
                    sym_name = _read_cstr(strtab, st_name)
                    if sym_name:
                        summary.symbol_names.append(sym_name)

    # Strings imprimibles y estadísticas de código en segmentos PT_LOAD con datos.
    for ph in summary.program_headers:
        if ph.p_type != PT_LOAD or ph.filesz == 0:
            continue
        blob = data[ph.offset:ph.offset + ph.filesz]
        summary.strings_count += len(re.findall(rb"[\x20-\x7e]{4,}", blob))
        for match in INTERESTING_RE.finditer(blob):
            text = match.group(0).decode("latin-1", errors="replace")
            if text not in summary.interesting_strings:
                summary.interesting_strings.append(text)
        if ph.flags & 0x1:  # PF_X
            for (word,) in struct.iter_unpack("<I", blob[:len(blob) - len(blob) % 4]):
                if word == 0x03E00008:
                    summary.jr_ra_count += 1
                if word >> 26 == 3:
                    # jal: opcode 3 y no instrucción de la región de datos
                    summary.jal_count += 1
                if word >> 16 == 0x27BD and word & 0x8000:
                    summary.frame_setup_count += 1
    return summary


def cmd_text(summary: ElfSummary) -> None:
    print(f"Archivo      : {summary.path}")
    print(f"Tamaño       : {summary.file_size:,} bytes")
    print(f"SHA-256      : {summary.sha256}")
    print(f"Clase/Endian : ELF{summary.elf_class * 32} - {'little' if summary.little_endian else 'big'} endian")
    print(f"Tipo/Máquina : e_type={summary.e_type} e_machine={summary.e_machine} "
          f"e_flags=0x{summary.e_flags:08X}")
    print(f"Entry point  : 0x{summary.entry:08X}")
    if summary.gp_value is not None:
        print(f"$gp (.reginfo): 0x{summary.gp_value:08X}")
    if summary.comments:
        print(f"Compiler     : {' | '.join(summary.comments)}")
    print()
    print("Segmentos de programa:")
    for ph in summary.program_headers:
        kind = {1: "LOAD", 2: "DYNAMIC", 3: "INTERP", 4: "NOTE", 0x70000000: "PS2"}.get(
            ph.p_type, f"0x{ph.p_type:X}")
        print(f"  [{ph.index:2d}] {kind:<7} off=0x{ph.offset:08X} vaddr=0x{ph.vaddr:08X} "
              f"filesz=0x{ph.filesz:07X} memsz=0x{ph.memsz:07X} "
              f"flags=0x{ph.flags:X} align=0x{ph.align:X}")
    print()
    print("Secciones:")
    for sh in summary.sections:
        kind = {1: "PROGBITS", 2: "SYMTAB", 3: "STRTAB", 8: "NOBITS"}.get(sh.sh_type, f"0x{sh.sh_type:X}")
        print(f"  [{sh.index:2d}] {sh.name:<14} {kind:<8} addr=0x{sh.addr:08X} "
              f"off=0x{sh.offset:08X} size=0x{sh.size:08X} flags=0x{sh.flags:X}")
    print()
    print(f"Símbolos (.symtab): {summary.symbols}")
    for name in summary.symbol_names[:40]:
        print(f"  {name}")
    if len(summary.symbol_names) > 40:
        print(f"  ... ({len(summary.symbol_names) - 40} más)")
    print(f"Strings imprimibles: {summary.strings_count}")
    print(f"Strings de interés  : {len(summary.interesting_strings)}")
    for text in summary.interesting_strings[:60]:
        print(f"  {text}")
    if len(summary.interesting_strings) > 60:
        print(f"  ... ({len(summary.interesting_strings) - 60} más; use --strings-out o --json)")
    print()
    print("Rastros de código (estimación en segmentos ejecutables):")
    print(f"  jal            : {summary.jal_count}")
    print(f"  jr $ra         : {summary.jr_ra_count}")
    print(f"  addiu sp,sp,-N : {summary.frame_setup_count}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("elf", help="ruta del ELF a analizar")
    ap.add_argument("--json", metavar="ARCHIVO", help="guarda el resumen completo en JSON")
    ap.add_argument("--strings-out", metavar="ARCHIVO",
                    help="guarda los strings de interés detectados (uno por línea)")
    ap.add_argument("--interesting", action="store_true",
                    help="imprime todos los strings de interés y sale")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        summary = parse_elf(Path(args.elf))
    except (OSError, ElfError) as exc:
        print(f"error: {exc}")
        return 2
    if args.interesting:
        for text in summary.interesting_strings:
            print(text)
        return 0
    cmd_text(summary)
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(json.dumps(asdict(summary), ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"\nJSON escrito en {out}")
    if args.strings_out:
        out = Path(args.strings_out)
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text("\n".join(summary.interesting_strings) + "\n", encoding="utf-8")
        print(f"Strings escritos en {out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
