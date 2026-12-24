#!/usr/bin/env python3
"""Detecta desbordes de texto en las traducciones al español.

Mide el ancho en píxeles de cada línea de ``spanish`` con las métricas de
avance de una fuente TrueType/OpenType (tablas ``cmap``, ``head``, ``hhea``,
``hmtx`` y ``maxp``) y lo compara con el ancho máximo del cuadro de diálogo.
No modifica la entrada, la fuente ni la ISO. Usa solo la biblioteca estándar.

Entrada (esquema 1 de ``translate_extract.py``):
    ``<workspace>/dialogues.jsonl`` (preferido) o ``dialogues.json``.

Medición (provisional hasta medir el cuadro real en Fase 2/3):
    - Cada línea se mide sumando los avances de glifo escalados por
      ``--font-size / unitsPerEm``; no se aplican kerning ni ligaduras.
    - ``\\n`` y el control ``①ｎ`` separan líneas; ``\\t`` equivale a 4
      espacios.
    - Las ranuras ``①Ｓ1..3`` suman ``--slot-width`` píxeles (por defecto 0,
      porque su ancho real en runtime aún no se conoce); los glifos ``②``/``③``
      se reportan como ``marker`` y tampoco suman ancho por ahora (en runtime
      son glifos T1 ordinarios; su ancho real se medirá en Fase 2/3).
    - Los caracteres sin glifo en ``cmap`` se miden con el avance de
      ``.notdef`` y se informan como ``missing_glyphs``.
    - Incidencias: ``line_overflow`` (ancho de línea > ``--max-width``),
      ``too_many_lines`` (líneas > ``--max-lines``, opcional),
      ``missing_glyphs`` e ``invalid_control`` (CR/NUL/controles C0 salvo
      LF/TAB, o surrogates).
    - Los registros con ``spanish`` vacío o solo espacios se omiten.

Salida por defecto:
    ``<workspace>/overflow_report.json``  informe JSON (ignorado por Git)
    ``--csv ARCHIVO``                     incidencias por registro en CSV

Códigos de salida:
    0  sin incidencias (informe escrito)
    1  hay incidencias (informe escrito)
    2  error fatal de entrada/salida, esquema, fuente o argumentos

Ejemplos:
    python tools/translate_check_overflow.py --workspace translation/workspace \\
        --font assets/fonts/noto_sans_jp_regular.ttf --max-width 580
    python tools/translate_check_overflow.py --workspace translation/workspace \\
        --font assets/fonts/noto_sans_jp_regular.ttf --max-width 580 \\
        --font-size 24 --max-lines 3 --csv out/overflow.csv
"""
from __future__ import annotations

import argparse
import bisect
import csv
import json
import math
import struct
import sys
import unicodedata
from collections import Counter
from pathlib import Path
from typing import Any

from parse_cg import split_text_controls
from translate_export import INPUT_NAMES, ExportError, load_records

SCHEMA_VERSION = 1
REPORT_NAME = "overflow_report.json"
DEFAULT_FONT_SIZE = 24.0
DEFAULT_MAX_WIDTH = 580.0
DEFAULT_SLOT_WIDTH = 0.0
TAB_SPACES = 4
_EPSILON = 1e-9
_SFNT_VERSIONS = (b"\x00\x01\x00\x00", b"OTTO", b"true", b"typ1")
_HEAD_MAGIC = 0x5F0F3CF5
CSV_COLUMNS = (
    "id",
    "source_file",
    "line_no",
    "role",
    "command",
    "max_line_width_px",
    "overflow_px",
    "line_count",
    "reasons",
    "missing_glyphs",
    "invalid_codepoints",
)


class OverflowCheckError(ValueError):
    """Entrada, fuente, parámetros o rutas inválidas para el chequeo."""


# ---------------------------------------------------------------------------
# Fuente TrueType/OpenType (solo métricas horizontales)
# ---------------------------------------------------------------------------
def _tag_name(tag: bytes) -> str:
    return tag.decode("latin-1", errors="replace")


def _u16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">H", data, offset)[0]


def _i16(data: bytes, offset: int) -> int:
    return struct.unpack_from(">h", data, offset)[0]


def _u32(data: bytes, offset: int) -> int:
    return struct.unpack_from(">I", data, offset)[0]


