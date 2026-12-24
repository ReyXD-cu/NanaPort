#!/usr/bin/env python3
"""Parsea scripts narrativos .cg de Nana (PS2).

Formato verificado sobre los 1092 scripts de STORY/ALLSC.NKP (2026-12-19):
    - Texto plano CP932 (Shift-JIS), sin cabecera binaria.
    - Líneas terminadas en CRLF; una orden por línea.
    - Indentación con tabuladores para reflejar bloques; // introduce comentario.
    - Etiquetas: @NOMBRE (p. ej. @LL_IF_000).
    - Órdenes: PALABRA args..., p. ej. MSGN 50180 "なな" "texto...".
    - Argumentos: cadenas "..." (sin escapes), grupos equilibrados ( ... )
      y átomos sueltos (números, registros G0/R0, etiquetas @..., etc.).
    - Padding de bytes NUL al final hasta el span del paquete (alineación).

Controles de texto presentes en las cadenas del juego:
    ①ｎ        salto de línea dentro del mensaje (U+2460 + U+FF4E)
    ①Ｓ１..３  ranuras de sustitución (U+2460 + U+FF33 + dígito fullwidth)
    ② / ③     glifos T1 ordinarios (U+2461/U+2462), no controles de runtime;
               el parser los expone como segmentos ``marker`` por compatibilidad
Un ① no seguido de ｎ o Ｓ<dígito> se conserva como texto literal
(p. ej. el caso aislado "①正解"). El tokenizer T1 del ELF también reconoce
①ｒ, ①ｃ, ①ａ, ①ｓ, ①ｚ y ①Ｓn, pero el corpus solo contiene ①ｎ y ①Ｓ１..３
(ver docs/formats.md §6).

Ejemplos:
    python tools/parse_cg.py out/cg_samples/evt_H_1_00.cg --show
    python tools/parse_cg.py script.cg --strings
    python tools/parse_cg.py scripts/*.cg --summary --json out/cg.json
"""
from __future__ import annotations

import argparse
import json
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

CG_ENCODING = "cp932"
CTRL_OPEN = "\u2460"
CTRL_MARKERS = "\u2461\u2462"  # ②/③: glifos T1 ordinarios; se segmentan como "marker" por compatibilidad
FULLWIDTH_N = "\uff4e"
FULLWIDTH_S = "\uff33"
FULLWIDTH_DIGITS = "１２３４５６７８９"
LINE_BREAK = CTRL_OPEN + FULLWIDTH_N


class CgError(ValueError):
    """Script .cg ilegible o con codificación inválida."""


class CgParseError(ValueError):
    """Error sintáctico en una línea concreta del script."""


@dataclass
class CgSegment:
    kind: str  # "text" | "line_break" | "slot" | "marker" (②/③ son glifos T1)
    text: str


@dataclass
class CgArg:
    kind: str  # "string" | "group" | "atom"
    raw: str
    value: str


@dataclass
class CgStatement:
    line_no: int
    kind: str  # "command" | "label"
    keyword: str | None
    label: str | None
    indent: str
    comment: str | None
    raw: str
    args: list[CgArg] = field(default_factory=list)


@dataclass
class CgText:
    path: str
    line_no: int
    command: str
    string_index: int
    arg_index: int
    value: str
    segments: list[CgSegment]


@dataclass
class CgScript:
    path: str
    byte_size: int
    logical_size: int
    line_count: int
    blank_lines: int
    comment_lines: int
    label_count: int
    statements: list[CgStatement]
    errors: list[str]
    warnings: list[str]
    lines: list[str] = field(default_factory=list, repr=False)

    def texts(self) -> list[CgText]:
        records: list[CgText] = []
        for statement in self.statements:
            if statement.kind != "command" or not statement.keyword:
                continue
            string_index = 0
            for arg_index, arg in enumerate(statement.args):
                if arg.kind != "string":
                    continue
                records.append(CgText(
                    path=self.path,
                    line_no=statement.line_no,
                    command=statement.keyword,
                    string_index=string_index,
                    arg_index=arg_index,
                    value=arg.value,
                    segments=split_text_controls(arg.value),
                ))
                string_index += 1
        return records

    def control_counts(self) -> dict[str, int]:
        counts: dict[str, int] = {}
        for text in self.texts():
            for seg in text.segments:
                if seg.kind != "text":
                    counts[seg.kind] = counts.get(seg.kind, 0) + 1
        return counts


