"""Tests unitarios de tools/translate_extract.py con ISO/ELF/NKP sintéticos."""
from __future__ import annotations

import json
import struct
from pathlib import Path

from builders import (
    SECTOR,
    build_elf32,
    build_iso,
    build_nkp,
    build_nkp_fat,
    build_nkt,
)
from parse_cg import parse_cg_bytes
from parse_nkp import parse_archive
from translate_extract import (
    ALLSC_PATH,
    ELF_FAT_VADDR,
    ELF_PATH,
    main,
    script_to_records,
)

EXPECTED_KEYS = [
    "id", "source_file", "line_no", "offset", "command", "role",
    "string_index", "speaker_ref", "japanese", "segments", "control_codes",
    "spanish", "status", "translator_notes", "reviewer_notes",
]


def _cg_bytes(lines: list[str], *, padding: int = 8) -> bytes:
    text = "\r\n".join(lines) + "\r\n"
    return text.encode("cp932") + b"\x00" * padding


def _build_elf_with_fat(fat: bytes) -> bytes:
    """ELF32 mínimo con la FAT en vaddr 0x39B380 dentro de un PT_LOAD."""
    segment_vaddr = 0x39B000
    delta = ELF_FAT_VADDR - segment_vaddr
    segment_off = 0x100
    payload = b"\x00" * delta + fat
    return build_elf32(
        [{
            "offset": segment_off,
            "vaddr": segment_vaddr,
            "filesz": len(payload),
            "memsz": len(payload),
            "flags": 4,
        }],
        payload_at={segment_off: payload},
    )


def _build_story_iso(
    packages: list[tuple[str, bytes]],
    *,
    raw_2352: bool = False,
    fat_entries: list[tuple[str, bytes]] | None = None,
    elf_fat: bytes | None = None,
    container: bytes | None = None,
) -> tuple[bytes, bytes]:
    """Construye (iso, contenedor) con paquetes NKP dentro de ALLSC.NKP."""
    if container is None:
        container = build_nkp(packages)
    entries_for_fat = packages if fat_entries is None else fat_entries
    if elf_fat is None:
        fat = build_nkp_fat(entries_for_fat, declared_size=len(container))
        elf = _build_elf_with_fat(fat)
    else:
        elf = elf_fat
    iso = build_iso(
        {
            "SYSTEM.CNF": b"BOOT2 = cdrom0:\\SLPM_659.14;1\r\nVER = 1.01\r\nVMODE = NTSC\r\n",
            ELF_PATH: elf,
            ALLSC_PATH: container,
        },
        raw_2352=raw_2352,
    )
    return iso, container


def _package(cg_name: str, cg_data: bytes, *, extra: bool = True) -> bytes:
    entries: list[tuple[str, bytes]] = [(cg_name, cg_data)]
    if extra:
        entries.extend([
            ("obj_pointers.txt", bytes(16)),
            ("objtbl.bin", bytes(16)),
            ("meta.nkt", build_nkt(0x100)),
        ])
    return build_nkp(entries)


def _sample_packages() -> list[tuple[str, bytes]]:
    script_a = _cg_bytes([
        "EXECMODE ( 4 )",
        'MSGN 50180 "なな" "あ、もしもし①ｎななですけど……"',
        'MSG ( 0 ) "①Ｓ１、空いてる？②"',
        'MSGD 11451 ( G0 ) "①Ｓ１、空けといてよ"',
        'TELSELMSGN ( 0 ) 50501 "えーっと……"',
        'EVTSELMSGN ( 3 ) ( 1 ) 8237 "ナナ" "昼ならＯＫ" "夕方ならＯＫ" "空いてない" ""',
        "EOF",
    ])
    script_b = _cg_bytes([
        'MSGN 50181 "なな" "今度の①Ｓ１の①Ｓ２だけど①ｎ①Ｓ３に行かないかと思って…"',
        "EOF",
    ])
    return [
        ("A-39-01.nkp", _package("A-39-01.cg", script_a)),
        ("evt_A_02.nkp", _package("evt_A_02.cg", script_b)),
    ]


def _write_iso(tmp_path: Path, iso: bytes, name: str = "test.iso") -> Path:
    path = tmp_path / name
    path.write_bytes(iso)
    return path


