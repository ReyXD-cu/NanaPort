"""Tests unitarios de tools/parse_nkp.py con paquetes NKP sintéticos."""
from __future__ import annotations

import json
import struct
from pathlib import Path

import pytest

import parse_nkp
from builders import (
    build_elf32,
    build_nkf,
    build_nkp,
    build_nkp_fat,
    build_nkt,
    build_vag,
)
from parse_nkp import (
    NkpError,
    _safe_component,
    _same_layout,
    collect_problems,
    count_kinds,
    elf_vaddr_to_offset,
    extract_entries,
    parse_archive,
)


def _problem_text(archive) -> str:
    return "\n".join(collect_problems(archive))


# ---------------------------------------------------------------------------
# Parseo básico y validación de hojas
# ---------------------------------------------------------------------------
def test_flat_archive_names_spans_and_kinds():
    entries = [
        ("a.cg", b"MSGN 1 \"n\" \"hola\"\r\n"),
        ("b.nkf", build_nkf(0x90)),
        ("c.nkt", build_nkt(0x100)),
        ("d.vag", build_vag(b"\x11" * 0x10)),
    ]
    blob = build_nkp(entries)
    archive = parse_archive(blob)
    assert archive.size == len(blob)
    assert archive.count == 4
    assert archive.flags == 0
    assert not archive.fat
    assert collect_problems(archive) == []
    assert [e.name for e in archive.entries] == ["a.cg", "b.nkf", "c.nkt", "d.vag"]
    assert [e.kind for e in archive.entries] == ["cg", "nkf", "nkt", "vag"]
    assert [e.declared_size for e in archive.entries] == [None, 0x90, 0x100, 0x40]

    for index, entry in enumerate(archive.entries):
        next_offset = (
            archive.entries[index + 1].data_offset
            if index + 1 < archive.count
            else archive.size
        )
        assert entry.span == next_offset - entry.data_offset
        assert entry.abs_offset == entry.data_offset
        extracted = blob[entry.abs_offset:entry.abs_offset + entry.span]
        assert len(extracted) == entry.span
        assert extracted.startswith(entries[index][1])


def test_count_kinds_and_iter_entries_recursive():
    inner = build_nkp([("evt.cg", b"EVTFADE ( 0 )\r\n"), ("x.nkt", build_nkt(0x100))])
    outer = build_nkp([("inner.nkp", inner), ("top.vag", build_vag(b"Z" * 0x10))])
    archive = parse_archive(outer)
    assert count_kinds(archive.entries) == {"cg": 1, "nkp": 1, "nkt": 1, "vag": 1}
    paths = [e.path for e in parse_nkp.iter_entries(archive.entries)]
    assert paths == ["inner.nkp", "inner.nkp/evt.cg", "inner.nkp/x.nkt", "top.vag"]


def test_empty_archive_is_valid():
    blob = build_nkp([])
    archive = parse_archive(blob)
    assert archive.count == 0
    assert archive.entries == []
    assert collect_problems(archive) == []


def test_tmf_and_binary_txt_are_opaque_blobs():
    tmf = b"\x02\x01\x00\x00" + bytes(12)
    blob = build_nkp([("eff_01.tmf", tmf), ("obj_pointers.txt", bytes(16))])
    archive = parse_archive(blob)
    assert [e.kind for e in archive.entries] == ["blob", "blob"]
    assert collect_problems(archive) == []


# ---------------------------------------------------------------------------
# Validación de contenedores NKT / NF2 / VAG
# ---------------------------------------------------------------------------
def test_invalid_nkt_total_is_reported():
    bad = bytearray(build_nkt(0x100))
    struct.pack_into("<I", bad, 4, 0xF0)
    archive = parse_archive(build_nkp([("bad.nkt", bytes(bad))]))
    text = _problem_text(archive)
    assert "bad.nkt" in text
    assert "nkt" in text


def test_invalid_nkt_section_table_is_reported():
    bad = bytearray(build_nkt(0x100))
    struct.pack_into("<I", bad, 0x10 + 4 * 8, 0x100)  # última sección fuera de total
    archive = parse_archive(build_nkp([("bad.nkt", bytes(bad))]))
    assert "bad.nkt" in _problem_text(archive)


