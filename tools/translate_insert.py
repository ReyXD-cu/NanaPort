#!/usr/bin/env python3
"""Construye y valida el catálogo de traducción que inserta el runtime.

Este paso implementa la «inserción» de ADR-004: el español **no** se escribe
como CP932 dentro de la ISO (CP932 no puede representar ``á é í ó ú ü ñ ¿
¡``), sino que se compila en un catálogo UTF-8 que el runtime carga y usa
mediante su hook de render. La ISO original nunca se abre ni se modifica.

Entrada (esquema 1 de ``translate_extract.py``):
    ``<workspace>/dialogues.jsonl`` (preferido) o ``dialogues.json``.

Salida por defecto:
    ``<workspace>/es.json``          catálogo para el runtime
    ``<workspace>/insert_report.json`` informe de validación

Catálogo (JSON, UTF-8 sin BOM, finales LF):
    {
      "schema_version": 1,
      "kind": "nana-translation-catalog",
      "locale": "es",
      "generated_by": "tools/translate_insert.py",
      "source_schema": 1,
      "entries": [
        {
          "id": "evt_001:42:1",
          "source_file": "evt_001.cg",
          "line_no": 42,
          "string_index": 1,
          "command": "MSGN",
          "role": "dialogue",
          "speaker_ref": "なな",
          "japanese": "...",
          "spanish": "...",
          "status": "translated",
          "controls": ["①Ｓ１"],
          "segments": [
            {"kind": "text", "text": "..."},
            {"kind": "line_break", "text": "\\n"},
            {"kind": "slot", "text": "①Ｓ１"}
          ]
        }
      ],
      "speakers": {"なな": "Nana"}
    }

Los ``segments`` de la traducción son la forma canónica de render: los saltos
``①ｎ`` y los ``\\n`` se normalizan a ``{"kind": "line_break", "text": "\\n"}``;
las ranuras ``①Ｓ1..3`` se conservan como ``slot`` y los glifos T1 ``②``/``③``
como ``marker`` (el runtime los dibuja como glifos ordinarios). El campo
``spanish`` mantiene el texto original del traductor.

Validación (falla sin escribir el catálogo):
    - ``segments``/``control_codes`` del registro coinciden con ``japanese``.
    - Las ranuras ``①Ｓn`` de la traducción son las mismas que las del original
      (multiconjunto: se permite reordenarlas).
    - Los glifos ``②``/``③`` (``marker``) conservan el mismo orden y número.
    - No hay CR, NUL, controles C0 (salvo LF) ni surrogates solitarios.
    - Un ``status`` distinto de ``pending`` exige texto en ``spanish``.
    - Avisos: ``pending`` con texto, caracteres japoneses residuales, NFC no
      normalizado, ``①`` literal, hablantes referenciados sin traducir.

Opciones de compilación:
    ``--require-complete``  falla si algún registro no tiene traducción.
    ``--strict``            los avisos también impiden escribir el catálogo.
    ``--allow-japanese``    silencia el aviso de caracteres japoneses.
    ``--check``             valida y escribe el informe, pero no el catálogo.

Códigos de salida:
    0  catálogo escrito (o ``--check`` correcto)
    1  errores de validación o avisos con ``--strict`` (no se escribe catálogo)
    2  error fatal de entrada/salida, esquema o argumentos

Ejemplos:
    python tools/translate_insert.py --workspace translation/workspace
    python tools/translate_insert.py --workspace translation/workspace \\
        --out translation/workspace/es.json --report out/insert_report.json
    python tools/translate_insert.py --workspace translation/workspace \\
        --check --strict --require-complete
"""
from __future__ import annotations

import argparse
import json
import re
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any, Iterator

from parse_cg import CTRL_OPEN, split_text_controls
from translate_export import INPUT_NAMES, ExportError, load_records

SCHEMA_VERSION = 1
CATALOG_KIND = "nana-translation-catalog"
OUTPUT_NAME = "es.json"
REPORT_NAME = "insert_report.json"
MAX_REPORTED_MESSAGES = 500
MAX_REPORTED_SPEAKERS = 50
LOCALE_RE = re.compile(r"^[A-Za-z0-9]+(?:[-_][A-Za-z0-9]+)*$")