def _read_sfnt_tables(data: bytes) -> dict[bytes, bytes]:
    if len(data) < 12:
        raise OverflowCheckError(
            "fuente truncada: faltan los 12 bytes de cabecera SFNT")
    magic = data[:4]
    if magic == b"ttcf":
        raise OverflowCheckError(
            "las colecciones TTC (.ttc) no están soportadas; "
            "extrae un TTF/OTF individual")
    if magic not in _SFNT_VERSIONS:
        raise OverflowCheckError(
            f"cabecera SFNT no reconocida: {magic!r}")
    num_tables = _u16(data, 4)
    if num_tables == 0:
        raise OverflowCheckError("la fuente no contiene tablas")
    if 12 + 16 * num_tables > len(data):
        raise OverflowCheckError(
            "fuente truncada: directorio de tablas incompleto")
    tables: dict[bytes, bytes] = {}
    for index in range(num_tables):
        tag, _checksum, offset, length = struct.unpack_from(
            ">4sIII", data, 12 + 16 * index)
        if tag in tables:
            raise OverflowCheckError(
                f"tabla duplicada en la fuente: {_tag_name(tag)!r}")
        if offset > len(data) or length > len(data) - offset:
            raise OverflowCheckError(
                f"tabla {_tag_name(tag)!r} fuera de los límites de la fuente")
        tables[tag] = data[offset:offset + length]
    return tables


