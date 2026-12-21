#!/usr/bin/env python3
"""Exporta una lista JSON de funciones Rizin/Ghidra a CSV plano.

La referencia de ``PS2-NANA-decomp`` (``docs/functions/functions_main.json``)
contiene el mapa de 2 348 funciones del ELF principal ``SLPM_659.14`` extraído
con Rizin. Este script lo aplana a CSV con columnas estables (offset decimal y
hexadecimal, tamaños, bloques, aristas, referencias, firma) para cruzarlo con
el análisis de ``elf_analyze.py`` y con Ghidra/REA.

Solo lee el JSON de entrada; nunca toca la ISO ni el ELF.

Ejemplos:
    python tools/functions_csv.py \\
        third_party/PS2-NANA-decomp/docs/functions/functions_main.json \\
        --out out/functions.csv
    python tools/functions_csv.py functions_main.json > out/functions.csv
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from pathlib import Path
from typing import Any, TextIO

COLUMNS = [
    "offset",
    "offset_hex",
    "name",
    "size",
    "realsz",
    "type",
    "calltype",
    "signature",
    "cc",
    "nargs",
    "nlocals",
    "stackframe",
    "nbbs",
    "ebbs",
    "edges",
    "loops",
    "indegree",
    "outdegree",
    "is_pure",
    "noreturn",
    "callrefs",
    "dataxrefs",
    "codexrefs",
]

INT_FIELDS = ("size", "realsz", "cc", "nargs", "nlocals", "stackframe",
              "nbbs", "ebbs", "edges", "loops", "indegree", "outdegree")
REF_FIELDS = ("callrefs", "dataxrefs", "codexrefs")


class FunctionsCsvError(ValueError):
    """JSON de funciones ilegible o con estructura inesperada."""


def load_functions(path: Path) -> list[dict[str, Any]]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError as exc:
        raise FunctionsCsvError(f"no se puede leer {path}: {exc}") from exc
    except UnicodeDecodeError as exc:
        raise FunctionsCsvError(f"{path}: UTF-8 inválido: {exc}") from exc
    try:
        data = json.loads(raw)
    except json.JSONDecodeError as exc:
        raise FunctionsCsvError(f"{path}: JSON inválido: {exc}") from exc
    if not isinstance(data, list):
        raise FunctionsCsvError(f"{path}: se esperaba una lista de funciones")
    for index, item in enumerate(data):
        if not isinstance(item, dict):
            raise FunctionsCsvError(f"{path}: entrada {index} no es un objeto")
        if "offset" not in item or "name" not in item:
            raise FunctionsCsvError(
                f"{path}: entrada {index} sin 'offset' o 'name'")
        if not isinstance(item["offset"], int) or isinstance(item["offset"], bool):
            raise FunctionsCsvError(f"{path}: entrada {index} con 'offset' no entero")
    return data


def _bool_text(value: Any) -> str:
    if isinstance(value, bool):
        return "true" if value else "false"
    if value is None:
        return ""
    return str(value)


def function_row(func: dict[str, Any]) -> dict[str, str]:
    offset = int(func["offset"])
    row = {
        "offset": str(offset),
        "offset_hex": f"0x{offset:08X}",
        "name": str(func.get("name", "")),
        "type": str(func.get("type", "")),
        "calltype": str(func.get("calltype", "")),
        "signature": str(func.get("signature", "")),
        "is_pure": _bool_text(func.get("is-pure", func.get("is_pure"))),
        "noreturn": _bool_text(func.get("noreturn")),
    }
    for field in INT_FIELDS:
        value = func.get(field)
        row[field] = "" if value is None else str(value)
    for field in REF_FIELDS:
        refs = func.get(field)
        row[field] = str(len(refs)) if isinstance(refs, list) else ""
    return {column: row.get(column, "") for column in COLUMNS}


def rows_to_csv(rows: list[dict[str, str]]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.DictWriter(
        buffer, fieldnames=COLUMNS, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    writer.writerows(rows)
    return buffer.getvalue()


def write_functions_csv(functions: list[dict[str, Any]], stream: TextIO) -> int:
    writer = csv.DictWriter(
        stream, fieldnames=COLUMNS, lineterminator="\n", extrasaction="ignore")
    writer.writeheader()
    for func in functions:
        writer.writerow(function_row(func))
    return len(functions)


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
    ap.add_argument("input", help="JSON de funciones (lista Rizin/Ghidra)")
    ap.add_argument("--out", metavar="ARCHIVO",
                    help="escribir el CSV en ARCHIVO (por defecto stdout)")
    return ap


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        functions = load_functions(Path(args.input))
    except FunctionsCsvError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    if args.out:
        out_path = Path(args.out)
        try:
            out_path.parent.mkdir(parents=True, exist_ok=True)
            with out_path.open("w", encoding="utf-8", newline="") as fh:
                count = write_functions_csv(functions, fh)
        except OSError as exc:
            print(f"error: no se puede escribir {out_path}: {exc}", file=sys.stderr)
            return 2
        print(f"{count} funciones -> {out_path}")
        return 0
    write_functions_csv(functions, sys.stdout)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
