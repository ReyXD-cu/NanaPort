"""Tests unitarios de tools/parse_mwo3.py con overlays MWo3 sintéticos."""
from __future__ import annotations

import json

import pytest

from builders import build_elf32, build_mwo3
from parse_mwo3 import Mwo3Error, host_reserved_regions, main, parse_overlay


def _write(tmp_path, name="SHOP2R.BIN", **kwargs):
    path = tmp_path / name
    path.write_bytes(build_mwo3(**kwargs))
    return path


def test_valid_overlay_fields_and_consistency(tmp_path):
    path = _write(tmp_path, number=3, load=0x00B7F800, text_size=0x1230,
                  data_size=0x456, bss_size=0x789, name="SHOP2R")
    info = parse_overlay(path)
    assert info.consistent is True
    assert info.errors == []
    assert info.number == 3
    assert info.load == 0x00B7F800
    assert info.text_size == 0x1230
    assert info.data_size == 0x456
    assert info.bss_size == 0x789
    assert info.name == "SHOP2R"
    assert info.text_va == 0x00B7F800 + 0x40
    assert info.data_va == 0x00B7F800 + 0x40 + 0x1230
    assert info.bss_start == 0x00B7F800 + 0x40 + 0x1230 + 0x456
    assert info.bss_start_repeated == info.bss_start
    assert info.memsz == 0x40 + 0x1230 + 0x456 + 0x789
    assert info.file_size == 0x40 + 0x1230 + 0x456


@pytest.mark.parametrize(
    "kwargs,expected",
    [
        ({"number": 0}, "número de overlay 0"),
        ({"trailing": b"\x00"}, "tamaño de archivo"),
        ({"bss_start": 0x00B7F000}, "bss_start"),
        ({"bss_start_repeated": 0x00B7F900}, "repetido"),
    ],
)
def test_inconsistent_overlays_are_flagged(tmp_path, kwargs, expected):
    path = _write(tmp_path, **kwargs)
    info = parse_overlay(path)
    assert info.consistent is False
    assert any(expected in err for err in info.errors)


def test_name_field_stops_at_nul_and_is_latin1(tmp_path):
    raw = bytearray(build_mwo3(name="X"))
    raw[0x20:0x40] = b"OVL\xe9" + b"\x00" * 28
    path = tmp_path / "name.BIN"
    path.write_bytes(bytes(raw))
    info = parse_overlay(path)
    assert info.name == "OVLé"
    assert info.consistent is True


@pytest.mark.parametrize(
    "data,message",
    [
        (b"MWo3" + bytes(10), "más pequeño"),
        (b"NOPE" + bytes(0x3C), "magic"),
    ],
)
def test_parse_overlay_errors(tmp_path, data, message):
    path = tmp_path / "bad.BIN"
    path.write_bytes(data)
    with pytest.raises(Mwo3Error, match=message):
        parse_overlay(path)


def test_host_reserved_regions_only_zero_fill_loads(tmp_path):
    host = tmp_path / "host.elf"
    host.write_bytes(build_elf32([
        {"offset": 0, "vaddr": 0x00100000, "filesz": 0x100, "memsz": 0x200, "flags": 5},
        {"offset": 0, "vaddr": 0x00B7F800, "filesz": 0, "memsz": 0x2000, "flags": 6},
        {"offset": 0, "vaddr": 0x00B80000, "filesz": 0, "memsz": 0x2800, "flags": 6},
        {"offset": 0, "vaddr": 0x00B90000, "filesz": 0, "memsz": 0, "flags": 6},
    ]))
    assert host_reserved_regions(host) == [(0x00B7F800, 0x2000), (0x00B80000, 0x2800)]


def test_host_reserved_regions_rejects_invalid_elf(tmp_path):
    host = tmp_path / "bad.elf"
    host.write_bytes(b"not an elf")
    with pytest.raises(Mwo3Error, match="ELF32"):
        host_reserved_regions(host)

    elf64 = tmp_path / "elf64.bin"
    elf64.write_bytes(b"\x7fELF" + bytes([2, 1, 1]) + bytes(60))
    with pytest.raises(Mwo3Error, match="ELF32"):
        host_reserved_regions(elf64)


def test_cli_host_cross_check_and_json(tmp_path, capsys):
    memsz = 0x40 + 0x100 + 0x80 + 0x200
    ov_path = _write(tmp_path)
    host = tmp_path / "SLPM_TEST"
    host.write_bytes(build_elf32([
        {"offset": 0, "vaddr": 0x00B7F800, "filesz": 0, "memsz": memsz, "flags": 6},
        {"offset": 0, "vaddr": 0x00B7F900, "filesz": 0, "memsz": 0x1234, "flags": 6},
    ]))
    out_json = tmp_path / "mwo3.json"
    code = main([str(ov_path), "--host", str(host), "--json", str(out_json), "--check"])
    assert code == 0
    out = capsys.readouterr().out
    assert "1 overlay(s); 1 consistente(s)." in out
    assert "#1 (0x00B7F800+0x3C0)" in out
    assert "sin overlay en OVL/: slot #2" in out
    payload = json.loads(out_json.read_text(encoding="utf-8"))
    assert payload["overlays"][0]["name"] == "SHOP2R"
    assert payload["host_reserved"] == [
        {"vaddr": 0x00B7F800, "memsz": memsz},
        {"vaddr": 0x00B7F900, "memsz": 0x1234},
    ]


def test_cli_check_fails_and_errors_return_2(tmp_path, capsys):
    bad = _write(tmp_path, name="BAD.BIN", number=0)
    assert main([str(bad), "--check"]) == 1
    assert "ERR" in capsys.readouterr().out

    assert main([str(tmp_path / "missing.BIN")]) == 2
    assert "error:" in capsys.readouterr().err

    corrupt = tmp_path / "CORRUPT.BIN"
    corrupt.write_bytes(b"NOPE" + bytes(0x3C))
    assert main([str(corrupt)]) == 2
    assert "magic" in capsys.readouterr().err