class TrueTypeMetrics:
    """Métricas de avance horizontal de una fuente TTF/OTF.

    Soporta ``cmap`` formatos 4 (BMP) y 12 (Unicode completo). No valida
    checksums ni interpreta contornos, kerning o variaciones.
    """

    def __init__(self, data: bytes | bytearray | memoryview) -> None:
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise OverflowCheckError(
                "los datos de la fuente deben ser bytes")
        raw = bytes(data)
        tables = _read_sfnt_tables(raw)
        for required in (b"head", b"hhea", b"maxp", b"hmtx", b"cmap"):
            if required not in tables:
                raise OverflowCheckError(
                    "falta la tabla requerida "
                    f"{_tag_name(required)!r} en la fuente")

        head = tables[b"head"]
        if len(head) < 54:
            raise OverflowCheckError("tabla 'head' truncada")
        if _u32(head, 12) != _HEAD_MAGIC:
            raise OverflowCheckError("tabla 'head' con magic inválido")
        units_per_em = _u16(head, 18)
        if not 16 <= units_per_em <= 16384:
            raise OverflowCheckError(
                f"unitsPerEm inválido en la fuente: {units_per_em}")
        self.units_per_em = units_per_em

        maxp = tables[b"maxp"]
        if len(maxp) < 6:
            raise OverflowCheckError("tabla 'maxp' truncada")
        num_glyphs = _u16(maxp, 4)
        if num_glyphs == 0:
            raise OverflowCheckError("la fuente no define glifos")
        self.num_glyphs = num_glyphs

        hhea = tables[b"hhea"]
        if len(hhea) < 36:
            raise OverflowCheckError("tabla 'hhea' truncada")
        num_hmetrics = _u16(hhea, 34)
        if num_hmetrics == 0 or num_hmetrics > num_glyphs:
            raise OverflowCheckError(
                f"numberOfHMetrics inválido en la fuente: {num_hmetrics}")
        self.num_hmetrics = num_hmetrics

        hmtx = tables[b"hmtx"]
        if len(hmtx) < 4 * num_hmetrics:
            raise OverflowCheckError("tabla 'hmtx' truncada")
        self._advances = tuple(
            _u16(hmtx, 4 * index) for index in range(num_hmetrics))

        cmap = tables[b"cmap"]
        self._init_cmap(cmap)
        self._gid_cache: dict[int, int | None] = {}

    # -- cmap ---------------------------------------------------------------
    def _init_cmap(self, cmap: bytes) -> None:
        if len(cmap) < 4:
            raise OverflowCheckError("tabla 'cmap' truncada")
        version, num_subtables = struct.unpack_from(">HH", cmap, 0)
        if version != 0:
            raise OverflowCheckError(
                f"versión de tabla 'cmap' no soportada: {version}")
        if num_subtables == 0:
            raise OverflowCheckError("tabla 'cmap' sin subtablas")
        if 4 + 8 * num_subtables > len(cmap):
            raise OverflowCheckError(
                "tabla 'cmap' truncada en el directorio de subtablas")
        candidates: list[tuple[int, int, int]] = []
        for index in range(num_subtables):
            platform, encoding, offset = struct.unpack_from(
                ">HHI", cmap, 4 + 8 * index)
            if offset + 4 > len(cmap):
                raise OverflowCheckError(
                    "subtabla 'cmap' fuera de los límites de la tabla")
            fmt = _u16(cmap, offset)
            if fmt == 12:
                if platform == 3 and encoding == 10:
                    rank = 0
                elif platform == 0:
                    rank = 1
                else:
                    rank = 4
                candidates.append((rank, offset, fmt))
            elif fmt == 4:
                if platform == 3 and encoding == 1:
                    rank = 2
                elif platform == 0:
                    rank = 3
                else:
                    rank = 5
                candidates.append((rank, offset, fmt))
        if not candidates:
            raise OverflowCheckError(
                "tabla 'cmap' sin subtabla Unicode soportada "
                "(se requieren formatos 4 o 12)")
        candidates.sort()
        _rank, offset, fmt = candidates[0]
        self._cmap_data = cmap
        self.cmap_format = fmt
        if fmt == 4:
            self._init_cmap4(cmap, offset)
            self._cmap_starts: tuple[int, ...] = ()
            self._cmap_groups: tuple[tuple[int, int, int], ...] = ()
        else:
            self._init_cmap12(cmap, offset)
            self._fmt4_seg_count = 0

    def _init_cmap4(self, cmap: bytes, offset: int) -> None:
        if offset + 14 > len(cmap):
            raise OverflowCheckError("subtabla 'cmap' formato 4 truncada")
        length = _u16(cmap, offset + 2)
        if length < 16 or offset + length > len(cmap):
            raise OverflowCheckError(
                "longitud inválida en subtabla 'cmap' formato 4")
        seg_count_x2 = _u16(cmap, offset + 6)
        if seg_count_x2 == 0 or seg_count_x2 % 2:
            raise OverflowCheckError(
                "segCountX2 inválido en subtabla 'cmap' formato 4")
        seg_count = seg_count_x2 // 2
        if length < 16 + 8 * seg_count:
            raise OverflowCheckError(
                "subtabla 'cmap' formato 4 truncada")
        end_pos = offset + 14
        start_pos = end_pos + 2 * seg_count + 2
        delta_pos = start_pos + 2 * seg_count
        range_pos = delta_pos + 2 * seg_count
        previous = -1
        for index in range(seg_count):
            end = _u16(cmap, end_pos + 2 * index)
            if end < previous:
                raise OverflowCheckError(
                    "endCode desordenado en subtabla 'cmap' formato 4")
            previous = end
        self._fmt4_end_pos = end_pos
        self._fmt4_start_pos = start_pos
        self._fmt4_delta_pos = delta_pos
        self._fmt4_range_pos = range_pos
        self._fmt4_seg_count = seg_count
        self._fmt4_limit = offset + length

    def _init_cmap12(self, cmap: bytes, offset: int) -> None:
        if offset + 16 > len(cmap):
            raise OverflowCheckError("subtabla 'cmap' formato 12 truncada")
        length = _u32(cmap, offset + 4)
        num_groups = _u32(cmap, offset + 12)
        if length < 16 or offset + length > len(cmap):
            raise OverflowCheckError(
                "longitud inválida en subtabla 'cmap' formato 12")
        if length < 16 + 12 * num_groups:
            raise OverflowCheckError(
                "subtabla 'cmap' formato 12 truncada")
        groups: list[tuple[int, int, int]] = []
        previous_end = -1
        for index in range(num_groups):
            start, end, start_gid = struct.unpack_from(
                ">III", cmap, offset + 16 + 12 * index)
            if start > end or end > 0x10FFFF:
                raise OverflowCheckError(
                    "rango inválido en grupos de subtabla 'cmap' formato 12")
            if start <= previous_end:
                raise OverflowCheckError(
                    "grupos desordenados en subtabla 'cmap' formato 12")
            previous_end = end
            groups.append((start, end, start_gid))
        self._cmap_groups = tuple(groups)
        self._cmap_starts = tuple(group[0] for group in groups)

    def _lookup_glyph(self, codepoint: int) -> int | None:
        if self.cmap_format == 4:
            if codepoint > 0xFFFF:
                return None
            cmap = self._cmap_data
            lo, hi = 0, self._fmt4_seg_count - 1
            while lo < hi:
                mid = (lo + hi) // 2
                end = _u16(cmap, self._fmt4_end_pos + 2 * mid)
                if codepoint <= end:
                    hi = mid
                else:
                    lo = mid + 1
            index = lo
            end = _u16(cmap, self._fmt4_end_pos + 2 * index)
            if codepoint > end:
                return None
            start = _u16(cmap, self._fmt4_start_pos + 2 * index)
            if codepoint < start:
                return None
            delta = _i16(cmap, self._fmt4_delta_pos + 2 * index)
            range_offset = _u16(cmap, self._fmt4_range_pos + 2 * index)
            if range_offset == 0:
                glyph = (codepoint + delta) & 0xFFFF
            else:
                address = (
                    self._fmt4_range_pos + 2 * index + range_offset
                    + 2 * (codepoint - start))
                if address + 2 > self._fmt4_limit:
                    raise OverflowCheckError(
                        "subtabla 'cmap' formato 4: índice de glifo "
                        "fuera de la subtabla")
                glyph = _u16(cmap, address)
                if glyph != 0:
                    glyph = (glyph + delta) & 0xFFFF
            return glyph or None

        index = bisect.bisect_right(self._cmap_starts, codepoint) - 1
        if index < 0:
            return None
        start, end, start_gid = self._cmap_groups[index]
        if codepoint > end:
            return None
        glyph = start_gid + (codepoint - start)
        return glyph or None

    def glyph_id(self, codepoint: int) -> int | None:
        """ID de glifo (0-based) para un codepoint, o ``None`` si falta."""
        if codepoint in self._gid_cache:
            return self._gid_cache[codepoint]
        glyph = self._lookup_glyph(codepoint)
        if glyph is None or glyph >= self.num_glyphs:
            glyph = None
        self._gid_cache[codepoint] = glyph
        return glyph

    # -- métricas -----------------------------------------------------------
    def advance_units(self, glyph: int) -> int:
        index = glyph if glyph < len(self._advances) else len(self._advances) - 1
        return self._advances[index]

    def advance_pixels(self, char: str, font_size: float) -> float | None:
        """Ancho de ``char`` en píxeles, o ``None`` si no tiene glifo."""
        glyph = self.glyph_id(ord(char))
        if glyph is None:
            return None
        return self.advance_units(glyph) * font_size / self.units_per_em

    def notdef_pixels(self, font_size: float) -> float:
        return self.advance_units(0) * font_size / self.units_per_em

    @classmethod
    def from_file(cls, path: Path | str) -> "TrueTypeMetrics":
        font_path = Path(path)
        try:
            data = font_path.read_bytes()
        except OSError as exc:
            raise OverflowCheckError(
                f"no se pudo leer la fuente {font_path}: {exc}") from exc
        return cls(data)