class InsertError(ValueError):
    """Entrada inválida, rutas incompatibles o error fatal de compilación."""


def _is_surrogate(char: str) -> bool:
    return 0xD800 <= ord(char) <= 0xDFFF


def _japanese_chars(text: str) -> Iterator[str]:
    """Genera caracteres de escritura japonesa o formas de ancho completo."""
    for char in text:
        code = ord(char)
        if (0x3000 <= code <= 0x303F          # puntuación CJK
                or 0x3040 <= code <= 0x30FF   # hiragana + katakana
                or 0x3400 <= code <= 0x4DBF   # CJK extensión A
                or 0x4E00 <= code <= 0x9FFF   # CJK unificado
                or 0xF900 <= code <= 0xFAFF   # CJK compatibilidad
                or 0xFF00 <= code <= 0xFFEF   # formas de ancho completo
                or 0x20000 <= code <= 0x2FA1F):  # CJK extensiones B-F
            yield char


def _validate_spanish_text(text: str, label: str) -> list[str]:
    """Comprueba caracteres no representables o peligrosos en el render."""
    errors: list[str] = []
    for char in text:
        code = ord(char)
        if _is_surrogate(char):
            errors.append(
                f"{label}: surrogate solitario U+{code:04X} en 'spanish'")
        elif char == "\r":
            errors.append(
                f"{label}: 'spanish' contiene CR; usa solo LF")
        elif char == "\x7f" or (code < 0x20 and char != "\n"):
            errors.append(
                f"{label}: carácter de control U+{code:04X} en 'spanish'")
    return errors


def _canonical_from_segments(segments: list[Any]) -> list[dict[str, str]]:
    """Normaliza segmentos de ``split_text_controls`` para el runtime."""
    canonical: list[dict[str, str]] = []
    for segment in segments:
        if segment.kind == "text":
            parts = segment.text.split("\n")
            for index, part in enumerate(parts):
                if index:
                    canonical.append({"kind": "line_break", "text": "\n"})
                if part:
                    canonical.append({"kind": "text", "text": part})
        elif segment.kind == "line_break":
            canonical.append({"kind": "line_break", "text": "\n"})
        else:
            canonical.append({"kind": segment.kind, "text": segment.text})
    return canonical


def canonical_segments(text: str) -> list[dict[str, str]]:
    """Devuelve los segmentos canónicos de render de una traducción."""
    return _canonical_from_segments(split_text_controls(text))


def segments_to_text(segments: list[dict[str, str]]) -> str:
    """Reconstruye el texto de render (los saltos se vuelven ``\\n``)."""
    return "".join(segment["text"] for segment in segments)


def _format_counter(counter: Counter[str]) -> str:
    if not counter:
        return "ninguna"
    return ", ".join(
        f"{token}×{count}" for token, count in sorted(counter.items()))