def test_invalid_nkf_last_section_is_reported():
    bad = bytearray(build_nkf(0x90))
    struct.pack_into("<I", bad, 0x10 + 4 * 8 + 4, 0x20)  # 0x80 + 0x20 = 0xA0 > 0x90
    archive = parse_archive(build_nkp([("bad.nkf", bytes(bad))]))
    text = _problem_text(archive)
    assert "bad.nkf" in text
    assert "última sección" in text


def test_invalid_vag_declared_size_is_reported():
    bad = build_vag(b"\x11" * 0x10, declared_data_size=0x20)
    archive = parse_archive(build_nkp([("bad.vag", bad)]))
    assert "bad.vag" in _problem_text(archive)


def test_expected_magic_missing_marks_blob_with_problem():
    archive = parse_archive(build_nkp([("fake.nkt", b"\x00" * 0x40), ("fake.cg", b"EOF\r\n")]))
    fake = archive.entries[0]
    assert fake.kind == "blob"
    assert any("magic ausente" in p for p in fake.problems)
    assert archive.entries[1].kind == "cg"
    assert archive.entries[1].problems == []


# ---------------------------------------------------------------------------
# NKP anidados y límites de profundidad
# ---------------------------------------------------------------------------
def test_nested_nkp_with_padding_larger_than_inner_size():
    inner = build_nkp([("evt.cg", b"MSGN 1 \"a\" \"b\"\r\n")], align=16)
    outer = build_nkp([("inner.nkp", inner), ("top.vag", build_vag(b"Q" * 0x10))], align=0x40)
    archive = parse_archive(outer)
    top = archive.entries[0]
    assert top.kind == "nkp"
    assert top.span >= len(inner)  # el span incluye padding de alineación
    assert top.children is not None
    assert [c.path for c in top.children] == ["inner.nkp/evt.cg"]
    assert top.children[0].depth == 1
    assert collect_problems(archive) == []


def test_max_depth_leaves_nested_archive_opaque_without_error():
    inner = build_nkp([("evt.cg", b"EOF\r\n")])
    outer = build_nkp([("inner.nkp", inner)])
    archive = parse_archive(outer, max_depth=0)
    assert archive.entries[0].kind == "nkp"
    assert archive.entries[0].children is None
    assert collect_problems(archive) == []
    parsed = parse_archive(outer, max_depth=1)
    assert parsed.entries[0].children is not None
    assert parsed.entries[0].children[0].name == "evt.cg"


def test_nested_archive_declaring_more_bytes_than_span_is_reported():
    inner = bytearray(build_nkp([("evt.cg", b"EOF\r\n")]))
    struct.pack_into("<I", inner, 4, len(inner) + 0x40)
    outer = build_nkp([("inner.nkp", bytes(inner))], align=16)
    archive = parse_archive(outer)
    assert archive.entries[0].children is not None
    text = _problem_text(archive)
    assert "inner.nkp" in text
    assert "tamaño declarado" in text


# ---------------------------------------------------------------------------
# Errores estructurales del NKP
# ---------------------------------------------------------------------------
@pytest.mark.parametrize(
    "data,message",
    [
        (b"", "demasiado pequeño"),
        (b"NKP\x1a" + bytes(12), "índice truncado"),
        (b"NKP\x1a" + struct.pack("<3I", 0x40, 0, 10) + bytes(60), "índice truncado"),
        (b"NOPE" + bytes(0x3C), "magic"),
    ],
)
def test_structural_errors_raise_nkp_error(data, message):
    with pytest.raises(NkpError) as excinfo:
        parse_archive(data)
    assert message in str(excinfo.value)


def test_index_beyond_buffer_raises():
    data = b"NKP\x1a" + struct.pack("<3I", 0x100, 0, 2) + bytes(8)
    with pytest.raises(NkpError, match="índice fuera del búfer"):
        parse_archive(data)


def test_name_offset_outside_pool_raises():
    blob = bytearray(build_nkp([("a.cg", b"EOF\r\n")]))
    struct.pack_into("<I", blob, 0x10, len(blob) + 0x100)
    with pytest.raises(NkpError, match="fuera del pool"):
        parse_archive(bytes(blob))


def test_name_without_nul_terminator_in_pool_raises():
    body = bytearray(0x40)
    struct.pack_into("<4s3I", body, 0, b"NKP\x1a", 0x40, 0, 1)
    struct.pack_into("<II", body, 0x10, 0x18, 0x1C)
    body[0x18:0x1C] = b"noNu"
    with pytest.raises(NkpError, match="terminador NUL"):
        parse_archive(bytes(body))