# ---------------------------------------------------------------------------
# Extracción básica, esquema y roles
# ---------------------------------------------------------------------------
def test_extract_json_schema_roles_and_controls(tmp_path: Path, capsys):
    packages = _sample_packages()
    iso_bytes, container = _build_story_iso(packages)
    iso_path = _write_iso(tmp_path, iso_bytes)
    out_dir = tmp_path / "ws"

    assert main(["--iso", str(iso_path), "--out", str(out_dir), "--format", "json"]) == 0
    stdout = capsys.readouterr().out
    assert "12 registro(s) de 2 script(s) en 2 paquete(s)" in stdout
    assert "Roles:" in stdout and "speaker=3" in stdout
    assert "errores: 0" in stdout

    json_path = out_dir / "dialogues.json"
    raw_text = json_path.read_text(encoding="utf-8")
    assert "\r\n" not in raw_text
    records = json.loads(raw_text)
    assert len(records) == 12
    assert all(list(rec) == EXPECTED_KEYS for rec in records)
    assert len({rec["id"] for rec in records}) == 12

    archive = parse_archive(container)
    cg_abs = {
        entry.name: entry.children[0].abs_offset
        for entry in archive.entries
    }
    a_off = cg_abs["A-39-01.nkp"]
    b_off = cg_abs["evt_A_02.nkp"]
    assert records[0]["offset"] == a_off
    assert records[-1]["offset"] == b_off

    msgn_speaker, msgn_dialogue, msg, msgd, tel, evt_speaker, *options = records[:10]
    assert msgn_speaker == {
        "id": "A-39-01:2:0",
        "source_file": "A-39-01.cg",
        "line_no": 2,
        "offset": a_off,
        "command": "MSGN",
        "role": "speaker",
        "string_index": 0,
        "speaker_ref": None,
        "japanese": "なな",
        "segments": [{"kind": "text", "text": "なな"}],
        "control_codes": [],
        "spanish": "",
        "status": "pending",
        "translator_notes": "",
        "reviewer_notes": "",
    }
    assert msgn_dialogue["id"] == "A-39-01:2:1"
    assert msgn_dialogue["role"] == "dialogue"
    assert msgn_dialogue["speaker_ref"] == "なな"
    assert msgn_dialogue["control_codes"] == ["①ｎ"]
    assert msgn_dialogue["segments"] == [
        {"kind": "text", "text": "あ、もしもし"},
        {"kind": "line_break", "text": "①ｎ"},
        {"kind": "text", "text": "ななですけど……"},
    ]

    assert msg["command"] == "MSG" and msg["role"] == "message"
    assert msg["speaker_ref"] is None
    assert msg["japanese"] == "①Ｓ１、空いてる？②"
    assert msg["control_codes"] == ["①Ｓ１", "②"]
    assert [seg["kind"] for seg in msg["segments"]] == [
        "slot", "text", "marker"]

    assert msgd["command"] == "MSGD" and msgd["role"] == "dialogue"
    assert msgd["speaker_ref"] is None
    assert tel["command"] == "TELSELMSGN" and tel["role"] == "dialogue"
    assert tel["speaker_ref"] is None

    assert evt_speaker["command"] == "EVTSELMSGN"
    assert evt_speaker["role"] == "speaker"
    assert evt_speaker["speaker_ref"] is None
    assert [opt["role"] for opt in options] == ["option"] * 4
    assert all(opt["speaker_ref"] == "ナナ" for opt in options)
    assert [opt["string_index"] for opt in options] == [1, 2, 3, 4]
    assert [opt["japanese"] for opt in options] == [
        "昼ならＯＫ", "夕方ならＯＫ", "空いてない", ""]
    assert options[3]["segments"] == []

    last_speaker, last_dialogue = records[10], records[11]
    assert last_speaker["id"] == "evt_A_02:1:0"
    assert last_speaker["source_file"] == "evt_A_02.cg"
    assert last_dialogue["id"] == "evt_A_02:1:1"
    assert last_dialogue["speaker_ref"] == "なな"
    assert last_dialogue["control_codes"] == ["①Ｓ１", "①Ｓ２", "①ｎ", "①Ｓ３"]

    report = json.loads((out_dir / "extract_report.json").read_text(encoding="utf-8"))
    assert report["schema_version"] == 1
    assert report["generator"] == "tools/translate_extract.py"
    assert report["format"] == "json"
    assert report["output"] == "dialogues.json"
    assert report["output_bytes"] == json_path.stat().st_size
    assert report["packages"] == 2
    assert report["scripts_parsed"] == 2
    assert report["scripts_with_errors"] == 0
    assert report["records"] == 12
    assert report["commands"] == {
        "EVTSELMSGN": 1, "MSG": 1, "MSGD": 1, "MSGN": 2, "TELSELMSGN": 1}
    assert report["roles"] == {
        "dialogue": 4, "message": 1, "option": 4, "speaker": 3}
    assert report["speakers"] == {"なな": 2, "ナナ": 1}
    assert report["control_codes"] == {
        "①ｎ": 2, "①Ｓ１": 3, "①Ｓ２": 1, "①Ｓ３": 1, "②": 1}
    assert report["segments"]["line_break"] == 2
    assert report["segments"]["slot"] == 5
    assert report["segments"]["marker"] == 1
    assert report["fat_validation"] == {
        "ok": True, "entries_checked": 2, "mismatches": []}
    assert report["errors"] == []
    assert report["error_count"] == 0
    assert report["ok"] is True
    assert report["iso_mode"] == "ISO9660/2048"