load_font = TrueTypeMetrics.from_file


# ---------------------------------------------------------------------------
# Medición y validación
# ---------------------------------------------------------------------------
def _validate_limits(
    font_size: float | int,
    max_width: float | int,
    max_lines: int | None,
    slot_width: float | int,
) -> tuple[float, float, int | None, float]:
    def _number(name: str, value: Any, *, allow_zero: bool) -> float:
        if (isinstance(value, bool)
                or not isinstance(value, (int, float))
                or not math.isfinite(value)):
            raise OverflowCheckError(
                f"{name} inválido {value!r} (debe ser un número finito)")
        number = float(value)
        if allow_zero:
            if number < 0:
                raise OverflowCheckError(
                    f"{name} inválido {value!r} (debe ser >= 0)")
        elif number <= 0:
            raise OverflowCheckError(
                f"{name} inválido {value!r} (debe ser > 0)")
        return number

    size = _number("font_size", font_size, allow_zero=False)
    width = _number("max_width", max_width, allow_zero=False)
    slot = _number("slot_width", slot_width, allow_zero=True)
    if max_lines is not None:
        if (isinstance(max_lines, bool)
                or not isinstance(max_lines, int)
                or max_lines < 1):
            raise OverflowCheckError(
                f"max_lines inválido {max_lines!r} "
                "(debe ser un entero >= 1)")
    return size, width, max_lines, slot


