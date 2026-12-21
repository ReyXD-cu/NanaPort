#!/usr/bin/env python3
"""Inspecciona y extrae paquetes NKP de Nana (PS2).

Formato verificado contra los paquetes de Nana (2026-12-19):
    +00  char[4]  "NKP\\x1A"
    +04  u32      tamaño total del paquete (offsets relativos al inicio)
    +08  u32      flags (0 observado)
    +0C  u32      número de entradas
    +10  Entrada[count]   { u32 name_offset, u32 data_offset }
El índice va seguido de un pool de nombres NUL-terminados (name_offset es
un offset absoluto dentro del paquete, no un id); los blobs de datos
empiezan en el primer data_offset, normalmente alineado a 0x800. El span de
una entrada es data_offset(siguiente) - data_offset(actual); el de la última
es size - data_offset. El padding entre blobs queda incluido en el span.

Los blobs pueden ser a su vez contenedores:
    NKP\\x1A  archivo NKP anidado (se recorre recursivamente)
    NKT\\x1A  contenedor NKT: +04 tamaño total; tabla de 5 pares (offset, size)
             en +10..+38; primera sección en 0x40; última termina en el total
    NF2\\x1A  contenedor NKF (.nkf): misma tabla de 5 pares en +10..+38;
             +04..+0F a cero; la última sección termina en el tamaño del blob
    VAGp     audio VAG PS2: +0C u32 BE tamaño de datos; total = 0x30 + datos
    .cg      guion de texto CP932 (ver parse_cg.py); padding NUL al final

Una FAT embebida en el ELF (p. ej. la de STORY/ALLSC.NKP en SLPM_659.14)
solo contiene cabecera, índice y pool de nombres: sus offsets apuntan al
contenedor externo. Con --elf se lista; con --data ARCHIVO se cruza contra el
contenedor real y se puede recorrer/extraer por completo.

Ejemplos:
    python tools/parse_nkp.py extracted/SELECT2.NKP
    python tools/parse_nkp.py extracted/SHIFTBG.NKP --info
    python tools/parse_nkp.py extracted/EPI_TXT.NKP --extract out/epi_txt
    python tools/parse_nkp.py extracted/SLPM_659.14 0x39B380 --elf --max 20
    python tools/parse_nkp.py extracted/SLPM_659.14 0x39B380 --elf --data ALLSC.NKP --check
"""
from __future__ import annotations

import argparse
import json
import mmap
import struct
import sys
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterator

NKP_MAGIC = b"NKP\x1a"
NKT_MAGIC = b"NKT\x1a"
NF2_MAGIC = b"NF2\x1a"
VAG_MAGIC = b"VAGp"
HEADER_SIZE = 0x10
ENTRY_SIZE = 8
SECTION_TABLE_OFFSET = 0x10
SECTION_PAIRS = 5
SECTION_HEADER_SIZE = 0x40
VAG_HEADER_SIZE = 0x30
PT_LOAD = 1

MAGIC_KIND = {
    NKP_MAGIC: "nkp",
    NKT_MAGIC: "nkt",
    NF2_MAGIC: "nkf",
    VAG_MAGIC: "vag",
}
EXT_KIND = {
    ".nkp": "nkp",
    ".nkf": "nkf",
    ".nkt": "nkt",
    ".vag": "vag",
    ".cg": "cg",
    ".bat": "text",
}
EXPECTED_MAGIC = {
    "nkp": NKP_MAGIC,
    "nkt": NKT_MAGIC,
    "nkf": NF2_MAGIC,
    "vag": VAG_MAGIC,
}
WINDOWS_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


class NkpError(ValueError):
    """Paquete NKP estructuralmente inválido o no disponible."""


@dataclass
class NkpEntry:
    index: int
    name: str
    kind: str
    name_offset: int
    data_offset: int
    abs_offset: int
    span: int
    path: str
    depth: int
    declared_size: int | None = None
    problems: list[str] = field(default_factory=list)
    children: list["NkpEntry"] | None = None


@dataclass
class NkpArchive:
    path: str
    offset: int
    size: int
    flags: int
    count: int
    available: int
    fat: bool
    entries: list[NkpEntry] = field(default_factory=list)
    errors: list[str] = field(default_factory=list)
    buffer: Any = field(default=None, repr=False, compare=False)
    _buffer_offset: int = field(default=0, repr=False, compare=False)

    @property
    def buffer_offset(self) -> int:
        return self._buffer_offset


