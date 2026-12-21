"""Tests unitarios de tools/parse_cg.py con scripts .cg sintéticos en CP932."""
from __future__ import annotations

import json

import pytest

import parse_cg
from parse_cg import (
    CgError,
    CgParseError,
    LINE_BREAK,
    main,
    parse_cg_bytes,
    parse_cg_file,
    script_to_dict,
    split_text_controls,
    tokenize_args,
)


def test_split_text_controls_known_sequences():
    segments = split_text_controls("a①ｎb①Ｓ１c②d③e①正解")
    assert [(s.kind, s.text) for s in segments] == [
        ("text", "a"),
        ("line_break", LINE_BREAK),
        ("text", "b"),
        ("slot", "①Ｓ１"),
        ("text", "c"),
        ("marker", "②"),
        ("text", "d"),
        ("marker", "③"),
        ("text", "e①正解"),
    ]


@pytest.mark.parametrize(
    "text",
    ["①", "①Ｓ", "①ＳＸ", "①ｘ", "①ｎ", "①①", "①正", "①n", "①S1", "x"],
)
def test_split_text_controls_incomplete_or_unknown(text):
    segments = split_text_controls(text)
    if text == "①ｎ":
        assert [s.kind for s in segments] == ["line_break"]
    else:
        # ① sin secuencia conocida se conserva literal; nada se pierde.
        assert "".join(s.text for s in segments) == text
        if "②" not in text and "③" not in text:
            assert [s.kind for s in segments] == ["text"]


def test_split_text_controls_slots_beyond_3_and_repeated():
    segments = split_text_controls("①Ｓ９①Ｓ１②③①Ｓ０")
    assert [(s.kind, s.text) for s in segments] == [
        ("slot", "①Ｓ９"),
        ("slot", "①Ｓ１"),
        ("marker", "②"),
        ("marker", "③"),
        ("text", "①Ｓ０"),
    ]


def test_tokenize_args_strings_groups_atoms_and_comments():
    args, comment = tokenize_args(' 123 "なな" ( ( G3 >= 200 ) == 0 ) R0 // nota final')
    assert comment == "nota final"
    assert [(a.kind, a.raw, a.value) for a in args] == [
        ("atom", "123", "123"),
        ("string", '"なな"', "なな"),
        ("group", "( ( G3 >= 200 ) == 0 )", "( G3 >= 200 ) == 0"),
        ("atom", "R0", "R0"),
    ]


def test_tokenize_args_group_with_quotes_and_empty_group():
    args, comment = tokenize_args('( "a)b" ( 1 ) ) ()')
    assert comment is None
    assert args[0].kind == "group"
    assert args[0].raw == '( "a)b" ( 1 ) )'
    assert args[1].kind == "group"
    assert args[1].raw == "()"
    assert args[1].value == ""


@pytest.mark.parametrize(
    "text,message",
    [
        ('"sin cerrar', "cadena sin cerrar"),
        ("( 1 + ( 2 )", "paréntesis sin cerrar"),
        ('( "x )', "cadena sin cerrar dentro de un grupo"),
        (")", "paréntesis de cierre inesperado"),
    ],
)
def test_tokenize_args_errors(text, message):
    with pytest.raises(CgParseError, match=message):
        tokenize_args(text)


SCRIPT_LINES = [
    "// comentario de cabecera",
    "",
    "\tEXECMODE ( 0 )",
    "\tBGMPLAY ( 2 ) // BGM de fondo",
    '\tMSGN 123 "なな" "あ、もしもし①ｎななですけど……"',
    "@LL_IF_000 // etiqueta de control",
    "\tOPE R0 = ( ( G3 >= 200 ) == 0 )",
    "\tIF R0 JMP @LL_IF_000",
    '\tPUSHD "①Ｓ１、空いてる？②"',
    "\tPUSH ( 10 ) // G0  int day",
    "\tEOF",
]


def _script_bytes(lines=None, padding: int = 7) -> bytes:
    text = "\r\n".join(SCRIPT_LINES if lines is None else lines)
    return text.encode("cp932") + b"\x00" * padding


def test_parse_script_cp932_statements_texts_and_controls():
    raw = _script_bytes()
    script = parse_cg_bytes(raw, "synthetic.cg")
    assert script.errors == []
    assert script.byte_size == len(raw)
    assert script.logical_size == len(raw) - 7
    assert script.line_count == len(SCRIPT_LINES)
    assert script.blank_lines == 1
    assert script.comment_lines == 1
    assert script.label_count == 1
    assert len(script.statements) == 9
    assert all("\r" not in line for line in script.lines)

    exe = script.statements[0]
    assert (exe.kind, exe.keyword, exe.line_no, exe.indent) == ("command", "EXECMODE", 3, "\t")
    assert [(a.kind, a.value) for a in exe.args] == [("group", "0")]

    bgm = script.statements[1]
    assert bgm.comment == "BGM de fondo"
    assert [a.kind for a in bgm.args] == ["group"]

    msgn = script.statements[2]
    assert msgn.keyword == "MSGN"
    assert [(a.kind, a.value) for a in msgn.args] == [
        ("atom", "123"), ("string", "なな"), ("string", "あ、もしもし①ｎななですけど……"),
    ]

    label = script.statements[3]
    assert (label.kind, label.label, label.comment) == ("label", "@LL_IF_000", "etiqueta de control")

    ope = script.statements[4]
    assert [(a.kind, a.value) for a in ope.args] == [
        ("atom", "R0"), ("atom", "="), ("group", "( G3 >= 200 ) == 0"),
    ]

    if_stmt = script.statements[5]
    assert [(a.kind, a.value) for a in if_stmt.args] == [
        ("atom", "R0"), ("atom", "JMP"), ("atom", "@LL_IF_000"),
    ]

    pushd = script.statements[6]
    assert [(a.kind, a.value) for a in pushd.args] == [("string", "①Ｓ１、空いてる？②")]

    push = script.statements[7]
    assert push.comment == "G0  int day"
    assert [(a.kind, a.value) for a in push.args] == [("group", "10")]

    eof = script.statements[8]
    assert eof.keyword == "EOF" and eof.args == []

    texts = script.texts()
    assert [(t.command, t.line_no, t.string_index, t.arg_index) for t in texts] == [
        ("MSGN", 5, 0, 1),
        ("MSGN", 5, 1, 2),
        ("PUSHD", 9, 0, 0),
    ]
    assert texts[0].value == "なな"
    assert [s.kind for s in texts[1].segments] == ["text", "line_break", "text"]
    assert [s.kind for s in texts[2].segments] == ["slot", "text", "marker"]
    assert script.control_counts() == {"line_break": 1, "slot": 1, "marker": 1}


