"""Tests unitarios de tools/translate_check_overflow.py (desbordes de texto)."""
from __future__ import annotations

import csv
import json
import struct
from pathlib import Path

import pytest

from builders import build_ttf_font
from parse_cg import split_text_controls
from translate_check_overflow import (
    CSV_COLUMNS,
    DEFAULT_FONT_SIZE,
    DEFAULT_MAX_WIDTH,
    OverflowCheckError,
    TrueTypeMetrics,
    build_report,
    check,
    load_font,
    main,
)
from translate_export import load_records

ALPHABET = (
    "abcdefghijklmnopqrstuvwxyz"
    "ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    "0123456789"
    " .,;:!?¡¿"
    "áéíóúüñÁÉÍÓÚÜÑ"
)


def _font_bytes(
    *,
    include: str = ALPHABET,
    advance: int = 100,
    notdef_advance: int = 500,
    **kwargs,
) -> bytes:
    """Fuente con avance uniforme: a font_size=10 y 1000 upem => 1 px/carácter."""
    advances = {ord(char): advance for char in include}
    return build_ttf_font(
        advances,
        units_per_em=1000,
        notdef_advance=notdef_advance,
        **kwargs,
    )


def _font(**kwargs) -> TrueTypeMetrics:
    return TrueTypeMetrics(_font_bytes(**kwargs))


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
    status: str = "translated",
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
# Métricas TrueType/OpenType
# ---------------------------------------------------------------------------
def test_metrics_cmap4_hmtx_fallback_and_scaling():
    raw = build_ttf_font(
        {ord("A"): 100, ord("B"): 200, ord("C"): 300},
        units_per_em=1000,
        notdef_advance=500,
        num_hmetrics=3,
    )
    metrics = TrueTypeMetrics(raw)

    assert metrics.units_per_em == 1000
    assert metrics.num_glyphs == 4
    assert metrics.num_hmetrics == 3
    assert metrics.cmap_format == 4
    assert metrics.glyph_id(ord("A")) == 1
    assert metrics.glyph_id(ord("B")) == 2
    assert metrics.glyph_id(ord("C")) == 3
    assert metrics.glyph_id(ord("D")) is None
    assert metrics.advance_pixels("A", 10) == 1.0
    assert metrics.advance_pixels("B", 10) == 2.0
    # El glifo 3 (C) no tiene longHorMetric propio: usa el último (B).
    assert metrics.advance_pixels("C", 10) == 2.0
    assert metrics.advance_pixels("D", 10) is None
    assert metrics.notdef_pixels(10) == 5.0
    # Caché de glifos: misses también se recuerdan.
    assert metrics.glyph_id(ord("D")) is None


def test_metrics_cmap12_astral_and_otto_header():
    # Grupo contiguo (A, B) y glifo del plano astral con avances distintos.
    raw = build_ttf_font(
        {ord("A"): 100, ord("B"): 200, 0x1F600: 300},
        units_per_em=1000,
        cmap_format=12,
        sfnt_version=b"OTTO",
    )
    metrics = TrueTypeMetrics(raw)
    assert metrics.cmap_format == 12
    assert metrics.glyph_id(ord("A")) == 1
    assert metrics.glyph_id(ord("B")) == 2
    assert metrics.glyph_id(0x1F600) == 3
    assert metrics.glyph_id(0x1F601) is None
    assert metrics.advance_pixels("A", 10) == 1.0
    assert metrics.advance_pixels("B", 10) == 2.0
    assert metrics.advance_pixels(chr(0x1F600), 10) == 3.0


def test_load_font_from_file_and_errors(tmp_path: Path):
    path = tmp_path / "synthetic.ttf"
    path.write_bytes(build_ttf_font({ord("A"): 500}, units_per_em=1000))
    metrics = load_font(path)
    assert metrics.cmap_format == 4
    assert metrics.advance_pixels("A", 10) == 5.0

    with pytest.raises(OverflowCheckError, match="no se pudo leer la fuente"):
        load_font(tmp_path / "missing.ttf")

    folder = tmp_path / "folder.ttf"
    folder.mkdir()
    with pytest.raises(OverflowCheckError, match="no se pudo leer la fuente"):
        load_font(folder)

    with pytest.raises(OverflowCheckError, match="deben ser bytes"):
        TrueTypeMetrics("no son bytes")  # type: ignore[arg-type]


_VALID_FONT = build_ttf_font({ord("A"): 100})


