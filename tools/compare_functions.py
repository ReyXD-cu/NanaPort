#!/usr/bin/env python3
"""Compara el mapa de funciones Rizin con el export de Ghidra.

La referencia ``PS2-NANA-decomp`` contiene el mapa Rizin del ELF principal
(2 348 funciones). Este script lo cruza con el CSV que genera
``tools/ghidra/ExportNanaFunctions.java`` en Ghidra/EE Reloaded para detectar
entradas ausentes, tamaños distintos y solapamientos de límites.

Con ``--supplements`` fusiona el mapa base de Ghidra con las funciones
verificadas manualmente en huecos (``tools/ghidra/function_supplements.json``
o ``.csv``) para formar el mapa canónico. Antes de fusionar valida rangos
inválidos, duplicados, solapamientos y límites del rango de código.

Solo lee los archivos de entrada; nunca toca la ISO ni el ELF.

Ejemplos:
    python tools/compare_functions.py \\
        --rizin third_party/PS2-NANA-decomp/docs/functions/functions_main.json \\
        --ghidra out/ghidra_functions2.csv \\
        --out out/function_map_compare.json
    python tools/compare_functions.py --rizin out/functions.csv \\
        --ghidra out/ghidra_functions2.csv \\
        --supplements tools/ghidra/function_supplements.json \\
        --out out/function_map_canonical.json --fail-on-diff
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

ENTRY_COLUMNS = ("entry", "offset")
SIZE_COLUMNS = ("realsz", "size")
DEFAULT_CODE_START = 0x00100000
DEFAULT_CODE_END = 0x001C5EE8


class CompareError(ValueError):
    """Entrada ilegible o con estructura inesperada."""


@dataclass(frozen=True)
class FunctionRange:
    """Rango [entry, entry + size) de una función."""

    entry: int
    name: str
    size: int
    kind: str = ""

    @property
    def end(self) -> int:
        return self.entry + self.size

    def to_dict(self) -> dict[str, Any]:
        data: dict[str, Any] = {
            "entry": self.entry,
            "entry_hex": f"0x{self.entry:08X}",
            "name": self.name,
            "size": self.size,
        }
        if self.kind:
            data["kind"] = self.kind
        return data


def _parse_int(text: str, *, field: str, source: Path | None) -> int:
    value = text.strip()
    origin = f"{source}: " if source is not None else ""
    if not value:
        raise CompareError(f"{origin}campo '{field}' vacío")
    try:
        if value.lower().startswith("0x"):
            return int(value, 16)
        return int(value, 10)
    except ValueError as exc:
        raise CompareError(
            f"{origin}campo '{field}' no entero: {value!r}") from exc


def _parse_int_value(value: Any, *, field: str, source: Path) -> int:
    if isinstance(value, bool):
        raise CompareError(
            f"{source}: campo '{field}' no entero: {value!r}")
    if isinstance(value, int):
        return value
    if isinstance(value, str):
        return _parse_int(value, field=field, source=source)
    raise CompareError(
        f"{source}: campo '{field}' no entero: {value!r}")


def _row_int(row: dict[str, str], columns: Iterable[str], *,
              source: Path, required: bool) -> int | None:
    for column in columns:
        if column in row and row[column].strip():
            return _parse_int(
                row[column], field=column, source=source)
    if required:
        raise CompareError(
            f"{source}: falta una columna de {', '.join(columns)}")
    return None


def _load_csv(path: Path, *, kind: str) -> list[FunctionRange]:
    try:
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise CompareError(f"{path}: CSV sin cabecera")
            functions: list[FunctionRange] = []
            for row in reader:
                entry = _row_int(
                    row, ENTRY_COLUMNS, source=path, required=True)
                size = _row_int(
                    row, SIZE_COLUMNS, source=path, required=False)
                name = (row.get("name") or "").strip()
                functions.append(FunctionRange(
                    entry=int(entry), name=name, size=size or 0))
    except OSError as exc:
        raise CompareError(f"no se puede leer {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise CompareError(f"{path}: UTF-8 inválido: {exc}") from exc
    if not functions:
        raise CompareError(f"{path}: el CSV de {kind} no contiene funciones")
    return functions


def load_rizin(path: Path) -> list[FunctionRange]:
    """Carga el mapa Rizin desde JSON o desde el CSV de functions_csv.py."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _load_csv(path, kind="Rizin")
    if suffix != ".json":
        raise CompareError(f"{path}: se esperaba .json o .csv")
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CompareError(f"no se puede leer {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise CompareError(f"{path}: UTF-8 inválido: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CompareError(f"{path}: JSON inválido: {exc}") from exc
    if not isinstance(data, list) or not data:
        raise CompareError(f"{path}: se esperaba una lista de funciones")
    functions: list[FunctionRange] = []
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise CompareError(f"{path}: entrada {index} no es un objeto")
        entry = item.get("offset")
        if not isinstance(entry, int) or isinstance(entry, bool):
            raise CompareError(f"{path}: entrada {index} sin 'offset' entero")
        size = item.get("realsz")
        if not isinstance(size, int) or isinstance(size, bool):
            size = item.get("size")
        if not isinstance(size, int) or isinstance(size, bool):
            size = 0
        functions.append(FunctionRange(
            entry=entry, name=str(item.get("name", "")), size=size))
    return functions


def load_ghidra(path: Path) -> list[FunctionRange]:
    """Carga el CSV de ExportNanaFunctions.java."""
    return _load_csv(path, kind="Ghidra")


def _range_from_fields(entry: int, end: int | None, size: int | None, *,
                       name: str, kind: str, source: Path) -> FunctionRange:
    if size is None and end is None:
        raise CompareError(
            f"{source}: entrada 0x{entry:08X} sin 'size' ni 'end'")
    if size is None:
        assert end is not None
        size = end - entry
    if end is not None and entry + size != end:
        raise CompareError(
            f"{source}: entrada 0x{entry:08X} con end inconsistente "
            f"(entry + size = 0x{entry + size:08X}, end = 0x{end:08X})")
    return FunctionRange(
        entry=entry,
        name=name or f"supp_{entry:08x}",
        size=size,
        kind=kind,
    )


def _load_supplements_csv(path: Path) -> list[FunctionRange]:
    try:
        with path.open("r", encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames:
                raise CompareError(f"{path}: CSV sin cabecera")
            functions: list[FunctionRange] = []
            for index, row in enumerate(reader, start=2):
                entry = _row_int(
                    row, ENTRY_COLUMNS, source=path, required=True)
                assert entry is not None
                end = _row_int(
                    row, ("end",), source=path, required=False)
                size = _row_int(
                    row, ("size",), source=path, required=False)
                name = (row.get("name") or "").strip()
                kind = (row.get("kind") or "").strip()
                functions.append(_range_from_fields(
                    entry, end, size, name=name, kind=kind, source=path))
    except OSError as exc:
        raise CompareError(f"no se puede leer {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise CompareError(f"{path}: UTF-8 inválido: {exc}") from exc
    if not functions:
        raise CompareError(
            f"{path}: el CSV de suplementos no contiene funciones")
    return functions


def _load_supplements_json(path: Path) -> list[FunctionRange]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise CompareError(f"no se puede leer {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise CompareError(f"{path}: UTF-8 inválido: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise CompareError(f"{path}: JSON inválido: {exc}") from exc
    if isinstance(data, dict):
        entries = data.get("entries")
    else:
        entries = data
    if not isinstance(entries, list) or not entries:
        raise CompareError(
            f"{path}: se esperaba una lista de entradas de suplementos")
    functions: list[FunctionRange] = []
    for index, item in enumerate(entries):
        if not isinstance(item, dict):
            raise CompareError(f"{path}: entrada {index} no es un objeto")
        if "entry" not in item:
            raise CompareError(f"{path}: entrada {index} sin 'entry'")
        entry = _parse_int_value(
            item["entry"], field="entry", source=path)
        end = None
        if item.get("end") is not None:
            end = _parse_int_value(item["end"], field="end", source=path)
        size = None
        if item.get("size") is not None:
            size = _parse_int_value(item["size"], field="size", source=path)
        name = str(item.get("name", "")).strip()
        kind = str(item.get("kind", "")).strip()
        functions.append(_range_from_fields(
            entry, end, size, name=name, kind=kind, source=path))
    return functions


def load_supplements(path: Path) -> list[FunctionRange]:
    """Carga el mapa de funciones suplementarias (JSON o CSV)."""
    suffix = path.suffix.lower()
    if suffix == ".csv":
        return _load_supplements_csv(path)
    if suffix == ".json":
        return _load_supplements_json(path)
    raise CompareError(f"{path}: se esperaba .json o .csv")


def find_overlaps(functions: list[FunctionRange]) -> list[dict[str, Any]]:
    """Detecta rangos que se solapan, incluidos los anidados."""
    ordered = sorted(functions, key=lambda f: (f.entry, f.end))
    overlaps: list[dict[str, Any]] = []
    active: FunctionRange | None = None
    for function in ordered:
        if active is not None and function.entry < active.end:
            overlaps.append({
                "first": active.entry,
                "first_hex": f"0x{active.entry:08X}",
                "first_name": active.name,
                "first_end": active.end,
                "second": function.entry,
                "second_hex": f"0x{function.entry:08X}",
                "second_name": function.name,
                "overlap_bytes": active.end - function.entry,
            })
        if active is None or function.end > active.end:
            active = function
    return overlaps


def validate_supplements(
        supplements: list[FunctionRange], ghidra: list[FunctionRange], *,
        code_start: int = DEFAULT_CODE_START,
        code_end: int = DEFAULT_CODE_END) -> list[dict[str, Any]]:
    """Valida los suplementos antes de fusionarlos con el mapa Ghidra.

    Devuelve una lista de incidencias; vacía si el mapa es fusionable.
    """
    if code_end <= code_start:
        raise CompareError(
            f"rango de código inválido: 0x{code_start:08X}..0x{code_end:08X}")
    issues: list[dict[str, Any]] = []
    for function in supplements:
        if function.size <= 0 or function.entry < 0:
            issues.append({
                "kind": "invalid_range",
                "entry": function.entry,
                "entry_hex": f"0x{function.entry:08X}",
                "size": function.size,
            })
            continue
        if function.entry < code_start or function.end > code_end:
            issues.append({
                "kind": "out_of_bounds",
                "entry": function.entry,
                "entry_hex": f"0x{function.entry:08X}",
                "end": function.end,
                "size": function.size,
                "code_start": code_start,
                "code_end": code_end,
            })

    seen: set[int] = set()
    for function in sorted(supplements, key=lambda f: f.entry):
        if function.entry in seen:
            issues.append({
                "kind": "duplicate_supplement",
                "entry": function.entry,
                "entry_hex": f"0x{function.entry:08X}",
            })
        else:
            seen.add(function.entry)

    ghidra_entries = {function.entry for function in ghidra}
    for function in sorted(supplements, key=lambda f: f.entry):
        if function.entry in ghidra_entries:
            issues.append({
                "kind": "duplicate_ghidra",
                "entry": function.entry,
                "entry_hex": f"0x{function.entry:08X}",
            })

    for overlap in find_overlaps(supplements):
        issues.append({
            "kind": "overlap_supplement",
            "first": overlap["first"],
            "first_hex": overlap["first_hex"],
            "second": overlap["second"],
            "second_hex": overlap["second_hex"],
            "overlap_bytes": overlap["overlap_bytes"],
        })

    ordered_ghidra = sorted(ghidra, key=lambda f: (f.entry, f.end))
    start_index = 0
    for function in sorted(supplements, key=lambda f: (f.entry, f.end)):
        if function.size <= 0:
            continue
        while (start_index < len(ordered_ghidra)
               and ordered_ghidra[start_index].end <= function.entry):
            start_index += 1
        index = start_index
        while (index < len(ordered_ghidra)
               and ordered_ghidra[index].entry < function.end):
            other = ordered_ghidra[index]
            if other.end > function.entry:
                issues.append({
                    "kind": "overlap_ghidra",
                    "first": function.entry,
                    "first_hex": f"0x{function.entry:08X}",
                    "second": other.entry,
                    "second_hex": f"0x{other.entry:08X}",
                    "overlap_bytes": (
                        min(function.end, other.end)
                        - max(function.entry, other.entry)),
                })
            index += 1
    return issues


def _format_issues(issues: list[dict[str, Any]]) -> str:
    first = issues[0]
    detail = first["kind"]
    if "entry_hex" in first:
        detail += f" en {first['entry_hex']}"
    elif "first_hex" in first:
        detail += f" entre {first['first_hex']} y {first['second_hex']}"
    return f"suplementos inválidos ({len(issues)} incidencias; {detail})"


def merge_supplements(
        supplements: list[FunctionRange], ghidra: list[FunctionRange], *,
        code_start: int = DEFAULT_CODE_START,
        code_end: int = DEFAULT_CODE_END) -> list[FunctionRange]:
    """Valida y fusiona suplementos con el mapa base de Ghidra."""
    issues = validate_supplements(
        supplements, ghidra, code_start=code_start, code_end=code_end)
    if issues:
        raise CompareError(_format_issues(issues))
    return sorted([*ghidra, *supplements],
                  key=lambda f: (f.entry, f.end))


def _compare_maps(rizin: list[FunctionRange],
                  reference: list[FunctionRange]) -> dict[str, Any]:
    rizin_by_entry = {f.entry: f for f in rizin}
    reference_by_entry = {f.entry: f for f in reference}
    if len(rizin_by_entry) != len(rizin):
        raise CompareError("el mapa Rizin contiene entradas duplicadas")
    if len(reference_by_entry) != len(reference):
        raise CompareError(
            "el mapa de referencia contiene entradas duplicadas")

    matched = sorted(rizin_by_entry.keys() & reference_by_entry.keys())
    rizin_only = [rizin_by_entry[e] for e in
                  sorted(rizin_by_entry.keys() - reference_by_entry.keys())]
    reference_only = [
        reference_by_entry[e] for e in
        sorted(reference_by_entry.keys() - rizin_by_entry.keys())
    ]

    size_mismatches: list[dict[str, Any]] = []
    for entry in matched:
        left = rizin_by_entry[entry]
        right = reference_by_entry[entry]
        if left.size != right.size:
            size_mismatches.append({
                "entry": entry,
                "entry_hex": f"0x{entry:08X}",
                "name": left.name,
                "rizin_size": left.size,
                "ghidra_size": right.size,
                "delta": right.size - left.size,
            })

    return {
        "matched": matched,
        "rizin_only": rizin_only,
        "reference_only": reference_only,
        "size_mismatches": size_mismatches,
        "rizin_overlaps": find_overlaps(rizin),
        "reference_overlaps": find_overlaps(reference),
    }


def compare(rizin: list[FunctionRange],
            ghidra: list[FunctionRange],
            supplements: list[FunctionRange] | None = None, *,
            code_start: int = DEFAULT_CODE_START,
            code_end: int = DEFAULT_CODE_END) -> dict[str, Any]:
    """Cruza ambos mapas; con ``supplements`` compara contra el canónico."""
    if supplements is None:
        base = _compare_maps(rizin, ghidra)
        return {
            "rizin": {"count": len(rizin)},
            "ghidra": {"count": len(ghidra)},
            "summary": {
                "matched_entries": len(base["matched"]),
                "rizin_only": len(base["rizin_only"]),
                "ghidra_only": len(base["reference_only"]),
                "size_mismatches": len(base["size_mismatches"]),
                "rizin_overlaps": len(base["rizin_overlaps"]),
                "ghidra_overlaps": len(base["reference_overlaps"]),
            },
            "rizin_only": [f.to_dict() for f in base["rizin_only"]],
            "ghidra_only": [f.to_dict() for f in base["reference_only"]],
            "size_mismatches": base["size_mismatches"],
            "overlaps": {
                "rizin": base["rizin_overlaps"],
                "ghidra": base["reference_overlaps"],
            },
        }

    canonical = merge_supplements(
        supplements, ghidra, code_start=code_start, code_end=code_end)
    base = _compare_maps(rizin, canonical)
    return {
        "rizin": {"count": len(rizin)},
        "ghidra": {"count": len(ghidra)},
        "supplements": {
            "count": len(supplements),
            "code_start": f"0x{code_start:08X}",
            "code_end": f"0x{code_end:08X}",
            "validation": {
                "issues": 0,
                "duplicates": 0,
                "overlaps": 0,
                "out_of_bounds": 0,
                "invalid_ranges": 0,
            },
        },
        "canonical": {"count": len(canonical)},
        "summary": {
            "matched_entries": len(base["matched"]),
            "rizin_only": len(base["rizin_only"]),
            "canonical_only": len(base["reference_only"]),
            "size_mismatches": len(base["size_mismatches"]),
            "rizin_overlaps": len(base["rizin_overlaps"]),
            "canonical_overlaps": len(base["reference_overlaps"]),
        },
        "rizin_only": [f.to_dict() for f in base["rizin_only"]],
        "canonical_only": [f.to_dict() for f in base["reference_only"]],
        "size_mismatches": base["size_mismatches"],
        "overlaps": {
            "rizin": base["rizin_overlaps"],
            "canonical": base["reference_overlaps"],
        },
    }


def has_entry_differences(report: dict[str, Any]) -> bool:
    summary = report["summary"]
    other_only = summary.get(
        "canonical_only", summary.get("ghidra_only", 0))
    other_overlaps = summary.get(
        "canonical_overlaps", summary.get("ghidra_overlaps", 0))
    return bool(
        summary["rizin_only"]
        or other_only
        or summary["rizin_overlaps"]
        or other_overlaps)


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
    ap.add_argument("--rizin", required=True, metavar="ARCHIVO",
                    help="mapa Rizin (.json de functions_main.json o .csv)")
    ap.add_argument("--ghidra", required=True, metavar="ARCHIVO",
                    help="CSV exportado por ExportNanaFunctions.java")
    ap.add_argument("--supplements", metavar="ARCHIVO",
                    help="JSON/CSV de suplementos verificados para el mapa "
                         "canónico")
    ap.add_argument("--code-start", default=f"0x{DEFAULT_CODE_START:08X}",
                    metavar="HEX",
                    help=f"inicio del rango de código (defecto: "
                         f"0x{DEFAULT_CODE_START:08X})")
    ap.add_argument("--code-end", default=f"0x{DEFAULT_CODE_END:08X}",
                    metavar="HEX",
                    help=f"fin exclusivo del rango de código (defecto: "
                         f"0x{DEFAULT_CODE_END:08X})")
    ap.add_argument("--out", metavar="ARCHIVO",
                    help="escribir el informe JSON en ARCHIVO")
    ap.add_argument("--fail-on-diff", action="store_true",
                    help="salir con 1 si difieren entradas o hay solapamientos")
    ap.add_argument("--limit", type=int, default=10, metavar="N",
                    help="máximo de discrepancias a mostrar (defecto: 10)")
    return ap


def _print_list(title: str, items: list[dict[str, Any]], limit: int) -> None:
    if not items:
        return
    print(f"{title}: {len(items)}")
    for item in items[:limit]:
        kind = f" [{item['kind']}]" if item.get("kind") else ""
        print(f"  {item['entry_hex']} {item['name']}{kind} "
              f"(tamaño {item['size']})")
    if len(items) > limit:
        print(f"  ... {len(items) - limit} más en el informe")


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    rizin_path = Path(args.rizin)
    ghidra_path = Path(args.ghidra)
    try:
        code_start = _parse_int(
            args.code_start, field="code-start", source=None)
        code_end = _parse_int(args.code_end, field="code-end", source=None)
        rizin = load_rizin(rizin_path)
        ghidra = load_ghidra(ghidra_path)
        supplements = None
        supplements_path = Path(args.supplements) if args.supplements else None
        if supplements_path is not None:
            supplements = load_supplements(supplements_path)
        report = compare(
            rizin, ghidra, supplements,
            code_start=code_start, code_end=code_end)
    except CompareError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    report["rizin"]["source"] = str(rizin_path)
    report["ghidra"]["source"] = str(ghidra_path)
    if supplements_path is not None:
        report["supplements"]["source"] = str(supplements_path)
    summary = report["summary"]
    print(f"Rizin: {report['rizin']['count']} funciones")
    print(f"Ghidra: {report['ghidra']['count']} funciones")
    if supplements_path is not None:
        print(f"Suplementos: {report['supplements']['count']} funciones")
        print(f"Mapa canónico: {report['canonical']['count']} funciones")
    print(f"Coinciden por entrada: {summary['matched_entries']}")
    print(f"Solo Rizin: {summary['rizin_only']}")
    other_label = "canónico" if supplements_path is not None else "Ghidra"
    other_key = "canonical_only" if supplements_path is not None else "ghidra_only"
    other_overlaps_key = (
        "canonical_overlaps" if supplements_path is not None
        else "ghidra_overlaps")
    print(f"Solo {other_label}: {summary[other_key]}")
    print(f"Tamaños distintos: {summary['size_mismatches']}")
    print(f"Solapamientos Rizin: {summary['rizin_overlaps']}, "
          f"{other_label}: {summary[other_overlaps_key]}")
    _print_list("Entradas solo en Rizin",
                report["rizin_only"], args.limit)
    _print_list(f"Entradas solo en {other_label}",
                report[other_key], args.limit)

    if args.out:
        out_path = Path(args.out)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            out_path.write_text(
                json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8")
        except OSError as exc:
            print(f"error: no se puede escribir {out_path}: {exc}",
                  file=sys.stderr)
            return 2
        print(f"Informe: {out_path}")

    if args.fail_on_diff and has_entry_differences(report):
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