def _u32_le(data: Any, offset: int) -> int:
    return struct.unpack_from("<I", data, offset)[0]


def _u16_le(data: Any, offset: int) -> int:
    return struct.unpack_from("<H", data, offset)[0]


def _dir_component(name: str) -> str:
    stem = Path(name).stem if Path(name).suffix else name
    return stem or name


def _kind_from_name(name: str) -> str:
    return EXT_KIND.get(Path(name).suffix.lower(), "blob")


def _validate_section_table(header: bytes, total: int, kind: str) -> list[str]:
    problems: list[str] = []
    if len(header) < SECTION_HEADER_SIZE:
        return [f"{kind}: cabecera truncada ({len(header)} < 0x40 bytes)"]
    pairs = [
        struct.unpack_from("<II", header, SECTION_TABLE_OFFSET + i * 8)
        for i in range(SECTION_PAIRS)
    ]
    if pairs[0][0] != SECTION_HEADER_SIZE:
        problems.append(
            f"{kind}: primera sección en 0x{pairs[0][0]:X}, se esperaba 0x40")
    prev_end = SECTION_HEADER_SIZE
    for idx, (sec_off, sec_size) in enumerate(pairs):
        if sec_off < SECTION_HEADER_SIZE:
            problems.append(
                f"{kind}: sección {idx} con offset 0x{sec_off:X} dentro de la cabecera")
        if idx and sec_off < prev_end:
            problems.append(
                f"{kind}: sección {idx} en 0x{sec_off:X} solapa la anterior "
                f"(fin 0x{prev_end:X})")
        if sec_off + sec_size > total:
            problems.append(
                f"{kind}: sección {idx} termina en 0x{sec_off + sec_size:X} "
                f"más allá del total 0x{total:X}")
        prev_end = sec_off + sec_size
    last_end = pairs[-1][0] + pairs[-1][1]
    if last_end != total:
        problems.append(
            f"{kind}: última sección termina en 0x{last_end:X}, se esperaba 0x{total:X}")
    return problems


def _validate_leaf(kind: str, header: bytes, span: int) -> tuple[int | None, list[str]]:
    """Valida la cabecera de un blob hoja autodescriptivo y devuelve su tamaño."""
    if kind == "nkt":
        if len(header) < 8:
            return None, ["nkt: cabecera truncada"]
        declared = _u32_le(header, 4)
        problems = _validate_section_table(header, declared, "nkt")
        if declared != span:
            problems.append(
                f"nkt: tamaño declarado 0x{declared:X} != span 0x{span:X}")
        return declared, problems
    if kind == "nkf":
        if len(header) < SECTION_HEADER_SIZE:
            return None, ["nkf: cabecera truncada (< 0x40 bytes)"]
        problems = _validate_section_table(header, span, "nkf")
        last_off, last_size = struct.unpack_from(
            "<II", header, SECTION_TABLE_OFFSET + (SECTION_PAIRS - 1) * 8)
        return last_off + last_size, problems
    if kind == "vag":
        if len(header) < VAG_HEADER_SIZE:
            return None, ["vag: cabecera truncada (< 0x30 bytes)"]
        data_size = struct.unpack_from(">I", header, 0x0C)[0]
        declared = VAG_HEADER_SIZE + data_size
        problems = []
        if declared != span:
            problems.append(
                f"vag: tamaño declarado 0x{declared:X} != span 0x{span:X}")
        return declared, problems
    return None, []


def _read_cstr(pool: bytes, pool_start_rel: int, name_offset: int, pool_end_rel: int) -> str:
    rel = name_offset - pool_start_rel
    if rel < 0 or rel >= len(pool):
        raise NkpError(
            f"name_offset 0x{name_offset:X} fuera del pool de nombres "
            f"[0x{pool_start_rel:X}, 0x{pool_end_rel:X})")
    end = pool.find(b"\x00", rel)
    if end < 0:
        raise NkpError(f"nombre sin terminador NUL en offset 0x{name_offset:X}")
    return pool[rel:end].decode("latin-1")


