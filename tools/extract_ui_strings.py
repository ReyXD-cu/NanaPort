#!/usr/bin/env python3
"""Extrae cadenas CP932 candidatas (textos UI/menús) de ELF, overlays o binarios.

Nana guarda parte de sus textos de interfaz como cadenas C (terminadas en NUL)
en CP932 dentro de ``.rodata`` del ELF y de la zona de datos de los overlays
``MWo3``. Este módulo localiza esas cadenas y aporta evidencia de uso:

1. Recorre los rangos cargados (segmentos ``PT_LOAD`` del ELF o el archivo
   completo del overlay mapeado en su dirección de carga).
2. Divide en cadenas NUL y decodifica cada una como CP932 estricto, aplicando
   filtros de caracteres permitidos y «texto japonés plausible» para descartar
   ruido binario.
3. Busca referencias: valores de 32 bits little-endian iguales a la dirección
   virtual de cada candidata (tablas de punteros) y anota dónde aparecen.
4. Agrupa candidatas próximas en clústeres (hueco <= ``cluster_gap``) y marca
   los clústeres fuertes (tamaño >= ``min_cluster`` y longitud media >=
   ``min_avg_chars`` o alguna candidata referenciada).

La heurística excluye cadenas cortas formadas solo por kanji (sin kana) para
reducir falsos positivos del código binario; es la misma heurística validada
sobre la copia local de Nana (ver ``docs/formats.md``).

Entrada:
    ``--format auto`` detecta ELF32 (``\\x7fELF``), overlay (``MWo3``) o bruto
    (cualquier otro contenido; en bruto se usa ``--base`` como dirección
    virtual del offset 0).

Salida (UTF-8 sin BOM, LF; escritura atómica si se usa ``--out``):
    json   informe con umbrales, resumen por fuente e ``items``
    jsonl  un objeto JSON por item exportado
    csv    cabecera + una fila por item (entrecomillado RFC 4180 con LF)
    tsv    cabecera + una fila por item (direcciones en hexadecimal)

Por defecto solo se exportan candidatas de clústeres fuertes; ``--all`` exporta
todas las candidatas decodificadas.

Códigos de salida:
    0  correcto
    2  error fatal (archivo ilegible, ELF/MWo3 inválido o argumentos)

Ejemplos:
    python tools/extract_ui_strings.py extracted/SLPM_659.14 \\
        --out out/elf_ui.json
    python tools/extract_ui_strings.py extracted/OVL/MYROOMR.BIN \\
        --format tsv --out out/ovl_ui.tsv
    python tools/extract_ui_strings.py extracted/OVL/MYROOMR.BIN --all
    python tools/extract_ui_strings.py dump.bin --base 0x300000 --all
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import struct
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Iterable

ENCODING = "cp932"
SCHEMA_VERSION = 1
ELF_LOAD = 1
MWO3_MAGIC = b"MWo3"
MWO3_HEADER_SIZE = 0x40

CTRL_OPEN = "\u2460"
FULLWIDTH_N = "\uff4e"
FULLWIDTH_S = "\uff33"
FULLWIDTH_Z = "\uff5a"
FULLWIDTH_DIGITS = "１２３４５６７８９"
CTRL_MARKERS = "\u2461\u2462\u2463"  # ② ③ ④

ALLOWED_EXTRA = set(
    "、。．，・？！ー―～…‥”（）「」『』－×＆＝＋：；／＼％＄＃＠＊’‘“”"
    "〈〉《》【】〔〕→←↑↓○●◎◇◆□■△▲▽▼★☆♪♭　"
)

DEFAULT_MIN_CHARS = 2
DEFAULT_CLUSTER_GAP = 0x100
DEFAULT_MIN_CLUSTER = 3
DEFAULT_MIN_AVG_CHARS = 4.0


class UiExtractError(ValueError):
    """Entrada inválida o formato no soportado."""


@dataclass
class LoadRange:
    file_offset: int
    vaddr: int
    size: int


@dataclass
class UiString:
    source: str
    format: str
    address: int
    file_offset: int
    text: str
    byte_length: int
    char_length: int
    control_codes: list[str] = field(default_factory=list)
    references: list[int] = field(default_factory=list)
    reference_count: int = 0
    cluster_id: int = 0
    cluster_start: int = 0
    cluster_end: int = 0
    cluster_size: int = 0
    cluster_avg_chars: float = 0.0
    cluster_ref_count: int = 0
    strong: bool = False


@dataclass
class SourceScan:
    source: str
    format: str
    file_size: int
    load_ranges: list[LoadRange]
    candidates: list[UiString]


def is_allowed(ch: str) -> bool:
    code = ord(ch)
    if 0x20 <= code <= 0x7E:
        return True
    if 0x3040 <= code <= 0x30FF or 0x4E00 <= code <= 0x9FFF:
        return True
    if 0x3000 <= code <= 0x303F or 0xFF01 <= code <= 0xFFEF:
        return True
    if 0x2460 <= code <= 0x2473:
        return True
    return ch in ALLOWED_EXTRA


def is_textlike(text: str) -> bool:
    jp = sum(
        1 for ch in text
        if 0x3040 <= ord(ch) <= 0x30FF or 0x4E00 <= ord(ch) <= 0x9FFF
    )
    kana = sum(1 for ch in text if 0x3040 <= ord(ch) <= 0x30FF)
    if jp == 0:
        return False
    if len(text) <= 2:
        return kana >= 1 and jp == len(text)
    if len(text) <= 5 and kana == 0:
        return False
    return jp >= 2


def decode_candidate(chunk: bytes, min_chars: int = DEFAULT_MIN_CHARS) -> str | None:
    """Decodifica una cadena C CP932 si supera los filtros de texto UI."""
    if len(chunk) < 2 or not any(byte >= 0x80 for byte in chunk):
        return None
    try:
        text = chunk.decode(ENCODING)
    except UnicodeDecodeError:
        return None
    if len(text) < min_chars:
        return None
    if not all(is_allowed(ch) for ch in text):
        return None
    if not is_textlike(text):
        return None
    return text


def ui_control_codes(text: str) -> list[str]:
    """Devuelve los códigos de control UI reconocidos, en orden de aparición."""
    codes: list[str] = []
    index = 0
    length = len(text)
    while index < length:
        ch = text[index]
        if ch == CTRL_OPEN and index + 1 < length:
            nxt = text[index + 1]
            if nxt == FULLWIDTH_N:
                codes.append(text[index:index + 2])
                index += 2
                continue
            if nxt == FULLWIDTH_Z:
                codes.append(text[index:index + 2])
                index += 2
                continue
            if (nxt == FULLWIDTH_S and index + 2 < length
                    and text[index + 2] in FULLWIDTH_DIGITS):
                codes.append(text[index:index + 3])
                index += 3
                continue
        elif ch in CTRL_MARKERS:
            codes.append(ch)
            index += 1
            continue
        index += 1
    return codes


def parse_elf_load_ranges(data: bytes) -> list[LoadRange]:
    """Rangos cargables (``PT_LOAD`` con ``filesz > 0``) de un ELF32 LE."""
    if len(data) < 52 or data[:4] != b"\x7fELF":
        raise UiExtractError("no es un ELF")
    if data[4] != 1:
        raise UiExtractError("solo se admite ELF32")
    if data[5] != 1:
        raise UiExtractError("solo se admite ELF little-endian")
    (_e_type, _e_machine, _e_version, _e_entry, e_phoff, _e_shoff,
     _e_flags, _e_ehsize, e_phentsize, e_phnum, _e_shentsize, _e_shnum,
     _e_shstrndx) = struct.unpack_from("<HHIIIIIHHHHHH", data, 16)
    if e_phnum == 0:
        raise UiExtractError("ELF sin program headers")
    if e_phentsize < 32:
        raise UiExtractError("e_phentsize inválido")
    ranges: list[LoadRange] = []
    for index in range(e_phnum):
        offset = e_phoff + index * e_phentsize
        if offset + 32 > len(data):
            raise UiExtractError("program header fuera de rango")
        p_type, p_offset, p_vaddr = struct.unpack_from("<3I", data, offset)
        p_filesz = struct.unpack_from("<I", data, offset + 16)[0]
        if p_type != ELF_LOAD or p_filesz == 0:
            continue
        if p_offset + p_filesz > len(data):
            raise UiExtractError("PT_LOAD fuera del archivo")
        ranges.append(LoadRange(p_offset, p_vaddr, p_filesz))
    if not ranges:
        raise UiExtractError("ELF sin segmentos PT_LOAD con datos")
    return ranges


def parse_overlay_load_range(data: bytes) -> LoadRange:
    """Rango cargado de un overlay ``MWo3`` (archivo completo en ``load``)."""
    if len(data) < MWO3_HEADER_SIZE or data[:4] != MWO3_MAGIC:
        raise UiExtractError("no es un overlay MWo3")
    load, text_size, data_size = struct.unpack_from("<3I", data, 8)
    span = MWO3_HEADER_SIZE + text_size + data_size
    if len(data) < span:
        raise UiExtractError(
            f"overlay MWo3 truncado: faltan {span - len(data)} bytes")
    return LoadRange(0, load, span)


def detect_format(data: bytes) -> str:
    if data[:4] == b"\x7fELF":
        return "elf"
    if data[:4] == MWO3_MAGIC:
        return "overlay"
    return "raw"


def scan_candidates(
    data: bytes,
    ranges: Iterable[LoadRange],
    *,
    source: str,
    fmt: str,
    min_chars: int = DEFAULT_MIN_CHARS,
) -> list[UiString]:
    """Escanea cadenas candidatas en los rangos indicados."""
    candidates: list[UiString] = []
    for load_range in ranges:
        blob = data[load_range.file_offset:
                    load_range.file_offset + load_range.size]
        start = 0
        for chunk in blob.split(b"\x00"):
            if len(chunk) >= 2:
                text = decode_candidate(chunk, min_chars=min_chars)
                if text is not None:
                    candidates.append(UiString(
                        source=source,
                        format=fmt,
                        address=load_range.vaddr + start,
                        file_offset=load_range.file_offset + start,
                        text=text,
                        byte_length=len(chunk),
                        char_length=len(text),
                        control_codes=ui_control_codes(text),
                    ))
            start += len(chunk) + 1
    candidates.sort(key=lambda item: (item.address, item.file_offset))
    return candidates


def scan_references(
    data: bytes,
    ranges: Iterable[LoadRange],
    targets: set[int],
) -> dict[int, list[int]]:
    """Busca punteros LE32 alineados a 4 bytes que apunten a ``targets``."""
    references: dict[int, list[int]] = {}
    if not targets:
        return references
    for load_range in ranges:
        blob = data[load_range.file_offset:
                    load_range.file_offset + load_range.size]
        usable = len(blob) - len(blob) % 4
        if usable <= 0:
            continue
        for index, (value,) in enumerate(
                struct.iter_unpack("<I", blob[:usable])):
            if value in targets:
                slot_va = load_range.vaddr + index * 4
                slots = references.setdefault(value, [])
                if slot_va not in slots:
                    slots.append(slot_va)
    for slots in references.values():
        slots.sort()
    return references


def cluster_candidates(
    candidates: list[UiString],
    *,
    gap: int = DEFAULT_CLUSTER_GAP,
    min_cluster: int = DEFAULT_MIN_CLUSTER,
    min_avg_chars: float = DEFAULT_MIN_AVG_CHARS,
) -> list[UiString]:
    """Asigna clústeres y marca los fuertes; devuelve la lista ordenada."""
    ordered = sorted(candidates, key=lambda item: item.address)
    groups: list[list[UiString]] = []
    for item in ordered:
        if groups and item.address - groups[-1][-1].address <= gap:
            groups[-1].append(item)
        else:
            groups.append([item])
    for cluster_id, group in enumerate(groups, start=1):
        size = len(group)
        avg_chars = round(
            sum(item.char_length for item in group) / size, 2)
        ref_count = sum(1 for item in group if item.reference_count > 0)
        strong = size >= min_cluster and (
            avg_chars >= min_avg_chars or ref_count > 0)
        for item in group:
            item.cluster_id = cluster_id
            item.cluster_start = group[0].address
            item.cluster_end = group[-1].address
            item.cluster_size = size
            item.cluster_avg_chars = avg_chars
            item.cluster_ref_count = ref_count
            item.strong = strong
    return ordered


def scan_bytes(
    data: bytes,
    *,
    source: str = "<bytes>",
    fmt: str = "auto",
    base: int = 0,
    min_chars: int = DEFAULT_MIN_CHARS,
    cluster_gap: int = DEFAULT_CLUSTER_GAP,
    min_cluster: int = DEFAULT_MIN_CLUSTER,
    min_avg_chars: float = DEFAULT_MIN_AVG_CHARS,
) -> SourceScan:
    """Escanea bytes en memoria y devuelve candidatas con clústeres y refs."""
    if min_chars < 1:
        raise UiExtractError("min_chars debe ser >= 1")
    if cluster_gap < 0:
        raise UiExtractError("cluster_gap no puede ser negativo")
    if min_cluster < 1:
        raise UiExtractError("min_cluster debe ser >= 1")
    if fmt == "auto":
        fmt = detect_format(data)
    if fmt == "elf":
        ranges = parse_elf_load_ranges(data)
    elif fmt == "overlay":
        ranges = [parse_overlay_load_range(data)]
    elif fmt == "raw":
        ranges = [LoadRange(0, base, len(data))]
    else:
        raise UiExtractError(f"formato desconocido: {fmt!r}")

    candidates = scan_candidates(
        data, ranges, source=source, fmt=fmt, min_chars=min_chars)
    references = scan_references(
        data, ranges, {item.address for item in candidates})
    for item in candidates:
        slots = references.get(item.address, [])
        item.references = slots
        item.reference_count = len(slots)
    ordered = cluster_candidates(
        candidates, gap=cluster_gap, min_cluster=min_cluster,
        min_avg_chars=min_avg_chars)
    return SourceScan(
        source=source,
        format=fmt,
        file_size=len(data),
        load_ranges=ranges,
        candidates=ordered,
    )


def scan_file(
    path: Path | str,
    *,
    fmt: str = "auto",
    base: int = 0,
    min_chars: int = DEFAULT_MIN_CHARS,
    cluster_gap: int = DEFAULT_CLUSTER_GAP,
    min_cluster: int = DEFAULT_MIN_CLUSTER,
    min_avg_chars: float = DEFAULT_MIN_AVG_CHARS,
) -> SourceScan:
    """Lee un archivo en modo binario y lo escanea."""
    path = Path(path)
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise UiExtractError(f"no se pudo leer {path}: {exc}") from exc
    return scan_bytes(
        data,
        source=str(path),
        fmt=fmt,
        base=base,
        min_chars=min_chars,
        cluster_gap=cluster_gap,
        min_cluster=min_cluster,
        min_avg_chars=min_avg_chars,
    )


def select_items(
    scan: SourceScan,
    *,
    include_all: bool = False,
) -> list[UiString]:
    if include_all:
        return list(scan.candidates)
    return [item for item in scan.candidates if item.strong]


def build_report(
    scans: list[SourceScan],
    *,
    include_all: bool = False,
    thresholds: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Construye el informe JSON con resumen por fuente e ``items``."""
    selector = "all" if include_all else "strong"
    items: list[dict[str, Any]] = []
    sources: list[dict[str, Any]] = []
    for scan in scans:
        selected = select_items(scan, include_all=include_all)
        cluster_ids = {item.cluster_id for item in scan.candidates}
        strong_ids = {
            item.cluster_id for item in scan.candidates if item.strong}
        sources.append({
            "source": scan.source,
            "format": scan.format,
            "file_size": scan.file_size,
            "load_ranges": [
                {
                    "file_offset": load_range.file_offset,
                    "vaddr": load_range.vaddr,
                    "size": load_range.size,
                }
                for load_range in scan.load_ranges
            ],
            "candidates": len(scan.candidates),
            "referenced": sum(
                1 for item in scan.candidates if item.reference_count > 0),
            "clusters": len(cluster_ids),
            "strong_clusters": len(strong_ids),
            "items_exported": len(selected),
        })
        items.extend(asdict(item) for item in selected)
    return {
        "schema_version": SCHEMA_VERSION,
        "encoding": ENCODING,
        "selector": selector,
        "thresholds": thresholds or {},
        "sources": sources,
        "totals": {
            "sources": len(scans),
            "candidates": sum(len(scan.candidates) for scan in scans),
            "referenced_candidates": sum(
                1 for scan in scans for item in scan.candidates
                if item.reference_count > 0),
            "items_exported": len(items),
            "referenced_items": sum(
                1 for item in items if item["reference_count"] > 0),
        },
        "items": items,
    }


