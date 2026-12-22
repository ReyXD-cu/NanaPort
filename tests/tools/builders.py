"""Fixtures sintéticos mínimos para los tests de herramientas.

Ningún dato proviene del juego: todos los paquetes, ELF, ISO y overlays se
construyen aquí byte a byte con los formatos documentados en docs/formats.md.
"""
from __future__ import annotations

import struct

NKP_MAGIC = b"NKP\x1a"
NKT_MAGIC = b"NKT\x1a"
NF2_MAGIC = b"NF2\x1a"
VAG_MAGIC = b"VAGp"
MWO3_MAGIC = b"MWo3"

SECTOR = 2048
RAW_SECTOR = 2352


def align_up(value: int, align: int) -> int:
    return (value + align - 1) // align * align


# ---------------------------------------------------------------------------
# NKP / NKT / NKF / VAG
# ---------------------------------------------------------------------------
def _nkp_layout(entries: list[tuple[str, bytes]], align: int = 16):
    count = len(entries)
    index_end = 0x10 + 8 * count
    name_offsets: list[int] = []
    data_offsets: list[int] = []
    names = bytearray()
    for name, _ in entries:
        name_offsets.append(index_end + len(names))
        names += name.encode("latin-1") + b"\x00"
    pool_end = index_end + len(names)
    next_data = align_up(pool_end, align)
    for _, data in entries:
        data_offsets.append(next_data)
        next_data = align_up(next_data + len(data), align)
    return count, name_offsets, data_offsets, bytes(names), next_data


def build_nkp(
    entries: list[tuple[str, bytes]],
    *,
    flags: int = 0,
    align: int = 16,
    declared_size: int | None = None,
    size_override_bytes: int | None = None,
) -> bytes:
    """Construye un NKP válido con blobs alineados (padding incluido en spans)."""
    count, name_offsets, data_offsets, names, total = _nkp_layout(entries, align)
    buf = bytearray(total)
    declared = total if declared_size is None else declared_size
    struct.pack_into("<4s3I", buf, 0, NKP_MAGIC, declared, flags, count)
    for i, (name_offset, data_offset) in enumerate(zip(name_offsets, data_offsets)):
        struct.pack_into("<II", buf, 0x10 + i * 8, name_offset, data_offset)
    pool_end = 0x10 + 8 * count
    buf[pool_end:pool_end + len(names)] = names
    for (_, data), data_offset in zip(entries, data_offsets):
        buf[data_offset:data_offset + len(data)] = data
    if size_override_bytes is not None:
        del buf[size_override_bytes:]
    return bytes(buf)


def build_nkp_fat(
    entries: list[tuple[str, bytes]],
    *,
    align: int = 16,
    declared_size: int | None = None,
    flags: int = 0,
) -> bytes:
    """Construye una FAT NKP (cabecera+índice+nombres) sin blobs de datos."""
    count, name_offsets, data_offsets, names, total = _nkp_layout(entries, align)
    declared = total if declared_size is None else declared_size
    pool_end = 0x10 + 8 * count
    buf = bytearray(align_up(pool_end + len(names), align))
    struct.pack_into("<4s3I", buf, 0, NKP_MAGIC, declared, flags, count)
    for i, (name_offset, data_offset) in enumerate(zip(name_offsets, data_offsets)):
        struct.pack_into("<II", buf, 0x10 + i * 8, name_offset, data_offset)
    buf[pool_end:pool_end + len(names)] = names
    return bytes(buf)


def build_nkt(total: int = 0x100, sections: list[tuple[int, int]] | None = None) -> bytes:
    if sections is None:
        sizes = [0x20, 0x20, 0x20, 0x20]
        sections = []
        cursor = 0x40
        for size in sizes:
            sections.append((cursor, size))
            cursor += size
        sections.append((cursor, total - cursor))
    buf = bytearray(total)
    buf[0:4] = NKT_MAGIC
    struct.pack_into("<I", buf, 4, total)
    for i, (offset, size) in enumerate(sections):
        struct.pack_into("<II", buf, 0x10 + i * 8, offset, size)
    return bytes(buf)


