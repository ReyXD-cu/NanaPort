#!/usr/bin/env python3
"""Extrae los textos traducibles de ``STORY/ALLSC.NKP`` a JSON/JSONL.

Recorre la ISO en modo solo lectura y acceso aleatorio: nunca carga el
contenedor completo de 1,65 GB en memoria. La ruta es:

1. Lee el ELF principal ``SLPM_659.14`` desde la ISO y localiza su FAT NKP
   embebida en ``vaddr 0x39B380``.
2. Lee la cabecera/índice de ``STORY/ALLSC.NKP`` y cruza tamaño, flags,
   recuento, nombres, offsets y spans contra la FAT del ELF.
3. Para cada uno de los 1092 paquetes externos lee solo su cabecera, índice,
   pool de nombres y el blob ``.cg`` (con su span exacto), y parsea el script
   con ``parse_cg.parse_cg_bytes``.
4. Escribe un registro por cada argumento de cadena de las órdenes con texto
   (``MSGN``, ``MSG``, ``MSGD``, ``TELSELMSGN``, ``EVTSELMSGN``).

Esquema 1 de cada registro (``dialogues.json`` / ``dialogues.jsonl``):
    id, source_file, line_no, offset, command, role, string_index,
    speaker_ref, japanese, segments, control_codes, spanish, status,
    translator_notes, reviewer_notes

- ``id``: ``<stem del .cg>:<línea>:<string_index>`` (determinista y único).
- ``offset``: offset absoluto del blob ``.cg`` dentro de ``STORY/ALLSC.NKP``.
- ``role``: ``speaker`` (etiqueta de hablante), ``dialogue`` (texto hablado),
  ``message`` (``MSG``), ``option`` (opciones de ``EVTSELMSGN``) o ``text``
  (reserva para órdenes desconocidas con cadenas).
- ``speaker_ref``: etiqueta japonesa del hablante de la misma orden para los
  registros que no son ``speaker``; ``null`` si no aplica.
- ``segments``: partición de ``japanese`` en texto y códigos reconocidos
  (``text``, ``line_break``, ``slot``, ``marker``); ``control_codes`` lista
  los códigos en orden (``①ｎ``, ``①Ｓ１``, ``①ｚ`` y los glifos ``②``/``③``
  segmentados como ``marker`` por compatibilidad; en runtime ``②``/``③`` son
  glifos T1 ordinarios, ver ``docs/formats.md`` §6).

Siempre escribe ``extract_report.json`` en el directorio de salida.

Códigos de salida:
    0  extracción correcta
    1  errores de estructura o de parseo de scripts (la salida SÍ se escribe)
    2  error fatal (ISO/ELF/FAT/ALLSC); no se escribe salida

Ejemplos:
    python tools/translate_extract.py --iso Nana.iso \\
        --out translation/workspace --format json
    python tools/translate_extract.py --iso Nana.iso \\
        --out translation/workspace --format jsonl
"""
from __future__ import annotations

import argparse
import json
import struct
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from iso_explore import IsoError, IsoImage, Record
from parse_cg import CgError, CgScript, parse_cg_bytes, split_text_controls
from parse_nkp import NKP_MAGIC, NkpError, elf_vaddr_to_offset, parse_archive

SECTOR = 2048
SCHEMA_VERSION = 1
ELF_PATH = "SLPM_659.14"
ELF_FAT_VADDR = 0x39B380
ALLSC_PATH = "STORY/ALLSC.NKP"
REPORT_NAME = "extract_report.json"
OUTPUT_NAMES = {"json": "dialogues.json", "jsonl": "dialogues.jsonl"}
SPEAKER_COMMANDS = frozenset({"MSGN", "EVTSELMSGN"})
HEADER_SIZE = 0x10
INDEX_ENTRY_SIZE = 8


class ExtractFatal(ValueError):
    """Error fatal de ISO/ELF/FAT/ALLSC: no se puede extraer."""


class PackageError(ValueError):
    """Paquete NKP anidado con estructura inválida (no aborta la extracción)."""


