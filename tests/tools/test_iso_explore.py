"""Tests unitarios de tools/iso_explore.py con imágenes ISO 9660 sintéticas."""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

import pytest

from builders import SECTOR, build_iso
from iso_explore import IsoError, IsoImage, main, safe_relative

FILES = {
    "SYSTEM.CNF": b"BOOT2 = cdrom0:\\SLPM_659.14;1\r\nVER = 1.00\r\nVMODE = NTSC\r\n",
    "SLPM_659.14": b"\x7fELF" + b"\x00" * 60,
    "OVL/SHOP2R.BIN": b"MWo3" + b"\x01" * 92,
    "STORY/ALLSC.NKP": b"NKP\x1a" + b"\x02" * 60,
    "RWA/RWA_SE1.NKP": b"NKP\x1a" + b"\x03" * 76,
}

EXPECTED_RECORDS = [
    "/OVL",
    "/OVL/SHOP2R.BIN",
    "/RWA",
    "/RWA/RWA_SE1.NKP",
    "/SLPM_659.14",
    "/STORY",
    "/STORY/ALLSC.NKP",
    "/SYSTEM.CNF",
]


def _write_iso(tmp_path: Path, files: dict[str, bytes] | None = None, **kwargs) -> Path:
    path = tmp_path / "test.iso"
    path.write_bytes(build_iso(FILES if files is None else files, **kwargs))
    return path


def _wrap_mode1(iso: bytes) -> bytes:
    """Envuelve sectores 2048 en tramas MODE1/2352 (16 cabecera + 2048 + 288)."""
    header = b"\x00" + b"\xff" * 10 + b"\x00" + bytes([0, 2, 0, 1])
    return b"".join(
        header + iso[offset:offset + SECTOR] + bytes(288)
        for offset in range(0, len(iso), SECTOR)
    )


# ---------------------------------------------------------------------------
# Lectura de la ISO 9660
# ---------------------------------------------------------------------------
def test_plain_iso_volume_system_cnf_and_walk(tmp_path: Path):
    path = _write_iso(tmp_path)
    with IsoImage(path) as iso:
        assert iso.mode == "ISO9660/2048"
        assert iso.sector_size == SECTOR
        assert iso.user_offset == 0
        assert iso.file_size == path.stat().st_size
        assert iso.volume["volume_id"] == "NANA_TEST"
        assert iso.volume["system_id"] == "PLAYSTATION"
        assert iso.volume["volume_space_size"] == iso.file_size // SECTOR
        assert iso.system_cnf == {
            "BOOT2": "cdrom0:\\SLPM_659.14;1",
            "VER": "1.00",
            "VMODE": "NTSC",
        }
        records = iso.walk()
        assert [rec.path for rec in records] == EXPECTED_RECORDS
        assert sorted(rec.path for rec in records if rec.is_dir) == [
            "/OVL", "/RWA", "/STORY",
        ]
        assert all(rec.size == SECTOR for rec in records if rec.is_dir)
        for rec in records:
            if not rec.is_dir:
                assert rec.size == len(FILES[rec.path.lstrip("/")])


def test_find_case_insensitive_and_read_file(tmp_path: Path):
    with IsoImage(_write_iso(tmp_path)) as iso:
        rec = iso.find("story/allsc.nkp")
        assert rec.path == "/STORY/ALLSC.NKP"
        assert iso.read_file(rec) == FILES["STORY/ALLSC.NKP"]

        rec2 = iso.find("/SYSTEM.CNF")
        assert iso.read_file(rec2) == FILES["SYSTEM.CNF"]

        with pytest.raises(IsoError, match="archivo no encontrado"):
            iso.find("NO_EXISTE.BIN")


def test_missing_system_cnf_yields_empty_dict(tmp_path: Path):
    path = _write_iso(tmp_path, {"SLPM_659.14": b"\x7fELF" + b"\x00" * 60})
    with IsoImage(path) as iso:
        assert iso.system_cnf == {}
        assert [rec.path for rec in iso.walk()] == ["/SLPM_659.14"]