def parse_archive(
    buffer: Any,
    offset: int = 0,
    *,
    span: int | None = None,
    fat: bool = False,
    root: bool = True,
    max_depth: int = 8,
    depth: int = 0,
    path: str = "",
    path_prefix: str = "",
) -> NkpArchive:
    """Parsea un paquete NKP en ``buffer`` a partir de ``offset``.

    ``span`` son los bytes disponibles para este archivo (para anidados, el
    span de la entrada padre). ``fat=True`` indica una FAT embebida en ELF:
    solo hay cabecera/índice/nombres y los offsets apuntan a un contenedor
    externo. ``root`` exige que el tamaño declarado coincida con ``span``.
    """
    if offset < 0 or offset > len(buffer):
        raise NkpError(f"offset 0x{offset:X} fuera del archivo")
    available_total = len(buffer) - offset
    if span is None:
        span = available_total
    if span < HEADER_SIZE or available_total < HEADER_SIZE:
        raise NkpError("archivo demasiado pequeño para la cabecera NKP (0x10 bytes)")
    magic, size, flags, count = struct.unpack_from("<4s3I", buffer, offset)
    if magic != NKP_MAGIC:
        raise NkpError(f"magic 0x{magic.hex()} distinto de 'NKP\\x1A' en 0x{offset:X}")
    index_rel_end = HEADER_SIZE + count * ENTRY_SIZE
    if index_rel_end > size:
        raise NkpError(
            f"índice truncado: {count} entradas ({index_rel_end} bytes) > tamaño 0x{size:X}")
    if offset + index_rel_end > len(buffer):
        raise NkpError(
            f"índice fuera del búfer: fin 0x{offset + index_rel_end:X} > "
            f"0x{len(buffer):X}")

    archive = NkpArchive(
        path=path, offset=offset, size=size, flags=flags, count=count,
        available=span, fat=fat, buffer=buffer, _buffer_offset=offset,
    )
    if not fat:
        if root and size != span:
            archive.errors.append(
                f"tamaño declarado 0x{size:X} != tamaño disponible 0x{span:X}")
        elif not root and size > span:
            archive.errors.append(
                f"tamaño declarado 0x{size:X} > span de la entrada 0x{span:X}")

    raw_pairs = [
        struct.unpack_from("<II", buffer, offset + HEADER_SIZE + i * ENTRY_SIZE)
        for i in range(count)
    ]
    name_pool_start = index_rel_end
    first_data = min((d for _, d in raw_pairs), default=size)
    if count and first_data < name_pool_start:
        raise NkpError(
            f"primer data_offset 0x{first_data:X} < fin del índice 0x{name_pool_start:X}")
    name_pool_end = first_data
    pool_abs_end = min(offset + name_pool_end, len(buffer))
    if offset + name_pool_start > len(buffer):
        raise NkpError("pool de nombres fuera del búfer")
    pool = bytes(buffer[offset + name_pool_start:pool_abs_end])

    entries: list[NkpEntry] = []
    for i, (name_offset, data_offset) in enumerate(raw_pairs):
        next_offset = raw_pairs[i + 1][1] if i + 1 < count else size
        if data_offset < name_pool_start or data_offset > size:
            raise NkpError(
                f"entrada {i}: data_offset 0x{data_offset:X} fuera de rango "
                f"[0x{name_pool_start:X}, 0x{size:X}]")
        if i and data_offset < raw_pairs[i - 1][1]:
            raise NkpError(
                f"entrada {i}: data_offset 0x{data_offset:X} no es monótono "
                f"(anterior 0x{raw_pairs[i - 1][1]:X})")
        if next_offset < data_offset:
            raise NkpError(
                f"entrada {i}: span negativo (0x{next_offset:X} - 0x{data_offset:X})")
        name = _read_cstr(pool, name_pool_start, name_offset, name_pool_end)
        entry_span = next_offset - data_offset
        entry_path = f"{path_prefix}/{name}" if path_prefix else name
        abs_offset = data_offset if fat else offset + data_offset
        available_blob = max(0, min(entry_span, len(buffer) - abs_offset))
        kind = _kind_from_name(name)
        entry = NkpEntry(
            index=i, name=name, kind=kind, name_offset=name_offset,
            data_offset=data_offset, abs_offset=abs_offset, span=entry_span,
            path=entry_path, depth=depth,
        )
        entries.append(entry)

        if fat:
            continue
        if available_blob < min(entry_span, 4) and entry_span:
            archive.errors.append(
                f"{entry_path}: datos fuera del búfer (offset 0x{abs_offset:X}, "
                f"span 0x{entry_span:X})")
            continue
        head = bytes(buffer[abs_offset:abs_offset + min(entry_span, SECTION_HEADER_SIZE)])
        magic_kind = None
        if len(head) >= 4:
            magic_kind = MAGIC_KIND.get(head[:4])
        expected_magic = EXPECTED_MAGIC.get(_kind_from_name(name))
        if magic_kind is not None:
            entry.kind = magic_kind
        elif entry.kind in EXPECTED_MAGIC:
            entry.kind = "blob"
            entry.problems.append(
                f"magic ausente o inesperado (se esperaba {expected_magic!r}, "
                f"visto 0x{head[:4].hex()})")
        elif entry.kind == "cg":
            pass  # texto CP932 sin cabecera binaria

        if entry.kind == "nkp":
            if available_blob < entry_span:
                entry.problems.append(
                    f"archivo NKP anidado truncado en el búfer "
                    f"(faltan {entry_span - available_blob} bytes)")
            elif depth >= max_depth:
                # Se deja como archivo opaco; no es un error, solo límite de recorrido.
                pass
            else:
                try:
                    child = parse_archive(
                        buffer, abs_offset, span=entry_span, fat=False, root=False,
                        max_depth=max_depth, depth=depth + 1,
                        path=entry_path, path_prefix=entry_path,
                    )
                    entry.children = child.entries
                    for err in child.errors:
                        entry.problems.append(f"archivo anidado: {err}")
                except NkpError as exc:
                    entry.problems.append(f"NKP anidado inválido: {exc}")
        elif entry.kind in {"nkt", "nkf", "vag"}:
            declared, problems = _validate_leaf(entry.kind, head[:entry_span], entry.span)
            entry.declared_size = declared
            entry.problems.extend(problems)
    archive.entries = entries
    return archive