@dataclass
class _Entry:
    index: int
    name: str
    data_offset: int
    span: int


@dataclass
class _Package:
    base: int
    size: int
    flags: int
    entries: list[_Entry]


class _Slice:
    """Acceso aleatorio acotado a un archivo de la ISO, sin cargarlo entero."""

    def __init__(self, iso: IsoImage, record: Record) -> None:
        self.iso = iso
        self.record = record
        self.size = record.size

    def read(self, offset: int, length: int) -> bytes:
        if length == 0:
            return b""
        if offset < 0 or length < 0 or offset + length > self.size:
            raise ExtractFatal(
                f"lectura fuera de {self.record.path}: "
                f"0x{offset:X}+0x{length:X} > 0x{self.size:X}")
        lba = self.record.lba + offset // SECTOR
        shift = offset % SECTOR
        sectors = (shift + length + SECTOR - 1) // SECTOR
        data = self.iso.read_sectors(lba, sectors)[shift:shift + length]
        if len(data) != length:
            raise ExtractFatal(
                f"lectura truncada de {self.record.path} en 0x{offset:X} "
                f"(faltan {length - len(data)} bytes)")
        return data


def _read_pool_name(
    pool: bytes,
    pool_start: int,
    name_offset: int,
    error_cls: type[Exception],
    label: str,
) -> str:
    rel = name_offset - pool_start
    if rel < 0 or rel >= len(pool):
        raise error_cls(
            f"{label}: name_offset 0x{name_offset:X} fuera del pool de nombres "
            f"[0x{pool_start:X}, 0x{pool_start + len(pool):X})")
    end = pool.find(b"\x00", rel)
    if end < 0:
        raise error_cls(f"{label}: nombre sin terminador NUL en 0x{name_offset:X}")
    return pool[rel:end].decode("latin-1")


def _parse_package(
    data: _Slice,
    base: int,
    available: int,
    *,
    label: str,
    root: bool,
    error_cls: type[Exception],
) -> _Package:
    """Lee cabecera, índice y nombres de un NKP sin leer los blobs de datos."""
    if available < HEADER_SIZE:
        raise error_cls(
            f"{label}: cabecera NKP truncada ({available} bytes < {HEADER_SIZE})")
    magic, size, flags, count = struct.unpack("<4s3I", data.read(base, HEADER_SIZE))
    if magic != NKP_MAGIC:
        raise error_cls(
            f"{label}: magic {magic!r} distinto de NKP\\x1A en 0x{base:X}")
    if root:
        if size != available:
            raise error_cls(
                f"{label}: tamaño declarado 0x{size:X} != tamaño disponible "
                f"0x{available:X}")
    elif size > available:
        raise error_cls(
            f"{label}: tamaño declarado 0x{size:X} > span de la entrada "
            f"0x{available:X}")
    if size < HEADER_SIZE:
        raise error_cls(
            f"{label}: tamaño declarado 0x{size:X} menor que la cabecera")
    index_end = HEADER_SIZE + count * INDEX_ENTRY_SIZE
    if index_end > size:
        raise error_cls(
            f"{label}: índice truncado ({count} entradas, fin 0x{index_end:X} "
            f"> tamaño 0x{size:X})")
    raw_index = data.read(base + HEADER_SIZE, count * INDEX_ENTRY_SIZE)
    pairs = [
        struct.unpack_from("<II", raw_index, i * INDEX_ENTRY_SIZE)
        for i in range(count)
    ]
    first_data = min((offset for _, offset in pairs), default=size)
    if first_data < index_end:
        raise error_cls(
            f"{label}: primer data_offset 0x{first_data:X} < fin del índice "
            f"0x{index_end:X}")
    if first_data > size:
        raise error_cls(
            f"{label}: primer data_offset 0x{first_data:X} > tamaño 0x{size:X}")
    pool = data.read(base + index_end, first_data - index_end) if count else b""

    entries: list[_Entry] = []
    for i, (name_offset, data_offset) in enumerate(pairs):
        next_offset = pairs[i + 1][1] if i + 1 < count else size
        if data_offset < index_end or data_offset > size:
            raise error_cls(
                f"{label}: entrada {i} con data_offset 0x{data_offset:X} fuera "
                f"de [0x{index_end:X}, 0x{size:X}]")
        if i and data_offset < pairs[i - 1][1]:
            raise error_cls(
                f"{label}: entrada {i} con data_offset 0x{data_offset:X} no "
                f"monótono (anterior 0x{pairs[i - 1][1]:X})")
        if next_offset < data_offset:
            raise error_cls(f"{label}: entrada {i} con span negativo")
        name = _read_pool_name(pool, index_end, name_offset, error_cls, label)
        entries.append(_Entry(
            index=i, name=name, data_offset=data_offset,
            span=next_offset - data_offset))
    return _Package(base=base, size=size, flags=flags, entries=entries)


