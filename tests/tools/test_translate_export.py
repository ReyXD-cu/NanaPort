"""Tests unitarios de tools/translate_export.py (exportación CSV/PO, esquema 1)."""
from __future__ import annotations

import csv
import json
import re
from pathlib import Path

import pytest

from parse_cg import parse_cg_bytes, split_text_controls
from translate_export import (
    CSV_COLUMNS,
    ExportError,
    export,
    filter_records,
    load_records,
    main,
    validate_record,
)
from translate_extract import script_to_records

PO_ENTRY_RE = re.compile(
    r'^#\. (?P<meta>.+)\n'
    r'^#: (?P<ref>.+)\n'
    r'^msgctxt "(?P<ctx>(?:[^"\\]|\\.)*)"\n'
    r'^msgid "(?P<msgid>(?:[^"\\]|\\.)*)"\n'
    r'^msgstr "(?P<msgstr>(?:[^"\\]|\\.)*)"$',
    re.MULTILINE,
)
PO_ESCAPES = {"\\\\": "\\", '\\"': '"', "\\n": "\n", "\\r": "\r", "\\t": "\t"}


def _po_unescape(text: str) -> str:
    def repl(match: re.Match[str]) -> str:
        token = match.group(0)
        if token in PO_ESCAPES:
            return PO_ESCAPES[token]
        if len(token) == 4 and token[1:].isdigit():
            return chr(int(token[1:], 8))
        raise AssertionError(f"escape PO inesperado: {token!r}")

    return re.sub(r'\\(?:["\\ntr]|[0-7]{3})', repl, text)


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
    translator_notes: str = "",
    reviewer_notes: str = "",
) -> dict:
    segments = [
        {"kind": seg.kind, "text": seg.text}
        for seg in split_text_controls(japanese)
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
            seg["text"] for seg in segments if seg["kind"] != "text"],
        "spanish": spanish,
        "status": status,
        "translator_notes": translator_notes,
        "reviewer_notes": reviewer_notes,
    }


def _sample_records() -> list[dict]:
    return [
        _record(
            "evt_001:1:0", line_no=1, offset=0x100,
            role="speaker", string_index=0, speaker_ref=None,
            japanese="なな",
        ),
        _record(
            "evt_001:1:1", line_no=1, offset=0x120,
            japanese="ねえ、知ってる？①ｎこの街で一番高いビル…②",
            spanish="¿Sabes una cosa?\nEl edificio más alto…",
            status="translated",
        ),
        _record(
            "evt_001:5:0", line_no=5, offset=0x140,
            command="EVTSELMSGN", role="option", string_index=1,
            speaker_ref="ナナ", japanese="昼ならＯＫ",
        ),
        _record(
            "evt_A_02:9:1", source_file="evt_A_02.cg", line_no=9,
            offset=0x2AB0, command="MSG", role="message", string_index=0,
            speaker_ref=None,
            japanese='「引用」と, "coma"\\barra\ttab',
            translator_notes="nota, con coma",
            reviewer_notes="revisar «estilo»",
        ),
        _record(
            "evt_A_02:12:0", source_file="evt_A_02.cg", line_no=12,
            offset=0x2C00, command="MSGD", role="dialogue", string_index=0,
            speaker_ref=None, japanese="", status="reviewed",
        ),
    ]