def _check_record(
    record: dict[str, Any],
    *,
    allow_japanese: bool,
    warnings: list[str],
) -> tuple[bool, list[str]]:
    """Valida un registro y devuelve ``(tiene_texto, errores)``."""
    label = record["id"]
    errors: list[str] = []

    parsed_japanese = split_text_controls(record["japanese"])
    expected_segments = [
        {"kind": segment.kind, "text": segment.text}
        for segment in parsed_japanese
    ]
    if record["segments"] != expected_segments:
        errors.append(
            f"{label}: 'segments' no coinciden con 'japanese'")
    expected_controls = [
        segment["text"] for segment in expected_segments
        if segment["kind"] != "text"
    ]
    if record["control_codes"] != expected_controls:
        errors.append(
            f"{label}: 'control_codes' no coinciden con 'japanese'")

    spanish = record["spanish"]
    status = record["status"]
    if not spanish.strip():
        if status != "pending":
            errors.append(
                f"{label}: status {status!r} sin texto en 'spanish'")
        return False, errors

    if status == "pending":
        warnings.append(f"{label}: traducción con status 'pending'")

    errors.extend(_validate_spanish_text(spanish, label))
    if unicodedata.normalize("NFC", spanish) != spanish:
        warnings.append(f"{label}: 'spanish' no está normalizado en NFC")

    parsed_spanish = split_text_controls(spanish)
    spanish_segments = _canonical_from_segments(parsed_spanish)

    japanese_slots = Counter(
        segment["text"] for segment in expected_segments
        if segment["kind"] == "slot")
    spanish_slots = Counter(
        segment["text"] for segment in spanish_segments
        if segment["kind"] == "slot")
    if japanese_slots != spanish_slots:
        errors.append(
            f"{label}: ranuras ①Ｓ distintas "
            f"(original: {_format_counter(japanese_slots)}; "
            f"traducción: {_format_counter(spanish_slots)})")

    japanese_markers = [
        segment["text"] for segment in expected_segments
        if segment["kind"] == "marker"
    ]
    spanish_markers = [
        segment["text"] for segment in spanish_segments
        if segment["kind"] == "marker"
    ]
    if japanese_markers != spanish_markers:
        errors.append(
            f"{label}: glifos ②/③ (marker) distintos "
            f"(original: {japanese_markers or 'ninguno'}; "
            f"traducción: {spanish_markers or 'ninguno'})")

    literal_open = spanish.count(CTRL_OPEN) - sum(
        1 for segment in parsed_spanish
        if segment.kind in ("line_break", "slot"))
    if literal_open > 0:
        warnings.append(
            f"{label}: {literal_open} ① literal(es) fuera de ①ｎ/①Ｓn")

    if not allow_japanese:
        found = list(dict.fromkeys(_japanese_chars(spanish)))
        if found:
            warnings.append(
                f"{label}: quedan caracteres japoneses en 'spanish': "
                + "".join(found[:5]))

    return True, errors