def iter_entries(entries: list[NkpEntry]) -> Iterator[NkpEntry]:
    for entry in entries:
        yield entry
        if entry.children:
            yield from iter_entries(entry.children)


def count_kinds(entries: list[NkpEntry]) -> dict[str, int]:
    counts: dict[str, int] = {}
    for entry in iter_entries(entries):
        counts[entry.kind] = counts.get(entry.kind, 0) + 1
    return dict(sorted(counts.items()))


def collect_problems(archive: NkpArchive) -> list[str]:
    problems = list(archive.errors)
    for entry in iter_entries(archive.entries):
        for prob in entry.problems:
            problems.append(f"{entry.path}: {prob}")
    return problems


def entry_to_dict(entry: NkpEntry) -> dict[str, Any]:
    data: dict[str, Any] = {
        "index": entry.index,
        "name": entry.name,
        "path": entry.path,
        "kind": entry.kind,
        "depth": entry.depth,
        "name_offset": entry.name_offset,
        "data_offset": entry.data_offset,
        "abs_offset": entry.abs_offset,
        "span": entry.span,
        "declared_size": entry.declared_size,
    }
    if entry.problems:
        data["problems"] = entry.problems
    if entry.children is not None:
        data["children"] = [entry_to_dict(child) for child in entry.children]
    return data


def archive_to_dict(archive: NkpArchive) -> dict[str, Any]:
    return {
        "path": archive.path,
        "offset": archive.offset,
        "size": archive.size,
        "flags": archive.flags,
        "count": archive.count,
        "available": archive.available,
        "fat": archive.fat,
        "errors": archive.errors,
        "problems": collect_problems(archive),
        "kinds": count_kinds(archive.entries),
        "entries": [entry_to_dict(entry) for entry in archive.entries],
    }


def _safe_component(name: str) -> str:
    cleaned = name.replace("\\", "/").split("/")[-1]
    cleaned = "".join(
        "_" if (ord(ch) < 32 or ch in '<>:"|?*') else ch for ch in cleaned)
    cleaned = cleaned.rstrip(" .")
    if not cleaned:
        cleaned = "_"
    if cleaned.split(".")[0].upper() in WINDOWS_RESERVED:
        cleaned = "_" + cleaned
    if len(cleaned) > 180:
        suffix = Path(cleaned).suffix[:16]
        cleaned = cleaned[:180 - len(suffix)] + suffix
    return cleaned


