#!/usr/bin/env python3
"""Exporta los diálogos del espacio de trabajo a CSV o PO editables.

Lee un workspace generado por ``translate_extract.py`` (``dialogues.jsonl`` o
``dialogues.json``, esquema 1) y produce una hoja CSV o un catálogo gettext PO
en UTF-8 sin BOM y con finales de línea LF. La exportación es determinista, no
modifica la entrada y escribe la salida de forma atómica (``.part`` -> destino).

Columnas CSV:
    id, source_file, line_no, offset, command, role, string_index,
    speaker_ref, japanese, spanish, status, control_codes,
    translator_notes, reviewer_notes

- ``speaker_ref`` vacío equivale a ``null`` en el JSON.
- ``control_codes`` es una lista separada por espacios (p. ej. ``①ｎ ②``).
- ``line_no`` y ``offset`` son enteros decimales; ``offset`` es el offset
  absoluto del blob ``.cg`` dentro de ``STORY/ALLSC.NKP``.

PO (gettext):
- Cabecera UTF-8 con ``Language: es``; una entrada por registro con
  ``msgctxt = id``, ``msgid = japanese`` y ``msgstr = spanish``.
- Comentarios ``#.`` (command, role, speaker_ref, control_codes, offset,
  status) y ``#:`` (source_file:line_no).

Entrada por defecto: ``<workspace>/dialogues.jsonl`` si existe; si no,
``<workspace>/dialogues.json``. Salida por defecto: ``<workspace>/dialogues.csv``
o ``<workspace>/dialogues.po``.

Códigos de salida:
    0  exportación correcta
    2  error de entrada/salida, validación o argumentos (no se escribe salida)

Ejemplos:
    python tools/translate_export.py --workspace translation/workspace
    python tools/translate_export.py --workspace translation/workspace \\
        --format po --out translation/workspace/dialogues.po
    python tools/translate_export.py --workspace translation/workspace \\
        --chapter evt_001 --role dialogue --role option --out out/evt_001.csv
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from pathlib import Path
from typing import Any

SCHEMA_VERSION = 1
ROLES = ("speaker", "dialogue", "option", "message", "text")
STATUSES = ("pending", "translated", "reviewed", "approved")
INPUT_NAMES = ("dialogues.jsonl", "dialogues.json")
OUTPUT_NAMES = {"csv": "dialogues.csv", "po": "dialogues.po"}
CSV_COLUMNS = (
    "id",
    "source_file",
    "line_no",
    "offset",
    "command",
    "role",
    "string_index",
    "speaker_ref",
    "japanese",
    "spanish",
    "status",
    "control_codes",
    "translator_notes",
    "reviewer_notes",
)
REQUIRED_FIELDS = (
    "id",
    "source_file",
    "line_no",
    "offset",
    "command",
    "role",
    "string_index",
    "speaker_ref",
    "japanese",
    "segments",
    "control_codes",
    "spanish",
    "status",
    "translator_notes",
    "reviewer_notes",
)
PO_HEADER_FIELDS = (
    ("Project-Id-Version", "NanaPort"),
    ("Report-Msgid-Bugs-To", ""),
    ("POT-Creation-Date", ""),
    ("PO-Revision-Date", ""),
    ("Last-Translator", ""),
    ("Language-Team", ""),
    ("Language", "es"),
    ("MIME-Version", "1.0"),
    ("Content-Type", "text/plain; charset=UTF-8"),
    ("Content-Transfer-Encoding", "8bit"),
    ("X-Generator", "NanaPort translate_export.py"),
)


class ExportError(ValueError):
    """Entrada inválida, filtros incompatibles o error de exportación."""


def _is_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool)


def validate_record(raw: Any, label: str) -> dict[str, Any]:
    """Valida un registro del esquema 1 y lo devuelve sin modificar."""
    if not isinstance(raw, dict):
        raise ExportError(f"{label}: se esperaba un objeto JSON")
    for field in REQUIRED_FIELDS:
        if field not in raw:
            raise ExportError(f"{label}: falta el campo obligatorio '{field}'")

    for field in ("id", "source_file", "command"):
        value = raw[field]
        if not isinstance(value, str) or not value:
            raise ExportError(
                f"{label}: '{field}' debe ser una cadena no vacía")
    for field in ("line_no", "offset", "string_index"):
        value = raw[field]
        if not _is_int(value) or value < 0:
            raise ExportError(
                f"{label}: '{field}' debe ser un entero no negativo")
    if raw["line_no"] < 1:
        raise ExportError(f"{label}: 'line_no' debe ser >= 1")

    if raw["role"] not in ROLES:
        raise ExportError(
            f"{label}: 'role' inválido {raw['role']!r} "
            f"(esperado: {', '.join(ROLES)})")
    if raw["status"] not in STATUSES:
        raise ExportError(
            f"{label}: 'status' inválido {raw['status']!r} "
            f"(esperado: {', '.join(STATUSES)})")

    speaker_ref = raw["speaker_ref"]
    if speaker_ref is not None and not isinstance(speaker_ref, str):
        raise ExportError(
            f"{label}: 'speaker_ref' debe ser una cadena o null")
    for field in ("japanese", "spanish", "translator_notes", "reviewer_notes"):
        if not isinstance(raw[field], str):
            raise ExportError(f"{label}: '{field}' debe ser una cadena")

    segments = raw["segments"]
    if not isinstance(segments, list):
        raise ExportError(f"{label}: 'segments' debe ser una lista")
    for index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            raise ExportError(
                f"{label}: 'segments[{index}]' debe ser un objeto JSON")
        for key in ("kind", "text"):
            if not isinstance(segment.get(key), str):
                raise ExportError(
                    f"{label}: 'segments[{index}].{key}' debe ser una cadena")

    controls = raw["control_codes"]
    if not isinstance(controls, list) or not all(
            isinstance(token, str) for token in controls):
        raise ExportError(
            f"{label}: 'control_codes' debe ser una lista de cadenas")
    return raw


def _parse_jsonl(text: str, path: Path) -> list[tuple[str, Any]]:
    parsed: list[tuple[str, Any]] = []
    for line_no, line in enumerate(text.splitlines(), 1):
        if not line.strip():
            continue
        label = f"{path}:{line_no}"
        try:
            obj = json.loads(line)
        except json.JSONDecodeError as exc:
            raise ExportError(
                f"{label}: JSON inválido: {exc.msg} "
                f"(columna {exc.colno})") from exc
        parsed.append((label, obj))
    return parsed


def _parse_json(text: str, path: Path) -> list[tuple[str, Any]]:
    try:
        data = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ExportError(
            f"{path}:{exc.lineno}:{exc.colno}: JSON inválido: {exc.msg}"
        ) from exc
    if not isinstance(data, list):
        raise ExportError(
            f"{path}: se esperaba una matriz JSON de registros (lista)")
    return [(f"{path}[{index}]", obj) for index, obj in enumerate(data)]


def load_records(path: Path) -> list[dict[str, Any]]:
    """Carga y valida un ``dialogues.json`` o ``dialogues.jsonl`` (esquema 1)."""
    path = Path(path)
    if not path.exists():
        raise ExportError(f"no existe el archivo de entrada: {path}")
    if not path.is_file():
        raise ExportError(f"la entrada no es un archivo: {path}")
    try:
        text = path.read_text(encoding="utf-8-sig")
    except UnicodeDecodeError as exc:
        raise ExportError(f"{path}: el archivo no es UTF-8 válido") from exc
    except OSError as exc:
        raise ExportError(f"no se pudo leer {path}: {exc}") from exc

    suffix = path.suffix.lower()
    if suffix == ".jsonl":
        parsed = _parse_jsonl(text, path)
    elif suffix == ".json":
        parsed = _parse_json(text, path)
    elif text.lstrip().startswith("["):
        parsed = _parse_json(text, path)
    else:
        parsed = _parse_jsonl(text, path)

    records: list[dict[str, Any]] = []
    seen: dict[str, str] = {}
    for label, raw in parsed:
        record = validate_record(raw, label)
        record_id = record["id"]
        if record_id in seen:
            raise ExportError(
                f"{label}: id duplicado {record_id!r} (ya definido en "
                f"{seen[record_id]})")
        seen[record_id] = label
        records.append(record)
    return records


def _dedupe(values: list[str]) -> list[str]:
    return list(dict.fromkeys(values))


def filter_records(
    records: list[dict[str, Any]],
    *,
    chapters: list[str] | None = None,
    roles: list[str] | None = None,
) -> list[dict[str, Any]]:
    """Aplica filtros de capítulo (stem o nombre de ``source_file``) y rol."""
    chapters = _dedupe(list(chapters or []))
    roles = _dedupe(list(roles or []))
    for role in roles:
        if role not in ROLES:
            raise ExportError(
                f"rol desconocido {role!r} (válidos: {', '.join(ROLES)})")

    if chapters:
        known: set[str] = set()
        for record in records:
            known.add(record["source_file"])
            known.add(Path(record["source_file"]).stem)
        missing = [chapter for chapter in chapters if chapter not in known]
        if missing:
            raise ExportError(
                "capítulo(s) sin registros: " + ", ".join(missing))
        wanted = set(chapters)
        records = [
            record for record in records
            if record["source_file"] in wanted
            or Path(record["source_file"]).stem in wanted
        ]
    if roles:
        wanted_roles = set(roles)
        records = [record for record in records if record["role"] in wanted_roles]

    if not records:
        raise ExportError("no hay registros que exportar")
    return records


def record_to_csv_row(record: dict[str, Any]) -> list[str]:
    """Convierte un registro del esquema 1 en una fila CSV (orden fijo)."""
    speaker_ref = record["speaker_ref"]
    return [
        record["id"],
        record["source_file"],
        str(record["line_no"]),
        str(record["offset"]),
        record["command"],
        record["role"],
        str(record["string_index"]),
        "" if speaker_ref is None else speaker_ref,
        record["japanese"],
        record["spanish"],
        record["status"],
        " ".join(record["control_codes"]),
        record["translator_notes"],
        record["reviewer_notes"],
    ]


def _write_atomic(path: Path, write_body) -> Path:
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="") as fh:
            write_body(fh)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def write_csv(records: list[dict[str, Any]], path: Path) -> Path:
    """Escribe los registros como CSV UTF-8 sin BOM con finales LF."""
    def body(fh) -> None:
        writer = csv.writer(fh, lineterminator="\n")
        writer.writerow(CSV_COLUMNS)
        for record in records:
            writer.writerow(record_to_csv_row(record))

    return _write_atomic(path, body)


def _po_escape(text: str) -> str:
    out: list[str] = []
    for char in text:
        if char == "\\":
            out.append("\\\\")
        elif char == '"':
            out.append('\\"')
        elif char == "\n":
            out.append("\\n")
        elif char == "\r":
            out.append("\\r")
        elif char == "\t":
            out.append("\\t")
        elif ord(char) < 0x20 or ord(char) == 0x7F:
            out.append(f"\\{ord(char):03o}")
        else:
            out.append(char)
    return "".join(out)


def _po_metadata(record: dict[str, Any]) -> str:
    parts = [f"command={record['command']}", f"role={record['role']}"]
    if record["speaker_ref"] is not None:
        parts.append(f"speaker_ref={record['speaker_ref']}")
    if record["control_codes"]:
        parts.append("control_codes=" + " ".join(record["control_codes"]))
    parts.append(f"offset=0x{record['offset']:X}")
    parts.append(f"status={record['status']}")
    return "; ".join(parts)


def write_po(records: list[dict[str, Any]], path: Path) -> Path:
    """Escribe los registros como catálogo gettext PO UTF-8 sin BOM."""
    def body(fh) -> None:
        fh.write("# Catálogo gettext generado por tools/translate_export.py "
                 f"(esquema {SCHEMA_VERSION})\n")
        fh.write('msgid ""\nmsgstr ""\n')
        for name, value in PO_HEADER_FIELDS:
            fh.write(f'"{name}: {value}\\n"\n')
        for record in records:
            fh.write("\n")
            fh.write("#. " + _po_metadata(record) + "\n")
            fh.write(f"#: {record['source_file']}:{record['line_no']}\n")
            fh.write(f'msgctxt "{_po_escape(record["id"])}"\n')
            fh.write(f'msgid "{_po_escape(record["japanese"])}"\n')
            fh.write(f'msgstr "{_po_escape(record["spanish"])}"\n')

    return _write_atomic(path, body)


def _resolve_input(workspace: Path, input_path: Path | None) -> Path:
    if input_path is not None:
        return input_path
    for name in INPUT_NAMES:
        candidate = workspace / name
        if candidate.is_file():
            return candidate
    raise ExportError(
        f"no se encontró {' ni '.join(INPUT_NAMES)} en {workspace}; "
        "ejecuta antes tools/translate_extract.py o indica --input")


def _counts(records: list[dict[str, Any]], key: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for record in records:
        value = record[key]
        counts[value] = counts.get(value, 0) + 1
    return dict(sorted(counts.items()))


def export(
    workspace: Path | str = "translation/workspace",
    fmt: str = "csv",
    *,
    input_path: Path | str | None = None,
    out_path: Path | str | None = None,
    chapters: list[str] | None = None,
    roles: list[str] | None = None,
) -> dict[str, Any]:
    """Exporta el workspace a CSV/PO y devuelve un informe con recuentos."""
    if fmt not in OUTPUT_NAMES:
        raise ExportError(
            f"formato no soportado: {fmt!r} "
            f"(válidos: {', '.join(sorted(OUTPUT_NAMES))})")
    workspace_path = Path(workspace)
    source = _resolve_input(
        workspace_path,
        Path(input_path) if input_path is not None else None)
    destination = (
        Path(out_path) if out_path is not None
        else workspace_path / OUTPUT_NAMES[fmt])
    try:
        same = source.resolve() == destination.resolve()
    except OSError:
        same = False
    if same:
        raise ExportError(
            "la ruta de salida no puede coincidir con la de entrada")

    records = load_records(source)
    selected = filter_records(records, chapters=chapters, roles=roles)
    if fmt == "csv":
        written = write_csv(selected, destination)
    else:
        written = write_po(selected, destination)
    return {
        "schema_version": SCHEMA_VERSION,
        "format": fmt,
        "input": str(source),
        "output": str(written),
        "output_bytes": written.stat().st_size,
        "records_loaded": len(records),
        "records_exported": len(selected),
        "chapters": sorted(_counts(records, "source_file")),
        "roles": _counts(selected, "role"),
        "statuses": _counts(selected, "status"),
        "filters": {
            "chapters": _dedupe(list(chapters or [])),
            "roles": _dedupe(list(roles or [])),
        },
    }


def _ensure_utf8_stdout() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):
            pass


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--workspace", default="translation/workspace",
                    help="directorio del workspace (por defecto translation/workspace)")
    ap.add_argument("--input", metavar="ARCHIVO",
                    help="dialogues.json/jsonl explícito (por defecto se autodetecta en --workspace)")
    ap.add_argument("--format", choices=sorted(OUTPUT_NAMES), default="csv",
                    help="formato de salida: csv (defecto) o po")
    ap.add_argument("--out", metavar="ARCHIVO",
                    help="archivo de salida (por defecto <workspace>/dialogues.csv|.po)")
    ap.add_argument("--chapter", action="append", metavar="STEM",
                    help="filtra por capítulo: stem o nombre de source_file (repetible)")
    ap.add_argument("--role", action="append", choices=ROLES, metavar="ROL",
                    help="filtra por rol (repetible): " + ", ".join(ROLES))
    return ap


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        report = export(
            args.workspace,
            args.format,
            input_path=args.input,
            out_path=args.out,
            chapters=args.chapter,
            roles=args.role,
        )
    except (ExportError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    print(
        f"Exportados {report['records_exported']} de "
        f"{report['records_loaded']} registro(s) a {report['output']} "
        f"({report['format']})")
    roles = ", ".join(f"{k}={v}" for k, v in report["roles"].items()) or "ninguno"
    print(f"Roles: {roles}")
    print(f"Entrada: {report['input']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