def _override(**tables: bytes) -> bytes:
    return build_ttf_font(
        {ord("A"): 100},
        table_overrides={tag.encode("ascii"): data for tag, data in tables.items()},
    )


@pytest.mark.parametrize(
    ("data", "match"),
    [
        (b"", "faltan los 12 bytes"),
        (_VALID_FONT[:11], "faltan los 12 bytes"),
        (b"ttcf" + b"\x00" * 20, "TTC"),
        (b"XXXX" + b"\x00" * 20, "cabecera SFNT no reconocida"),
        (b"\x00\x01\x00\x00" + b"\x00" * 8, "no contiene tablas"),
        (_VALID_FONT[:40], "directorio de tablas incompleto"),
        (_VALID_FONT[:-1], "fuera de los límites"),
        (build_ttf_font({ord("A"): 100}, drop_tables={b"hmtx"}), "falta la tabla requerida 'hmtx'"),
        (_override(head=b"\x00" * 54), "magic inválido"),
        (_override(head=b"\x00" * 10), "tabla 'head' truncada"),
        (build_ttf_font({ord("A"): 100}, units_per_em=0), "unitsPerEm inválido"),
        (_override(maxp=b"\x00" * 32), "no define glifos"),
        (_override(maxp=b"\x00" * 4), "tabla 'maxp' truncada"),
        (_override(hhea=b"\x00" * 36), "numberOfHMetrics inválido"),
        (_override(hhea=b"\x00" * 10), "tabla 'hhea' truncada"),
        (_override(hmtx=b"\x00" * 2), "tabla 'hmtx' truncada"),
        (_override(cmap=b"\x00" * 2), "tabla 'cmap' truncada"),
    ],
    ids=[
        "empty", "short-header", "ttc", "bad-magic", "no-tables",
        "short-directory", "truncated-body", "missing-table", "head-magic",
        "head-short", "units-per-em-zero", "maxp-zero", "maxp-short",
        "hhea-zero-metrics", "hhea-short", "hmtx-short", "cmap-short",
    ],
)
def test_malformed_sfnt_fonts(data: bytes, match: str):
    with pytest.raises(OverflowCheckError, match=match):
        TrueTypeMetrics(data)


def _cmap_with(subtable: bytes, *, encoding: int = 1, platform: int = 3) -> bytes:
    return (
        struct.pack(">HHHHI", 0, 1, platform, encoding, 12) + subtable)


@pytest.mark.parametrize(
    ("cmap", "match"),
    [
        (b"\x00\x01" + struct.pack(">HHHI", 1, 3, 1, 12)
         + struct.pack(">HH", 4, 16), "versión de tabla 'cmap'"),
        (struct.pack(">HH", 0, 0), "sin subtablas"),
        (struct.pack(">HH", 0, 1) + b"\x00" * 4, "directorio de subtablas"),
        (struct.pack(">HHHHI", 0, 1, 3, 1, 999), "fuera de los límites de la tabla"),
        (_cmap_with(struct.pack(">HH", 2, 0)), "sin subtabla Unicode"),
        (_cmap_with(struct.pack(">HHHHHHH", 4, 16, 0, 0, 0, 0, 0) + b"\x00\x00"),
         "segCountX2 inválido"),
        (_cmap_with(struct.pack(">HHHHHHH", 4, 8, 0, 2, 0, 0, 0) + b"\x00\x00"),
         "longitud inválida"),
        (_cmap_with(struct.pack(">HHIII", 12, 0, 40, 0, 1), encoding=10),
         "longitud inválida en subtabla 'cmap' formato 12"),
        (_cmap_with(struct.pack(">HHIII", 12, 0, 20, 0, 1) + b"\x00" * 4,
                    encoding=10), "subtabla 'cmap' formato 12 truncada"),
    ],
    ids=[
        "version", "no-subtables", "short-directory", "record-offset",
        "unsupported-format", "format4-segcount", "format4-length",
        "format12-length", "format12-groups",
    ],
)
def test_malformed_cmap_tables(cmap: bytes, match: str):
    raw = build_ttf_font({ord("A"): 100}, table_overrides={b"cmap": cmap})
    with pytest.raises(OverflowCheckError, match=match):
        TrueTypeMetrics(raw)