def _write_json(path: Path, data) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(data, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n")
    return path


def _write_jsonl(path: Path, records: list[dict], *, blank_line: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    lines = [json.dumps(rec, ensure_ascii=False) for rec in records]
    if blank_line:
        lines.insert(1, "")
    path.write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    return path


# ---------------------------------------------------------------------------
# Validación del esquema 1
# ---------------------------------------------------------------------------
def test_validate_record_accepts_schema_and_rejects_bad_fields():
    record = _record("a:1:0")
    assert validate_record(record, "a:1:0") is record

    missing = dict(record)
    del missing["japanese"]
    with pytest.raises(ExportError, match="falta el campo obligatorio 'japanese'"):
        validate_record(missing, "x")

    with pytest.raises(ExportError, match="objeto JSON"):
        validate_record(["no", "objeto"], "x")

    cases = [
        ({"id": ""}, "'id'"),
        ({"source_file": ""}, "'source_file'"),
        ({"command": ""}, "'command'"),
        ({"line_no": 0}, "'line_no'"),
        ({"line_no": True}, "'line_no'"),
        ({"line_no": "1"}, "'line_no'"),
        ({"offset": -1}, "'offset'"),
        ({"offset": 1.5}, "'offset'"),
        ({"string_index": -2}, "'string_index'"),
        ({"string_index": False}, "'string_index'"),
        ({"role": "otro"}, "'role' inválido"),
        ({"status": "done"}, "'status' inválido"),
        ({"speaker_ref": 123}, "'speaker_ref'"),
        ({"japanese": 123}, "'japanese'"),
        ({"spanish": None}, "'spanish'"),
        ({"translator_notes": 5}, "'translator_notes'"),
        ({"reviewer_notes": []}, "'reviewer_notes'"),
        ({"segments": "texto"}, "'segments'"),
        ({"segments": ["texto"]}, "segments[0]"),
        ({"segments": [{"kind": "text"}]}, "segments[0].text"),
        ({"control_codes": "①ｎ"}, "'control_codes'"),
        ({"control_codes": ["①ｎ", 2]}, "'control_codes'"),
    ]
    for patch, match in cases:
        bad = dict(record)
        bad.update(patch)
        with pytest.raises(ExportError, match=re.escape(match)):
            validate_record(bad, "x")


def test_schema_matches_translate_extract_output(tmp_path: Path):
    raw = (
        'MSGN 1 "なな" "あ①ｎい②"\r\n'
        'MSG ( 0 ) "①Ｓ１、空いてる？"\r\n'
        'EVTSELMSGN ( 3 ) ( 1 ) 8237 "ナナ" "昼" "夜" ""\r\n'
        "EOF\r\n"
    ).encode("cp932")
    records = script_to_records(parse_cg_bytes(raw, "T-01.cg"), "T-01.cg", 0x40)
    assert len(records) == 7
    for record in records:
        validate_record(record, record["id"])
    out = _write_jsonl(tmp_path / "ws" / "dialogues.jsonl", records)
    workspace = out.parent
    report = export(workspace, "csv")
    assert report["records_loaded"] == report["records_exported"] == 7
    assert report["roles"] == {
        "dialogue": 1, "message": 1, "option": 3, "speaker": 2}


# ---------------------------------------------------------------------------
# Carga JSON / JSONL
# ---------------------------------------------------------------------------
def test_load_records_json_jsonl_sniffing_and_bom(tmp_path: Path):
    records = _sample_records()
    json_path = _write_json(tmp_path / "a.json", records)
    jsonl_path = _write_jsonl(tmp_path / "b.jsonl", records, blank_line=True)
    assert load_records(json_path) == records
    assert load_records(jsonl_path) == records

    # BOM tolerado en la entrada (la salida siempre se escribe sin BOM).
    bom_path = tmp_path / "bom.json"
    bom_path.write_bytes(b"\xef\xbb\xbf" + json_path.read_bytes())
    assert load_records(bom_path) == records

    # Sufijo desconocido: se detecta matriz JSON o JSONL por el contenido.
    sniff_json = tmp_path / "data.txt"
    sniff_json.write_text(json.dumps(records, ensure_ascii=False), encoding="utf-8")
    assert load_records(sniff_json) == records
    sniff_jsonl = tmp_path / "data.ndjson"
    sniff_jsonl.write_text(
        "\n".join(json.dumps(r, ensure_ascii=False) for r in records) + "\n",
        encoding="utf-8")
    assert load_records(sniff_jsonl) == records

    evidence_path = tmp_path / "cropped.jsonl"
    evidence_path.write_text('{"id": "a"}\n', encoding="utf-8")
    assert validate_record(load_records(tmp_path / "a.json")[0], "x")["id"] == (
        "evt_001:1:0")


def test_load_records_errors(tmp_path: Path):
    with pytest.raises(ExportError, match="no existe") as exc:
        load_records(tmp_path / "falta.json")
    assert "falta.json" in str(exc.value)

    with pytest.raises(ExportError, match="no es un archivo"):
        load_records(tmp_path)

    bad_json = tmp_path / "bad.json"
    bad_json.write_text('[\n  {"id": }\n]\n', encoding="utf-8")
    with pytest.raises(ExportError, match=r"bad\.json:2:\d+: JSON inválido"):
        load_records(bad_json)

    not_list = _write_json(tmp_path / "obj.json", {"records": []})
    with pytest.raises(ExportError, match="matriz JSON"):
        load_records(not_list)

    bad_jsonl = tmp_path / "bad.jsonl"
    bad_jsonl.write_text(
        json.dumps(_record("a:1:0"), ensure_ascii=False) + "\n{\n",
        encoding="utf-8")
    with pytest.raises(ExportError, match=r"bad\.jsonl:2: JSON inválido"):
        load_records(bad_jsonl)

    empty = tmp_path / "empty.json"
    empty.write_text("[]\n", encoding="utf-8")
    assert load_records(empty) == []

    duplicated = _write_json(
        tmp_path / "dup.json", [_record("a:1:0"), _record("a:1:0")])
    with pytest.raises(ExportError, match="id duplicado 'a:1:0'"):
        load_records(duplicated)

    invalid_utf8 = tmp_path / "latin.jsonl"
    invalid_utf8.write_bytes(b'{"id": "\xff"}\n')
    with pytest.raises(ExportError, match="UTF-8"):
        load_records(invalid_utf8)


# ---------------------------------------------------------------------------
# Filtros
# ---------------------------------------------------------------------------
def test_filter_records_by_chapter_and_role():
    records = _sample_records()
    assert [r["id"] for r in filter_records(records, chapters=["evt_001"])] == [
        "evt_001:1:0", "evt_001:1:1", "evt_001:5:0"]
    assert [r["id"] for r in filter_records(
        records, chapters=["evt_001.cg"])] == [
        "evt_001:1:0", "evt_001:1:1", "evt_001:5:0"]
    # Capítulos y roles repetidos se deduplican.
    assert [r["id"] for r in filter_records(
        records, chapters=["evt_A_02", "evt_A_02.cg"],
        roles=["message", "message"])] == ["evt_A_02:9:1"]
    assert [r["id"] for r in filter_records(
        records, chapters=["evt_001"], roles=["option"])] == [
        "evt_001:5:0"]
    assert [r["id"] for r in filter_records(
        records, roles=["speaker", "option"])] == [
        "evt_001:1:0", "evt_001:5:0"]

    with pytest.raises(ExportError, match="capítulo\\(s\\) sin registros: nope"):
        filter_records(records, chapters=["evt_001", "nope"])
    with pytest.raises(ExportError, match="rol desconocido 'otro'"):
        filter_records(records, roles=["otro"])
    with pytest.raises(ExportError, match="no hay registros que exportar"):
        filter_records(records, chapters=["evt_A_02"], roles=["speaker"])
    with pytest.raises(ExportError, match="capítulo\\(s\\) sin registros: evt_001"):
        filter_records([], chapters=["evt_001"])
    with pytest.raises(ExportError, match="no hay registros que exportar"):
        filter_records([])


# ---------------------------------------------------------------------------
# CSV
# ---------------------------------------------------------------------------
def test_export_csv_default_path_rows_and_round_trip(tmp_path: Path):
    records = _sample_records()
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", records)

    report = export(workspace, "csv")
    out_path = workspace / "dialogues.csv"
    assert report == {
        "schema_version": 1,
        "format": "csv",
        "input": str(workspace / "dialogues.jsonl"),
        "output": str(out_path),
        "output_bytes": out_path.stat().st_size,
        "records_loaded": 5,
        "records_exported": 5,
        "chapters": ["evt_001.cg", "evt_A_02.cg"],
        "roles": {"dialogue": 2, "message": 1, "option": 1, "speaker": 1},
        "statuses": {"pending": 3, "reviewed": 1, "translated": 1},
        "filters": {"chapters": [], "roles": []},
    }

    raw = out_path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    text = raw.decode("utf-8")
    assert '"¿Sabes una cosa?\nEl edificio más alto…"' in text

    with out_path.open("r", encoding="utf-8", newline="") as fh:
        reader = csv.DictReader(fh)
        assert reader.fieldnames == list(CSV_COLUMNS)
        rows = list(reader)
    assert len(rows) == 5

    speaker, dialogue, option, message, empty = rows
    assert speaker == {
        "id": "evt_001:1:0", "source_file": "evt_001.cg", "line_no": "1",
        "offset": "256", "command": "MSGN", "role": "speaker",
        "string_index": "0", "speaker_ref": "", "japanese": "なな",
        "spanish": "", "status": "pending", "control_codes": "",
        "translator_notes": "", "reviewer_notes": "",
    }
    # CSV no incluye segments.
    assert dialogue["japanese"] == "ねえ、知ってる？①ｎこの街で一番高いビル…②"
    assert dialogue["control_codes"] == "①ｎ ②"
    assert dialogue["spanish"] == "¿Sabes una cosa?\nEl edificio más alto…"
    assert dialogue["status"] == "translated"
    assert option["role"] == "option"
    assert option["speaker_ref"] == "ナナ"
    assert option["command"] == "EVTSELMSGN"
    assert message["japanese"] == '「引用」と, "coma"\\barra\ttab'
    assert message["translator_notes"] == "nota, con coma"
    assert message["reviewer_notes"] == "revisar «estilo»"
    assert message["offset"] == str(0x2AB0)
    assert empty["japanese"] == ""
    assert empty["speaker_ref"] == ""
    assert empty["status"] == "reviewed"
    assert empty["control_codes"] == ""

    # Reconstrucción de los campos exportados a partir del CSV.
    for record, row in zip(records, rows):
        assert row["id"] == record["id"]
        assert row["source_file"] == record["source_file"]
        assert int(row["line_no"]) == record["line_no"]
        assert int(row["offset"]) == record["offset"]
        assert row["command"] == record["command"]
        assert row["role"] == record["role"]
        assert int(row["string_index"]) == record["string_index"]
        assert row["speaker_ref"] == (record["speaker_ref"] or "")
        assert row["japanese"] == record["japanese"]
        assert row["spanish"] == record["spanish"]
        assert row["status"] == record["status"]
        assert row["control_codes"].split() == record["control_codes"]
        assert row["translator_notes"] == record["translator_notes"]
        assert row["reviewer_notes"] == record["reviewer_notes"]

    # Determinista y sin modificar la entrada.
    again = tmp_path / "again" / "out.csv"
    report_again = export(workspace, "csv", out_path=again)
    assert again.read_bytes() == raw
    assert report_again["records_exported"] == 5
    assert load_records(workspace / "dialogues.jsonl") == records


def test_export_input_selection_prefers_jsonl_then_json(tmp_path: Path):
    records = _sample_records()
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", records)
    _write_json(workspace / "dialogues.json", records[:2])

    report = export(workspace, "csv")
    assert Path(report["input"]) == workspace / "dialogues.jsonl"
    assert report["records_loaded"] == 5

    (workspace / "dialogues.jsonl").unlink()
    report = export(workspace, "csv")
    assert Path(report["input"]) == workspace / "dialogues.json"
    assert report["records_loaded"] == 2
    with (workspace / "dialogues.csv").open(
            "r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [row["id"] for row in rows] == ["evt_001:1:0", "evt_001:1:1"]


# ---------------------------------------------------------------------------
# PO
# ---------------------------------------------------------------------------
def test_export_po_header_comments_and_escaping(tmp_path: Path):
    records = [
        _record(
            "evt_001:1:1", line_no=1, offset=0x120,
            japanese='línea "uno" \\ dos\nlínea2\ttab',
            spanish='¡Hola "mundo"!\nSegunda\\línea\tfin',
            status="translated",
        ),
        _record(
            "evt_001:5:0", line_no=5, offset=0x140,
            command="EVTSELMSGN", role="option", string_index=1,
            speaker_ref="ナナ", japanese="昼ならＯＫ",
        ),
        _record(
            "evt_A_02:12:0", source_file="evt_A_02.cg", line_no=12,
            offset=0x2C00, command="MSGD", role="dialogue", string_index=0,
            speaker_ref=None, japanese="",
        ),
    ]
    workspace = tmp_path / "ws"
    _write_json(workspace / "dialogues.json", records)

    report = export(workspace, "po")
    out_path = workspace / "dialogues.po"
    assert report["format"] == "po"
    assert report["output"] == str(out_path)
    assert report["records_exported"] == 3
    assert report["roles"] == {"dialogue": 2, "option": 1}

    raw = out_path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    text = raw.decode("utf-8")
    assert text.startswith(
        "# Catálogo gettext generado por tools/translate_export.py (esquema 1)\n")
    for header_line in (
        'msgid ""\nmsgstr ""\n',
        '"Project-Id-Version: NanaPort\\n"\n',
        '"Language: es\\n"\n',
        '"MIME-Version: 1.0\\n"\n',
        '"Content-Type: text/plain; charset=UTF-8\\n"\n',
        '"Content-Transfer-Encoding: 8bit\\n"\n',
        '"X-Generator: NanaPort translate_export.py\\n"\n',
    ):
        assert header_line in text
    assert 'msgid "línea \\"uno\\" \\\\ dos\\nlínea2\\ttab"' in text
    assert 'msgstr "¡Hola \\"mundo\\"!\\nSegunda\\\\línea\\tfin"' in text
    assert text.count('msgctxt "') == 3
    assert "\n\n#. " in text  # una línea en blanco antes de cada entrada

    entries = {m.group("ctx"): m for m in PO_ENTRY_RE.finditer(text)}
    # Corrige el contexto crudo para buscar por id sin escapes.
    parsed = {}
    for match in PO_ENTRY_RE.finditer(text):
        ctx = _po_unescape(match.group("ctx"))
        parsed[ctx] = match
    assert list(parsed) == [r["id"] for r in records]
    for record in records:
        match = parsed[record["id"]]
        assert match.group("ref") == f"{record['source_file']}:{record['line_no']}"
        assert _po_unescape(match.group("msgid")) == record["japanese"]
        assert _po_unescape(match.group("msgstr")) == record["spanish"]
        meta = match.group("meta")
        assert f"command={record['command']}" in meta
        assert f"role={record['role']}" in meta
        assert f"offset=0x{record['offset']:X}" in meta
        assert f"status={record['status']}" in meta
        if record["speaker_ref"] is None:
            assert "speaker_ref=" not in meta
        else:
            assert f"speaker_ref={record['speaker_ref']}" in meta
        if record["control_codes"]:
            assert "control_codes=" + " ".join(record["control_codes"]) in meta
        else:
            assert "control_codes=" not in meta

    # Determinista; el control de 0x01 se escapa en octal.
    ctrl = _record("ctrl:1:0", japanese="a\x01b", speaker_ref=None)
    _write_json(workspace / "dialogues.json", records + [ctrl])
    export(workspace, "po")
    po_text = out_path.read_text(encoding="utf-8")
    assert 'msgid "a\\001b"' in po_text
    before = out_path.read_bytes()
    export(workspace, "po")
    assert out_path.read_bytes() == before


# ---------------------------------------------------------------------------
# CLI y errores
# ---------------------------------------------------------------------------
def test_cli_filters_custom_out_and_summary(tmp_path: Path, capsys):
    records = _sample_records()
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", records)

    assert main([
        "--workspace", str(workspace), "--chapter", "evt_001",
        "--role", "dialogue",
    ]) == 0
    stdout = capsys.readouterr().out
    assert "Exportados 1 de 5 registro(s)" in stdout
    assert "dialogues.csv (csv)" in stdout
    assert "Roles: dialogue=1" in stdout
    assert f"Entrada: {workspace / 'dialogues.jsonl'}" in stdout
    with (workspace / "dialogues.csv").open(
            "r", encoding="utf-8", newline="") as fh:
        rows = list(csv.DictReader(fh))
    assert [row["id"] for row in rows] == ["evt_001:1:1"]

    custom = tmp_path / "nested" / "deep" / "salida.po"
    assert main([
        "--workspace", str(workspace), "--format", "po",
        "--out", str(custom), "--role", "option", "--role", "message",
    ]) == 0
    stdout = capsys.readouterr().out
    assert "Exportados 2 de 5 registro(s)" in stdout
    assert "Roles: message=1, option=1" in stdout
    assert custom.is_file()
    assert custom.read_text(encoding="utf-8").count('msgctxt "') == 2


def test_cli_fatal_errors_do_not_write_output(tmp_path: Path, capsys):
    workspace = tmp_path / "ws"
    _write_json(workspace / "dialogues.json", _sample_records())

    assert main(["--workspace", str(tmp_path / "vacio")]) == 2
    err = capsys.readouterr().err
    assert "error:" in err and "no se encontró" in err
    assert not (tmp_path / "vacio" / "dialogues.csv").exists()

    assert main([
        "--workspace", str(workspace), "--chapter", "no_existe",
    ]) == 2
    err = capsys.readouterr().err
    assert "capítulo(s) sin registros: no_existe" in err
    assert not (workspace / "dialogues.csv").exists()

    # Entrada == salida: se rechaza sin tocar la entrada.
    original = (workspace / "dialogues.json").read_bytes()
    assert main([
        "--workspace", str(workspace), "--input",
        str(workspace / "dialogues.json"), "--out",
        str(workspace / "dialogues.json"),
    ]) == 2
    err = capsys.readouterr().err
    assert "no puede coincidir" in err
    assert (workspace / "dialogues.json").read_bytes() == original

    bad = tmp_path / "bad.json"
    bad.write_text("{", encoding="utf-8")
    out = tmp_path / "bad_out.csv"
    assert main(["--workspace", str(workspace), "--input", str(bad),
                 "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert "JSON inválido" in err
    assert not out.exists()

    # Si el destino es un directorio, falla limpiamente sin dejar .part.
    dest_dir = tmp_path / "destino.csv"
    dest_dir.mkdir()
    assert main(["--workspace", str(workspace)]) == 0  # salida por defecto
    capsys.readouterr()
    assert main(["--workspace", str(workspace), "--out", str(dest_dir)]) == 2
    err = capsys.readouterr().err
    assert "error:" in err
    assert not (tmp_path / "destino.csv.part").exists()
    assert dest_dir.is_dir()

    with pytest.raises(SystemExit) as exc:
        main(["--workspace", str(workspace), "--role", "inventado"])
    assert exc.value.code == 2
    capsys.readouterr()

    with pytest.raises(ExportError, match="formato no soportado"):
        export(workspace, "xlsx")
    with pytest.raises(ExportError, match="no existe el archivo de entrada"):
        export(workspace, "csv", input_path=tmp_path / "missing.json")
