"""Tests unitarios de tools/translate_coverage.py (cobertura de traducción)."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from parse_cg import split_text_controls
from translate_coverage import (
    CSV_COLUMNS,
    CoverageError,
    build_report,
    coverage,
    main,
)
from translate_export import load_records


def _record(
    record_id: str,
    *,
    source_file: str = "evt_001.cg",
    line_no: int = 10,
    offset: int = 0x1000,
    command: str = "MSGN",
    role: str = "dialogue",
    string_index: int = 1,
    speaker_ref: str | None = "なな",
    japanese: str = "こんにちは",
    spanish: str = "",
    status: str = "pending",
) -> dict:
    segments = [
        {"kind": segment.kind, "text": segment.text}
        for segment in split_text_controls(japanese)
    ]
    return {
        "id": record_id,
        "source_file": source_file,
        "line_no": line_no,
        "offset": offset,
        "command": command,
        "role": role,
        "string_index": string_index,
        "speaker_ref": speaker_ref,
        "japanese": japanese,
        "segments": segments,
        "control_codes": [
            segment["text"] for segment in segments
            if segment["kind"] != "text"],
        "spanish": spanish,
        "status": status,
        "translator_notes": "",
        "reviewer_notes": "",
    }


def _sample_records() -> list[dict]:
    return [
        _record(
            "evt_001:1:0", line_no=1, role="speaker", string_index=0,
            speaker_ref=None, japanese="なな", spanish="Nana",
            status="translated"),
        _record(
            "evt_001:1:1", line_no=1, japanese="こんにちは", spanish="Hola",
            status="translated"),
        _record(
            "evt_A_02:5:0", source_file="evt_A_02.cg", line_no=5,
            command="EVTSELMSGN", role="option", string_index=1,
            speaker_ref="ナナ", japanese="はい", spanish="",
            status="pending"),
        _record(
            "evt_A_02:6:0", source_file="evt_A_02.cg", line_no=6,
            role="dialogue", string_index=1, speaker_ref="アキコ",
            japanese="またね", spanish="   ", status="translated"),
        _record(
            "evt_A_02:7:0", source_file="evt_A_02.cg", line_no=7,
            role="speaker", string_index=0, speaker_ref=None,
            japanese="ナナ", spanish="Nana", status="pending"),
    ]


def _write_jsonl(path: Path, records: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records)
        + "\n",
        encoding="utf-8", newline="\n")
    return path


def _write_json(path: Path, records: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(records, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    return path


# ---------------------------------------------------------------------------
# build_report
# ---------------------------------------------------------------------------
def test_build_report_counts_chapters_roles_and_speakers():
    report = build_report(_sample_records(), source="ws/dialogues.jsonl")

    assert report["schema_version"] == 1
    assert report["generator"] == "tools/translate_coverage.py"
    assert report["input"] == "ws/dialogues.jsonl"
    assert report["records_loaded"] == 5
    assert report["records_translated"] == 3
    assert report["records_missing"] == 2
    assert report["percent_translated"] == 60.0
    assert report["statuses"] == {"pending": 2, "translated": 3}
    assert report["roles"] == {"dialogue": 2, "option": 1, "speaker": 2}
    assert report["commands"] == {"EVTSELMSGN": 1, "MSGN": 4}
    assert report["status_conflicts"] == {
        "pending_with_text": 1,
        "nonpending_without_text": 1,
    }
    assert report["speakers"] == {
        "labels_total": 2,
        "labels_with_text": 2,
        "referenced_total": 3,
        "referenced_with_text": 2,
        "missing_referenced": ["アキコ"],
    }
    assert report["chapters"] == [
        {
            "source_file": "evt_001.cg",
            "total": 2,
            "translated": 2,
            "missing": 0,
            "percent": 100.0,
            "statuses": {"translated": 2},
        },
        {
            "source_file": "evt_A_02.cg",
            "total": 3,
            "translated": 1,
            "missing": 2,
            "percent": 33.33,
            "statuses": {"pending": 2, "translated": 1},
        },
    ]
    assert report["by_role"] == [
        {"role": "dialogue", "total": 2, "translated": 1,
         "missing": 1, "percent": 50.0},
        {"role": "option", "total": 1, "translated": 0,
         "missing": 1, "percent": 0.0},
        {"role": "speaker", "total": 2, "translated": 2,
         "missing": 0, "percent": 100.0},
    ]
    assert report["gates"] == {
        "require_complete": False,
        "min_coverage": None,
        "ok": True,
        "failures": [],
    }
    assert report["ok"] is True


def test_build_report_empty_workspace_is_error():
    with pytest.raises(CoverageError, match="no contiene registros"):
        build_report([])


def test_build_report_whitespace_only_is_missing():
    report = build_report([
        _record("a:1:0", spanish=" \n\t ", status="pending"),
        _record("a:2:0", spanish="\n", status="translated"),
    ])
    assert report["records_translated"] == 0
    assert report["records_missing"] == 2
    assert report["percent_translated"] == 0.0
    assert report["status_conflicts"] == {
        "pending_with_text": 0,
        "nonpending_without_text": 1,
    }
    assert report["speakers"]["missing_referenced"] == ["なな"]


def test_build_report_speaker_label_criteria():
    report = build_report([
        _record(
            "a:1:0", role="speaker", speaker_ref=None,
            japanese="", spanish="Vacío", status="translated"),
        _record(
            "a:2:0", role="speaker", speaker_ref=None,
            japanese="なな", spanish="   ", status="pending"),
        _record(
            "a:3:0", role="speaker", speaker_ref=None,
            japanese="ナナ", spanish="Nana", status="translated"),
        _record(
            "a:4:0", speaker_ref="", japanese="あ", spanish="A",
            status="translated"),
        _record(
            "a:5:0", speaker_ref="なな", japanese="い", spanish="B",
            status="translated"),
    ])
    assert report["speakers"] == {
        "labels_total": 2,
        "labels_with_text": 1,
        "referenced_total": 1,
        "referenced_with_text": 0,
        "missing_referenced": ["なな"],
    }


def test_build_report_gates_and_boundaries():
    records = _sample_records()

    passing = build_report(
        records, require_complete=False, min_coverage=60)
    assert passing["ok"] is True
    assert passing["gates"]["min_coverage"] == 60.0
    assert passing["gates"]["failures"] == []

    below = build_report(records, min_coverage=60.01)
    assert below["ok"] is False
    assert below["gates"]["ok"] is False
    assert below["gates"]["failures"] == [
        "cobertura 60.00 % por debajo del mínimo 60.01 %"]

    incomplete = build_report(records, require_complete=True)
    assert incomplete["ok"] is False
    assert incomplete["gates"]["require_complete"] is True
    assert incomplete["gates"]["failures"] == [
        "faltan 2 traducción(es) de 5 registro(s)"]

    both = build_report(records, require_complete=True, min_coverage=80)
    assert len(both["gates"]["failures"]) == 2
    assert both["records_translated"] == 3

    complete = build_report([
        _record("a:1:0", spanish="A", status="translated"),
    ], require_complete=True, min_coverage=100)
    assert complete["ok"] is True
    assert complete["percent_translated"] == 100.0


@pytest.mark.parametrize(
    "value",
    [-0.01, 100.01, float("nan"), float("inf"), float("-inf"), True, "50"],
)
def test_build_report_rejects_invalid_min_coverage(value):
    with pytest.raises(CoverageError, match="min_coverage inválido"):
        build_report(_sample_records(), min_coverage=value)


def test_build_report_zero_and_integer_min_coverage():
    report = build_report(_sample_records(), min_coverage=0)
    assert report["gates"]["min_coverage"] == 0.0
    assert report["ok"] is True

    report = build_report(
        [_record("a:1:0", spanish="", status="pending")],
        min_coverage=0)
    assert report["ok"] is True
    assert report["percent_translated"] == 0.0


# ---------------------------------------------------------------------------
# Escritura y CLI
# ---------------------------------------------------------------------------
def test_coverage_writes_report_atomically_and_deterministically(tmp_path: Path):
    workspace = tmp_path / "ws"
    source = _write_jsonl(workspace / "dialogues.jsonl", _sample_records())
    original = source.read_bytes()

    report = coverage(workspace)
    report_path = workspace / "coverage_report.json"

    assert report["ok"] is True
    assert report["report"] == str(report_path)
    assert report["csv"] is None
    assert report["input"] == str(source)
    assert report_path.is_file()

    raw = report_path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    saved = json.loads(raw.decode("utf-8"))
    assert saved == report
    assert saved["records_loaded"] == 5
    assert source.read_bytes() == original
    assert load_records(source) == _sample_records()

    # Segunda ejecución sobre la misma ruta: bytes idénticos.
    coverage(workspace)
    assert report_path.read_bytes() == raw


def test_coverage_writes_chapter_csv_and_quotes_fields(tmp_path: Path):
    workspace = tmp_path / "ws"
    records = _sample_records()
    records[0]["source_file"] = "evt,001.cg"
    records[1]["source_file"] = "evt,001.cg"
    _write_jsonl(workspace / "dialogues.jsonl", records)
    csv_path = tmp_path / "out" / "coverage.csv"
    report_path = tmp_path / "out" / "coverage.json"

    report = coverage(workspace, out_path=report_path, csv_path=csv_path)
    assert report["ok"] is True
    assert report["report"] == str(report_path)
    assert report["csv"] == str(csv_path)

    raw = csv_path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    rows = list(csv.reader(raw.decode("utf-8").splitlines()))
    assert tuple(rows[0]) == CSV_COLUMNS
    assert rows[0] == [
        "source_file", "total", "translated", "missing", "percent",
        "status_pending", "status_translated", "status_reviewed",
        "status_approved",
    ]
    # Orden alfabético por source_file; el campo con coma va entrecomillado.
    assert raw.decode("utf-8").splitlines()[1].startswith('"evt,001.cg"')
    assert rows[1] == [
        "evt,001.cg", "2", "2", "0", "100.00", "0", "2", "0", "0",
    ]
    assert rows[2] == [
        "evt_A_02.cg", "3", "1", "2", "33.33", "2", "1", "0", "0",
    ]

    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["csv"] == str(csv_path)
    assert saved["chapters"][0]["source_file"] == "evt,001.cg"


def test_coverage_accepts_json_bom_and_sniffs_unknown_extension(
        tmp_path: Path):
    workspace = tmp_path / "ws"
    source = _write_json(workspace / "dialogues.json", _sample_records())
    source.write_bytes(b"\xef\xbb\xbf" + source.read_bytes())
    report = coverage(workspace)
    assert report["ok"] is True
    assert report["input"] == str(source)
    assert report["records_loaded"] == 5

    other = tmp_path / "data.txt"
    other.write_text(
        json.dumps(_sample_records(), ensure_ascii=False),
        encoding="utf-8")
    report = coverage(workspace, input_path=other,
                      out_path=tmp_path / "out.json")
    assert report["ok"] is True
    assert report["input"] == str(other)
    assert report["records_loaded"] == 5


def test_coverage_gate_failure_still_writes_reports(tmp_path: Path):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", _sample_records())
    report_path = tmp_path / "coverage.json"
    csv_path = tmp_path / "coverage.csv"

    report = coverage(
        workspace, out_path=report_path, csv_path=csv_path,
        require_complete=True, min_coverage=80)
    assert report["ok"] is False
    assert len(report["gates"]["failures"]) == 2
    assert report_path.is_file()
    assert csv_path.is_file()
    saved = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved["ok"] is False
    assert saved["gates"]["failures"] == report["gates"]["failures"]


def test_coverage_path_collisions_and_fatal_errors(tmp_path: Path):
    workspace = tmp_path / "ws"
    source = _write_jsonl(workspace / "dialogues.jsonl", _sample_records())

    with pytest.raises(CoverageError, match="no puede coincidir"):
        coverage(workspace, out_path=source)
    with pytest.raises(CoverageError, match="no puede coincidir"):
        coverage(workspace, csv_path=source)
    with pytest.raises(CoverageError, match="no puede coincidir"):
        coverage(workspace, out_path=tmp_path / "same",
                 csv_path=tmp_path / "same")

    with pytest.raises(CoverageError, match="no se encontró"):
        coverage(tmp_path / "missing")

    duplicate = tmp_path / "dup"
    records = _sample_records()
    _write_jsonl(duplicate / "dialogues.jsonl", records + [records[0]])
    with pytest.raises(CoverageError, match="id duplicado"):
        coverage(duplicate)

    empty = tmp_path / "empty"
    _write_jsonl(empty / "dialogues.jsonl", [])
    with pytest.raises(CoverageError, match="no contiene registros"):
        coverage(empty)

    invalid_utf8 = tmp_path / "latin.jsonl"
    invalid_utf8.write_bytes(b'{"id": "\xff"}\n')
    with pytest.raises(CoverageError, match="UTF-8"):
        coverage(workspace, input_path=invalid_utf8)

    dest_dir = tmp_path / "destino.json"
    dest_dir.mkdir()
    with pytest.raises(OSError):
        coverage(workspace, out_path=dest_dir)
    assert not (tmp_path / "destino.json.part").exists()
    assert dest_dir.is_dir()

    csv_dir = tmp_path / "destino.csv"
    csv_dir.mkdir()
    with pytest.raises(OSError):
        coverage(workspace, csv_path=csv_dir)
    assert not (tmp_path / "destino.csv.part").exists()
    assert csv_dir.is_dir()


def test_cli_success_and_gates(tmp_path: Path, capsys):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", _sample_records())

    assert main(["--workspace", str(workspace)]) == 0
    stdout = capsys.readouterr().out
    assert "Cobertura: 3 de 5 registro(s) (60.00 %); 2 sin traducir." in stdout
    assert "Por rol: dialogue=1/2, option=0/1, speaker=2/2" in stdout
    assert "Hablantes: 2/3 referenciados traducidos; 2/2 etiquetas con texto." in stdout
    assert f"Informe: {workspace / 'coverage_report.json'}" in stdout
    assert "CSV:" not in stdout

    assert main([
        "--workspace", str(workspace), "--min-coverage", "60",
    ]) == 0
    stdout = capsys.readouterr().out
    assert "Cobertura: 3 de 5" in stdout

    assert main([
        "--workspace", str(workspace), "--require-complete",
    ]) == 1
    captured = capsys.readouterr()
    assert "Cobertura: 3 de 5" in captured.out
    assert "gate: faltan 2 traducción(es) de 5 registro(s)" in captured.err

    assert main([
        "--workspace", str(workspace), "--min-coverage", "80",
    ]) == 1
    captured = capsys.readouterr()
    assert "gate: cobertura 60.00 % por debajo del mínimo 80 %" in captured.err

    csv_path = tmp_path / "capitulos.csv"
    out_path = tmp_path / "informe.json"
    assert main([
        "--workspace", str(workspace), "--csv", str(csv_path),
        "--out", str(out_path),
    ]) == 0
    stdout = capsys.readouterr().out
    assert f"Informe: {out_path}" in stdout
    assert f"CSV: {csv_path}" in stdout
    assert csv_path.is_file()
    assert json.loads(out_path.read_text(encoding="utf-8"))["ok"] is True


def test_cli_fatal_errors(tmp_path: Path, capsys):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", _sample_records())

    assert main(["--workspace", str(tmp_path / "missing")]) == 2
    captured = capsys.readouterr()
    assert "error:" in captured.err
    assert "no se encontró" in captured.err

    assert main([
        "--workspace", str(workspace), "--min-coverage", "101",
    ]) == 2
    captured = capsys.readouterr()
    assert "min_coverage inválido" in captured.err

    assert main([
        "--workspace", str(workspace), "--min-coverage", "nan",
    ]) == 2
    captured = capsys.readouterr()
    assert "min_coverage inválido" in captured.err

    with pytest.raises(SystemExit) as exc:
        main(["--workspace", str(workspace), "--min-coverage", "abc"])
    assert exc.value.code == 2
    capsys.readouterr()

    with pytest.raises(SystemExit) as exc:
        main(["--workspace", str(workspace), "--formato", "x"])
    assert exc.value.code == 2
    capsys.readouterr()