def test_extract_jsonl_matches_json_and_is_deterministic(tmp_path: Path):
    iso_bytes, _ = _build_story_iso(_sample_packages())
    iso_path = _write_iso(tmp_path, iso_bytes)

    out_json = tmp_path / "json_out"
    out_jsonl = tmp_path / "jsonl_out"
    assert main(["--iso", str(iso_path), "--out", str(out_json), "--format", "json"]) == 0
    assert main(["--iso", str(iso_path), "--out", str(out_jsonl), "--format", "jsonl"]) == 0

    records_json = json.loads((out_json / "dialogues.json").read_text(encoding="utf-8"))
    lines = (out_jsonl / "dialogues.jsonl").read_text(encoding="utf-8").splitlines()
    records_jsonl = [json.loads(line) for line in lines]
    assert records_jsonl == records_json

    report = json.loads((out_jsonl / "extract_report.json").read_text(encoding="utf-8"))
    assert report["format"] == "jsonl"
    assert report["output"] == "dialogues.jsonl"
    assert report["records"] == len(lines)

    # Repetir produce exactamente el mismo JSON.
    out_again = tmp_path / "again"
    assert main(["--iso", str(iso_path), "--out", str(out_again), "--format", "json"]) == 0
    assert (out_again / "dialogues.json").read_bytes() == (
        out_json / "dialogues.json").read_bytes()


def test_extract_raw_2352_iso_matches_plain(tmp_path: Path):
    plain_bytes, _ = _build_story_iso(_sample_packages())
    raw_bytes, _ = _build_story_iso(_sample_packages(), raw_2352=True)
    assert len(raw_bytes) == len(plain_bytes) // SECTOR * 2352

    plain_path = _write_iso(tmp_path, plain_bytes, "plain.iso")
    raw_path = _write_iso(tmp_path, raw_bytes, "raw.iso")
    out_plain = tmp_path / "out_plain"
    out_raw = tmp_path / "out_raw"
    assert main(["--iso", str(plain_path), "--out", str(out_plain)]) == 0
    assert main(["--iso", str(raw_path), "--out", str(out_raw)]) == 0
    assert (out_raw / "dialogues.json").read_bytes() == (
        out_plain / "dialogues.json").read_bytes()
    report = json.loads((out_raw / "extract_report.json").read_text(encoding="utf-8"))
    assert report["iso_mode"] == "MODE2/2352"
    assert report["records"] == 12


def test_script_to_records_unknown_command_falls_back_to_text():
    script = parse_cg_bytes(b'FOO ( 0 ) "bar"\r\n', "z.cg")
    records = script_to_records(script, "z.cg", 123)
    assert len(records) == 1
    record = records[0]
    assert record["id"] == "z:1:0"
    assert record["command"] == "FOO"
    assert record["role"] == "text"
    assert record["speaker_ref"] is None
    assert record["offset"] == 123
    assert record["japanese"] == "bar"