def _unique_file_path(path: Path, used_files: set[str]) -> Path:
    counter = 2
    candidate = path
    while (candidate.as_posix().casefold() in used_files) or candidate.is_dir():
        candidate = path.with_name(f"{path.stem}_{counter}{path.suffix}")
        counter += 1
    used_files.add(candidate.as_posix().casefold())
    return candidate


def _unique_dir_path(path: Path, used_files: set[str]) -> Path:
    counter = 2
    candidate = path
    while (candidate.as_posix().casefold() in used_files) or candidate.is_file():
        candidate = path.with_name(f"{path.name}_{counter}")
        counter += 1
    return candidate


def extract_entries(
    archive: NkpArchive,
    out_dir: Path,
    *,
    entries: list[NkpEntry] | None = None,
    keep_archives: bool = False,
) -> dict[str, Any]:
    """Extrae las entradas a ``out_dir`` sin permitir escape de rutas.

    Los NKP anidados se convierten en directorios con su nombre; sus hojas se
    escriben dentro. Las entradas hoja conservan el span exacto (incluido el
    padding). Cada nombre se sanea como un único componente de ruta. Devuelve
    estadísticas y la lista de archivos.
    """
    if archive.fat or archive.buffer is None:
        raise NkpError("no hay blobs de datos en una FAT sin contenedor externo")
    root = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    used_files: set[str] = set()
    written: list[str] = []
    skipped: list[str] = []
    problems: list[str] = []
    total_bytes = 0

    def check_contained(target: Path, logical_path: str) -> Path:
        resolved = target.resolve()
        if resolved != root and root not in resolved.parents:
            raise NkpError(f"ruta de extracción insegura: {logical_path!r}")
        return target

    def write_blob(entry: NkpEntry, directory: Path) -> None:
        nonlocal total_bytes
        start = entry.abs_offset
        end = start + entry.span
        if start < 0 or end > len(archive.buffer):
            problems.append(
                f"{entry.path}: datos fuera del búfer (0x{start:X}..0x{end:X})")
            return
        target = _unique_file_path(
            directory / _safe_component(entry.name), used_files)
        check_contained(target, entry.path)
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(bytes(archive.buffer[start:end]))
        except OSError as exc:
            problems.append(f"{entry.path}: error de escritura: {exc}")
            return
        written.append(target.as_posix())
        total_bytes += entry.span

    def visit(nodes: list[NkpEntry], directory: Path) -> None:
        for entry in nodes:
            if entry.kind == "nkp" and entry.children is not None:
                if keep_archives:
                    write_blob(entry, directory)
                child_dir = _unique_dir_path(
                    directory / _safe_component(entry.name), used_files)
                check_contained(child_dir, entry.path)
                child_dir.mkdir(parents=True, exist_ok=True)
                visit(entry.children, child_dir)
            else:
                write_blob(entry, directory)
            if entry.problems:
                skipped.extend(f"{entry.path}: {p}" for p in entry.problems)

    visit(entries if entries is not None else archive.entries, out_dir)
    return {
        "out_dir": out_dir.as_posix(),
        "files": written,
        "file_count": len(written),
        "bytes": total_bytes,
        "problems": problems,
        "entry_problems": skipped,
    }


def elf_vaddr_to_offset(data: Any, vaddr: int) -> int:
    """Traduce una dirección virtual de un ELF32 little-endian a offset de archivo."""
    if len(data) < 52 or bytes(data[:4]) != b"\x7fELF":
        raise NkpError("la entrada no es un ELF")
    if data[4] != 1 or data[5] != 1:
        raise NkpError("solo se admite ELF32 little-endian")
    e_phoff = _u32_le(data, 28)
    e_phentsize = _u16_le(data, 42)
    e_phnum = _u16_le(data, 44)
    for i in range(e_phnum):
        off = e_phoff + i * e_phentsize
        if off + 32 > len(data):
            raise NkpError("tabla de segmentos ELF truncada")
        p_type, p_offset, p_vaddr, _paddr, p_filesz, _memsz, _flags, _align = (
            struct.unpack_from("<8I", data, off))
        if p_type == PT_LOAD and p_vaddr <= vaddr < p_vaddr + p_filesz:
            return p_offset + (vaddr - p_vaddr)
    raise NkpError(f"dirección virtual 0x{vaddr:X} no mapeada en ningún PT_LOAD")