# ---------------------------------------------------------------------------
# build_report (medición)
# ---------------------------------------------------------------------------
def test_build_report_clean_records_and_skipped():
    font = _font()
    records = [
        _record("evt:1:0", spanish="abc\nabc"),
        _record("evt:2:0", spanish="abc", status="pending"),
        _record("evt:3:0", spanish="   \n\t", status="pending"),
        _record("evt:4:0", spanish="", status="pending"),
    ]
    report = build_report(
        records, font, source="ws/dialogues.jsonl", font_path="f.ttf",
        font_size=10, max_width=3.0)

    assert report["schema_version"] == 1
    assert report["generator"] == "tools/translate_check_overflow.py"
    assert report["input"] == "ws/dialogues.jsonl"
    assert report["font"] == {
        "path": "f.ttf",
        "size_px": 10.0,
        "units_per_em": 1000,
        "glyphs": font.num_glyphs,
        "cmap_format": 4,
    }
    assert report["limits"] == {
        "max_width_px": 3.0,
        "max_lines": None,
        "slot_width_px": 0.0,
        "tab_spaces": 4,
    }
    assert report["summary"] == {
        "records_loaded": 4,
        "records_checked": 2,
        "records_skipped": 2,
        "records_with_issues": 0,
        "reason_counts": {},
        "overflow_lines": 0,
        "max_width_px_observed": 3.0,
        "percent_with_issues": 0.0,
    }
    assert report["issues"] == []
    assert report["ok"] is True


def test_build_report_line_overflow_and_line_breaks():
    font = _font()
    record = _record(
        "evt_001:1:1", line_no=7, spanish="abcd\nabcde①ｎab")
    report = build_report(
        [record], font, source="ws", font_path="f.ttf",
        font_size=10, max_width=4)

    assert report["ok"] is False
    assert report["summary"] == {
        "records_loaded": 1,
        "records_checked": 1,
        "records_skipped": 0,
        "records_with_issues": 1,
        "reason_counts": {"line_overflow": 1},
        "overflow_lines": 1,
        "max_width_px_observed": 5.0,
        "percent_with_issues": 100.0,
    }
    assert report["issues"] == [{
        "id": "evt_001:1:1",
        "source_file": "evt_001.cg",
        "line_no": 7,
        "role": "dialogue",
        "command": "MSGN",
        "speaker_ref": "なな",
        "spanish": "abcd\nabcde①ｎab",
        "line_count": 3,
        "max_line_width_px": 5.0,
        "overflow_px": 1.0,
        "slots": 0,
        "markers": 0,
        "missing_glyphs": [],
        "invalid_codepoints": [],
        "reasons": ["line_overflow"],
        "lines": [
            {"line_index": 1, "text": "abcd", "width_px": 4.0,
             "overflow": False, "overflow_px": 0.0, "slots": 0,
             "markers": 0, "missing_glyphs": [],
             "invalid_codepoints": []},
            {"line_index": 2, "text": "abcde", "width_px": 5.0,
             "overflow": True, "overflow_px": 1.0, "slots": 0,
             "markers": 0, "missing_glyphs": [],
             "invalid_codepoints": []},
            {"line_index": 3, "text": "ab", "width_px": 2.0,
             "overflow": False, "overflow_px": 0.0, "slots": 0,
             "markers": 0, "missing_glyphs": [],
             "invalid_codepoints": []},
        ],
    }]


def test_build_report_max_lines_and_combined_reasons():
    font = _font()
    record = _record("evt:1:0", spanish="a\nb\nc")

    exact = build_report(
        [record], font, font_size=10, max_width=10, max_lines=3)
    assert exact["ok"] is True
    assert exact["limits"]["max_lines"] == 3
    assert exact["summary"]["overflow_lines"] == 0

    too_many = build_report(
        [record], font, font_size=10, max_width=10, max_lines=2)
    issue = too_many["issues"][0]
    assert issue["reasons"] == ["too_many_lines"]
    assert issue["line_count"] == 3
    assert issue["overflow_px"] == 0.0
    assert too_many["summary"]["reason_counts"] == {"too_many_lines": 1}
    assert too_many["summary"]["overflow_lines"] == 0
    assert too_many["summary"]["max_width_px_observed"] == 1.0

    combined = build_report(
        [_record("evt:2:0", spanish="abcd\nb\nc")],
        font, font_size=10, max_width=3, max_lines=2)
    issue = combined["issues"][0]
    assert issue["reasons"] == ["line_overflow", "too_many_lines"]
    assert issue["overflow_px"] == 1.0
    assert issue["lines"][0]["overflow"] is True
    assert combined["summary"]["reason_counts"] == {
        "line_overflow": 1,
        "too_many_lines": 1,
    }
    assert combined["summary"]["overflow_lines"] == 1