def _is_invalid_control(char: str) -> bool:
    codepoint = ord(char)
    if 0xD800 <= codepoint <= 0xDFFF:
        return True
    return unicodedata.category(char) == "Cc"


def _safe_text(text: str) -> str:
    """Sustituye surrogates por U+FFFD para serializar el informe en UTF-8."""
    return "".join(
        "\ufffd" if 0xD800 <= ord(char) <= 0xDFFF else char
        for char in text
    )


def _new_line() -> dict[str, Any]:
    return {
        "parts": [],
        "width": 0.0,
        "slots": 0,
        "markers": 0,
        "missing": set(),
        "invalid": set(),
    }


def _char_width(
    metrics: TrueTypeMetrics,
    char: str,
    font_size: float,
    line: dict[str, Any],
) -> float:
    advance = metrics.advance_pixels(char, font_size)
    if advance is not None:
        return advance
    line["missing"].add(char)
    return metrics.notdef_pixels(font_size)


def _analyze_record(
    record: dict[str, Any],
    metrics: TrueTypeMetrics,
    *,
    font_size: float,
    max_width: float,
    max_lines: int | None,
    slot_width: float,
) -> tuple[dict[str, Any] | None, float, int]:
    spanish = record["spanish"]
    lines = [_new_line()]

    for segment in split_text_controls(spanish):
        if segment.kind == "line_break":
            lines.append(_new_line())
        elif segment.kind == "slot":
            line = lines[-1]
            line["parts"].append(segment.text)
            line["slots"] += 1
            line["width"] += slot_width
        elif segment.kind == "marker":
            line = lines[-1]
            line["parts"].append(segment.text)
            line["markers"] += 1
        else:
            for char in segment.text:
                if char == "\n":
                    lines.append(_new_line())
                    continue
                line = lines[-1]
                line["parts"].append(char)
                if char == "\t":
                    line["width"] += (
                        _char_width(metrics, " ", font_size, line) * TAB_SPACES)
                    continue
                if _is_invalid_control(char):
                    line["invalid"].add(f"U+{ord(char):04X}")
                    continue
                line["width"] += _char_width(
                    metrics, char, font_size, line)

    line_reports: list[dict[str, Any]] = []
    missing_all: set[str] = set()
    invalid_all: set[str] = set()
    any_overflow = False
    overflow_lines = 0
    max_seen = 0.0
    max_overflow = 0.0
    total_slots = 0
    total_markers = 0

    for line_index, line in enumerate(lines, 1):
        width = line["width"]
        overflowing = width > max_width + _EPSILON
        overflow_px = (
            round(max(0.0, width - max_width), 2) if overflowing else 0.0)
        line_reports.append({
            "line_index": line_index,
            "text": _safe_text("".join(line["parts"])),
            "width_px": round(width, 2),
            "overflow": overflowing,
            "overflow_px": overflow_px,
            "slots": line["slots"],
            "markers": line["markers"],
            "missing_glyphs": sorted(line["missing"]),
            "invalid_codepoints": sorted(line["invalid"]),
        })
        if overflowing:
            any_overflow = True
            overflow_lines += 1
            max_overflow = max(max_overflow, overflow_px)
        max_seen = max(max_seen, width)
        missing_all.update(line["missing"])
        invalid_all.update(line["invalid"])
        total_slots += line["slots"]
        total_markers += line["markers"]

    reasons: list[str] = []
    if any_overflow:
        reasons.append("line_overflow")
    if max_lines is not None and len(lines) > max_lines:
        reasons.append("too_many_lines")
    if missing_all:
        reasons.append("missing_glyphs")
    if invalid_all:
        reasons.append("invalid_control")
    reasons.sort()

    if not reasons:
        return None, max_seen, overflow_lines

    issue = {
        "id": _safe_text(record["id"]),
        "source_file": _safe_text(record["source_file"]),
        "line_no": record["line_no"],
        "role": _safe_text(record["role"]),
        "command": _safe_text(record["command"]),
        "speaker_ref": (
            _safe_text(record["speaker_ref"])
            if record["speaker_ref"] is not None else None),
        "spanish": _safe_text(spanish),
        "line_count": len(lines),
        "max_line_width_px": round(max_seen, 2),
        "overflow_px": round(max_overflow, 2),
        "slots": total_slots,
        "markers": total_markers,
        "missing_glyphs": sorted(missing_all),
        "invalid_codepoints": sorted(invalid_all),
        "reasons": reasons,
        "lines": line_reports,
    }
    return issue, max_seen, overflow_lines