def build_catalog(
    records: list[dict[str, Any]],
    *,
    source: str = "<memoria>",
    locale: str = "es",
    require_complete: bool = False,
    strict: bool = False,
    allow_japanese: bool = False,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Compila registros del esquema 1 en ``(catálogo, informe)``.

    Los registros deben venir ya validados por ``translate_export.load_records``
    (esquema 1). Los errores de traducción se acumulan en el informe; el
    catálogo solo debe escribirse si ``informe["ok"]`` es verdadero.
    """
    if not LOCALE_RE.fullmatch(locale):
        raise InsertError(
            f"locale inválido {locale!r} (ejemplo: es, es-ES)")

    warnings: list[str] = []
    errors: list[str] = []
    entries: list[dict[str, Any]] = []
    speakers: dict[str, str] = {}
    speaker_ids: dict[str, str] = {}
    statuses: Counter[str] = Counter()
    roles: Counter[str] = Counter()
    referenced_speakers: set[str] = set()
    translated = 0
    missing = 0
    invalid = 0

    if not records:
        errors.append("el workspace no contiene registros")

    for record in records:
        label = record["id"]
        statuses[record["status"]] += 1
        roles[record["role"]] += 1
        speaker_ref = record["speaker_ref"]
        if speaker_ref:
            referenced_speakers.add(speaker_ref)

        has_text, record_errors = _check_record(
            record, allow_japanese=allow_japanese, warnings=warnings)
        if record_errors:
            invalid += 1
            errors.extend(record_errors)
        if not has_text:
            missing += 1
            continue

        translated += 1
        segments = canonical_segments(record["spanish"])
        entries.append({
            "id": record["id"],
            "source_file": record["source_file"],
            "line_no": record["line_no"],
            "string_index": record["string_index"],
            "command": record["command"],
            "role": record["role"],
            "speaker_ref": record["speaker_ref"],
            "japanese": record["japanese"],
            "spanish": record["spanish"],
            "status": record["status"],
            "controls": [
                segment["text"] for segment in segments
                if segment["kind"] in ("slot", "marker")
            ],
            "segments": segments,
        })

        if record["role"] == "speaker":
            japanese_label = record["japanese"]
            spanish_name = record["spanish"].strip()
            if not japanese_label:
                warnings.append(f"{label}: etiqueta de hablante vacía")
            elif (japanese_label in speakers
                  and speakers[japanese_label] != spanish_name):
                errors.append(
                    f"{label}: hablante {japanese_label!r} con dos "
                    f"traducciones: {speakers[japanese_label]!r} y "
                    f"{spanish_name!r} (ya definido en "
                    f"{speaker_ids[japanese_label]})")
            else:
                speakers[japanese_label] = spanish_name
                speaker_ids.setdefault(japanese_label, label)

    missing_speakers = sorted(referenced_speakers - speakers.keys())
    if missing_speakers:
        preview = ", ".join(repr(name) for name in missing_speakers[:10])
        if len(missing_speakers) > 10:
            preview += f" y {len(missing_speakers) - 10} más"
        warnings.append(
            f"{len(missing_speakers)} hablante(s) referenciado(s) sin "
            f"traducción: {preview}")

    if require_complete and missing:
        errors.append(
            f"faltan {missing} traducción(es) de {len(records)} registro(s)")

    if records and translated == 0:
        warnings.append("no hay traducciones; el catálogo quedaría vacío")

    strict_failed = strict and bool(warnings)
    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generator": "tools/translate_insert.py",
        "input": source,
        "locale": locale,
        "catalog_kind": CATALOG_KIND,
        "records_loaded": len(records),
        "records_translated": translated,
        "records_missing": missing,
        "records_invalid": invalid,
        "statuses": dict(sorted(statuses.items())),
        "roles": dict(sorted(roles.items())),
        "speakers_translated": len(speakers),
        "speakers_referenced": len(referenced_speakers),
        "speakers_missing": missing_speakers[:MAX_REPORTED_SPEAKERS],
        "speakers_missing_count": len(missing_speakers),
        "speakers_missing_truncated": (
            len(missing_speakers) > MAX_REPORTED_SPEAKERS),
        "warnings": warnings[:MAX_REPORTED_MESSAGES],
        "warning_count": len(warnings),
        "warnings_truncated": len(warnings) > MAX_REPORTED_MESSAGES,
        "errors": errors[:MAX_REPORTED_MESSAGES],
        "error_count": len(errors),
        "errors_truncated": len(errors) > MAX_REPORTED_MESSAGES,
        "strict": strict,
        "strict_failed": strict_failed,
        "require_complete": require_complete,
        "ok": not errors and not strict_failed,
    }
    catalog: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "kind": CATALOG_KIND,
        "locale": locale,
        "generated_by": "tools/translate_insert.py",
        "source_schema": SCHEMA_VERSION,
        "entries": entries,
        "speakers": dict(sorted(speakers.items())),
    }
    return catalog, report


def _resolve_input(workspace: Path, input_path: Path | None) -> Path:
    if input_path is not None:
        return input_path
    for name in INPUT_NAMES:
        candidate = workspace / name
        if candidate.is_file():
            return candidate
    raise InsertError(
        f"no se encontró {' ni '.join(INPUT_NAMES)} en {workspace}; "
        "ejecuta antes tools/translate_extract.py o indica --input")


def _same_path(first: Path, second: Path) -> bool:
    try:
        return first.resolve() == second.resolve()
    except OSError:
        return False


def _write_text_atomic(path: Path, text: str) -> Path:
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def _write_json_atomic(
    path: Path,
    data: Any,
    *,
    indent: int | None = None,
) -> Path:
    if indent is None:
        text = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    else:
        text = json.dumps(data, ensure_ascii=False, indent=indent)
    return _write_text_atomic(path, text + "\n")


def insert(
    workspace: Path | str = "translation/workspace",
    *,
    input_path: Path | str | None = None,
    out_path: Path | str | None = None,
    report_path: Path | str | None = None,
    locale: str = "es",
    require_complete: bool = False,
    strict: bool = False,
    allow_japanese: bool = False,
    check: bool = False,
) -> dict[str, Any]:
    """Valida el workspace y escribe el catálogo y el informe.

    Devuelve el informe. Si la validación falla (o ``check`` es verdadero) no
    se escribe el catálogo, pero el informe sí se escribe para su diagnóstico.
    """
    workspace_path = Path(workspace)
    source = _resolve_input(
        workspace_path,
        Path(input_path) if input_path is not None else None)
    destination = (
        Path(out_path) if out_path is not None
        else workspace_path / OUTPUT_NAME)
    report_file = (
        Path(report_path) if report_path is not None
        else workspace_path / REPORT_NAME)

    for first_name, first, second_name, second in (
        ("entrada", source, "catálogo", destination),
        ("entrada", source, "informe", report_file),
        ("catálogo", destination, "informe", report_file),
    ):
        if _same_path(first, second):
            raise InsertError(
                f"la ruta de {first_name} no puede coincidir con la de "
                f"{second_name}: {first}")

    try:
        records = load_records(source)
    except ExportError as exc:
        raise InsertError(str(exc)) from exc

    catalog, report = build_catalog(
        records,
        source=str(source),
        locale=locale,
        require_complete=require_complete,
        strict=strict,
        allow_japanese=allow_japanese,
    )
    report["check"] = check
    report["report"] = str(report_file)
    report["output"] = None
    report["catalog_written"] = False
    report["entries_written"] = 0
    report["output_bytes"] = None

    if report["ok"] and not check:
        written = _write_json_atomic(destination, catalog)
        report["catalog_written"] = True
        report["output"] = str(written)
        report["entries_written"] = len(catalog["entries"])
        report["output_bytes"] = written.stat().st_size

    _write_json_atomic(report_file, report, indent=2)
    return report


def _ensure_utf8_stdout() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8")
        except (ValueError, OSError):
            pass


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--workspace", default="translation/workspace",
        help="directorio del workspace (por defecto translation/workspace)")
    ap.add_argument(
        "--input", metavar="ARCHIVO",
        help="dialogues.json/jsonl explícito (por defecto se autodetecta)")
    ap.add_argument(
        "--out", metavar="ARCHIVO",
        help=f"catálogo de salida (por defecto <workspace>/{OUTPUT_NAME})")
    ap.add_argument(
        "--report", metavar="ARCHIVO",
        help=f"informe JSON (por defecto <workspace>/{REPORT_NAME})")
    ap.add_argument(
        "--locale", default="es",
        help="código de locale del catálogo (por defecto es)")
    ap.add_argument(
        "--require-complete", action="store_true",
        help="falla si algún registro no tiene traducción")
    ap.add_argument(
        "--strict", action="store_true",
        help="los avisos también impiden escribir el catálogo")
    ap.add_argument(
        "--allow-japanese", action="store_true",
        help="no avisar de caracteres japoneses residuales")
    ap.add_argument(
        "--check", action="store_true",
        help="valida y escribe el informe, pero no el catálogo")
    return ap


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        report = insert(
            args.workspace,
            input_path=args.input,
            out_path=args.out,
            report_path=args.report,
            locale=args.locale,
            require_complete=args.require_complete,
            strict=args.strict,
            allow_japanese=args.allow_japanese,
            check=args.check,
        )
    except (InsertError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    if report["catalog_written"]:
        print(
            f"Catálogo: {report['output']} "
            f"({report['entries_written']} entrada(s), "
            f"{report['output_bytes']} bytes)")
    elif report["check"]:
        print("Comprobación completada; no se escribió catálogo (--check).")
    else:
        print("No se escribió catálogo: la validación falló.")

    print(
        f"Traducidos {report['records_translated']} de "
        f"{report['records_loaded']} registro(s); "
        f"{report['records_missing']} sin traducir.")
    print(
        f"Hablantes: {report['speakers_translated']} traducido(s), "
        f"{report['speakers_referenced']} referenciado(s), "
        f"{report['speakers_missing_count']} sin traducir.")
    print(
        f"Informe: {report['report']} "
        f"(errores: {report['error_count']}, "
        f"avisos: {report['warning_count']})")

    if report["error_count"]:
        for message in report["errors"][:10]:
            print(f"  error: {message}", file=sys.stderr)
    if report["strict_failed"]:
        print(
            f"  --strict: {report['warning_count']} aviso(s) impiden "
            "escribir el catálogo", file=sys.stderr)
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