def test_build_report_missing_glyphs_and_notdef_width():
    font = _font(include="abcde ")  # sin Z ni ñ; .notdef = 500 => 5 px a 10 px
    records = [
        _record("a:1:0", spanish="aZñ"),
        _record("a:2:0", spanish="ZZ"),
        _record("a:3:0", spanish="Z"),
    ]
    report = build_report(
        records, font, font_size=10, max_width=20)

    assert report["summary"]["reason_counts"] == {"missing_glyphs": 3}
    assert report["summary"]["overflow_lines"] == 0
    assert report["summary"]["max_width_px_observed"] == 11.0
    first, second, third = report["issues"]
    assert first["missing_glyphs"] == ["Z", "ñ"]
    assert first["max_line_width_px"] == 11.0
    assert first["lines"][0]["width_px"] == 11.0
    assert first["reasons"] == ["missing_glyphs"]
    # El glifo faltante cuenta una sola vez pero suma ancho por aparición.
    assert second["missing_glyphs"] == ["Z"]
    assert second["lines"][0]["width_px"] == 10.0
    assert third["lines"][0]["width_px"] == 5.0

    tight = build_report(
        records, font, font_size=10, max_width=10)
    assert tight["issues"][0]["reasons"] == [
        "line_overflow", "missing_glyphs"]
    assert tight["issues"][0]["overflow_px"] == 1.0
    assert tight["issues"][1]["reasons"] == ["missing_glyphs"]
    assert tight["summary"]["overflow_lines"] == 1

    # El tabulador usa 4 espacios; si falta el espacio se informa y mide con
    # el avance de .notdef.
    no_space = _font(include="ab")
    tabbed = build_report(
        [_record("b:1:0", spanish="a\tb")], no_space,
        font_size=10, max_width=100)
    issue = tabbed["issues"][0]
    assert issue["missing_glyphs"] == [" "]
    assert issue["lines"][0]["width_px"] == 22.0
    assert issue["reasons"] == ["missing_glyphs"]


def test_build_report_slots_markers_and_slot_width():
    font = _font(include="ab")
    record = _record("a:1:0", spanish="a①Ｓ１b②")

    zero_slot = build_report(
        [record], font, font_size=10, max_width=1.5, slot_width=0)
    issue = zero_slot["issues"][0]
    assert issue["reasons"] == ["line_overflow"]
    assert issue["slots"] == 1
    assert issue["markers"] == 1
    assert issue["max_line_width_px"] == 2.0
    assert issue["overflow_px"] == 0.5
    assert issue["lines"][0]["slots"] == 1
    assert issue["lines"][0]["markers"] == 1
    assert issue["lines"][0]["text"] == "a①Ｓ１b②"
    assert issue["missing_glyphs"] == []

    exact = build_report(
        [record], font, font_size=10, max_width=4, slot_width=2)
    assert exact["ok"] is True

    wide = build_report(
        [record], font, font_size=10, max_width=4, slot_width=2.5)
    issue = wide["issues"][0]
    assert issue["max_line_width_px"] == 4.5
    assert issue["overflow_px"] == 0.5
    assert issue["reasons"] == ["line_overflow"]


def test_build_report_invalid_controls_tab_and_surrogate():
    font = _font(include="abc xyz")
    records = [
        _record("a:1:0", spanish="a\rb\x00c\x7f"),
        _record("a:2:0", spanish="a\tb"),
        _record("a:3:0", spanish="x\ud800y"),
    ]
    report = build_report(
        records, font, font_size=10, max_width=5)

    assert report["summary"]["reason_counts"] == {
        "invalid_control": 2,
        "line_overflow": 1,
    }
    assert report["summary"]["overflow_lines"] == 1
    assert report["summary"]["max_width_px_observed"] == 6.0
    first, second, third = report["issues"]

    assert first["reasons"] == ["invalid_control"]
    assert first["invalid_codepoints"] == ["U+0000", "U+000D", "U+007F"]
    assert first["lines"][0]["width_px"] == 3.0
    assert first["lines"][0]["invalid_codepoints"] == [
        "U+0000", "U+000D", "U+007F"]

    assert second["reasons"] == ["line_overflow"]
    assert second["invalid_codepoints"] == []
    assert second["lines"][0]["width_px"] == 6.0  # 1 + 4 espacios + 1
    assert second["overflow_px"] == 1.0

    assert third["reasons"] == ["invalid_control"]
    assert third["invalid_codepoints"] == ["U+D800"]
    assert third["lines"][0]["width_px"] == 2.0
    assert third["lines"][0]["text"] == "x\ufffdy"
    assert third["spanish"] == "x\ufffdy"
    # El informe con surrogates saneados siempre serializa a UTF-8.
    json.dumps(report, ensure_ascii=False).encode("utf-8")