def test_read_errors_on_bad_sectors_and_directory(tmp_path: Path):
    with IsoImage(_write_iso(tmp_path)) as iso:
        with pytest.raises(IsoError, match="sector inválido"):
            iso.read_sectors(-1, 1)
        with pytest.raises(IsoError, match="sector inválido"):
            iso.read_sectors(0, -1)
        directory = next(rec for rec in iso.walk() if rec.is_dir)
        with pytest.raises(IsoError, match="es un directorio"):
            iso.read_file(directory)


# ---------------------------------------------------------------------------
# Volcados MODE2/2352 y MODE1/2352
# ---------------------------------------------------------------------------
def test_mode2_2352_dump(tmp_path: Path):
    path = _write_iso(tmp_path, raw_2352=True)
    assert path.stat().st_size % 2352 == 0
    with IsoImage(path) as iso:
        assert iso.mode == "MODE2/2352"
        assert iso.sector_size == 2352
        assert iso.user_offset == 24
        assert iso.volume["volume_id"] == "NANA_TEST"
        assert iso.system_cnf["BOOT2"] == "cdrom0:\\SLPM_659.14;1"
        assert [rec.path for rec in iso.walk()] == EXPECTED_RECORDS
        for name, expected in FILES.items():
            assert iso.read_file(iso.find(name)) == expected


def test_mode1_2352_dump(tmp_path: Path):
    plain = build_iso(FILES)
    path = tmp_path / "mode1.iso"
    path.write_bytes(_wrap_mode1(plain))
    with IsoImage(path) as iso:
        assert iso.mode == "MODE1/2352"
        assert iso.sector_size == 2352
        assert iso.user_offset == 16
        assert iso.read_file(iso.find("SYSTEM.CNF")) == FILES["SYSTEM.CNF"]
        assert [rec.path for rec in iso.walk()] == EXPECTED_RECORDS


# ---------------------------------------------------------------------------
# Errores de apertura y rutas seguras
# ---------------------------------------------------------------------------
def test_open_errors(tmp_path: Path):
    with pytest.raises(IsoError, match="no existe"):
        IsoImage(tmp_path / "missing.iso")

    garbage = tmp_path / "garbage.bin"
    garbage.write_bytes(bytes(100))
    with pytest.raises(IsoError, match="tamaño de imagen incompatible"):
        IsoImage(garbage)

    zeros = tmp_path / "zeros.iso"
    zeros.write_bytes(bytes(SECTOR * 20))
    with pytest.raises(IsoError, match="tamaño de imagen incompatible"):
        IsoImage(zeros)


def test_safe_relative_filters_and_rejects(tmp_path: Path):
    assert safe_relative("/SYSTEM.CNF") == Path("SYSTEM.CNF")
    assert safe_relative("STORY/ALLSC.NKP") == Path("STORY/ALLSC.NKP")
    assert safe_relative("A\\B.CNF") == Path("A/B.CNF")
    assert safe_relative("./A/./B") == Path("A/B")

    for bad in ("", ".", "..", "../evil", "A/../../evil", "C:/evil", "A/B:1"):
        with pytest.raises(IsoError, match="no permitida"):
            safe_relative(bad)


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def test_cli_info(tmp_path: Path, capsys):
    path = _write_iso(tmp_path)
    assert main(["--iso", str(path), "--info"]) == 0
    out = capsys.readouterr().out
    assert "Modo        : ISO9660/2048" in out
    assert "Volumen     : 'NANA_TEST'  sistema='PLAYSTATION'" in out
    assert "SYSTEM.CNF  : BOOT2=cdrom0:\\SLPM_659.14;1  VER=1.00  VMODE=NTSC" in out
    assert "Contenido   : 5 archivos en 3 directorios" in out