def split_text_controls(text: str) -> list[CgSegment]:
    """Divide una cadena en texto literal y controles reconocidos."""
    segments: list[CgSegment] = []
    buffer: list[str] = []

    def flush() -> None:
        if buffer:
            segments.append(CgSegment("text", "".join(buffer)))
            buffer.clear()

    i = 0
    length = len(text)
    while i < length:
        ch = text[i]
        if ch == CTRL_OPEN:
            nxt = text[i + 1] if i + 1 < length else ""
            if nxt == FULLWIDTH_N:
                flush()
                segments.append(CgSegment("line_break", LINE_BREAK))
                i += 2
                continue
            if (nxt == FULLWIDTH_S and i + 2 < length
                    and text[i + 2] in FULLWIDTH_DIGITS):
                flush()
                segments.append(CgSegment("slot", text[i:i + 3]))
                i += 3
                continue
            # ① sin secuencia conocida: se conserva como texto literal.
        elif ch in CTRL_MARKERS:
            flush()
            segments.append(CgSegment("marker", ch))
            i += 1
            continue
        buffer.append(ch)
        i += 1
    flush()
    return segments


def tokenize_args(rest: str) -> tuple[list[CgArg], str | None]:
    """Tokeniza los argumentos de una línea y devuelve (args, comentario)."""
    args: list[CgArg] = []
    i = 0
    length = len(rest)
    while i < length:
        ch = rest[i]
        if ch.isspace():
            i += 1
            continue
        if rest.startswith("//", i):
            return args, rest[i + 2:].strip() or None
        if ch == '"':
            end = rest.find('"', i + 1)
            if end < 0:
                raise CgParseError("cadena sin cerrar")
            raw = rest[i:end + 1]
            args.append(CgArg("string", raw, rest[i + 1:end]))
            i = end + 1
            continue
        if ch == '(':
            depth = 0
            j = i
            while j < length:
                cj = rest[j]
                if cj == '"':
                    quote_end = rest.find('"', j + 1)
                    if quote_end < 0:
                        raise CgParseError("cadena sin cerrar dentro de un grupo")
                    j = quote_end + 1
                    continue
                if cj == '(':
                    depth += 1
                elif cj == ')':
                    depth -= 1
                    if depth == 0:
                        break
                j += 1
            if j >= length or depth != 0:
                raise CgParseError("paréntesis sin cerrar")
            raw = rest[i:j + 1]
            args.append(CgArg("group", raw, raw[1:-1].strip()))
            i = j + 1
            continue
        if ch == ')':
            raise CgParseError("paréntesis de cierre inesperado")
        j = i
        while (j < length and not rest[j].isspace()
               and rest[j] not in '("' and not rest.startswith("//", j)):
            j += 1
        if j == i:
            raise CgParseError(f"carácter inesperado {rest[i]!r}")
        atom = rest[i:j]
        args.append(CgArg("atom", atom, atom))
        i = j
    return args, None


def parse_cg_bytes(raw: bytes, path: str = "<memoria>") -> CgScript:
    """Decodifica y parsea un script .cg completo."""
    logical = raw.rstrip(b"\x00")
    try:
        text = logical.decode(CG_ENCODING)
    except UnicodeDecodeError as exc:
        raise CgError(f"{path}: CP932 inválido: {exc}") from exc
    lines = text.split("\n") if text else []
    script = CgScript(
        path=path, byte_size=len(raw), logical_size=len(logical),
        line_count=len(lines), blank_lines=0, comment_lines=0, label_count=0,
        statements=[], errors=[], warnings=[], lines=[],
    )
    for line_no, raw_line in enumerate(lines, 1):
        line = raw_line[:-1] if raw_line.endswith("\r") else raw_line
        script.lines.append(line)
        stripped = line.lstrip(" \t")
        if not stripped:
            script.blank_lines += 1
            continue
        indent = line[:len(line) - len(stripped)]
        if stripped.startswith("//"):
            script.comment_lines += 1
            continue
        try:
            if stripped.startswith("@"):
                parts = stripped.split(None, 1)
                label = parts[0]
                rest = parts[1] if len(parts) > 1 else ""
                if not (len(label) > 1 and all(c.isalnum() or c == "_" for c in label[1:])):
                    raise CgParseError(f"etiqueta inválida {label!r}")
                comment = None
                if rest.strip():
                    if rest.lstrip().startswith("//"):
                        comment = rest.lstrip()[2:].strip() or None
                    else:
                        raise CgParseError(f"texto inesperado tras la etiqueta: {rest.strip()!r}")
                script.statements.append(CgStatement(
                    line_no=line_no, kind="label", keyword=None, label=label,
                    indent=indent, comment=comment, raw=line, args=[]))
                script.label_count += 1
                continue
            j = 0
            while j < len(stripped) and (stripped[j].isalnum() or stripped[j] == "_"):
                j += 1
            keyword = stripped[:j]
            if not keyword or not (keyword[0].isalpha() or keyword[0] == "_"):
                raise CgParseError(f"orden no reconocida: {stripped[:40]!r}")
            args, comment = tokenize_args(stripped[j:])
            script.statements.append(CgStatement(
                line_no=line_no, kind="command", keyword=keyword, label=None,
                indent=indent, comment=comment, raw=line, args=args))
        except CgParseError as exc:
            script.errors.append(f"línea {line_no}: {exc}")
    return script


