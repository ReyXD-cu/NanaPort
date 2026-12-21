"""Tests unitarios de tools/elf_analyze.py con ELF32 sintéticos."""
from __future__ import annotations

import hashlib
import json
import struct
from pathlib import Path

import pytest

from builders import build_elf32
from elf_analyze import ElfError, main, parse_elf

# Palabras MIPS R5900 little-endian usadas en los segmentos ejecutables.
JR_RA = 0x03E00008
JAL_TARGET = (3 << 26) | 0x00100000
ADDIU_SP_NEG = 0x27BDFFC0   # addiu sp, sp, -0x40
ADDIU_SP_NEG2 = 0x27BDFF00  # addiu sp, sp, -0x100
ADDIU_SP_POS = 0x27BD0040   # addiu sp, sp, +0x40 (no cuenta)


def _words(*values: int) -> bytes:
    return b"".join(struct.pack("<I", value) for value in values)


def _with_sections(
    base: bytes,
    sections: list[tuple[str, int, bytes, int, int, int]],
    *,
    endian: str = "<",
) -> bytes:
    """Añade a un ELF sintético secciones con nombres y tabla final.

    ``sections``: (nombre, sh_type, datos, sh_link, sh_info, sh_entsize).
    """
    shstr = bytearray(b"\x00")
    name_offsets: dict[str, int] = {}
    for name, *_ in sections:
        name_offsets[name] = len(shstr)
        shstr += name.encode("latin-1") + b"\x00"
    shstrtab_name = len(shstr)
    shstr += b".shstrtab\x00"
    all_sections = list(sections) + [(".shstrtab", 3, bytes(shstr), 0, 0, 0)]
    name_offsets[".shstrtab"] = shstrtab_name

    buf = bytearray(base)
    placed: list[tuple[str, int, int, int, int, int, int]] = []
    for name, sh_type, data, link, info, entsize in all_sections:
        while len(buf) % 4:
            buf.append(0)
        offset = len(buf)
        buf += data
        placed.append((name, sh_type, offset, len(data), link, info, entsize))
    while len(buf) % 4:
        buf.append(0)
    shoff = len(buf)
    buf += bytes(40)  # sección nula
    for name, sh_type, offset, size, link, info, entsize in placed:
        buf += struct.pack(
            endian + "10I", name_offsets[name], sh_type, 0, 0, offset, size,
            link, info, 4, entsize,
        )
    struct.pack_into(endian + "I", buf, 32, shoff)
    struct.pack_into(endian + "H", buf, 46, 40)
    struct.pack_into(endian + "H", buf, 48, 1 + len(placed))
    struct.pack_into(endian + "H", buf, 50, len(placed))
    return bytes(buf)


def _write(tmp_path: Path, data: bytes, name: str = "SLPM_TEST") -> Path:
    path = tmp_path / name
    path.write_bytes(data)
    return path


# ---------------------------------------------------------------------------
# Segmentos PT_LOAD, strings y rastros de código
# ---------------------------------------------------------------------------
def test_parse_elf_loads_code_stats_and_strings(tmp_path: Path):
    code = _words(
        JR_RA,
        JAL_TARGET,
        ADDIU_SP_NEG,
        ADDIU_SP_POS,
        ADDIU_SP_NEG2,
        JR_RA,
    )
    rodata = (
        b"hello world\x00SYSTEM.CNF\x00SYSTEM.CNF\x00"
        b"sceCdRead\x00A-00-00.nkp\x00"
    )
    code_off = 0x100
    rodata_off = code_off + len(code)
    raw = build_elf32(
        [
            {"offset": code_off, "vaddr": 0x00100000, "filesz": len(code),
             "memsz": len(code), "flags": 5},
            {"offset": rodata_off, "vaddr": 0x00200000, "filesz": len(rodata),
             "memsz": len(rodata), "flags": 4},
            {"offset": 0, "vaddr": 0x00B7F800, "filesz": 0,
             "memsz": 0x1000, "flags": 6},
        ],
        payload_at={code_off: code, rodata_off: rodata},
        entry=0x00100008,
        e_flags=0x20924001,
    )
    path = _write(tmp_path, raw)

    summary = parse_elf(path)
    assert summary.path == str(path)
    assert summary.file_size == len(raw)
    assert summary.sha256 == hashlib.sha256(raw).hexdigest()
    assert summary.elf_class == 1
    assert summary.little_endian is True
    assert summary.e_type == 2
    assert summary.e_machine == 8
    assert summary.e_flags == 0x20924001
    assert summary.entry == 0x00100008
    assert [ph.p_type for ph in summary.program_headers] == [1, 1, 1]
    assert [ph.flags for ph in summary.program_headers] == [5, 4, 6]
    assert summary.program_headers[2].filesz == 0
    assert summary.program_headers[2].memsz == 0x1000

    assert summary.comments == []
    assert summary.gp_value is None
    assert summary.symbols == 0
    assert summary.symbol_names == []
    assert summary.sections == []

    # Strings: el segmento ejecutable no aporta strings imprimibles de 4+.
    assert summary.strings_count == 5
    assert summary.interesting_strings == ["SYSTEM.CNF", "sceCdRead", "A-00-00.nkp"]

    assert summary.jr_ra_count == 2
    assert summary.jal_count == 1
    assert summary.frame_setup_count == 2