def _role_for(keyword: str, string_index: int) -> str:
    if keyword == "MSGN":
        return "speaker" if string_index == 0 else "dialogue"
    if keyword == "EVTSELMSGN":
        return "speaker" if string_index == 0 else "option"
    if keyword == "MSG":
        return "message"
    if keyword in {"MSGD", "TELSELMSGN"}:
        return "dialogue"
    return "text"


def script_to_records(
    script: CgScript,
    source_file: str,
    blob_offset: int,
) -> list[dict[str, Any]]:
    """Convierte un ``CgScript`` ya parseado en registros del esquema 1."""
    records: list[dict[str, Any]] = []
    stem = Path(source_file).stem
    for statement in script.statements:
        if statement.kind != "command" or not statement.keyword:
            continue
        strings = [arg for arg in statement.args if arg.kind == "string"]
        if not strings:
            continue
        keyword = statement.keyword
        speaker_label = strings[0].value if keyword in SPEAKER_COMMANDS else None
        for string_index, arg in enumerate(strings):
            role = _role_for(keyword, string_index)
            speaker_ref = (
                speaker_label
                if speaker_label is not None and role != "speaker"
                else None
            )
            segments = [asdict(seg) for seg in split_text_controls(arg.value)]
            records.append({
                "id": f"{stem}:{statement.line_no}:{string_index}",
                "source_file": source_file,
                "line_no": statement.line_no,
                "offset": blob_offset,
                "command": keyword,
                "role": role,
                "string_index": string_index,
                "speaker_ref": speaker_ref,
                "japanese": arg.value,
                "segments": segments,
                "control_codes": [
                    seg["text"] for seg in segments if seg["kind"] != "text"
                ],
                "spanish": "",
                "status": "pending",
                "translator_notes": "",
                "reviewer_notes": "",
            })
    return records


def _compare_with_fat(fat: Any, container: _Package) -> list[str]:
    mismatches: list[str] = []
    if len(fat.entries) != len(container.entries):
        # La comprobación de recuento ya es fatal antes de llegar aquí.
        mismatches.append(
            f"recuento FAT {len(fat.entries)} != contenedor "
            f"{len(container.entries)}")
        return mismatches
    for fat_entry, entry in zip(fat.entries, container.entries):
        diffs: list[str] = []
        if fat_entry.name != entry.name:
            diffs.append(f"nombre FAT {fat_entry.name!r} != contenedor {entry.name!r}")
        if fat_entry.data_offset != entry.data_offset:
            diffs.append(
                f"data_offset FAT 0x{fat_entry.data_offset:X} != contenedor "
                f"0x{entry.data_offset:X}")
        if fat_entry.span != entry.span:
            diffs.append(
                f"span FAT 0x{fat_entry.span:X} != contenedor 0x{entry.span:X}")
        if diffs:
            mismatches.append(f"entrada {entry.index}: " + "; ".join(diffs))
    return mismatches