def _tsv_escape(text: str) -> str:
    return (text.replace("\\", "\\\\").replace("\t", "\\t")
            .replace("\n", "\\n").replace("\r", "\\r"))


def render_json(report: dict[str, Any]) -> str:
    return json.dumps(report, ensure_ascii=False, indent=2) + "\n"


def render_jsonl(report: dict[str, Any]) -> str:
    lines = [
        json.dumps(item, ensure_ascii=False)
        for item in report["items"]
    ]
    return "\n".join(lines) + ("\n" if lines else "")


OUTPUT_COLUMNS = (
    "source", "format", "address", "file_offset", "byte_length",
    "char_length", "reference_count", "references", "cluster_id",
    "cluster_size", "cluster_avg_chars", "strong", "control_codes", "text",
)


def _item_row(item: dict[str, Any]) -> list[str]:
    refs = ",".join(f"0x{ref:08X}" for ref in item["references"])
    controls = " ".join(item["control_codes"])
    return [
        item["source"],
        item["format"],
        f"0x{item['address']:08X}",
        f"0x{item['file_offset']:X}",
        str(item["byte_length"]),
        str(item["char_length"]),
        str(item["reference_count"]),
        refs,
        str(item["cluster_id"]),
        str(item["cluster_size"]),
        f"{item['cluster_avg_chars']:.2f}",
        "1" if item["strong"] else "0",
        controls,
        item["text"],
    ]