def test_build_report_sanitizes_surrogates_in_identifiers():
    font = _font(include="abcdef ")
    record = _record(
        "a\ud800:1:0",
        source_file="a\ud800.cg",
        command="MS\ud800GN",
        speaker_ref="な\ud800",
        spanish="abcdef",
    )
    report = build_report(
        [record], font, font_size=10, max_width=5)
    issue = report["issues"][0]
    assert issue["id"] == "a\ufffd:1:0"
    assert issue["source_file"] == "a\ufffd.cg"
    assert issue["command"] == "MS\ufffdGN"
    assert issue["speaker_ref"] == "な\ufffd"
    assert issue["reasons"] == ["line_overflow"]
    json.dumps(report, ensure_ascii=False).encode("utf-8")


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"font_size": 0}, "font_size inválido"),
        ({"font_size": -1}, "font_size inválido"),
        ({"font_size": float("nan")}, "font_size inválido"),
        ({"font_size": float("inf")}, "font_size inválido"),
        ({"font_size": True}, "font_size inválido"),
        ({"max_width": 0}, "max_width inválido"),
        ({"max_width": -0.1}, "max_width inválido"),
        ({"max_width": float("nan")}, "max_width inválido"),
        ({"max_width": float("inf")}, "max_width inválido"),
        ({"max_width": "580"}, "max_width inválido"),
        ({"slot_width": -0.1}, "slot_width inválido"),
        ({"slot_width": float("nan")}, "slot_width inválido"),
        ({"slot_width": float("inf")}, "slot_width inválido"),
        ({"slot_width": True}, "slot_width inválido"),
        ({"max_lines": 0}, "max_lines inválido"),
        ({"max_lines": -1}, "max_lines inválido"),
        ({"max_lines": 2.0}, "max_lines inválido"),
        ({"max_lines": True}, "max_lines inválido"),
    ],
    ids=[
        "font-size-zero", "font-size-negative", "font-size-nan",
        "font-size-inf", "font-size-bool", "max-width-zero",
        "max-width-negative", "max-width-nan", "max-width-inf",
        "max-width-string", "slot-width-negative", "slot-width-nan",
        "slot-width-inf", "slot-width-bool", "max-lines-zero",
        "max-lines-negative", "max-lines-float", "max-lines-bool",
    ],
)
def test_build_report_rejects_invalid_limits(overrides: dict, match: str):
    font = _font()
    with pytest.raises(OverflowCheckError, match=match):
        build_report(
            [_record("a:1:0", spanish="abc")], font, **overrides)


def test_build_report_rejects_empty_records_and_non_metrics():
    font = _font()
    with pytest.raises(OverflowCheckError, match="no contiene registros"):
        build_report([], font)
    with pytest.raises(OverflowCheckError, match="TrueTypeMetrics"):
        build_report([_record("a:1:0", spanish="abc")], object())  # type: ignore[arg-type]