def test_trailing_crlf_adds_empty_final_line_and_nul_stripping():
    raw = ("EOF\r\n".encode("cp932") + b"\x00" * 5)
    script = parse_cg_bytes(raw, "eof.cg")
    assert script.logical_size == 5
    assert script.lines == ["EOF", ""]
    assert script.line_count == 2
    assert script.blank_lines == 1
    assert script.errors == []


def test_script_without_errors_serializes_to_json():
    script = parse_cg_bytes(_script_bytes(), "synthetic.cg")
    payload = script_to_dict(script)
    round_trip = json.loads(json.dumps(payload, ensure_ascii=False))
    assert round_trip["path"] == "synthetic.cg"
    assert round_trip["control_counts"] == {"line_break": 1, "slot": 1, "marker": 1}
    assert len(round_trip["statements"]) == 9
    assert round_trip["statements"][2]["args"][1]["value"] == "なな"
    assert round_trip["texts"][1]["segments"][1]["kind"] == "line_break"
    assert round_trip["errors"] == []


def test_parse_errors_are_collected_per_line():
    lines = [
        '@BAD-LABEL',
        '@OK extra',
        '123',
        '!bad',
        'MSGN 1 "sin cerrar',
        'MSGN 2 "ok" ( 1',
        'MSGN 3 "bien"',
    ]
    script = parse_cg_bytes("\r\n".join(lines).encode("cp932"), "bad.cg")
    assert len(script.errors) == 6
    joined = "\n".join(script.errors)
    assert "línea 1: etiqueta inválida" in joined
    assert "línea 2: texto inesperado tras la etiqueta" in joined
    assert "línea 3: orden no reconocida" in joined
    assert "línea 4: orden no reconocida" in joined
    assert "línea 5: cadena sin cerrar" in joined
    assert "línea 6: paréntesis sin cerrar" in joined
    assert len(script.statements) == 1
    assert script.statements[0].keyword == "MSGN"


def test_label_without_comment_and_tabs_only_line():
    raw = "\t@LOOP_1\r\n\t   \r\n\tEOF\r\n".encode("cp932")
    script = parse_cg_bytes(raw, "labels.cg")
    assert script.errors == []
    assert script.label_count == 1
    assert script.blank_lines == 2  # línea de espacios + línea final vacía tras CRLF
    assert script.statements[0].label == "@LOOP_1"
    assert script.statements[0].comment is None


def test_invalid_cp932_raises_cg_error():
    with pytest.raises(CgError, match="CP932 inválido"):
        parse_cg_bytes(b'MSGN 1 "\x82\x00\x00', "bad.cg")
    with pytest.raises(CgError):
        parse_cg_bytes(b"\x81", "bad.cg")


def test_parse_cg_file_missing_raises(tmp_path):
    with pytest.raises(CgError, match="no se puede leer"):
        parse_cg_file(tmp_path / "missing.cg")


def test_cli_summary_show_strings_json_and_check(tmp_path, capsys):
    good = tmp_path / "good.cg"
    good.write_bytes(_script_bytes())
    json_path = tmp_path / "out.json"

    assert main([str(good), "--summary", "--json", str(json_path)]) == 0
    out = capsys.readouterr().out
    assert "errores=0" in out
    assert "BGM de fondo" not in out  # el resumen no vuelca el script
    payload = json.loads(json_path.read_text(encoding="utf-8"))
    assert len(payload) == 1
    assert payload[0]["path"] == good.as_posix()
    assert payload[0]["texts"][1]["value"] == "あ、もしもし①ｎななですけど……"

    assert main([str(good), "--strings"]) == 0
    out = capsys.readouterr().out
    assert "MSGN" in out and "あ、もしもし①ｎななですけど……" in out
    assert "PUSHD" in out and "①Ｓ１、空いてる？②" in out

    assert main([str(good), "--show"]) == 0
    out = capsys.readouterr().out
    assert "\tMSGN 123 \"なな\"" in out
    assert "@LL_IF_000" in out
    assert "errores=0" in out

    bad = tmp_path / "bad.cg"
    bad.write_bytes(b'MSGN 1 "sin cerrar\r\n')
    assert main([str(bad), "--summary", "--check"]) == 1
    captured = capsys.readouterr()
    assert "error:" in captured.err and "línea 1" in captured.err

    assert main([str(tmp_path / "missing.cg"), "--check"]) == 2
    assert "error:" in capsys.readouterr().err


def test_cli_strings_empty_script(tmp_path, capsys):
    path = tmp_path / "empty.cg"
    path.write_bytes(b"\x00" * 4)
    assert main([str(path), "--strings"]) == 0
    assert "Sin cadenas." in capsys.readouterr().out