def _same_layout(fat: NkpArchive, full: NkpArchive) -> list[str]:
    diffs: list[str] = []
    if fat.size != full.size:
        diffs.append(f"tamaño FAT 0x{fat.size:X} != contenedor 0x{full.size:X}")
    if fat.flags != full.flags:
        diffs.append(f"flags FAT {fat.flags} != contenedor {full.flags}")
    if fat.count != full.count:
        diffs.append(f"entradas FAT {fat.count} != contenedor {full.count}")
    if not diffs:
        for f_entry, c_entry in zip(fat.entries, full.entries):
            if (f_entry.name, f_entry.data_offset, f_entry.span) != (
                    c_entry.name, c_entry.data_offset, c_entry.span):
                diffs.append(
                    f"entrada {f_entry.index} difiere: FAT "
                    f"({f_entry.name!r}, 0x{f_entry.data_offset:X}, 0x{f_entry.span:X}) vs "
                    f"contenedor ({c_entry.name!r}, 0x{c_entry.data_offset:X}, 0x{c_entry.span:X})")
                break
    return diffs


@contextmanager
def _open_buffer(path: Path) -> Iterator[Any]:
    with path.open("rb") as fh:
        fh.seek(0, 2)
        size = fh.tell()
        if size == 0:
            yield b""
            return
        fh.seek(0)
        mapping = mmap.mmap(fh.fileno(), 0, access=mmap.ACCESS_READ)
        try:
            yield mapping
        finally:
            mapping.close()


def _print_table(archive: NkpArchive, max_entries: int, list_only: bool) -> None:
    entries = archive.entries[:max_entries] if max_entries > 0 else archive.entries

    def rows(nodes: list[NkpEntry]) -> Iterator[NkpEntry]:
        for entry in nodes:
            yield entry
            if entry.children:
                yield from rows(entry.children)

    if list_only:
        for entry in rows(entries):
            print(entry.path)
        return
    all_rows = list(rows(entries))
    width = max([46] + [len(entry.path) + 2 for entry in all_rows])
    print(f"{'ruta':<{width}} {'tipo':<5} {'off':>10} {'tamaño':>10} {'declarado':>10}")
    for entry in all_rows:
        declared = f"0x{entry.declared_size:X}" if entry.declared_size is not None else "-"
        print(f"{entry.path:<{width}} {entry.kind:<5} 0x{entry.abs_offset:08X} "
              f"0x{entry.span:08X} {declared:>10}")


def _ensure_utf8_stdout() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):
            pass


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", help="archivo NKP o ELF con FAT embebida (--elf)")
    ap.add_argument(
        "offset", nargs="?", default="0",
        help="offset de archivo o dirección virtual con --vaddr (se acepta 0x...)")
    ap.add_argument("--elf", action="store_true",
                    help="entrada es un ELF con una FAT NKP embebida (sin blobs de datos)")
    ap.add_argument("--vaddr", action="store_true",
                    help="interpretar offset como dirección virtual ELF (implica --elf)")
    ap.add_argument("--data", metavar="ARCHIVO",
                    help="contenedor de datos externo para una FAT embebida")
    ap.add_argument("--max", type=int, default=0,
                    help="máximo de entradas de primer nivel a mostrar/extraer (0 = todas)")
    ap.add_argument("--max-depth", type=int, default=8,
                    help="profundidad máxima de NKP anidados (por defecto 8)")
    ap.add_argument("--list", action="store_true", help="imprimir solo rutas lógicas")
    ap.add_argument("--info", action="store_true", help="solo resumen, sin tabla")
    ap.add_argument("--json", metavar="ARCHIVO", help="escribir resultado JSON")
    ap.add_argument("--extract", metavar="DIR", help="extraer hojas a un directorio")
    ap.add_argument("--keep-archives", action="store_true",
                    help="extraer también los NKP anidados como archivos")
    ap.add_argument("--check", action="store_true",
                    help="devolver código 1 si hay inconsistencias")
    return ap


def _decode_offset(text: str) -> int:
    try:
        value = int(text, 0)
    except ValueError as exc:
        raise NkpError(f"offset inválido: {text!r}") from exc
    if value < 0:
        raise NkpError(f"offset negativo: {text!r}")
    return value