def test_data_offset_before_index_end_raises():
    body = bytearray(0x40)
    struct.pack_into("<4s3I", body, 0, b"NKP\x1a", 0x40, 0, 2)
    struct.pack_into("<II", body, 0x10, 0x20, 0x18)
    struct.pack_into("<II", body, 0x18, 0x22, 0x30)
    with pytest.raises(NkpError, match="primer data_offset"):
        parse_archive(bytes(body))


def test_non_monotonic_data_offsets_raise():
    body = bytearray(0x80)
    struct.pack_into("<4s3I", body, 0, b"NKP\x1a", 0x80, 0, 2)
    struct.pack_into("<II", body, 0x10, 0x20, 0x40)
    struct.pack_into("<II", body, 0x18, 0x22, 0x30)
    body[0x20:0x24] = b"a\x00b\x00"
    with pytest.raises(NkpError, match="no es monótono|span negativo"):
        parse_archive(bytes(body))


def test_root_size_mismatch_is_not_a_parse_error_but_a_problem():
    blob = build_nkp([("a.cg", b"EOF\r\n")]) + b"\x00"
    archive = parse_archive(blob)
    assert archive.size == len(blob) - 1
    assert archive.entries[0].name == "a.cg"
    assert any("tamaño declarado" in p for p in collect_problems(archive))
    assert collect_problems(parse_archive(blob, root=False)) == []


# ---------------------------------------------------------------------------
# Extracción segura
# ---------------------------------------------------------------------------
def test_safe_component_sanitizes_and_preserves_extension():
    assert _safe_component("../../evil.cg") == "evil.cg"
    assert _safe_component("..\\evil.cg") == "evil.cg"
    assert _safe_component("CON.cg") == "_CON.cg"
    assert _safe_component("a<b>:c?.cg") == "a_b__c_.cg"
    assert _safe_component("name. ") == "name"
    assert _safe_component("") == "_"
    long_name = _safe_component("x" * 200 + ".cg")
    assert len(long_name) <= 180
    assert long_name.endswith(".cg")


def test_extract_flat_and_nested_archive(tmp_path: Path):
    inner = build_nkp([("evt.cg", b"MSGN 1 \"n\" \"t\"\r\n"), ("map.nkf", build_nkf(0x90))])
    outer = build_nkp([("inner.nkp", inner), ("top.vag", build_vag(b"V" * 0x10))])
    archive = parse_archive(outer)
    out = tmp_path / "extract"
    stats = extract_entries(archive, out)
    assert stats["problems"] == []
    assert stats["entry_problems"] == []
    assert stats["file_count"] == 3
    assert (out / "inner.nkp" / "evt.cg").read_bytes().startswith(b"MSGN 1")
    assert (out / "inner.nkp" / "map.nkf").read_bytes().startswith(b"NF2\x1a")
    assert (out / "top.vag").read_bytes().startswith(b"VAGp")


def test_extract_keep_archives_avoids_file_directory_collision(tmp_path: Path):
    inner = build_nkp([("evt.cg", b"EOF\r\n"), ("other.cg", b"EOF\r\n")])
    outer = build_nkp([("inner.nkp", inner)])
    archive = parse_archive(outer)
    out = tmp_path / "extract"
    stats = extract_entries(archive, out, keep_archives=True)
    assert stats["problems"] == []
    assert stats["file_count"] == 3
    assert (out / "inner.nkp").is_file()
    children = sorted(p.name for p in (out / "inner.nkp_2").iterdir())
    assert children == ["evt.cg", "other.cg"]


def test_extract_sanitizes_traversal_and_duplicate_names(tmp_path: Path):
    entries = [
        ("../evil.cg", b"one"),
        ("CON.cg", b"two"),
        ("dup.cg", b"three"),
        ("dup.cg", b"four"),
    ]
    archive = parse_archive(build_nkp(entries))
    out = tmp_path / "extract"
    stats = extract_entries(archive, out)
    resolved_root = out.resolve()
    for written in stats["files"]:
        assert Path(written).resolve().is_relative_to(resolved_root)
    extracted = sorted(p.name for p in out.rglob("*") if p.is_file())
    assert extracted == ["_CON.cg", "dup.cg", "dup_2.cg", "evil.cg"]
    assert (out / "evil.cg").read_bytes().startswith(b"one")
    assert not (tmp_path / "evil.cg").exists()
    assert (out / "dup.cg").read_bytes().startswith(b"three")
    assert (out / "dup_2.cg").read_bytes().startswith(b"four")


