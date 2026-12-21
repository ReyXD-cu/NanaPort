#!/usr/bin/env python3
"""Analiza overlays Metrowerks CodeWarrior para PS2 ("MWo3", OVL/*.BIN).

Formato verificado contra los 7 overlays de Nana (2026-12-19):
    +00  char[4]  "MWo3"
    +04  u32      número de overlay (1-based, orden de enlace)
    +08  u32      dirección de carga (0x00B7F800 en todos los de Nana)
    +0C  u32      tamaño de .text
    +10  u32      tamaño de .data
    +14  u32      tamaño de .bss
    +18  u32      inicio de .bss (= load + 0x40 + text + data)
    +1C  u32      inicio de .bss repetido
    +20  char[32] nombre original del archivo
El archivo completo (cabecera incluida) se carga en load; text empieza en
load + 0x40. Se cumple file_size == 0x40 + text_size + data_size.

Ejemplos:
    python tools/parse_mwo3.py extracted/OVL/*.BIN
    python tools/parse_mwo3.py extracted/OVL/*.BIN --host extracted/SLPM_659.14
    python tools/parse_mwo3.py extracted/OVL/*.BIN --json out/mwo3.json
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

HEADER_SIZE = 0x40
MAGIC = b"MWo3"
PT_LOAD = 1


class Mwo3Error(Exception):
    """Cabecera MWo3 inválida."""


@dataclass
class OverlayInfo:
    path: str
    file_size: int
    number: int
    load: int
    text_size: int
    data_size: int
    bss_size: int
    bss_start: int
    bss_start_repeated: int
    name: str
    memsz: int
    consistent: bool
    errors: list[str]

    @property
    def text_va(self) -> int:
        return self.load + HEADER_SIZE

    @property
    def data_va(self) -> int:
        return self.load + HEADER_SIZE + self.text_size


def parse_overlay(path: Path) -> OverlayInfo:
    data = path.read_bytes()
    if len(data) < HEADER_SIZE:
        raise Mwo3Error("archivo más pequeño que la cabecera de 0x40 bytes")
    if data[:4] != MAGIC:
        raise Mwo3Error("magic distinto de 'MWo3'")
    number, load, text_size, data_size, bss_size, bss_start, bss_start2 = struct.unpack_from(
        "<7I", data, 4)
    name = data[0x20:0x40].split(b"\x00", 1)[0].decode("latin-1", errors="replace")
    memsz = HEADER_SIZE + text_size + data_size + bss_size
    errors: list[str] = []
    if HEADER_SIZE + text_size + data_size != len(data):
        errors.append(f"tamaño de archivo {len(data)} != 0x40+text+data "
                      f"({HEADER_SIZE + text_size + data_size})")
    expected_bss = load + HEADER_SIZE + text_size + data_size
    if bss_start != expected_bss:
        errors.append(f"bss_start 0x{bss_start:08X} != esperado 0x{expected_bss:08X}")
    if bss_start != bss_start2:
        errors.append(f"bss_start repetido no coincide: 0x{bss_start:08X} vs 0x{bss_start2:08X}")
    if number == 0:
        errors.append("número de overlay 0 (se espera 1-based)")
    return OverlayInfo(
        path=str(path), file_size=len(data), number=number, load=load,
        text_size=text_size, data_size=data_size, bss_size=bss_size,
        bss_start=bss_start, bss_start_repeated=bss_start2, name=name,
        memsz=memsz, consistent=not errors, errors=errors,
    )


def host_reserved_regions(elf_path: Path) -> list[tuple[int, int]]:
    """Segmentos PT_LOAD sin datos (filesz=0) del ELF anfitrión: (vaddr, memsz)."""
    data = elf_path.read_bytes()
    if len(data) < 52 or data[:4] != b"\x7fELF" or data[4] != 1:
        raise Mwo3Error("el --host no es un ELF32 válido")
    endian = "<" if data[5] == 1 else ">"
    e_phoff = struct.unpack_from(endian + "I", data, 28)[0]
    e_phentsize, e_phnum = struct.unpack_from(endian + "HH", data, 42)
    regions: list[tuple[int, int]] = []
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + 32 > len(data):
            break
        p_type, _p_offset, p_vaddr, _p_paddr, p_filesz, p_memsz, _flags, _align = struct.unpack_from(
            endian + "8I", data, off)
        if p_type == PT_LOAD and p_filesz == 0 and p_memsz:
            regions.append((p_vaddr, p_memsz))
    return regions


def print_table(overlays: list[OverlayInfo], regions: list[tuple[int, int]] | None) -> None:
    print(f"{'Archivo':<24} {'#':>2} {'load':>10} {'text':>9} {'data':>9} "
          f"{'bss':>9} {'memsz':>9}  {'nombre':<16} {'ok':>3}  slot")
    for ov in overlays:
        slot = ""
        if regions is not None:
            matches = [f"#{i + 1} (0x{vaddr:08X}+0x{msz:X})" for i, (vaddr, msz) in enumerate(regions)
                       if vaddr == ov.load and msz == ov.memsz]
            slot = matches[0] if matches else "sin coincidencia"
        ok = "OK" if ov.consistent else "ERR"
        print(f"{Path(ov.path).name:<24} {ov.number:>2} 0x{ov.load:08X} "
              f"0x{ov.text_size:06X} 0x{ov.data_size:06X} 0x{ov.bss_size:06X} "
              f"0x{ov.memsz:07X}  {ov.name:<16} {ok:>3}  {slot}")
        for err in ov.errors:
            print(f"    ! {err}")
    print()
    print(f"{len(overlays)} overlay(s); {sum(o.consistent for o in overlays)} consistente(s).")
    if overlays:
        loads = {o.load for o in overlays}
        if len(loads) == 1:
            print(f"Dirección de carga común: 0x{next(iter(loads)):08X}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("files", nargs="+", help="archivos OVL/*.BIN")
    ap.add_argument("--host", metavar="ELF", help="ELF principal para cruzar los segmentos PT_LOAD reservados")
    ap.add_argument("--json", metavar="ARCHIVO", help="escribe el resultado en JSON")
    ap.add_argument("--check", action="store_true", help="devuelve código 1 si algún overlay es inconsistente")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        overlays = [parse_overlay(Path(p)) for p in args.files]
        regions = host_reserved_regions(Path(args.host)) if args.host else None
    except (OSError, Mwo3Error) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print_table(overlays, regions)
    if regions is not None:
        print(f"Segmentos PT_LOAD reservados en el host: {len(regions)}")
        used = {ov.memsz for ov in overlays}
        unmatched = [(i + 1, va, msz) for i, (va, msz) in enumerate(regions) if msz not in used]
        for idx, va, msz in unmatched:
            print(f"  sin overlay en OVL/: slot #{idx} vaddr=0x{va:08X} memsz=0x{msz:X}")
    if args.json:
        out = Path(args.json)
        out.parent.mkdir(parents=True, exist_ok=True)
        payload = {
            "overlays": [asdict(o) for o in overlays],
            "host_reserved": ([{"vaddr": va, "memsz": msz} for va, msz in regions]
                              if regions is not None else None),
        }
        out.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"JSON escrito en {out}")
    if args.check and not all(o.consistent for o in overlays):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