def build_report(
    records: list[dict[str, Any]],
    metrics: TrueTypeMetrics,
    *,
    source: str = "<memoria>",
    font_path: str = "<memoria>",
    font_size: float = DEFAULT_FONT_SIZE,
    max_width: float = DEFAULT_MAX_WIDTH,
    max_lines: int | None = None,
    slot_width: float = DEFAULT_SLOT_WIDTH,
) -> dict[str, Any]:
    """Calcula el informe de desbordes sin escribir archivos."""
    size, width, lines_limit, slot = _validate_limits(
        font_size, max_width, max_lines, slot_width)
    if not isinstance(metrics, TrueTypeMetrics):
        raise OverflowCheckError(
            "metrics debe ser una instancia de TrueTypeMetrics")
    if not records:
        raise OverflowCheckError("el workspace no contiene registros")

    loaded = len(records)
    checked = 0
    issues: list[dict[str, Any]] = []
    reason_counts: Counter[str] = Counter()
    overflow_lines = 0
    max_observed = 0.0

    for record in records:
        if not record["spanish"].strip():
            continue
        checked += 1
        issue, record_max, record_overflow_lines = _analyze_record(
            record,
            metrics,
            font_size=size,
            max_width=width,
            max_lines=lines_limit,
            slot_width=slot,
        )
        max_observed = max(max_observed, record_max)
        overflow_lines += record_overflow_lines
        if issue is not None:
            issues.append(issue)
            reason_counts.update(issue["reasons"])

    with_issues = len(issues)
    return {
        "schema_version": SCHEMA_VERSION,
        "generator": "tools/translate_check_overflow.py",
        "input": source,
        "font": {
            "path": str(font_path),
            "size_px": size,
            "units_per_em": metrics.units_per_em,
            "glyphs": metrics.num_glyphs,
            "cmap_format": metrics.cmap_format,
        },
        "limits": {
            "max_width_px": width,
            "max_lines": lines_limit,
            "slot_width_px": slot,
            "tab_spaces": TAB_SPACES,
        },
        "summary": {
            "records_loaded": loaded,
            "records_checked": checked,
            "records_skipped": loaded - checked,
            "records_with_issues": with_issues,
            "reason_counts": dict(sorted(reason_counts.items())),
            "overflow_lines": overflow_lines,
            "max_width_px_observed": round(max_observed, 2),
            "percent_with_issues": (
                round(with_issues * 100.0 / checked, 2) if checked else 0.0),
        },
        "issues": issues,
        "ok": with_issues == 0,
    }


# ---------------------------------------------------------------------------
# E/S y CLI
# ---------------------------------------------------------------------------
def _same_path(first: Path, second: Path) -> bool:
    try:
        return first.resolve() == second.resolve()
    except OSError:
        return False


def _resolve_input(workspace: Path, input_path: Path | None) -> Path:
    if input_path is not None:
        return input_path
    for name in INPUT_NAMES:
        candidate = workspace / name
        if candidate.is_file():
            return candidate
    raise OverflowCheckError(
        f"no se encontró {' ni '.join(INPUT_NAMES)} en {workspace}; "
        "ejecuta antes tools/translate_extract.py o indica --input")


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