def test_zero_fill_load_does_not_crash_or_count(tmp_path: Path):
    raw = build_elf32([
        {"offset": 0, "vaddr": 0x00B7F800, "filesz": 0, "memsz": 0x400, "flags": 6},
    ])
    summary = parse_elf(_write(tmp_path, raw))
    assert summary.strings_count == 0
    assert summary.interesting_strings == []
    assert summary.jr_ra_count == 0
    assert summary.jal_count == 0
    assert summary.frame_setup_count == 0


# ---------------------------------------------------------------------------
# Secciones .comment, .reginfo y .symtab
# ---------------------------------------------------------------------------
@pytest.mark.parametrize("endian", ["<", ">"])
def test_sections_comment_gp_and_symbols(tmp_path: Path, endian: str):
    comment = b"Metrowerks CodeWarrior C/C++\x00\x00"
    reginfo = bytearray(24)
    struct.pack_into(endian + "I", reginfo, 20, 0x005AB270)
    strtab = b"\x00alpha\x00beta\x00"
    symtab = b"".join([
        struct.pack(endian + "IIIBBH", 1, 0x00100000, 0x10, 0x12, 0, 1),
        struct.pack(endian + "IIIBBH", 7, 0x00100010, 0x20, 0x12, 0, 1),
        struct.pack(endian + "IIIBBH", 0, 0x00100030, 0, 0x00, 0, 0),
    ])
    base = build_elf32(
        [{"offset": 0x100, "vaddr": 0x00200000, "filesz": 4,
          "memsz": 4, "flags": 4}],
        endian=endian,
        payload_at={0x100: b"DATA"},
    )
    raw = _with_sections(
        base,
        [
            (".comment", 1, comment, 0, 0, 0),
            (".reginfo", 0x70000006, bytes(reginfo), 0, 0, 0),
            # sh_link=4 apunta a .strtab (índice 4: null, comment, reginfo, symtab, strtab)
            (".symtab", 2, symtab, 4, 1, 16),
            (".strtab", 3, strtab, 0, 0, 0),
        ],
        endian=endian,
    )
    summary = parse_elf(_write(tmp_path, raw))
    assert summary.little_endian is (endian == "<")
    assert summary.comments == ["Metrowerks CodeWarrior C/C++"]
    assert summary.gp_value == 0x005AB270
    assert summary.symbols == 3
    assert summary.symbol_names == ["alpha", "beta"]
    assert [sh.name for sh in summary.sections] == [
        "", ".comment", ".reginfo", ".symtab", ".strtab", ".shstrtab",
    ]
    assert [sh.index for sh in summary.sections] == [0, 1, 2, 3, 4, 5]
    assert summary.sections[3].sh_type == 2
    assert summary.sections[3].link == 4
    assert summary.strings_count == 1
    assert summary.interesting_strings == []


def test_short_reginfo_is_ignored(tmp_path: Path):
    raw = _with_sections(
        build_elf32([]),
        [(".reginfo", 0x70000006, bytes(16), 0, 0, 0)],
    )
    summary = parse_elf(_write(tmp_path, raw))
    assert summary.gp_value is None