def build_nkf(span: int = 0x90, sizes: list[int] | None = None) -> bytes:
    if sizes is None:
        if span < 0x80:
            raise ValueError("span demasiado pequeño para 5 secciones")
        sizes = [0x10, 0x10, 0x10, 0x10, span - 0x80]
    buf = bytearray(span)
    buf[0:4] = NF2_MAGIC
    cursor = 0x40
    for i, size in enumerate(sizes):
        struct.pack_into("<II", buf, 0x10 + i * 8, cursor, size)
        cursor += size
    return bytes(buf)


def build_vag(payload: bytes = b"\x11" * 0x10, declared_data_size: int | None = None) -> bytes:
    header = bytearray(0x30)
    header[0:4] = VAG_MAGIC
    struct.pack_into(">I", header, 0x0C, len(payload) if declared_data_size is None else declared_data_size)
    return bytes(header) + payload


# ---------------------------------------------------------------------------
# ELF32
# ---------------------------------------------------------------------------
def build_elf32(
    loads: list[dict],
    *,
    total_size: int | None = None,
    endian: str = "<",
    e_machine: int = 8,
    entry: int = 0x00100008,
    e_flags: int = 0,
    payload_at: dict[int, bytes] | None = None,
    e_type: int = 2,
) -> bytes:
    """ELF32 mínimo con program headers PT_LOAD.

    Cada load es {"offset", "vaddr", "filesz", "memsz", "flags", "type"}.
    ``payload_at`` escribe bytes en offsets concretos del archivo.
    """
    phoff = 52
    phentsize = 32
    phnum = len(loads)
    end = phoff + phentsize * phnum
    for load in loads:
        end = max(end, int(load.get("offset", 0)) + int(load.get("filesz", 0)))
    if payload_at:
        for off, data in payload_at.items():
            end = max(end, off + len(data))
    size = max(end, total_size or 0)
    buf = bytearray(size)
    buf[0:16] = b"\x7fELF" + bytes([1, 1 if endian == "<" else 2, 1]) + b"\x00" * 9
    struct.pack_into(
        endian + "HHIIIIIHHHHHH", buf, 16, e_type, e_machine, 1, entry, phoff, 0,
        e_flags, 52, phentsize, phnum, 40, 0, 0,
    )
    for i, load in enumerate(loads):
        off = phoff + i * phentsize
        struct.pack_into(
            endian + "8I", buf, off,
            int(load.get("type", 1)), int(load.get("offset", 0)),
            int(load.get("vaddr", 0)), int(load.get("paddr", 0)),
            int(load.get("filesz", 0)), int(load.get("memsz", 0)),
            int(load.get("flags", 0)), int(load.get("align", 0x10)),
        )
    if payload_at:
        for off, data in payload_at.items():
            buf[off:off + len(data)] = data
    return bytes(buf)


# ---------------------------------------------------------------------------
# MWo3
# ---------------------------------------------------------------------------
def build_mwo3(
    *,
    number: int = 1,
    load: int = 0x00B7F800,
    text_size: int = 0x100,
    data_size: int = 0x80,
    bss_size: int = 0x200,
    name: str = "SHOP2R",
    bss_start: int | None = None,
    bss_start_repeated: int | None = None,
    magic: bytes = MWO3_MAGIC,
    trailing: bytes = b"",
) -> bytes:
    expected_bss = load + 0x40 + text_size + data_size
    bss_start = expected_bss if bss_start is None else bss_start
    bss_start_repeated = bss_start if bss_start_repeated is None else bss_start_repeated
    raw_name = name.encode("latin-1")[:31].ljust(32, b"\x00")
    header = struct.pack(
        "<4s7I32s", magic, number, load, text_size, data_size, bss_size,
        bss_start, bss_start_repeated, raw_name,
    )
    return header + bytes(text_size + data_size) + trailing