# ---------------------------------------------------------------------------
# check() y E/S
# ---------------------------------------------------------------------------
def test_check_writes_report_and_csv_atomically(tmp_path: Path):
    workspace = tmp_path / "ws"
    records = [
        _record("evt_001:1:0", source_file="evt_001.cg", line_no=1,
                spanish="abcdef"),
        _record("evt_001:2:0", source_file="evt_001.cg", line_no=2,
                spanish="abc"),
        _record("evt,002:1:0", source_file="evt,002.cg", line_no=1,
                spanish="Z", status="pending"),
        _record("evt_001:3:0", source_file="evt_001.cg", line_no=3,
                spanish="  ", status="pending"),
    ]
    source = _write_jsonl(workspace / "dialogues.jsonl", records)
    original = source.read_bytes()
    font_file = tmp_path / "font.ttf"
    font_file.write_bytes(_font_bytes(include="abcdef "))
    report_path = tmp_path / "out" / "report.json"
    csv_path = tmp_path / "out" / "issues.csv"

    report = check(
        workspace,
        font_path=font_file,
        out_path=report_path,
        csv_path=csv_path,
        font_size=10,
        max_width=5,
        max_lines=1,
    )

    assert report["ok"] is False
    assert report["input"] == str(source)
    assert report["font"]["path"] == str(font_file)
    assert report["report"] == str(report_path)
    assert report["csv"] == str(csv_path)
    assert report["summary"] == {
        "records_loaded": 4,
        "records_checked": 3,
        "records_skipped": 1,
        "records_with_issues": 2,
        "reason_counts": {"line_overflow": 1, "missing_glyphs": 1},
        "overflow_lines": 1,
        "max_width_px_observed": 6.0,
        "percent_with_issues": 66.67,
    }
    assert [issue["id"] for issue in report["issues"]] == [
        "evt_001:1:0", "evt,002:1:0"]
    first, second = report["issues"]
    assert first["reasons"] == ["line_overflow"]
    assert first["max_line_width_px"] == 6.0
    assert first["overflow_px"] == 1.0
    assert first["line_count"] == 1
    assert second["reasons"] == ["missing_glyphs"]
    assert second["max_line_width_px"] == 5.0
    assert second["overflow_px"] == 0.0
    assert second["missing_glyphs"] == ["Z"]

    assert source.read_bytes() == original
    assert load_records(source) == records

    raw_report = report_path.read_bytes()
    assert not raw_report.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw_report
    assert raw_report.endswith(b"\n")
    saved = json.loads(raw_report.decode("utf-8"))
    assert saved == report

    raw_csv = csv_path.read_bytes()
    assert not raw_csv.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw_csv
    assert raw_csv.endswith(b"\n")
    rows = list(csv.reader(raw_csv.decode("utf-8").splitlines()))
    assert tuple(rows[0]) == CSV_COLUMNS
    assert rows[1] == [
        "evt_001:1:0", "evt_001.cg", "1", "dialogue", "MSGN",
        "6.00", "1.00", "1", "line_overflow", "", "",
    ]
    assert rows[2] == [
        "evt,002:1:0", "evt,002.cg", "1", "dialogue", "MSGN",
        "5.00", "0.00", "1", "missing_glyphs", "Z", "",
    ]
    # Los campos con coma van entrecomillados.
    assert raw_csv.decode("utf-8").splitlines()[2].startswith(
        '"evt,002:1:0","evt,002.cg"')

    # Segunda ejecución: mismos bytes en informe y CSV.
    check(
        workspace,
        font_path=font_file,
        out_path=report_path,
        csv_path=csv_path,
        font_size=10,
        max_width=5,
        max_lines=1,
    )
    assert report_path.read_bytes() == raw_report
    assert csv_path.read_bytes() == raw_csv


def test_check_clean_workspace_writes_header_only_csv(tmp_path: Path):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", [
        _record("evt:1:0", spanish="abc"),
    ])
    font_file = tmp_path / "font.ttf"
    font_file.write_bytes(_font_bytes(include="abc "))
    csv_path = tmp_path / "issues.csv"

    report = check(
        workspace, font_path=font_file, csv_path=csv_path,
        font_size=10, max_width=5)

    assert report["ok"] is True
    assert report["issues"] == []
    assert report["report"] == str(workspace / "overflow_report.json")
    assert (workspace / "overflow_report.json").is_file()
    raw_csv = csv_path.read_bytes()
    assert raw_csv == (",".join(CSV_COLUMNS) + "\n").encode("utf-8")
    assert not raw_csv.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw_csv


def test_check_accepts_json_bom_and_sniffs_unknown_extension(tmp_path: Path):
    workspace = tmp_path / "ws"
    source = _write_json(workspace / "dialogues.json", [
        _record("evt:1:0", spanish="abc"),
    ])
    source.write_bytes(b"\xef\xbb\xbf" + source.read_bytes())
    font_file = tmp_path / "font.ttf"
    font_file.write_bytes(_font_bytes(include="abc "))

    report = check(
        workspace, font_path=font_file, font_size=10, max_width=5)
    assert report["ok"] is True
    assert report["input"] == str(source)

    other = tmp_path / "data.txt"
    other.write_text(
        json.dumps([_record("evt:2:0", spanish="abc")], ensure_ascii=False),
        encoding="utf-8", newline="\n")
    out_path = tmp_path / "nested" / "custom.json"
    report = check(
        tmp_path / "unused-workspace",
        font_path=font_file,
        input_path=other,
        out_path=out_path,
        font_size=10,
        max_width=5,
    )
    assert report["ok"] is True
    assert report["input"] == str(other)
    assert report["report"] == str(out_path)
    assert out_path.is_file()