def parse_cg_file(path: Path) -> CgScript:
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise CgError(f"no se puede leer {path}: {exc}") from exc
    return parse_cg_bytes(raw, path.as_posix())


def script_to_dict(script: CgScript) -> dict[str, Any]:
    texts = script.texts()
    return {
        "path": script.path,
        "byte_size": script.byte_size,
        "logical_size": script.logical_size,
        "line_count": script.line_count,
        "blank_lines": script.blank_lines,
        "comment_lines": script.comment_lines,
        "label_count": script.label_count,
        "errors": script.errors,
        "warnings": script.warnings,
        "control_counts": script.control_counts(),
        "statements": [
            {
                "line_no": st.line_no,
                "kind": st.kind,
                "keyword": st.keyword,
                "label": st.label,
                "indent": st.indent,
                "comment": st.comment,
                "raw": st.raw,
                "args": [asdict(arg) for arg in st.args],
            }
            for st in script.statements
        ],
        "texts": [
            {
                "line_no": tx.line_no,
                "command": tx.command,
                "string_index": tx.string_index,
                "arg_index": tx.arg_index,
                "value": tx.value,
                "segments": [asdict(seg) for seg in tx.segments],
            }
            for tx in texts
        ],
    }


def _ensure_utf8_stdout() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):
            pass


def _summary_line(script: CgScript) -> str:
    commands = sum(1 for st in script.statements if st.kind == "command")
    controls = script.control_counts()
    controls_text = ", ".join(f"{k}={v}" for k, v in sorted(controls.items())) or "ninguno"
    return (f"{script.path}: {script.logical_size} bytes lógicos, "
            f"{script.line_count} líneas ({script.blank_lines} en blanco), "
            f"{commands} órdenes, {script.label_count} etiquetas, "
            f"{len(script.texts())} cadenas, controles: {controls_text}; "
            f"errores={len(script.errors)}")


def _print_show(script: CgScript) -> None:
    print(f"=== {script.path} ===")
    print(_summary_line(script))
    width = max(4, len(str(max(script.line_count, 1))))
    for line_no, line in enumerate(script.lines, 1):
        print(f"{line_no:>{width}}: {line}")
    for error in script.errors:
        print(f"  ! {error}", file=sys.stderr)
    for warning in script.warnings:
        print(f"  aviso: {warning}", file=sys.stderr)


def _print_strings(scripts: list[CgScript]) -> None:
    rows: list[tuple[str, str, str, str]] = []
    for script in scripts:
        for text in script.texts():
            rows.append((
                f"{Path(script.path).name}:{text.line_no}",
                text.command,
                f"#{text.string_index}",
                text.value,
            ))
    if not rows:
        print("Sin cadenas.")
        return
    widths = [max(len(row[i]) for row in rows) for i in range(3)]
    print(f"{'archivo:línea':<{widths[0]}}  {'orden':<{widths[1]}}  {'#':<{widths[2]}}  texto")
    for col0, col1, col2, value in rows:
        print(f"{col0:<{widths[0]}}  {col1:<{widths[1]}}  {col2:<{widths[2]}}  {value}")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("paths", nargs="+", help="scripts .cg a analizar")
    mode = ap.add_mutually_exclusive_group()
    mode.add_argument("--show", action="store_true",
                      help="mostrar el script decodificado (modo por defecto)")
    mode.add_argument("--summary", action="store_true", help="solo resumen por archivo")
    mode.add_argument("--strings", action="store_true",
                      help="tabla de cadenas de texto con su orden y línea")
    ap.add_argument("--json", metavar="ARCHIVO", help="escribir el resultado en JSON")
    ap.add_argument("--check", action="store_true",
                    help="devolver código 1 si hay errores de parseo")
    return ap


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    scripts: list[CgScript] = []
    had_fatal = False
    for raw_path in args.paths:
        path = Path(raw_path)
        try:
            script = parse_cg_file(path)
        except CgError as exc:
            print(f"error: {exc}", file=sys.stderr)
            had_fatal = True
            continue
        scripts.append(script)

    if args.strings:
        _print_strings(scripts)
        for script in scripts:
            for error in script.errors:
                print(f"error: {script.path}: {error}", file=sys.stderr)
    elif args.summary:
        for script in scripts:
            print(_summary_line(script))
            for error in script.errors:
                print(f"  error: {error}", file=sys.stderr)
            for warning in script.warnings:
                print(f"  aviso: {warning}", file=sys.stderr)
    else:
        for script in scripts:
            _print_show(script)

    if args.json:
        out_path = Path(args.json)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        payload = [script_to_dict(script) for script in scripts]
        out_path.write_text(
            json.dumps(payload, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8", newline="\n")
        print(f"JSON escrito en {out_path}")

    if had_fatal:
        return 2
    if args.check and any(script.errors for script in scripts):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
