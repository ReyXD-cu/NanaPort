"""Tests unitarios de tools/functions_csv.py con listas Rizin sintéticas."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from functions_csv import COLUMNS, FunctionsCsvError, load_functions, main, rows_to_csv, function_row


def _sample_functions() -> list[dict]:
    return [
        {
            "offset": 1048816,
            "name": "fcn.001000f0",
            "size": 32,
            "realsz": 32,
            "type": "fcn",
            "calltype": "n32",
            "signature": "fcn.001000f0();",
            "cc": 1,
            "nargs": 0,
            "nlocals": 0,
            "stackframe": 0,
            "nbbs": 1,
            "ebbs": 1,
            "edges": 0,
            "loops": 0,
            "indegree": 1,
            "outdegree": 0,
            "is-pure": True,
            "noreturn": False,
            "callrefs": [{"from": 1, "to": 2, "type": "CALL"}],
            "dataxrefs": [],
            "codexrefs": [{"from": 1, "to": 2}, {"from": 3, "to": 4}],
        },
        {
            "offset": 0x0013B8B0,
            "name": "main",
        },
    ]


def _write_json(tmp_path: Path, payload: object, name: str = "functions.json") -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(payload), encoding="utf-8")
    return path


def test_function_row_flattens_fields_and_refs():
    row = function_row(_sample_functions()[0])
    assert list(row) == COLUMNS
    assert row["offset"] == "1048816"
    assert row["offset_hex"] == "0x001000F0"
    assert row["name"] == "fcn.001000f0"
    assert row["size"] == "32"
    assert row["is_pure"] == "true"
    assert row["noreturn"] == "false"
    assert row["callrefs"] == "1"
    assert row["dataxrefs"] == "0"
    assert row["codexrefs"] == "2"
    assert row["signature"] == "fcn.001000f0();"


def test_function_row_tolerates_missing_optional_fields():
    row = function_row({"offset": 0x0013B8B0, "name": "main"})
    assert row["offset_hex"] == "0x0013B8B0"
    assert row["size"] == ""
    assert row["signature"] == ""
    assert row["is_pure"] == ""
    assert row["noreturn"] == ""
    assert row["callrefs"] == ""
    assert list(row) == COLUMNS


def test_rows_to_csv_header_and_lf():
    text = rows_to_csv([function_row(f) for f in _sample_functions()])
    assert "\r\n" not in text
    lines = text.splitlines()
    assert lines[0] == ",".join(COLUMNS)
    assert len(lines) == 3
    parsed = list(csv.DictReader(lines))
    assert [r["name"] for r in parsed] == ["fcn.001000f0", "main"]


def test_load_functions_errors(tmp_path: Path):
    with pytest.raises(FunctionsCsvError, match="no se puede leer"):
        load_functions(tmp_path / "missing.json")

    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{", encoding="utf-8")
    with pytest.raises(FunctionsCsvError, match="JSON inválido"):
        load_functions(bad_json)

    with pytest.raises(FunctionsCsvError, match="lista"):
        load_functions(_write_json(tmp_path, {"offset": 1}))

    with pytest.raises(FunctionsCsvError, match="no es un objeto"):
        load_functions(_write_json(tmp_path, [1], "item.json"))

    with pytest.raises(FunctionsCsvError, match="sin 'offset' o 'name'"):
        load_functions(_write_json(tmp_path, [{"offset": 1}], "noname.json"))

    with pytest.raises(FunctionsCsvError, match="'offset' no entero"):
        load_functions(_write_json(tmp_path, [{"offset": "x", "name": "f"}], "bad_off.json"))


def test_cli_writes_file(tmp_path: Path, capsys):
    src = _write_json(tmp_path, _sample_functions())
    out = tmp_path / "nested" / "functions.csv"
    assert main([str(src), "--out", str(out)]) == 0
    assert f"2 funciones -> {out}" in capsys.readouterr().out
    assert out.read_bytes().endswith(b"\n")
    assert b"\r\n" not in out.read_bytes()
    rows = list(csv.DictReader(out.read_text(encoding="utf-8").splitlines()))
    assert [r["offset_hex"] for r in rows] == ["0x001000F0", "0x0013B8B0"]


def test_cli_stdout_and_errors(tmp_path: Path, capsys):
    src = _write_json(tmp_path, _sample_functions())
    assert main([str(src)]) == 0
    out = capsys.readouterr().out
    assert out.splitlines()[0] == ",".join(COLUMNS)
    assert len(out.splitlines()) == 3

    assert main([str(tmp_path / "missing.json"), "--out", str(tmp_path / "x.csv")]) == 2
    assert "error:" in capsys.readouterr().err
    assert not (tmp_path / "x.csv").exists()