def render_tsv(report: dict[str, Any]) -> str:
    lines = ["\t".join(OUTPUT_COLUMNS)]
    for item in report["items"]:
        lines.append("\t".join(_tsv_escape(value) for value in _item_row(item)))
    return "\n".join(lines) + "\n"


def render_csv(report: dict[str, Any]) -> str:
    buffer = io.StringIO(newline="")
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(OUTPUT_COLUMNS)
    for item in report["items"]:
        writer.writerow(_item_row(item))
    return buffer.getvalue()


RENDERERS = {
    "json": render_json,
    "jsonl": render_jsonl,
    "csv": render_csv,
    "tsv": render_tsv,
}


def _write_atomic(path: Path, content: str) -> Path:
    tmp = path.with_name(path.name + ".part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="\n") as handle:
            handle.write(content)
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def _ensure_utf8_stdout() -> None:
    reconfigure = getattr(sys.stdout, "reconfigure", None)
    if reconfigure is not None:
        try:
            reconfigure(encoding="utf-8", newline="\n")
        except (ValueError, OSError):
            pass


def _int_auto(value: str) -> int:
    try:
        return int(value, 0)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            f"entero inválido: {value!r}") from exc


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=__doc__,
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("inputs", nargs="+", metavar="ARCHIVO",
                        help="ELF, overlay MWo3 o binario bruto a escanear")
    parser.add_argument("--format", choices=sorted(RENDERERS), default="json",
                        help="formato de salida (por defecto json)")
    parser.add_argument("--out", metavar="ARCHIVO",
                        help="archivo de salida (si se omite, escribe a stdout)")
    parser.add_argument("--input-format", choices=("auto", "elf", "overlay", "raw"),
                        default="auto", help="forzar formato de entrada (defecto auto)")
    parser.add_argument("--base", type=_int_auto, default=0,
                        help="dirección virtual del offset 0 para entradas brutas")
    parser.add_argument("--min-chars", type=int, default=DEFAULT_MIN_CHARS,
                        help=f"longitud mínima en caracteres (defecto {DEFAULT_MIN_CHARS})")
    parser.add_argument("--cluster-gap", type=_int_auto,
                        default=DEFAULT_CLUSTER_GAP,
                        help=f"hueco máximo dentro de un clúster (defecto 0x{DEFAULT_CLUSTER_GAP:X})")
    parser.add_argument("--min-cluster", type=int, default=DEFAULT_MIN_CLUSTER,
                        help=f"tamaño mínimo de clúster fuerte (defecto {DEFAULT_MIN_CLUSTER})")
    parser.add_argument("--min-avg-chars", type=float,
                        default=DEFAULT_MIN_AVG_CHARS,
                        help=f"longitud media mínima para clúster fuerte (defecto {DEFAULT_MIN_AVG_CHARS})")
    parser.add_argument("--all", action="store_true",
                        help="exportar todas las candidatas, no solo clústeres fuertes")
    return parser


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        scans = [
            scan_file(
                path,
                fmt=args.input_format,
                base=args.base,
                min_chars=args.min_chars,
                cluster_gap=args.cluster_gap,
                min_cluster=args.min_cluster,
                min_avg_chars=args.min_avg_chars,
            )
            for path in args.inputs
        ]
        thresholds = {
            "min_chars": args.min_chars,
            "cluster_gap": args.cluster_gap,
            "min_cluster": args.min_cluster,
            "min_avg_chars": args.min_avg_chars,
        }
        report = build_report(
            scans, include_all=args.all, thresholds=thresholds)
        content = RENDERERS[args.format](report)
        if args.out:
            written = _write_atomic(Path(args.out), content)
            print(
                f"Exportados {report['totals']['items_exported']} item(s) de "
                f"{report['totals']['candidates']} candidata(s) en "
                f"{report['totals']['sources']} fuente(s) a {written} "
                f"({args.format})")
        else:
            sys.stdout.write(content)
    except (UiExtractError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