def test_cli_list_plain_and_json(tmp_path: Path, capsys):
    path = _write_iso(tmp_path)
    assert main(["--iso", str(path), "--list"]) == 0
    lines = capsys.readouterr().out.strip().splitlines()
    assert len(lines) == len(EXPECTED_RECORDS)
    assert any(line.startswith("/OVL") and "<dir>" in line for line in lines)
    assert any(
        line.startswith("/STORY/ALLSC.NKP") and str(len(FILES["STORY/ALLSC.NKP"])) in line
        for line in lines
    )

    assert main(["--iso", str(path), "--list", "--json"]) == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["mode"] == "ISO9660/2048"
    assert payload["volume"]["volume_id"] == "NANA_TEST"
    assert payload["system_cnf"]["VER"] == "1.00"
    assert [rec["path"] for rec in payload["records"]] == EXPECTED_RECORDS
    system = next(rec for rec in payload["records"] if rec["path"] == "/SYSTEM.CNF")
    assert system["size"] == len(FILES["SYSTEM.CNF"])
    assert system["is_dir"] is False


def test_cli_extract_repeat_and_force(tmp_path: Path, capsys):
    path = _write_iso(tmp_path)
    out_dir = tmp_path / "out"

    code = main([
        "--iso", str(path), "--extract", "SYSTEM.CNF", "story/allsc.nkp",
        "--out", str(out_dir),
    ])
    assert code == 0
    out = capsys.readouterr().out
    assert "+ SYSTEM.CNF" in out
    assert f"+ {Path('STORY/ALLSC.NKP')}" in out
    assert "2 archivo(s) extraído(s)" in out
    assert (out_dir / "SYSTEM.CNF").read_bytes() == FILES["SYSTEM.CNF"]
    assert (out_dir / "STORY" / "ALLSC.NKP").read_bytes() == FILES["STORY/ALLSC.NKP"]

    # Repetir sin --force: mismo tamaño, se omite.
    assert main([
        "--iso", str(path), "--extract", "SYSTEM.CNF", "--out", str(out_dir),
    ]) == 0
    out = capsys.readouterr().out
    assert "= SYSTEM.CNF" in out
    assert "0 archivo(s) extraído(s)" in out

    # Un archivo existente de distinto tamaño exige --force.
    (out_dir / "SYSTEM.CNF").write_bytes(b"x")
    code = main(["--iso", str(path), "--extract", "SYSTEM.CNF", "--out", str(out_dir)])
    assert code == 2
    captured = capsys.readouterr()
    assert "el destino existe y difiere" in captured.err
    assert (out_dir / "SYSTEM.CNF").read_bytes() == b"x"

    code = main([
        "--iso", str(path), "--extract", "SYSTEM.CNF", "--out", str(out_dir), "--force",
    ])
    assert code == 0
    assert "1 archivo(s) extraído(s)" in capsys.readouterr().out
    assert (out_dir / "SYSTEM.CNF").read_bytes() == FILES["SYSTEM.CNF"]


def test_cli_verify_sha256_and_size(tmp_path: Path, capsys):
    path = _write_iso(tmp_path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()

    assert main(["--iso", str(path), "--verify-sha256", digest]) == 0
    assert f"sha256 OK: {digest}" in capsys.readouterr().out

    assert main(["--iso", str(path), "--verify-sha256", "0" * 64]) == 1
    out = capsys.readouterr().out
    assert "sha256 MISMATCH" in out
    assert "esperado:" in out

    # Sin valor usa el hash esperado del juego: la ISO sintética no coincide.
    assert main(["--iso", str(path), "--verify-sha256"]) == 1
    assert "sha256 MISMATCH" in capsys.readouterr().out

    assert main(["--iso", str(path), "--verify-sha256", digest, "--size-only"]) == 1
    out = capsys.readouterr().out
    assert "tamaño MISMATCH" in out
    assert f"{path.stat().st_size:,}" in out


def test_cli_fatal_error_returns_2(tmp_path: Path, capsys):
    assert main(["--iso", str(tmp_path / "missing.iso"), "--info"]) == 2
    err = capsys.readouterr().err
    assert "error:" in err
    assert "no existe" in err

    garbage = tmp_path / "garbage.bin"
    garbage.write_bytes(bytes(100))
    assert main(["--iso", str(garbage), "--list"]) == 2
    assert "tamaño de imagen incompatible" in capsys.readouterr().err