def test_check_path_collisions_and_fatal_errors(tmp_path: Path):
    workspace = tmp_path / "ws"
    source = _write_jsonl(workspace / "dialogues.jsonl", [
        _record("evt:1:0", spanish="abc"),
    ])
    original_source = source.read_bytes()
    font_file = tmp_path / "font.ttf"
    font_bytes = _font_bytes(include="abc ")
    font_file.write_bytes(font_bytes)

    with pytest.raises(OverflowCheckError, match="no puede coincidir"):
        check(workspace, font_path=font_file, out_path=source)
    with pytest.raises(OverflowCheckError, match="no puede coincidir"):
        check(workspace, font_path=font_file, csv_path=source)
    with pytest.raises(OverflowCheckError, match="no puede coincidir"):
        check(workspace, font_path=font_file, out_path=font_file)
    with pytest.raises(OverflowCheckError, match="no puede coincidir"):
        check(workspace, font_path=font_file, csv_path=font_file)
    with pytest.raises(OverflowCheckError, match="no puede coincidir"):
        check(workspace, font_path=font_file, input_path=source,
              out_path=source)
    same = tmp_path / "same.out"
    with pytest.raises(OverflowCheckError, match="no puede coincidir"):
        check(workspace, font_path=font_file, out_path=same, csv_path=same)
    with pytest.raises(OverflowCheckError, match="no puede coincidir"):
        check(workspace, font_path=source)
    assert source.read_bytes() == original_source
    assert font_file.read_bytes() == font_bytes

    with pytest.raises(OverflowCheckError, match="no se encontró"):
        check(tmp_path / "missing", font_path=font_file)

    with pytest.raises(OverflowCheckError, match="no existe el archivo"):
        check(workspace, font_path=font_file,
              input_path=tmp_path / "missing.jsonl")

    dup = tmp_path / "dup"
    record = _record("dup:1:0", spanish="abc")
    _write_jsonl(dup / "dialogues.jsonl", [record, record])
    with pytest.raises(OverflowCheckError, match="id duplicado"):
        check(dup, font_path=font_file)

    empty = tmp_path / "empty"
    _write_jsonl(empty / "dialogues.jsonl", [])
    with pytest.raises(OverflowCheckError, match="no contiene registros"):
        check(empty, font_path=font_file)

    invalid_utf8 = tmp_path / "latin.jsonl"
    invalid_utf8.write_bytes(b'{"id": "\xff"}\n')
    with pytest.raises(OverflowCheckError, match="UTF-8"):
        check(workspace, font_path=font_file, input_path=invalid_utf8)

    never = tmp_path / "never.json"
    with pytest.raises(OverflowCheckError, match="no se pudo leer la fuente"):
        check(workspace, font_path=tmp_path / "missing.ttf", out_path=never)
    assert not never.exists()
    assert not (tmp_path / "never.json.part").exists()

    dest_dir = tmp_path / "destino.json"
    dest_dir.mkdir()
    with pytest.raises(OSError):
        check(workspace, font_path=font_file, out_path=dest_dir)
    assert dest_dir.is_dir()
    assert not (tmp_path / "destino.json.part").exists()

    csv_dir = tmp_path / "issues.csv"
    csv_dir.mkdir()
    csv_never = tmp_path / "csv_fail_report.json"
    with pytest.raises(OSError):
        check(workspace, font_path=font_file, out_path=csv_never,
              csv_path=csv_dir)
    assert csv_dir.is_dir()
    assert not (tmp_path / "issues.csv.part").exists()
    assert not csv_never.exists()


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------
def test_cli_success_defaults_and_reports(tmp_path: Path, capsys):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", [
        _record("evt:1:0", spanish="abc"),
        _record("evt:2:0", spanish="", status="pending"),
    ])
    font_file = tmp_path / "font.ttf"
    font_file.write_bytes(_font_bytes(include="abc "))

    code = main([
        "--workspace", str(workspace),
        "--font", str(font_file),
        "--font-size", "10",
        "--max-width", "5",
    ])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert captured.out.splitlines() == [
        "Overflow: 1 de 2 registro(s) medidos (1 sin traducir); "
        "0 con incidencia(s).",
        "Ancho máximo observado: 3.00 px (límite 5 px).",
        f"Informe: {workspace / 'overflow_report.json'}",
    ]
    assert "Motivos:" not in captured.out
    assert "CSV:" not in captured.out
    saved = json.loads(
        (workspace / "overflow_report.json").read_text(encoding="utf-8"))
    assert saved["ok"] is True
    assert saved["font"]["size_px"] == 10.0
    assert saved["limits"]["max_width_px"] == 5.0

    custom = tmp_path / "custom.json"
    code = main([
        "--workspace", str(workspace),
        "--font", str(font_file),
        "--out", str(custom),
    ])
    captured = capsys.readouterr()
    assert code == 0
    assert captured.err == ""
    assert captured.out.splitlines() == [
        "Overflow: 1 de 2 registro(s) medidos (1 sin traducir); "
        "0 con incidencia(s).",
        "Ancho máximo observado: 7.20 px (límite 580 px).",
        f"Informe: {custom}",
    ]
    saved = json.loads(custom.read_text(encoding="utf-8"))
    assert saved["font"]["size_px"] == DEFAULT_FONT_SIZE == 24.0
    assert saved["limits"]["max_width_px"] == DEFAULT_MAX_WIDTH == 580.0