def test_extract_reports_blob_outside_buffer(tmp_path: Path):
    blob = build_nkp([("a.cg", b"EOF\r\n")])
    truncated = blob[: archive_first_data_offset(blob) + 1]
    archive = parse_archive(truncated)
    stats = extract_entries(archive, tmp_path / "extract")
    # El parseo ya registra el truncamiento; la extracción no escribe fuera de rango.
    assert any("fuera del búfer" in p for p in stats["problems"])
    assert not (tmp_path / "extract" / "a.cg").exists()


def archive_first_data_offset(blob: bytes) -> int:
    return struct.unpack_from("<I", blob, 0x14)[0]


# ---------------------------------------------------------------------------
# FAT embebida en ELF
# ---------------------------------------------------------------------------
def _fat_elf(tmp_path: Path, entries, *, align: int = 16):
    full = build_nkp(entries, align=align)
    fat = build_nkp_fat(entries, align=align, declared_size=len(full))
    fat_offset, fat_vaddr = 0x100, 0x1000
    elf = build_elf32(
        [{"offset": fat_offset, "vaddr": fat_vaddr, "filesz": len(fat), "memsz": len(fat), "flags": 5}],
        payload_at={fat_offset: fat},
    )
    elf_path = tmp_path / "SLPM_TEST"
    elf_path.write_bytes(elf)
    container = tmp_path / "STORY_ALLSC.NKP"
    container.write_bytes(full)
    return elf_path, container, fat, full, fat_vaddr


def test_fat_mode_lists_without_data(tmp_path: Path, capsys):
    entries = [("A-00-00.nkp", b"\x00" * 32), ("evt_001.nkp", b"\x00" * 32)]
    elf_path, _container, fat, full, vaddr = _fat_elf(tmp_path, entries)
    assert len(full) == len(fat) or len(fat) <= len(full)
    assert parse_nkp.main([str(elf_path), hex(vaddr), "--elf", "--check", "--info"]) == 0
    out = capsys.readouterr().out
    assert "FAT embebida" in out
    assert "entradas=2" in out
    assert "OK" in out


def test_fat_mode_translates_vaddr_automatically(tmp_path: Path, capsys):
    entries = [("A-00-00.nkp", b"\x00" * 32)]
    elf_path, _container, _fat, _full, vaddr = _fat_elf(tmp_path, entries)
    assert parse_nkp.main([str(elf_path), hex(vaddr), "--elf", "--list"]) == 0
    assert capsys.readouterr().out.strip().splitlines()[-1] == "A-00-00.nkp"


def test_fat_mode_with_data_verifies_and_extracts(tmp_path: Path, capsys):
    entries = [("a.cg", b"MSGN 1 \"n\" \"hola\"\r\n"), ("b.nkt", build_nkt(0x100))]
    elf_path, container, _fat, _full, vaddr = _fat_elf(tmp_path, entries)
    out_json = tmp_path / "out.json"
    out_dir = tmp_path / "extract"
    code = parse_nkp.main([
        str(elf_path), hex(vaddr), "--elf", "--data", str(container),
        "--check", "--json", str(out_json), "--extract", str(out_dir),
    ])
    assert code == 0
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["count"] == 2
    assert "embedded_fat" in payload
    assert payload["embedded_fat"]["fat"] is True
    assert "FAT verificada" in capsys.readouterr().out
    assert (out_dir / "a.cg").read_bytes().startswith(b"MSGN 1")
    assert (out_dir / "b.nkt").read_bytes().startswith(b"NKT\x1a")


def test_fat_mode_with_mismatched_data_fails_check(tmp_path: Path, capsys):
    entries = [("a.cg", b"EOF\r\n")]
    elf_path, container, _fat, _full, vaddr = _fat_elf(tmp_path, entries)
    other = build_nkp([("different.cg", b"EOF\r\n")])
    container.write_bytes(other)
    code = parse_nkp.main([
        str(elf_path), hex(vaddr), "--elf", "--data", str(container), "--check", "--info",
    ])
    assert code == 1
    out = capsys.readouterr().out
    assert "FAT embebida vs contenedor" in out