def _write_issue_csv(report: dict[str, Any], path: Path) -> Path:
    path = Path(path)
    tmp = path.with_name(path.name + ".part")
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tmp.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.writer(handle, lineterminator="\n")
            writer.writerow(CSV_COLUMNS)
            for issue in report["issues"]:
                writer.writerow([
                    issue["id"],
                    issue["source_file"],
                    issue["line_no"],
                    issue["role"],
                    issue["command"],
                    f"{issue['max_line_width_px']:.2f}",
                    f"{issue['overflow_px']:.2f}",
                    issue["line_count"],
                    " ".join(issue["reasons"]),
                    " ".join(issue["missing_glyphs"]),
                    " ".join(issue["invalid_codepoints"]),
                ])
        tmp.replace(path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def check(
    workspace: Path | str = "translation/workspace",
    *,
    font_path: Path | str,
    input_path: Path | str | None = None,
    out_path: Path | str | None = None,
    csv_path: Path | str | None = None,
    font_size: float = DEFAULT_FONT_SIZE,
    max_width: float = DEFAULT_MAX_WIDTH,
    max_lines: int | None = None,
    slot_width: float = DEFAULT_SLOT_WIDTH,
) -> dict[str, Any]:
    """Mide el workspace, escribe el informe (y CSV opcional) y lo devuelve."""
    size, width, lines_limit, slot = _validate_limits(
        font_size, max_width, max_lines, slot_width)
    workspace_path = Path(workspace)
    source = _resolve_input(
        workspace_path,
        Path(input_path) if input_path is not None else None)
    font_file = Path(font_path)
    report_file = (
        Path(out_path) if out_path is not None
        else workspace_path / REPORT_NAME)
    csv_file = Path(csv_path) if csv_path is not None else None

    paths: list[tuple[str, Path]] = [
        ("entrada", source),
        ("fuente", font_file),
        ("informe", report_file),
    ]
    if csv_file is not None:
        paths.append(("CSV", csv_file))
    for index, (first_name, first) in enumerate(paths):
        for second_name, second in paths[index + 1:]:
            if _same_path(first, second):
                raise OverflowCheckError(
                    "la ruta de "
                    f"{first_name} no puede coincidir con la de "
                    f"{second_name}: {first}")

    try:
        records = load_records(source)
    except ExportError as exc:
        raise OverflowCheckError(str(exc)) from exc
    metrics = load_font(font_file)
    report = build_report(
        records,
        metrics,
        source=str(source),
        font_path=str(font_file),
        font_size=size,
        max_width=width,
        max_lines=lines_limit,
        slot_width=slot,
    )
    report["report"] = str(report_file)
    report["csv"] = None
    if csv_file is not None:
        report["csv"] = str(_write_issue_csv(report, csv_file))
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
        help="CSV opcional con una fila por registro con incidencias")
    ap.add_argument(
        "--font", required=True, metavar="TTF",
        help="fuente TrueType/OpenType para medir avances (obligatoria)")
    ap.add_argument(
        "--font-size", type=float, default=DEFAULT_FONT_SIZE, metavar="PX",
        help=f"tamaño de fuente en píxeles (por defecto {DEFAULT_FONT_SIZE:g})")
    ap.add_argument(
        "--max-width", type=float, default=DEFAULT_MAX_WIDTH, metavar="PX",
        help=(
            "ancho máximo del cuadro de diálogo en píxeles "
            f"(por defecto {DEFAULT_MAX_WIDTH:g})"))
    ap.add_argument(
        "--max-lines", type=int, default=None, metavar="N",
        help="número máximo opcional de líneas por registro")
    ap.add_argument(
        "--slot-width", type=float, default=DEFAULT_SLOT_WIDTH, metavar="PX",
        help=(
            "ancho estimado de cada ranura ①Ｓn en píxeles "
            f"(por defecto {DEFAULT_SLOT_WIDTH:g})"))
    return ap


def main(argv: list[str] | None = None) -> int:
    _ensure_utf8_stdout()
    args = build_parser().parse_args(argv)
    try:
        report = check(
            args.workspace,
            font_path=args.font,
            input_path=args.input,
            out_path=args.out,
            csv_path=args.csv,
            font_size=args.font_size,
            max_width=args.max_width,
            max_lines=args.max_lines,
            slot_width=args.slot_width,
        )
    except (OverflowCheckError, OSError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2

    summary = report["summary"]
    print(
        f"Overflow: {summary['records_checked']} de "
        f"{summary['records_loaded']} registro(s) medidos "
        f"({summary['records_skipped']} sin traducir); "
        f"{summary['records_with_issues']} con incidencia(s).")
    print(
        f"Ancho máximo observado: {summary['max_width_px_observed']:.2f} px "
        f"(límite {report['limits']['max_width_px']:g} px).")
    if summary["reason_counts"]:
        reasons = ", ".join(
            f"{name}={count}"
            for name, count in summary["reason_counts"].items())
        print(f"Motivos: {reasons}")
    print(f"Informe: {report['report']}")
    if report["csv"] is not None:
        print(f"CSV: {report['csv']}")
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