def extract(
    iso_path: Path,
    out_dir: Path,
    fmt: str = "json",
    *,
    report_path: Path | None = None,
) -> dict[str, Any]:
    """Extrae los diálogos de la ISO y escribe salida + informe.

    Lanza ``IsoError``, ``NkpError`` o ``ExtractFatal`` ante errores fatales
    (no se escribe la salida de diálogos). Los errores de estructura o de
    parseo de scripts se acumulan en ``report["errors"]`` y la salida se
    escribe igualmente.
    """
    if fmt not in OUTPUT_NAMES:
        raise ValueError(f"formato no soportado: {fmt!r}")
    output_name = OUTPUT_NAMES[fmt]
    report_file = report_path if report_path is not None else out_dir / REPORT_NAME

    with IsoImage(iso_path) as iso:
        elf_record = iso.find(ELF_PATH)
        elf_bytes = iso.read_file(elf_record)
        allsc_record = iso.find(ALLSC_PATH)
        data = _Slice(iso, allsc_record)

        try:
            fat_offset = elf_vaddr_to_offset(elf_bytes, ELF_FAT_VADDR)
            fat = parse_archive(
                elf_bytes, fat_offset, fat=True,
                path=f"{ELF_PATH}:FAT@0x{ELF_FAT_VADDR:08X}", max_depth=0)
        except NkpError as exc:
            raise ExtractFatal(f"FAT NKP embebida en {ELF_PATH} inválida: {exc}") from exc
        if fat.errors:
            raise ExtractFatal(
                f"FAT NKP embebida en {ELF_PATH} con errores: {fat.errors[0]}")

        container = _parse_package(
            data, 0, data.size, label=ALLSC_PATH, root=True,
            error_cls=ExtractFatal)

        # Validación de cabecera FAT <-> contenedor: una discrepancia aquí
        # invalida todos los offsets y es fatal.
        if fat.size != container.size:
            raise ExtractFatal(
                f"FAT: tamaño 0x{fat.size:X} != cabecera ALLSC 0x{container.size:X}")
        if fat.flags != container.flags:
            raise ExtractFatal(
                f"FAT: flags {fat.flags} != cabecera ALLSC {container.flags}")
        if fat.count != len(container.entries):
            raise ExtractFatal(
                f"FAT: recuento {fat.count} != cabecera ALLSC "
                f"{len(container.entries)}")

        mismatches = _compare_with_fat(fat, container)
        errors: list[str] = [f"FAT: {msg}" for msg in mismatches]

        out_dir.mkdir(parents=True, exist_ok=True)
        output_path = out_dir / output_name
        tmp_path = output_path.with_name(output_path.name + ".part")

        commands: dict[str, int] = {}
        roles: dict[str, int] = {}
        segment_kinds: dict[str, int] = {}
        control_counts: dict[str, int] = {}
        speakers: dict[str, int] = {}
        records_count = 0
        scripts_parsed = 0
        scripts_with_errors = 0

        def emit(record: dict[str, Any]) -> None:
            nonlocal records_count
            record_json = json.dumps(record, ensure_ascii=False, separators=(",", ":"))
            if fmt == "json":
                fh.write(",\n" if records_count else "")
                fh.write(record_json)
            else:
                fh.write(record_json + "\n")
            records_count += 1
            roles[record["role"]] = roles.get(record["role"], 0) + 1
            if record["role"] == "speaker":
                speakers[record["japanese"]] = speakers.get(record["japanese"], 0) + 1
            for segment in record["segments"]:
                kind = segment["kind"]
                segment_kinds[kind] = segment_kinds.get(kind, 0) + 1
                if kind != "text":
                    token = segment["text"]
                    control_counts[token] = control_counts.get(token, 0) + 1

        completed = False
        try:
            with tmp_path.open("w", encoding="utf-8", newline="\n") as fh:
                if fmt == "json":
                    fh.write("[\n")
                for outer in container.entries:
                    try:
                        package = _parse_package(
                            data, outer.data_offset, outer.span,
                            label=outer.name, root=False,
                            error_cls=PackageError)
                    except PackageError as exc:
                        errors.append(str(exc))
                        continue
                    scripts_in_package = 0
                    for inner in package.entries:
                        if not inner.name.lower().endswith(".cg"):
                            continue
                        scripts_in_package += 1
                        label = f"{outer.name}/{inner.name}"
                        blob_offset = outer.data_offset + inner.data_offset
                        if inner.span == 0:
                            errors.append(f"{label}: blob .cg vacío")
                            continue
                        try:
                            raw = data.read(blob_offset, inner.span)
                            script = parse_cg_bytes(raw, label)
                        except ExtractFatal as exc:
                            errors.append(f"{label}: {exc}")
                            continue
                        except CgError as exc:
                            errors.append(str(exc))
                            continue
                        scripts_parsed += 1
                        if script.errors:
                            scripts_with_errors += 1
                            errors.extend(f"{label}: {err}" for err in script.errors)
                        for statement in script.statements:
                            if (statement.kind == "command" and statement.keyword
                                    and any(arg.kind == "string"
                                            for arg in statement.args)):
                                keyword = statement.keyword
                                commands[keyword] = commands.get(keyword, 0) + 1
                        for record in script_to_records(
                                script, inner.name, blob_offset):
                            emit(record)
                    if scripts_in_package == 0:
                        errors.append(f"{outer.name}: paquete sin entrada .cg")
                if fmt == "json":
                    fh.write("\n]\n" if records_count else "]\n")
            tmp_path.replace(output_path)
            completed = True
        finally:
            if not completed and tmp_path.exists():
                tmp_path.unlink()

    report: dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "generator": "tools/translate_extract.py",
        "iso": str(iso_path),
        "iso_size": iso.file_size,
        "iso_mode": iso.mode,
        "elf": ELF_PATH,
        "elf_fat_vaddr": f"0x{ELF_FAT_VADDR:08X}",
        "container": ALLSC_PATH,
        "container_size": allsc_record.size,
        "format": fmt,
        "output": output_name,
        "output_bytes": output_path.stat().st_size,
        "packages": len(container.entries),
        "scripts_parsed": scripts_parsed,
        "scripts_with_errors": scripts_with_errors,
        "records": records_count,
        "commands": dict(sorted(commands.items())),
        "roles": dict(sorted(roles.items())),
        "segments": dict(sorted(segment_kinds.items())),
        "control_codes": dict(sorted(control_counts.items())),
        "speakers": dict(sorted(speakers.items())),
        "fat_validation": {
            "ok": not mismatches,
            "entries_checked": len(container.entries),
            "mismatches": mismatches,
        },
        "errors": errors,
        "error_count": len(errors),
        "ok": not errors,
    }
    report_file.parent.mkdir(parents=True, exist_ok=True)
    report_file.write_text(
        json.dumps(report, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8", newline="\n")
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
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iso", default="Nana.iso",
                    help="ruta de la ISO (por defecto Nana.iso)")
    ap.add_argument("--out", default="translation/workspace",
                    help="directorio de salida (por defecto translation/workspace)")
    ap.add_argument("--format", choices=sorted(OUTPUT_NAMES), default="json",
                    help="formato de diálogos: json (matriz) o jsonl (uno por línea)")
    ap.add_argument("--report", metavar="ARCHIVO",
                    help="ruta del informe JSON (por defecto OUT/extract_report.json)")
    return ap


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    out_dir = Path(args.out)
    report_path = Path(args.report) if args.report else None
    try:
        report = extract(Path(args.iso), out_dir, args.format, report_path=report_path)
    except (IsoError, NkpError, ExtractFatal, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    final_report = report_path if report_path else out_dir / REPORT_NAME
    roles = ", ".join(f"{k}={v}" for k, v in report["roles"].items()) or "ninguno"
    print(
        f"{report['records']} registro(s) de {report['scripts_parsed']} script(s) "
        f"en {report['packages']} paquete(s) -> {out_dir / report['output']}")
    print(f"Roles: {roles}")
    print(
        f"Informe: {final_report} (errores: {report['error_count']})")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
