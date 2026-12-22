#!/usr/bin/env python3
"""Calcula la cobertura de traducción del workspace y escribe un informe.

Lee un workspace generado por ``translate_extract.py`` (``dialogues.jsonl`` o
``dialogues.json``, esquema 1) y resume cuántos registros tienen texto en
``spanish``, desglosados por capítulo, rol, estado, comando y hablante. No
modifica la entrada ni la ISO.

Salida por defecto:
    ``<workspace>/coverage_report.json``  informe JSON (ignorado por Git)

Opcional:
    ``--csv ARCHIVO``  desglose por capítulo en CSV UTF-8/LF

Criterios:
    - Un registro cuenta como traducido si ``spanish.strip()`` no está vacío.
    - ``percent_translated`` y los porcentajes por capítulo/rol se redondean a
      dos decimales; los gates usan el porcentaje exacto.
    - ``status_conflicts`` detecta ``pending`` con texto y estados distintos de
      ``pending`` sin texto (la validación estricta vive en ``translate_insert``).
    - ``speakers`` cruza las etiquetas ``role=speaker`` con texto contra los
      ``speaker_ref`` referenciados (mismo criterio que ``translate_insert``).
    - ``--require-complete`` falla si falta algún registro.
    - ``--min-coverage N`` falla si el porcentaje traducido es menor que N
      (0–100). En ambos casos el informe se escribe para diagnóstico.

Códigos de salida:
    0  cobertura calculada y gates superados
    1  cobertura calculada pero algún gate falló (informe escrito)
    2  error fatal de entrada/salida, esquema o argumentos

Ejemplos:
    python tools/translate_coverage.py --workspace translation/workspace
    python tools/translate_coverage.py --workspace translation/workspace \\
        --out out/coverage_report.json --csv out/coverage.csv
    python tools/translate_coverage.py --workspace translation/workspace \\
        --require-complete --min-coverage 100
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from collections import Counter
from pathlib import Path
from typing import Any

from translate_export import (
    INPUT_NAMES,
    STATUSES,
    ExportError,
    load_records,
)

SCHEMA_VERSION = 1
REPORT_NAME = "coverage_report.json"
CSV_COLUMNS = (
    "source_file",
    "total",
    "translated",
    "missing",
    "percent",
    *(f"status_{status}" for status in STATUSES),
)


class CoverageError(ValueError):
    """Entrada inválida, rutas incompatibles o error fatal de cobertura."""


def _has_text(record: dict[str, Any]) -> bool:
    return bool(record["spanish"].strip())


def _percent(part: int, total: int) -> float:
    return round(part * 100.0 / total, 2) if total else 0.0


def _sorted_counts(counter: Counter[str]) -> dict[str, int]:
    return dict(sorted(counter.items()))


def _validate_min_coverage(value: float | int | None) -> float | None:
    if value is None:
        return None
    if (isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
            or not 0 <= value <= 100):
        raise CoverageError(
            f"min_coverage inválido {value!r} (rango: 0..100)")
    return float(value)


def build_report(
    records: list[dict[str, Any]],
    *,
    source: str = "<memoria>",
    require_complete: bool = False,
    min_coverage: float | int | None = None,
) -> dict[str, Any]:
    """Calcula el informe de cobertura (sin escribir archivos)."""
    minimum = _validate_min_coverage(min_coverage)
    if not records:
        raise CoverageError("el workspace no contiene registros")

    total = len(records)
    translated = 0
    statuses: Counter[str] = Counter()
    roles: Counter[str] = Counter()
    commands: Counter[str] = Counter()
    role_stats: dict[str, dict[str, int]] = {}
    chapter_stats: dict[str, dict[str, Any]] = {}
    pending_with_text = 0
    nonpending_without_text = 0

    referenced_speakers: set[str] = set()
    speaker_labels: set[str] = set()
    translated_speaker_labels: set[str] = set()

    for record in records:
        has_text = _has_text(record)
        status = record["status"]
        role = record["role"]
        source_file = record["source_file"]
        statuses[status] += 1
        roles[role] += 1
        commands[record["command"]] += 1

        if has_text:
            translated += 1
        if status == "pending" and has_text:
            pending_with_text += 1
        if status != "pending" and not has_text:
            nonpending_without_text += 1

        chapter = chapter_stats.setdefault(source_file, {
            "total": 0,
            "translated": 0,
            "statuses": Counter(),
        })
        chapter["total"] += 1
        chapter["statuses"][status] += 1
        if has_text:
            chapter["translated"] += 1

        role_entry = role_stats.setdefault(role, {
            "total": 0,
            "translated": 0,
        })
        role_entry["total"] += 1
        if has_text:
            role_entry["translated"] += 1

        speaker_ref = record["speaker_ref"]
        if speaker_ref:
            referenced_speakers.add(speaker_ref)
        if role == "speaker" and record["japanese"]:
            speaker_labels.add(record["japanese"])
            if has_text:
                translated_speaker_labels.add(record["japanese"])

    missing = total - translated
    actual_percent = translated * 100.0 / total

    chapters = []
    for source_file in sorted(chapter_stats):
        stats = chapter_stats[source_file]
        chapter_total = stats["total"]
        chapter_translated = stats["translated"]
        chapters.append({
            "source_file": source_file,
            "total": chapter_total,
            "translated": chapter_translated,
            "missing": chapter_total - chapter_translated,
            "percent": _percent(chapter_translated, chapter_total),
            "statuses": _sorted_counts(stats["statuses"]),
        })

    by_role = []
    for role in sorted(role_stats):
        stats = role_stats[role]
        by_role.append({
            "role": role,
            "total": stats["total"],
            "translated": stats["translated"],
            "missing": stats["total"] - stats["translated"],
            "percent": _percent(stats["translated"], stats["total"]),
        })

    missing_speakers = sorted(referenced_speakers - translated_speaker_labels)
    referenced_translated = len(referenced_speakers & translated_speaker_labels)

    failures: list[str] = []
    if require_complete and missing:
        failures.append(
            f"faltan {missing} traducción(es) de {total} registro(s)")
    if minimum is not None and actual_percent < minimum:
        failures.append(
            f"cobertura {actual_percent:.2f} % por debajo del mínimo "
            f"{minimum:g} %")

    return {
        "schema_version": SCHEMA_VERSION,
        "generator": "tools/translate_coverage.py",
        "input": source,
        "records_loaded": total,
        "records_translated": translated,
        "records_missing": missing,
        "percent_translated": _percent(translated, total),
        "statuses": _sorted_counts(statuses),
        "roles": _sorted_counts(roles),
        "commands": _sorted_counts(commands),
        "status_conflicts": {
            "pending_with_text": pending_with_text,
            "nonpending_without_text": nonpending_without_text,
        },
        "speakers": {
            "labels_total": len(speaker_labels),
            "labels_with_text": len(translated_speaker_labels),
            "referenced_total": len(referenced_speakers),
            "referenced_with_text": referenced_translated,
            "missing_referenced": missing_speakers,
        },
        "chapters": chapters,
        "by_role": by_role,
        "gates": {
            "require_complete": require_complete,
            "min_coverage": minimum,
            "ok": not failures,
            "failures": failures,
        },
        "ok": not failures,
    }


def _write_chapter_csv(report: dict[str, Any], path: Path) -> Path:
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(CSV_COLUMNS)
            for chapter in report["chapters"]:
                chapter_statuses = chapter["statuses"]
                writer.writerow([
                    chapter["source_file"],
                    chapter["total"],
                    chapter["translated"],
                    chapter["missing"],
                    f"{chapter['percent']:.2f}",
                    *(chapter_statuses.get(status, 0) for status in STATUSES),
                ])
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def _write_json_atomic(path: Path, data: Any) -> Path:
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    text = json.dumps(data, ensure_ascii=False, indent=2) + "\n"
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="") as handle:
            handle.write(text)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def _resolve_input(workspace: Path, input_path: Path | None) -> Path:
    if input_path is not None:
        return input_path
    for name in INPUT_NAMES:
        candidate = workspace / name
        if candidate.is_file():
            return candidate
    raise CoverageError(
        f"no se encontró {' ni '.join(INPUT_NAMES)} en {workspace}; "
        "ejecuta antes tools/translate_extract.py o indica --input")


def _same_path(first: Path, second: Path) -> bool:
    try:
        return first.resolve() == second.resolve()
    except OSError:
        return False


def coverage(
    workspace: Path | str = "translation/workspace",
    *,
    input_path: Path | str | None = None,
    out_path: Path | str | None = None,
    csv_path: Path | str | None = None,
    require_complete: bool = False,
    min_coverage: float | int | None = None,
) -> dict[str, Any]:
    """Calcula la cobertura y escribe el informe JSON y, si se pide, el CSV."""
    workspace_path = Path(workspace)
    source = _resolve_input(
        workspace_path,
        Path(input_path) if input_path is not None else None)
    report_file = (
        Path(out_path) if out_path is not None
        else workspace_path / REPORT_NAME)
    csv_file = Path(csv_path) if csv_path is not None else None

    paths: list[tuple[str, Path]] = [
        ("entrada", source),
        ("informe", report_file),
    ]
    if csv_file is not None:
        paths.append(("CSV", csv_file))
    for index, (first_name, first) in enumerate(paths):
        for second_name, second in paths[index + 1:]:
            if _same_path(first, second):
                raise CoverageError(
                    f"la ruta de {first_name} no puede coincidir con la de "
                    f"{second_name}: {first}")

    try:
        records = load_records(source)
    except ExportError as exc:
        raise CoverageError(str(exc)) from exc

    report = build_report(
        records,
        source=str(source),
        require_complete=require_complete,
        min_coverage=min_coverage,
    )
    report["report"] = str(report_file)
    report["csv"] = str(csv_file) if csv_file is not None else None
    if csv_file is not None:
        report["csv"] = str(_write_chapter_csv(report, csv_file))
    _write_json_atomic(report_file, report)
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
        help=f"informe JSON (por defecto <workspace>/{REPORT_NAME})")
    ap.add_argument(
        "--csv", metavar="ARCHIVO",
        help="desglose opcional por capítulo en CSV")
    ap.add_argument(
        "--require-complete", action="store_true",
        help="falla si algún registro no tiene traducción")
    ap.add_argument(
        "--min-coverage", type=float, metavar="PORCENTAJE",
        help="falla si la cobertura es menor que este porcentaje (0..100)")
    return ap


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        report = coverage(
            args.workspace,
            input_path=args.input,
            out_path=args.out,
            csv_path=args.csv,
            require_complete=args.require_complete,
            min_coverage=args.min_coverage,
        )
    except (CoverageError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    print(
        f"Cobertura: {report['records_translated']} de "
        f"{report['records_loaded']} registro(s) "
        f"({report['percent_translated']:.2f} %); "
        f"{report['records_missing']} sin traducir.")
    roles = ", ".join(
        f"{item['role']}={item['translated']}/{item['total']}"
        for item in report["by_role"])
    print(f"Por rol: {roles or 'ninguno'}")
    speakers = report["speakers"]
    print(
        f"Hablantes: {speakers['referenced_with_text']}/"
        f"{speakers['referenced_total']} referenciados traducidos; "
        f"{speakers['labels_with_text']}/{speakers['labels_total']} "
        "etiquetas con texto.")
    print(f"Informe: {report['report']}")
    if report["csv"] is not None:
        print(f"CSV: {report['csv']}")

    if not report["ok"]:
        for failure in report["gates"]["failures"]:
            print(f"  gate: {failure}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