# ---------------------------------------------------------------------------
# Errores de formato
# ---------------------------------------------------------------------------
def test_invalid_headers_raise_elf_error(tmp_path: Path):
    with pytest.raises(ElfError, match="no es un ELF"):
        parse_elf(_write(tmp_path, b"not an elf", "a.bin"))
    with pytest.raises(ElfError, match="no es un ELF"):
        parse_elf(_write(tmp_path, b"\x7fELF" + bytes(10), "short.bin"))

    elf64 = bytearray(build_elf32([]))
    elf64[4] = 2
    with pytest.raises(ElfError, match="solo se admite ELF32"):
        parse_elf(_write(tmp_path, bytes(elf64), "elf64.bin"))

    bad_enc = bytearray(build_elf32([]))
    bad_enc[5] = 0
    with pytest.raises(ElfError, match="endianness ELF inválida"):
        parse_elf(_write(tmp_path, bytes(bad_enc), "badend.bin"))


def test_truncated_program_and_section_headers_raise(tmp_path: Path):
    truncated = build_elf32([
        {"offset": 0x100, "vaddr": 0x00100000, "filesz": 0x40, "memsz": 0x40},
    ])[:60]
    with pytest.raises(ElfError, match="program header fuera de rango"):
        parse_elf(_write(tmp_path, truncated, "trunc_ph.bin"))

    base = bytearray(build_elf32([]))
    struct.pack_into("<I", base, 32, len(base) - 8)  # e_shoff casi al final
    struct.pack_into("<H", base, 48, 1)              # e_shnum = 1
    with pytest.raises(ElfError, match="section header fuera de rango"):
        parse_elf(_write(tmp_path, bytes(base), "trunc_sh.bin"))


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _sample_elf() -> bytes:
    code = _words(JR_RA, (3 << 26) | 0x100)
    rodata = b"SYSTEM.CNF\x00libcdvd\x00texto normal\x00"
    code_off = 0x100
    rodata_off = code_off + len(code)
    return build_elf32(
        [
            {"offset": code_off, "vaddr": 0x00100000, "filesz": len(code),
             "memsz": len(code), "flags": 5},
            {"offset": rodata_off, "vaddr": 0x00200000, "filesz": len(rodata),
             "memsz": len(rodata), "flags": 4},
        ],
        payload_at={code_off: code, rodata_off: rodata},
    )


def test_cli_text_json_and_strings_out(tmp_path: Path, capsys):
    path = _write(tmp_path, _sample_elf())
    json_path = tmp_path / "nested" / "elf.json"
    strings_path = tmp_path / "nested" / "strings.txt"

    code = main([str(path), "--json", str(json_path), "--strings-out", str(strings_path)])
    assert code == 0
    out = capsys.readouterr().out
    assert "Entry point  : 0x00100008" in out
    assert "Segmentos de programa:" in out
    assert "jal            : 1" in out
    assert "jr $ra         : 1" in out
    assert "SYSTEM.CNF" in out
    assert f"JSON escrito en {json_path}" in out
    assert f"Strings escritos en {strings_path}" in out

    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["entry"] == 0x00100008
    assert payload["jr_ra_count"] == 1
    assert payload["jal_count"] == 1
    assert payload["interesting_strings"] == ["SYSTEM.CNF", "libcdvd"]
    assert payload["program_headers"][0]["vaddr"] == 0x00100000
    assert strings_path.read_text(encoding="utf-8") == "SYSTEM.CNF\nlibcdvd\n"


def test_cli_interesting_only(tmp_path: Path, capsys):
    path = _write(tmp_path, _sample_elf())
    assert main([str(path), "--interesting"]) == 0
    out = capsys.readouterr().out
    assert out.splitlines() == ["SYSTEM.CNF", "libcdvd"]
    assert "Archivo" not in out


def test_cli_errors_return_2(tmp_path: Path, capsys):
    assert main([str(tmp_path / "missing.elf")]) == 2
    assert "error:" in capsys.readouterr().out

    bad = _write(tmp_path, b"garbage", "bad.elf")
    assert main([str(bad)]) == 2
    assert "no es un ELF" in capsys.readouterr().out