# ---------------------------------------------------------------------------
# Errores no fatales: salida escrita, código 1
# ---------------------------------------------------------------------------
def test_structure_and_script_errors_write_output_and_return_1(tmp_path: Path, capsys):
    good = _package("G-01.cg", _cg_bytes([
        'MSGN 1 "なな" "hola①ｎmundo"',
        "EOF",
    ]))
    bad_syntax = _package("B-01.cg", _cg_bytes([
        'MSGN 2 "なな" "sin cerrar',
        "EOF",
    ]))
    bad_encoding = build_nkp([
        ("C-01.cg", b'MSGN 3 "a" "\x81\x00"\r\n'),
    ])
    missing_cg = build_nkp([("objtbl.bin", bytes(16))])
    packages = [
        ("G-01.nkp", good),
        ("B-01.nkp", bad_syntax),
        ("C-01.nkp", bad_encoding),
        ("N-01.nkp", missing_cg),
    ]
    iso_bytes, _ = _build_story_iso(packages)
    iso_path = _write_iso(tmp_path, iso_bytes)
    out_dir = tmp_path / "out"

    assert main(["--iso", str(iso_path), "--out", str(out_dir)]) == 1
    stdout = capsys.readouterr().out
    assert "errores:" in stdout
    assert "errores: 0" not in stdout

    # La salida se escribe pese a los errores: solo el script bueno aporta.
    records = json.loads((out_dir / "dialogues.json").read_text(encoding="utf-8"))
    assert [rec["id"] for rec in records] == ["G-01:1:0", "G-01:1:1"]

    report = json.loads((out_dir / "extract_report.json").read_text(encoding="utf-8"))
    assert report["ok"] is False
    assert report["records"] == 2
    assert report["scripts_parsed"] == 2  # G-01 y B-01 (con error de parseo)
    assert report["scripts_with_errors"] == 1
    assert report["error_count"] == len(report["errors"]) == 3
    joined = "\n".join(report["errors"])
    assert "B-01.nkp/B-01.cg" in joined and "línea 1" in joined
    assert "C-01.nkp/C-01.cg" in joined and "CP932" in joined
    assert "N-01.nkp: paquete sin entrada .cg" in joined
    assert report["fat_validation"]["ok"] is True


def test_fat_entry_mismatch_is_structure_error_and_uses_container(tmp_path: Path):
    packages = [("AAA.nkp", _package("AAA.cg", _cg_bytes([
        'MSGN 10 "ナナ" "uno"', "EOF"]))) ]
    # FAT con el mismo tamaño/layout pero nombre distinto (misma longitud).
    fat_packages = [("BBB.nkp", packages[0][1])]
    iso_bytes, _ = _build_story_iso(packages, fat_entries=fat_packages)
    iso_path = _write_iso(tmp_path, iso_bytes)
    out_dir = tmp_path / "out"

    assert main(["--iso", str(iso_path), "--out", str(out_dir)]) == 1
    records = json.loads((out_dir / "dialogues.json").read_text(encoding="utf-8"))
    assert [rec["id"] for rec in records] == ["AAA:1:0", "AAA:1:1"]
    report = json.loads((out_dir / "extract_report.json").read_text(encoding="utf-8"))
    assert report["fat_validation"]["ok"] is False
    assert report["fat_validation"]["entries_checked"] == 1
    assert report["fat_validation"]["mismatches"] == [
        "entrada 0: nombre FAT 'BBB.nkp' != contenedor 'AAA.nkp'"]
    assert any(err.startswith("FAT: entrada 0") for err in report["errors"])
    assert report["ok"] is False


# ---------------------------------------------------------------------------
# Errores fatales: código 2, sin salida
# ---------------------------------------------------------------------------
def _assert_fatal(tmp_path: Path, iso_path: Path, capsys, match: str) -> None:
    out_dir = tmp_path / "fatal_out"
    assert main(["--iso", str(iso_path), "--out", str(out_dir)]) == 2
    err = capsys.readouterr().err
    assert "error:" in err
    assert match in err
    assert not (out_dir / "dialogues.json").exists()
    assert not (out_dir / "extract_report.json").exists()