# ---------------------------------------------------------------------------
# ISO 9660 sintética
# ---------------------------------------------------------------------------
def _dir_record(name: bytes, lba: int, size: int, is_dir: bool) -> bytes:
    length = 33 + len(name) + (1 - len(name) % 2)
    rec = bytearray(length)
    rec[0] = length
    struct.pack_into("<I", rec, 2, lba)
    struct.pack_into(">I", rec, 6, lba)
    struct.pack_into("<I", rec, 10, size)
    struct.pack_into(">I", rec, 14, size)
    rec[25] = 0x02 if is_dir else 0x00
    rec[32] = len(name)
    rec[33:33 + len(name)] = name
    return bytes(rec)


def _build_dir_sector(records: list[bytes]) -> bytes:
    data = b"".join(records)
    if len(data) > SECTOR:
        raise ValueError("directorio sintético demasiado grande para un sector")
    return data.ljust(SECTOR, b"\x00")


def build_iso(files: dict[str, bytes], *, raw_2352: bool = False) -> bytes:
    """ISO 9660 mínima con SYSTEM.CNF y jerarquía de directorios simple."""
    tree: dict[str, object] = {"files": {}, "dirs": {}}
    for path, data in files.items():
        parts = [p for p in path.replace("\\", "/").split("/") if p]
        if not parts:
            continue
        node = tree
        for part in parts[:-1]:
            dirs = node.setdefault("dirs", {})
            node = dirs.setdefault(part, {"files": {}, "dirs": {}})
        node.setdefault("files", {})[parts[-1]] = data

    dir_nodes: list[tuple[str, dict]] = []

    def collect(prefix: str, node: dict) -> None:
        dir_nodes.append((prefix, node))
        for name, child in node.get("dirs", {}).items():
            collect(f"{prefix}/{name}" if prefix else name, child)

    collect("", tree)

    root_lba = 18
    dir_lbas: dict[int, int] = {}
    next_lba = root_lba
    for prefix, node in dir_nodes:
        dir_lbas[id(node)] = next_lba
        next_lba += 1

    file_lbas: dict[tuple[int, str], int] = {}
    file_order: list[tuple[dict, str, bytes, int]] = []
    file_positions = file_order

    def assign_files(node: dict) -> None:
        nonlocal next_lba
        for name, data in node.get("files", {}).items():
            lba = next_lba
            next_lba += max(1, (len(data) + SECTOR - 1) // SECTOR)
            file_lbas[(id(node), name)] = lba
            file_order.append((node, name, data, lba))
        for child in node.get("dirs", {}).values():
            assign_files(child)

    assign_files(tree)
    total_sectors = next_lba

    def dir_bytes(node: dict, parent_lba: int, my_lba: int) -> bytes:
        records = [
            _dir_record(b"\x00", my_lba, SECTOR, True),
            _dir_record(b"\x01", parent_lba, SECTOR, True),
        ]
        for dname, child in sorted(node.get("dirs", {}).items()):
            records.append(_dir_record(
                (dname.upper() + ";1").encode("latin-1"),
                dir_lbas[id(child)], SECTOR, True,
            ))
        for name, data in sorted(node.get("files", {}).items()):
            records.append(_dir_record(
                (name.upper() + ";1").encode("latin-1"),
                file_lbas[(id(node), name)], len(data), False,
            ))
        return _build_dir_sector(records)

    sectors: list[bytes] = [b"\x00" * SECTOR for _ in range(total_sectors)]

    pvd = bytearray(SECTOR)
    pvd[0] = 1
    pvd[1:6] = b"CD001"
    pvd[6] = 1
    pvd[8:40] = b"PLAYSTATION".ljust(32, b" ")
    pvd[40:72] = b"NANA_TEST".ljust(32, b" ")
    struct.pack_into("<I", pvd, 80, total_sectors)
    struct.pack_into(">I", pvd, 84, total_sectors)
    root_rec = _dir_record(b"\x00", root_lba, SECTOR, True)
    pvd[156:156 + len(root_rec)] = root_rec
    pvd[881] = 1
    sectors[16] = bytes(pvd)
    term = bytearray(SECTOR)
    term[0] = 0xFF
    term[1:6] = b"CD001"
    term[6] = 1
    sectors[17] = bytes(term)

    for prefix, node in dir_nodes:
        parent = root_lba if not prefix else None
        if prefix:
            parent_name = prefix.rsplit("/", 1)[0] if "/" in prefix else ""
            for p2, n2 in dir_nodes:
                if p2 == parent_name:
                    parent = dir_lbas[id(n2)]
                    break
        sectors[dir_lbas[id(node)]] = dir_bytes(node, parent, dir_lbas[id(node)])

    for _node, _name, data, lba in file_positions:
        sectors[lba] = data.ljust(max(1, (len(data) + SECTOR - 1) // SECTOR) * SECTOR, b"\x00")

    iso = b"".join(sectors)
    if not raw_2352:
        return iso

    raw_parts: list[bytes] = []
    for index, sector in enumerate(sectors):
        header = bytearray(24)
        header[0:12] = b"\x00" + b"\xff" * 10 + b"\x00"
        header[12:15] = bytes([(index // 75 // 60) % 100, (index // 75) % 60, index % 75])
        header[15] = 2
        # Mode 2 Form 1: 24 bytes de cabecera + 2048 de datos + 4 EDC + 276 ECC.
        raw_parts.append(bytes(header) + sector + b"\x00" * 280)
    return b"".join(raw_parts)


# ---------------------------------------------------------------------------
# Fuente OpenType/TrueType sintética (solo tablas de métricas)
# ---------------------------------------------------------------------------
def build_ttf_font(
    advances: dict[int, int],
    *,
    units_per_em: int = 1000,
    notdef_advance: int = 500,
    cmap_format: int = 4,
    sfnt_version: bytes = b"\x00\x01\x00\x00",
    num_hmetrics: int | None = None,
    table_overrides: dict[bytes, bytes] | None = None,
    drop_tables: set[bytes] | None = None,
) -> bytes:
    """TTF mínimo con head/hhea/maxp/hmtx/cmap para probar métricas.

    ``advances`` asigna avance (en unidades de fuente) a cada codepoint
    (``ord('a')``); el glifo 0 (`.notdef`) usa ``notdef_advance``. El resto de
    glifos recibe IDs consecutivos desde 1 y ``hmtx`` se genera completo.
    """
    codepoints = sorted(advances)
    if cmap_format not in (4, 12):
        raise ValueError("cmap_format debe ser 4 o 12")
    if cmap_format == 4 and any(cp > 0xFFFE for cp in codepoints):
        raise ValueError("cmap formato 4 solo admite codepoints <= 0xFFFE")
    glyph_of = {cp: index + 1 for index, cp in enumerate(codepoints)}
    advance_list = [notdef_advance] + [advances[cp] for cp in codepoints]
    num_glyphs = len(advance_list)
    if not 1 <= num_glyphs <= 0xFFFF:
        raise ValueError("demasiados glifos para la fuente sintética")

    head = bytearray(54)
    struct.pack_into(">II", head, 0, 0x00010000, 0x00010000)
    struct.pack_into(">I", head, 12, 0x5F0F3CF5)
    struct.pack_into(">H", head, 18, units_per_em)

    hhea = bytearray(36)
    struct.pack_into(">I", hhea, 0, 0x00010000)
    n_metrics = num_glyphs if num_hmetrics is None else num_hmetrics
    if not 1 <= n_metrics <= num_glyphs:
        raise ValueError("num_hmetrics inválido para la fuente sintética")
    struct.pack_into(">H", hhea, 34, n_metrics)

    maxp = bytearray(32)
    struct.pack_into(">I", maxp, 0, 0x00010000)
    struct.pack_into(">H", maxp, 4, num_glyphs)

    hmtx = bytearray(4 * n_metrics + 2 * (num_glyphs - n_metrics))
    for index in range(n_metrics):
        struct.pack_into(">Hh", hmtx, 4 * index, advance_list[index], 0)

    if cmap_format == 4:
        segments = [
            (cp, cp, (gid - cp) & 0xFFFF)
            for cp, gid in sorted(glyph_of.items())
        ]
        segments.append((0xFFFF, 0xFFFF, 1))
        seg_count = len(segments)
        power = 1 << (seg_count.bit_length() - 1)
        search_range = 2 * power
        entry_selector = power.bit_length() - 1
        range_shift = 2 * seg_count - search_range
        length = 16 + 8 * seg_count
        sub = bytearray(length)
        struct.pack_into(
            ">HHHHHHH", sub, 0, 4, length, 0, 2 * seg_count,
            search_range, entry_selector, range_shift)
        pos = 14
        for _start, end, _delta in segments:
            struct.pack_into(">H", sub, pos, end)
            pos += 2
        pos += 2  # reservedPad
        for start, _end, _delta in segments:
            struct.pack_into(">H", sub, pos, start)
            pos += 2
        for _start, _end, delta in segments:
            struct.pack_into(">H", sub, pos, delta)
            pos += 2
        # idRangeOffset ya son ceros en el bytearray.
        cmap = bytearray(12 + len(sub))
        struct.pack_into(">HHHHI", cmap, 0, 0, 1, 3, 1, 12)
        cmap[12:] = sub
    else:
        groups: list[tuple[int, int, int]] = []
        for cp, gid in sorted(glyph_of.items()):
            if groups and cp == groups[-1][1] + 1:
                start, end, start_gid = groups[-1]
                if gid == start_gid + (cp - start):
                    groups[-1] = (start, cp, start_gid)
                    continue
            groups.append((cp, cp, gid))
        sub = bytearray(16 + 12 * len(groups))
        struct.pack_into(
            ">HHIII", sub, 0, 12, 0, 16 + 12 * len(groups), 0, len(groups))
        for index, (start, end, start_gid) in enumerate(groups):
            struct.pack_into(
                ">III", sub, 16 + 12 * index, start, end, start_gid)
        cmap = bytearray(12 + len(sub))
        struct.pack_into(">HHHHI", cmap, 0, 0, 1, 3, 10, 12)
        cmap[12:] = sub

    tables: dict[bytes, bytes] = {
        b"cmap": bytes(cmap),
        b"head": bytes(head),
        b"hhea": bytes(hhea),
        b"hmtx": bytes(hmtx),
        b"maxp": bytes(maxp),
    }
    if table_overrides:
        tables.update(table_overrides)
    for tag in drop_tables or ():
        tables.pop(tag, None)
    tags = sorted(tables)
    num_tables = len(tags)
    if num_tables:
        power = 1 << (num_tables.bit_length() - 1)
        search_range = 16 * power
        entry_selector = power.bit_length() - 1
        range_shift = 16 * num_tables - search_range
    else:
        search_range = entry_selector = range_shift = 0
    header = bytearray(12)
    struct.pack_into(
        ">4sHHHH", header, 0, sfnt_version, num_tables,
        search_range, entry_selector, range_shift)
    records = bytearray()
    body = bytearray()
    offset = 12 + 16 * num_tables
    for tag in tags:
        blob = tables[tag]
        records += struct.pack(">4sIII", tag, 0, offset, len(blob))
        body += blob
        padding = (-len(blob)) % 4
        body += b"\x00" * padding
        offset += len(blob) + padding
    return bytes(header + records + body)