def test_fat_mode_extract_without_data_is_rejected(tmp_path: Path, capsys):
    elf_path, _container, _fat, _full, vaddr = _fat_elf(tmp_path, [("a.cg", b"EOF\r\n")])
    code = parse_nkp.main([str(elf_path), hex(vaddr), "--elf", "--extract", str(tmp_path / "out")])
    assert code == 2
    assert "no se puede extraer" in capsys.readouterr().err


def test_same_layout_reports_differences(tmp_path: Path):
    entries = [("a.cg", b"EOF\r\n")]
    fat = parse_archive(build_nkp_fat(entries, declared_size=0x80), 0, fat=True, root=False)
    same = parse_archive(build_nkp(entries, declared_size=0x80))
    assert _same_layout(fat, same) == []
    other = parse_archive(build_nkp([("b.cg", b"EOF\r\n")], declared_size=0x80))
    diffs = _same_layout(fat, other)
    assert diffs and "difiere" in diffs[0]
    smaller = parse_archive(build_nkp(entries))
    assert any("tamaño FAT" in d for d in _same_layout(fat, smaller))


def test_elf_vaddr_translation_errors():
    elf = build_elf32([{"offset": 0x100, "vaddr": 0x1000, "filesz": 0x40, "memsz": 0x40}])
    assert elf_vaddr_to_offset(elf, 0x1010) == 0x110
    with pytest.raises(NkpError, match="no mapeada"):
        elf_vaddr_to_offset(elf, 0x1040)
    with pytest.raises(NkpError, match="no es un ELF"):
        elf_vaddr_to_offset(b"not elf", 0x1000)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def _write_package(tmp_path: Path) -> Path:
    inner = build_nkp([("inner.cg", b"EOF\r\n"), ("map.nkf", build_nkf(0x90))])
    outer = build_nkp([
        ("first.nkp", inner),
        ("second.vag", build_vag(b"S" * 0x10)),
    ])
    path = tmp_path / "PACK.NKP"
    path.write_bytes(outer)
    return path


def test_cli_list_info_json_extract(tmp_path: Path, capsys):
    path = _write_package(tmp_path)
    assert parse_nkp.main([str(path), "--list"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert "first.nkp/inner.cg" in lines
    assert "second.vag" in lines

    assert parse_nkp.main([str(path), "--info"]) == 0
    info = capsys.readouterr().out
    assert "entradas=2" in info
    assert "ruta" not in info

    json_path = tmp_path / "tree.json"
    out_dir = tmp_path / "out"
    assert parse_nkp.main([str(path), "--json", str(json_path), "--extract", str(out_dir), "--check"]) == 0
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert payload["count"] == 2
    assert payload["kinds"] == {"cg": 1, "nkf": 1, "nkp": 1, "vag": 1}
    assert payload["entries"][0]["children"][0]["name"] == "inner.cg"
    assert (out_dir / "first.nkp" / "inner.cg").is_file()
    assert (out_dir / "second.vag").is_file()


def test_cli_max_limits_only_top_level(tmp_path: Path, capsys):
    path = _write_package(tmp_path)
    assert parse_nkp.main([str(path), "--max", "1", "--list"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert lines[-3:] == ["first.nkp", "first.nkp/inner.cg", "first.nkp/map.nkf"]
    assert not any("second.vag" in line for line in lines)


def test_cli_check_fails_on_inconsistent_package(tmp_path: Path, capsys):
    bad = build_nkp([("bad.vag", build_vag(b"\x00" * 16, declared_data_size=0x40))])
    path = tmp_path / "BAD.NKP"
    path.write_bytes(bad)
    assert parse_nkp.main([str(path), "--check", "--info"]) == 1
    assert "bad.vag" in capsys.readouterr().out


def test_cli_fatal_errors_return_2(tmp_path: Path, capsys):
    assert parse_nkp.main([str(tmp_path / "missing.NKP")]) == 2
    assert "error" in capsys.readouterr().err

    bad_magic = tmp_path / "BADMAGIC.NKP"
    bad_magic.write_bytes(b"XXXX" + bytes(0x3C))
    assert parse_nkp.main([str(bad_magic)]) == 2
    assert "magic" in capsys.readouterr().err

    good = _write_package(tmp_path)
    assert parse_nkp.main([str(good), "no-es-offset"]) == 2
    assert "offset inválido" in capsys.readouterr().err
    assert parse_nkp.main([str(good), "--max", "-1"]) == 2