def test_fatal_missing_iso_and_missing_members(tmp_path: Path, capsys):
    _assert_fatal(tmp_path, tmp_path / "missing.iso", capsys, "no existe")

    iso_no_story = _write_iso(tmp_path, build_iso({
        ELF_PATH: _build_elf_with_fat(b"\x00" * 0x40),
    }), "nostory.iso")
    _assert_fatal(tmp_path, iso_no_story, capsys, "no encontrado")

    iso_no_elf = _write_iso(tmp_path, build_iso({
        ALLSC_PATH: build_nkp([]),
    }), "noelf.iso")
    _assert_fatal(tmp_path, iso_no_elf, capsys, "no encontrado")


def test_fatal_bad_elf_fat_and_bad_container(tmp_path: Path, capsys):
    # FAT en una dirección no mapeada por ningún PT_LOAD.
    elf_no_fat = build_elf32([{
        "offset": 0x100, "vaddr": 0x00100000, "filesz": 0x40,
        "memsz": 0x40, "flags": 5,
    }], payload_at={0x100: bytes(0x40)})
    iso_bad_fat_vaddr = _write_iso(tmp_path, build_iso({
        "SYSTEM.CNF": b"BOOT2 = cdrom0:\\SLPM_659.14;1\r\n",
        ELF_PATH: elf_no_fat,
        ALLSC_PATH: build_nkp([]),
    }), "bad_fat_vaddr.iso")
    _assert_fatal(tmp_path, iso_bad_fat_vaddr, capsys, "FAT NKP embebida")

    # FAT corrupta (magic inválido) en la dirección esperada.
    iso_bad_fat = _write_iso(tmp_path, build_iso({
        ELF_PATH: _build_elf_with_fat(b"XXXX" + bytes(0x40)),
        ALLSC_PATH: build_nkp([]),
    }), "bad_fat.iso")
    _assert_fatal(tmp_path, iso_bad_fat, capsys, "FAT NKP embebida")

    # Magic de contenedor ALLSC inválido.
    packages = _sample_packages()
    good_container = build_nkp(packages)
    bad_container = b"BAD!" + good_container[4:]
    iso_bad_container = _build_story_iso(packages, container=bad_container)[0]
    _assert_fatal(
        tmp_path, _write_iso(tmp_path, iso_bad_container, "bad_container.iso"),
        capsys, "magic")


def test_fatal_fat_header_mismatch(tmp_path: Path, capsys):
    packages = _sample_packages()
    container = build_nkp(packages)
    # FAT declara menos entradas que el contenedor.
    fat = build_nkp_fat(packages[:1], declared_size=len(container))
    iso_bytes = build_iso({
        "SYSTEM.CNF": b"BOOT2 = cdrom0:\\SLPM_659.14;1\r\n",
        ELF_PATH: _build_elf_with_fat(fat),
        ALLSC_PATH: container,
    })
    iso_path = _write_iso(tmp_path, iso_bytes)
    _assert_fatal(tmp_path, iso_path, capsys, "FAT: recuento 1 != cabecera ALLSC 2")

    # FAT con tamaño declarado distinto al del contenedor.
    fat_size = build_nkp_fat(packages, declared_size=len(container) + 0x10)
    iso_size = build_iso({
        ELF_PATH: _build_elf_with_fat(fat_size),
        ALLSC_PATH: container,
    })
    _assert_fatal(
        tmp_path, _write_iso(tmp_path, iso_size, "bad_size.iso"),
        capsys, "FAT: tamaño")

    # Contenedor cuyo tamaño declarado no coincide con el archivo ISO.
    bad_container = bytearray(container)
    struct.pack_into("<I", bad_container, 4, len(container) - 0x10)
    fat_ok = build_nkp_fat(packages, declared_size=len(bad_container))
    iso_trunc = build_iso({
        ELF_PATH: _build_elf_with_fat(fat_ok),
        ALLSC_PATH: bytes(bad_container),
    })
    _assert_fatal(
        tmp_path, _write_iso(tmp_path, iso_trunc, "trunc_container.iso"),
        capsys, "tamaño declarado")