def test_cli_issues_exit_codes_and_csv(tmp_path: Path, capsys):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", [
        _record("evt:1:0", spanish="abcdef"),
        _record("evt:2:0", spanish="Z"),
    ])
    font_file = tmp_path / "font.ttf"
    font_file.write_bytes(_font_bytes(include="abcdef "))
    out_path = tmp_path / "out.json"
    csv_path = tmp_path / "out.csv"

    code = main([
        "--workspace", str(workspace),
        "--font", str(font_file),
        "--font-size", "10",
        "--max-width", "5",
        "--max-lines", "1",
        "--out", str(out_path),
        "--csv", str(csv_path),
    ])
    captured = capsys.readouterr()
    assert code == 1
    assert captured.err == ""
    assert captured.out.splitlines() == [
        "Overflow: 2 de 2 registro(s) medidos (0 sin traducir); "
        "2 con incidencia(s).",
        "Ancho máximo observado: 6.00 px (límite 5 px).",
        "Motivos: line_overflow=1, missing_glyphs=1",
        f"Informe: {out_path}",
        f"CSV: {csv_path}",
    ]
    saved = json.loads(out_path.read_text(encoding="utf-8"))
    assert saved["ok"] is False
    assert len(saved["issues"]) == 2
    assert csv_path.is_file()


def test_cli_fatal_errors(tmp_path: Path, capsys):
    workspace = tmp_path / "ws"
    _write_jsonl(workspace / "dialogues.jsonl", [
        _record("evt:1:0", spanish="abc"),
    ])
    font_file = tmp_path / "font.ttf"
    font_file.write_bytes(_font_bytes(include="abc "))
    default_report = workspace / "overflow_report.json"

    assert main([
        "--workspace", str(tmp_path / "missing"),
        "--font", str(font_file),
    ]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err
    assert "no se encontró" in captured.err

    bad_args = [
        (["--font-size", "0"], "font_size inválido"),
        (["--font-size", "nan"], "font_size inválido"),
        (["--font-size", "inf"], "font_size inválido"),
        (["--max-width", "-1"], "max_width inválido"),
        (["--max-width", "nan"], "max_width inválido"),
        (["--slot-width", "-0.5"], "slot_width inválido"),
        (["--slot-width", "inf"], "slot_width inválido"),
        (["--max-lines", "0"], "max_lines inválido"),
    ]
    for extra, needle in bad_args:
        code = main([
            "--workspace", str(workspace),
            "--font", str(font_file),
            *extra,
        ])
        captured = capsys.readouterr()
        assert code == 2
        assert captured.out == ""
        assert "error:" in captured.err
        assert needle in captured.err
        assert "Traceback" not in captured.err
        assert not default_report.exists()

    bad_font = tmp_path / "bad.ttf"
    bad_font.write_bytes(b"this is not a font file")
    never = tmp_path / "never.json"
    assert main([
        "--workspace", str(workspace),
        "--font", str(bad_font),
        "--out", str(never),
    ]) == 2
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "error:" in captured.err
    assert "SFNT" in captured.err
    assert "Traceback" not in captured.err
    assert not never.exists()
    assert not (tmp_path / "never.json.part").exists()

    assert main([
        "--workspace", str(workspace),
        "--font", str(tmp_path / "missing.ttf"),
        "--out", str(never),
    ]) == 2
    captured = capsys.readouterr()
    assert "no se pudo leer la fuente" in captured.err
    assert not never.exists()

    with pytest.raises(SystemExit) as exc:
        main(["--workspace", str(workspace)])
    assert exc.value.code == 2
    capsys.readouterr()

    with pytest.raises(SystemExit) as exc:
        main([
            "--workspace", str(workspace),
            "--font", str(font_file),
            "--bogus",
        ])
    assert exc.value.code == 2
    capsys.readouterr()
