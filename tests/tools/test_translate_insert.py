"""Tests unitarios de tools/translate_insert.py (catálogo UTF-8, ADR-004)."""
from __future__ import annotations

import json
from pathlib import Path

import pytest

import translate_insert
from parse_cg import split_text_controls
from translate_insert import (
    InsertError,
    build_catalog,
    canonical_segments,
    insert,
    main,
    segments_to_text,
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
    translator_notes: str = "",
    reviewer_notes: str = "",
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
        "translator_notes": translator_notes,
        "reviewer_notes": reviewer_notes,
    }


def _sample_records() -> list[dict]:
    return [
        _record(
            "evt_001:1:0", line_no=1, role="speaker", string_index=0,
            speaker_ref=None, japanese="なな", spanish="Nana",
            status="translated"),
        _record(
            "evt_001:1:1", line_no=1, role="dialogue", string_index=1,
            speaker_ref="なな", japanese="こんにちは①ｎ元気？",
            spanish="Hola,\n¿qué tal?", status="translated"),
        _record(
            "evt_001:5:0", line_no=5, command="EVTSELMSGN", role="option",
            string_index=1, speaker_ref="ナナ", japanese="はい②",
            spanish="Sí②", status="reviewed"),
        _record(
            "evt_001:6:0", line_no=6, role="dialogue", string_index=1,
            speaker_ref="なな", japanese="またね", spanish="",
            status="pending"),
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
# Segmentos canónicos
# ---------------------------------------------------------------------------
def test_canonical_segments_and_round_trip():
    segments = canonical_segments("Hola\nmundo①Ｓ１②")
    assert segments == [
        {"kind": "text", "text": "Hola"},
        {"kind": "line_break", "text": "\n"},
        {"kind": "text", "text": "mundo"},
        {"kind": "slot", "text": "①Ｓ１"},
        {"kind": "marker", "text": "②"},
    ]
    assert segments_to_text(segments) == "Hola\nmundo①Ｓ１②"

    # ①ｎ y \n se normalizan al mismo salto de render.
    assert canonical_segments("A①ｎB") == [
        {"kind": "text", "text": "A"},
        {"kind": "line_break", "text": "\n"},
        {"kind": "text", "text": "B"},
    ]
    assert canonical_segments("A\n\nB") == [
        {"kind": "text", "text": "A"},
        {"kind": "line_break", "text": "\n"},
        {"kind": "line_break", "text": "\n"},
        {"kind": "text", "text": "B"},
    ]
    assert canonical_segments("") == []
    # Un ① sin secuencia conocida es texto literal.
    assert canonical_segments("①") == [{"kind": "text", "text": "①"}]


# ---------------------------------------------------------------------------
# Catálogo básico
# ---------------------------------------------------------------------------
def test_build_catalog_basic_counts_and_speakers():
    catalog, report = build_catalog(
        _sample_records(), source="ws/dialogues.jsonl")

    assert report["records_loaded"] == 4
    assert report["records_translated"] == 3
    assert report["records_missing"] == 1
    assert report["records_invalid"] == 0
    assert report["statuses"] == {
        "pending": 1, "reviewed": 1, "translated": 2}
    assert report["roles"] == {
        "dialogue": 2, "option": 1, "speaker": 1}
    assert report["speakers_translated"] == 1
    assert report["speakers_referenced"] == 2
    assert report["speakers_missing"] == ["ナナ"]
    assert report["speakers_missing_count"] == 1
    assert report["warning_count"] == 1
    assert "sin traducción" in report["warnings"][0]
    assert report["error_count"] == 0
    assert report["ok"] is True

    assert catalog["schema_version"] == 1
    assert catalog["kind"] == "nana-translation-catalog"
    assert catalog["locale"] == "es"
    assert catalog["source_schema"] == 1
    assert catalog["speakers"] == {"なな": "Nana"}
    assert [entry["id"] for entry in catalog["entries"]] == [
        "evt_001:1:0", "evt_001:1:1", "evt_001:5:0"]

    speaker, dialogue, option = catalog["entries"]
    assert speaker["segments"] == [{"kind": "text", "text": "Nana"}]
    assert speaker["controls"] == []

    assert dialogue["segments"] == [
        {"kind": "text", "text": "Hola,"},
        {"kind": "line_break", "text": "\n"},
        {"kind": "text", "text": "¿qué tal?"},
    ]
    assert dialogue["controls"] == []
    assert segments_to_text(dialogue["segments"]) == dialogue["spanish"]

    assert option["segments"] == [
        {"kind": "text", "text": "Sí"},
        {"kind": "marker", "text": "②"},
    ]
    assert option["controls"] == ["②"]
    assert segments_to_text(option["segments"]) == option["spanish"]


def test_build_catalog_empty_workspace_is_error():
    catalog, report = build_catalog([], source="vacio")
    assert catalog["entries"] == []
    assert report["records_loaded"] == 0
    assert report["ok"] is False
    assert report["error_count"] == 1
    assert "no contiene registros" in report["errors"][0]


# ---------------------------------------------------------------------------
# Controles
# ---------------------------------------------------------------------------
def _single(japanese: str, spanish: str, **kwargs) -> list[dict]:
    kwargs.setdefault("status", "translated")
    return [_record(
        "t:1:1", japanese=japanese, spanish=spanish,
        speaker_ref=None, **kwargs)]


def test_slots_allow_reordering_but_require_same_multiset():
    catalog, report = build_catalog(_single(
        "A①Ｓ１B①Ｓ２C②③", "②③A①Ｓ２B①Ｓ１C"))
    assert report["ok"] is True
    assert report["error_count"] == 0
    assert catalog["entries"][0]["controls"] == ["②", "③", "①Ｓ２", "①Ｓ１"]

    _, report = build_catalog(_single(
        "A①Ｓ１B①Ｓ２C②③", "A①Ｓ１B①Ｓ１C②③"))
    assert report["ok"] is False
    assert any("ranuras ①Ｓ distintas" in error for error in report["errors"])

    _, report = build_catalog(_single(
        "A①Ｓ１B①Ｓ２C②③", "A①Ｓ１C②③"))
    assert report["ok"] is False
    assert any("ranuras ①Ｓ distintas" in error for error in report["errors"])


def test_markers_require_same_order_and_count():
    _, report = build_catalog(_single("A②③B", "A③②B"))
    assert report["ok"] is False
    assert any("glifos ②/③ (marker) distintos" in error
               for error in report["errors"])

    _, report = build_catalog(_single("A②③B", "A②B"))
    assert report["ok"] is False
    assert any("glifos ②/③ (marker) distintos" in error
               for error in report["errors"])

    _, report = build_catalog(_single("A②③B", "A②③B④"))
    # ④ no es un control reconocido por el parser; queda como texto.
    assert report["ok"] is True


def test_literal_control_mark_is_warned():
    _, report = build_catalog(_single("あ", "① texto"))
    assert report["ok"] is True
    assert any("① literal" in warning for warning in report["warnings"])


# ---------------------------------------------------------------------------
# Estados y texto
# ---------------------------------------------------------------------------
def test_status_consistency_and_missing_translations():
    records = [
        _record("a:1:0", japanese="あ", spanish="", status="pending"),
        _record("a:2:0", japanese="い", spanish="", status="translated"),
        _record("a:3:0", japanese="う", spanish="U", status="pending"),
        _record("a:4:0", japanese="え", spanish="", status="reviewed"),
    ]
    catalog, report = build_catalog(records)
    assert report["records_loaded"] == 4
    assert report["records_translated"] == 1
    assert report["records_missing"] == 3
    assert report["records_invalid"] == 2
    assert report["error_count"] == 2
    assert any("status 'translated' sin texto" in error
               for error in report["errors"])
    assert any("status 'reviewed' sin texto" in error
               for error in report["errors"])
    assert any("status 'pending'" in warning for warning in report["warnings"])
    assert report["ok"] is False
    assert len(catalog["entries"]) == 1


def test_pending_with_text_is_warning_and_strict_fails():
    _, report = build_catalog(_single("あ", "Ah", status="pending"))
    assert report["ok"] is True
    assert report["warning_count"] == 1
    assert "status 'pending'" in report["warnings"][0]

    _, report = build_catalog(
        _single("あ", "Ah", status="pending"), strict=True)
    assert report["ok"] is False
    assert report["strict_failed"] is True
    assert report["error_count"] == 0


def test_require_complete_fails_with_missing_records():
    _, report = build_catalog(_sample_records(), require_complete=True)
    assert report["ok"] is False
    assert report["strict_failed"] is False
    assert any("faltan 1 traducción(es) de 4" in error
               for error in report["errors"])

    _, report = build_catalog(
        [_record("a:1:0", japanese="あ", spanish="A", status="translated")],
        require_complete=True)
    assert report["ok"] is True


def test_invalid_characters_are_errors():
    cases = [
        ("a\rb", "CR"),
        ("a\tb", "U+0009"),
        ("a\x00b", "U+0000"),
        ("a\x7fb", "U+007F"),
        ("\ud800", "surrogate"),
    ]
    for spanish, expected in cases:
        _, report = build_catalog(_single("あ", spanish))
        assert report["ok"] is False
        assert any(expected in error for error in report["errors"]), (
            spanish, report["errors"])


def test_japanese_and_nfc_warnings_and_allow_japanese():
    _, report = build_catalog(_single("こんにちは", "こんにちは"))
    assert report["ok"] is True
    assert any("caracteres japoneses" in warning
               for warning in report["warnings"])

    _, report = build_catalog(
        _single("こんにちは", "こんにちは"), allow_japanese=True)
    assert report["ok"] is True
    assert report["warning_count"] == 0

    # "á" descompuesta (a + acento combinante) no está en NFC.
    _, report = build_catalog(_single("あ", "a\u0301"))
    assert report["ok"] is True
    assert any("NFC" in warning for warning in report["warnings"])
    _, report = build_catalog(_single("あ", "a\u0301"), strict=True)
    assert report["strict_failed"] is True


def test_workspace_segments_and_control_codes_must_match_japanese():
    record = _record(
        "a:1:0", japanese="あ①ｎい", spanish="A\nB", status="translated")
    record["segments"] = [{"kind": "text", "text": "mal"}]
    _, report = build_catalog([record])
    assert report["ok"] is False
    assert any("'segments' no coinciden" in error
               for error in report["errors"])

    record = _record(
        "a:1:0", japanese="あ①ｎい", spanish="A\nB", status="translated")
    record["control_codes"] = ["②"]
    _, report = build_catalog([record])
    assert report["ok"] is False
    assert any("'control_codes' no coinciden" in error
               for error in report["errors"])


# ---------------------------------------------------------------------------
# Hablantes
# ---------------------------------------------------------------------------
def test_speaker_translations_must_be_consistent():
    records = [
        _record("a:1:0", role="speaker", speaker_ref=None,
                japanese="なな", spanish="Nana", status="translated"),
        _record("a:2:0", role="speaker", speaker_ref=None,
                japanese="なな", spanish="Hachi", status="translated"),
    ]
    catalog, report = build_catalog(records)
    assert report["ok"] is False
    assert any("dos traducciones" in error for error in report["errors"])
    assert catalog["speakers"] == {"なな": "Nana"}

    # Dos etiquetas distintas pueden compartir el mismo nombre en español.
    records = [
        _record("a:1:0", role="speaker", speaker_ref=None,
                japanese="なな", spanish="Nana", status="translated"),
        _record("a:2:0", role="speaker", speaker_ref=None,
                japanese="ナナ", spanish="Nana", status="translated"),
    ]
    catalog, report = build_catalog(records)
    assert report["ok"] is True
    assert catalog["speakers"] == {"なな": "Nana", "ナナ": "Nana"}


def test_empty_speaker_label_and_missing_speakers():
    _, report = build_catalog([
        _record("a:1:0", role="speaker", speaker_ref=None,
                japanese="", spanish="Nana", status="translated"),
    ])
    assert report["ok"] is True
    assert any("etiqueta de hablante vacía" in warning
               for warning in report["warnings"])

    _, report = build_catalog(_sample_records(), strict=True)
    assert report["strict_failed"] is True
    assert report["speakers_missing"] == ["ナナ"]


# ---------------------------------------------------------------------------
# Escritura y CLI
# ---------------------------------------------------------------------------
def test_insert_writes_catalog_and_report(tmp_path: Path):
    workspace = tmp_path / "ws"
    records = _sample_records()
    source = _write_jsonl(workspace / "dialogues.jsonl", records)

    report = insert(workspace)
    out_path = workspace / "es.json"
    report_path = workspace / "insert_report.json"

    assert report["ok"] is True
    assert report["catalog_written"] is True
    assert report["output"] == str(out_path)
    assert report["entries_written"] == 3
    assert report["output_bytes"] == out_path.stat().st_size
    assert report["report"] == str(report_path)
    assert report_path.is_file()

    raw = out_path.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    catalog = json.loads(raw.decode("utf-8"))
    assert catalog["kind"] == "nana-translation-catalog"
    assert len(catalog["entries"]) == 3
    assert catalog["speakers"] == {"なな": "Nana"}

    saved_report = json.loads(report_path.read_text(encoding="utf-8"))
    assert saved_report["catalog_written"] is True
    assert saved_report["input"] == str(source)

    # Determinista y sin modificar la entrada.
    again = tmp_path / "again.json"
    report_again = insert(
        workspace, out_path=again,
        report_path=tmp_path / "again_report.json")
    assert again.read_bytes() == raw
    assert report_again["entries_written"] == 3
    assert load_records(source) == records


def test_insert_check_and_validation_failures(tmp_path: Path):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", _sample_records())

    report = insert(workspace, check=True)
    assert report["ok"] is True
    assert report["check"] is True
    assert report["catalog_written"] is False
    assert report["output"] is None
    assert report["entries_written"] == 0
    assert not (workspace / "es.json").exists()
    assert (workspace / "insert_report.json").is_file()

    # status=translated sin texto -> error, no se escribe catálogo.
    bad_workspace = tmp_path / "bad"
    _write_jsonl(bad_workspace / "dialogues.jsonl", [
        _record("a:1:0", japanese="あ", spanish="", status="translated"),
    ])
    report = insert(bad_workspace)
    assert report["ok"] is False
    assert report["catalog_written"] is False
    assert report["error_count"] >= 1
    assert not (bad_workspace / "es.json").exists()
    assert (bad_workspace / "insert_report.json").is_file()

    # --require-complete falla con traducciones pendientes.
    report = insert(workspace, require_complete=True)
    assert report["ok"] is False
    assert report["catalog_written"] is False
    assert any("faltan 1 traducción" in error for error in report["errors"])

    # --strict convierte el aviso de hablante ausente en fallo.
    report = insert(workspace, strict=True)
    assert report["ok"] is False
    assert report["strict_failed"] is True
    assert report["catalog_written"] is False

    # Workspace vacío.
    empty = tmp_path / "empty"
    _write_jsonl(empty / "dialogues.jsonl", [])
    report = insert(empty)
    assert report["ok"] is False
    assert any("no contiene registros" in error for error in report["errors"])
    assert not (empty / "es.json").exists()

    with pytest.raises(InsertError, match="locale inválido"):
        insert(workspace, locale="es ES")


def test_insert_accepts_json_and_bom_and_sniffs_input(tmp_path: Path):
    records = _sample_records()
    workspace = tmp_path / "ws"
    source = _write_json(workspace / "dialogues.json", records)
    source.write_bytes(b"\xef\xbb\xbf" + source.read_bytes())
    report = insert(workspace)
    assert report["ok"] is True
    assert report["input"] == str(source)
    assert report["entries_written"] == 3

    # Entrada con extensión desconocida: se detecta por contenido.
    other = tmp_path / "data.txt"
    other.write_text(
        "\n".join(json.dumps(record, ensure_ascii=False) for record in records)
        + "\n", encoding="utf-8", newline="\n")
    report = insert(workspace, input_path=other)
    assert report["ok"] is True
    assert report["input"] == str(other)


def test_insert_path_collisions_and_fatal_errors(tmp_path: Path):
    workspace = tmp_path / "ws"
    source = _write_jsonl(workspace / "dialogues.jsonl", _sample_records())

    with pytest.raises(InsertError, match="no puede coincidir"):
        insert(workspace, out_path=source)
    with pytest.raises(InsertError, match="no puede coincidir"):
        insert(workspace, report_path=source)
    with pytest.raises(InsertError, match="no puede coincidir"):
        insert(workspace, out_path=tmp_path / "same.json",
               report_path=tmp_path / "same.json")

    with pytest.raises(InsertError, match="no se encontró"):
        insert(tmp_path / "missing")

    duplicate = tmp_path / "dup"
    records = _sample_records()
    _write_jsonl(duplicate / "dialogues.jsonl", records + [records[0]])
    with pytest.raises(InsertError, match="id duplicado"):
        insert(duplicate)

    invalid_utf8 = tmp_path / "latin.jsonl"
    invalid_utf8.write_bytes(b'{"id": "\xff"}\n')
    with pytest.raises(InsertError, match="UTF-8"):
        insert(workspace, input_path=invalid_utf8)

    dest_dir = tmp_path / "destino.json"
    dest_dir.mkdir()
    with pytest.raises(OSError):
        insert(workspace, out_path=dest_dir)
    assert not (tmp_path / "destino.json.part").exists()
    assert dest_dir.is_dir()


def test_cli_success_check_and_errors(tmp_path: Path, capsys):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", _sample_records())

    assert main(["--workspace", str(workspace)]) == 0
    stdout = capsys.readouterr().out
    assert "Catálogo:" in stdout
    assert "Traducidos 3 de 4 registro(s)" in stdout
    assert "Hablantes: 1 traducido(s), 2 referenciado(s), 1 sin traducir." in stdout
    assert "Informe:" in stdout

    assert main(["--workspace", str(workspace), "--check"]) == 0
    stdout = capsys.readouterr().out
    assert "Comprobación completada" in stdout
    assert "Traducidos 3 de 4" in stdout

    bad = tmp_path / "bad"
    _write_jsonl(bad / "dialogues.jsonl", [
        _record("a:1:0", japanese="あ", spanish="", status="translated"),
    ])
    assert main(["--workspace", str(bad)]) == 1
    captured = capsys.readouterr()
    assert "No se escribió catálogo" in captured.out
    assert "error:" in captured.err
    assert "status 'translated' sin texto" in captured.err
    assert not (bad / "es.json").exists()

    assert main(["--workspace", str(workspace), "--require-complete"]) == 1
    captured = capsys.readouterr()
    assert "faltan 1 traducción" in captured.err

    assert main(["--workspace", str(workspace), "--strict"]) == 1
    captured = capsys.readouterr()
    assert "--strict:" in captured.err

    assert main(["--workspace", str(tmp_path / "missing")]) == 2
    captured = capsys.readouterr()
    assert "error:" in captured.err
    assert "no se encontró" in captured.err

    assert main(["--workspace", str(workspace), "--locale", "es ES"]) == 2
    captured = capsys.readouterr()
    assert "locale inválido" in captured.err

    with pytest.raises(SystemExit) as exc:
        main(["--workspace", str(workspace), "--formato", "x"])
    assert exc.value.code == 2
    capsys.readouterr()


def test_report_message_and_speaker_caps(tmp_path: Path, monkeypatch):
    monkeypatch.setattr(translate_insert, "MAX_REPORTED_MESSAGES", 2)
    monkeypatch.setattr(translate_insert, "MAX_REPORTED_SPEAKERS", 1)

    records = [
        _record(f"a:{index}:0", japanese="あ", spanish="①",
                status="translated", speaker_ref=None)
        for index in range(1, 6)
    ]
    _, report = build_catalog(records)
    assert report["ok"] is True
    assert report["warning_count"] == 5
    assert len(report["warnings"]) == 2
    assert report["warnings_truncated"] is True

    records = [
        _record(f"a:{index}:0", japanese="あ", spanish="",
                status="translated", speaker_ref=None)
        for index in range(1, 6)
    ]
    _, report = build_catalog(records)
    assert report["ok"] is False
    assert report["error_count"] == 5
    assert len(report["errors"]) == 2
    assert report["errors_truncated"] is True

    records = [
        _record(f"a:{index}:0", japanese="あ", spanish="A",
                status="translated", speaker_ref=f"spk{index}")
        for index in range(1, 4)
    ]
    _, report = build_catalog(records)
    assert report["speakers_missing_count"] == 3
    assert report["speakers_missing"] == ["spk1"]
    assert report["speakers_missing_truncated"] is True