def _resolve_elf_offset(data: Any, raw_offset: int, force_vaddr: bool) -> int:
    if not force_vaddr and len(data) >= raw_offset + 4 and \
            bytes(data[raw_offset:raw_offset + 4]) == NKP_MAGIC:
        return raw_offset
    try:
        translated = elf_vaddr_to_offset(data, raw_offset)
    except NkpError as exc:
        if force_vaddr:
            raise
        raise NkpError(
            f"no hay magic NKP en offset 0x{raw_offset:X} ni dirección virtual "
            f"traducible ({exc})") from exc
    if len(data) < translated + 4 or bytes(data[translated:translated + 4]) != NKP_MAGIC:
        raise NkpError(
            f"0x{raw_offset:X} se traduce a 0x{translated:X}, pero no contiene un NKP")
    return translated


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        raw_offset = _decode_offset(args.offset)
        if args.max < 0:
            raise NkpError("--max debe ser >= 0")
        main_path = Path(args.path)
        with ExitStack() as stack:
            main_buffer = stack.enter_context(_open_buffer(main_path))
            fat = args.elf or args.vaddr
            fat_archive: NkpArchive | None = None
            data_archive: NkpArchive | None = None
            if fat:
                elf_offset = _resolve_elf_offset(main_buffer, raw_offset, args.vaddr)
                fat_archive = parse_archive(
                    main_buffer, elf_offset, fat=True, root=False,
                    max_depth=0, path=main_path.as_posix())
                if args.data:
                    data_buffer = stack.enter_context(_open_buffer(Path(args.data)))
                    full = parse_archive(
                        data_buffer, 0, fat=False, root=True,
                        max_depth=args.max_depth, path=Path(args.data).as_posix())
                    diffs = _same_layout(fat_archive, full)
                    full.errors.extend(
                        f"FAT embebida vs contenedor: {diff}" for diff in diffs)
                    data_archive = full
                archive = data_archive if data_archive is not None else fat_archive
            else:
                archive = parse_archive(
                    main_buffer, raw_offset, fat=False, root=(raw_offset == 0),
                    max_depth=args.max_depth, path=main_path.as_posix(),
                    span=len(main_buffer) - raw_offset)
            problems = collect_problems(archive)
            if fat_archive is not None and data_archive is not None:
                problems.extend(
                    e for e in data_archive.errors if e not in problems and "FAT" in e)

            entries_limited = (
                archive.entries[:args.max] if args.max > 0 else archive.entries)
            summary_ok = "OK" if not problems else f"{len(problems)} problema(s)"
            mode = "FAT embebida" if archive.fat else "archivo NKP"
            print(f"Archivo: {archive.path} ({mode})")
            print(f"NKP en 0x{archive.offset:X}: tamaño=0x{archive.size:X} ({archive.size}) "
                  f"flags={archive.flags} entradas={archive.count} [{summary_ok}]")
            if fat_archive is not None and data_archive is not None:
                print(f"FAT verificada contra {data_archive.path}: "
                      f"{'OK' if not any('FAT embebida' in p for p in problems) else 'CON DIFERENCIAS'}")
            counts = count_kinds(entries_limited)
            if counts:
                print("Tipos: " + ", ".join(f"{k}={v}" for k, v in counts.items()))
            for problem in problems:
                print(f"  ! {problem}")
            if not args.info:
                _print_table(archive, args.max, args.list)
            if args.json:
                payload = archive_to_dict(archive)
                if fat_archive is not None and data_archive is not None:
                    payload["embedded_fat"] = archive_to_dict(fat_archive)
                out_path = Path(args.json)
                out_path.parent.mkdir(parents=True, exist_ok=True)
                out_path.write_text(
                    json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8", newline="\n")
                print(f"JSON escrito en {out_path}")
            if args.extract:
                if archive.fat:
                    raise NkpError(
                        "no se puede extraer de una FAT sin --data (no contiene blobs)")
                stats = extract_entries(
                    archive, Path(args.extract),
                    entries=entries_limited,
                    keep_archives=args.keep_archives)
                print(f"Extraídos {stats['file_count']} archivo(s), "
                      f"{stats['bytes']} bytes en {stats['out_dir']}")
                for problem in stats["problems"]:
                    print(f"  ! {problem}")
                for warning in stats["entry_problems"]:
                    print(f"  aviso: {warning}")
                if stats["problems"]:
                    problems.extend(stats["problems"])
            if args.check and problems:
                return 1
            return 0
    except (OSError, NkpError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
