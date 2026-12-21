"""Tests unitarios de tools/extract_ui_strings.py con ELF/overlays sintéticos."""
from __future__ import annotations

import csv
import json
import struct
from pathlib import Path

import pytest

from builders import build_elf32, build_mwo3
from extract_ui_strings import (
    DEFAULT_CLUSTER_GAP,
    LoadRange,
    UiExtractError,
    build_report,
    cluster_candidates,
    decode_candidate,
    detect_format,
    main,
    parse_elf_load_ranges,
    parse_overlay_load_range,
    scan_bytes,
    scan_file,
    scan_references,
    ui_control_codes,
)

TEXT_A = ["あおい", "ひなた", "そら"]
TEXT_B = [
    "こんにちは①ｎ世界②",
    "設定を①ｚ保存しました",
    "枠①Ｓ１と④です",
]
TEXT_C = ["だめ", "よくない"]


def _put_strings(buf: bytearray, offsets: list[int], texts: list[str],
                 address_base: int) -> list[int]:
    addresses: list[int] = []
    for offset, text in zip(offsets, texts):
        raw = text.encode("cp932")
        buf[offset:offset + len(raw)] = raw
        addresses.append(address_base + offset)
    return addresses


def _elf_payload() -> tuple[bytes, dict[str, int]]:
    """Payload con dos clústeres fuertes, uno débil y ruido."""
    payload = bytearray(0xC00)
    # Clúster A (rel 0x100): 3 nombres referenciados desde una tabla en 0x200.
    offs_a = [0x100, 0x110, 0x120]
    addrs_a = _put_strings(payload, offs_a, TEXT_A, 0x100000)
    table_rel = 0x200
    for index, addr in enumerate(addrs_a):
        struct.pack_into("<I", payload, table_rel + index * 4, addr)
    # Clúster B (rel 0x400): 3 textos largos sin referencias (media >= 4).
    offs_b = [0x400, 0x430, 0x460]
    _put_strings(payload, offs_b, TEXT_B, 0x100000)
    # Clúster C (rel 0x800): 2 textos cortos sin referencias (débil).
    offs_c = [0x800, 0x820]
    _put_strings(payload, offs_c, TEXT_C, 0x100000)
    # Ruido: ASCII, un carácter suelto y bytes no CP932.
    raw_ascii = b"ascii-only\x00"
    payload[0x900:0x900 + len(raw_ascii)] = raw_ascii
    single = "・".encode("cp932")
    payload[0x920:0x920 + len(single)] = single
    payload[0x940:0x944] = b"\xff\xff\xff\x00"
    return bytes(payload), {
        "first_a": addrs_a[0],
        "table_va": 0x100000 + table_rel,
    }


def _build_elf() -> tuple[bytes, dict[str, int]]:
    payload, meta = _elf_payload()
    load_off, load_va = 0x180, 0x100000
    raw = build_elf32(
        [{
            "offset": load_off,
            "vaddr": load_va,
            "filesz": len(payload),
            "memsz": len(payload),
            "flags": 7,
        }],
        payload_at={load_off: payload},
    )
    meta.update({"load_off": load_off, "load_va": load_va,
                 "payload_len": len(payload)})
    return raw, meta


def _build_overlay() -> tuple[bytes, dict[str, int]]:
    load = 0x00B7F800
    text_size, data_size = 0x100, 0x400
    raw = bytearray(build_mwo3(
        load=load, text_size=text_size, data_size=data_size,
        name="TESTR"))
    # Las cadenas van en la zona de datos (tras la cabecera y .text).
    data_off = 0x40 + text_size
    offsets = [0x20, 0x50, 0x80]
    texts = ["おはよう①ｎございます", "またね②", "げんきですか"]
    file_offsets = [data_off + offset for offset in offsets]
    addrs = _put_strings(raw, file_offsets, texts, load)
    table_off = data_off + 0x100
    struct.pack_into("<I", raw, table_off, addrs[0])
    return bytes(raw), {
        "load": load,
        "first_va": addrs[0],
        "first_file_offset": data_off + offsets[0],
        "table_va": load + table_off,
        "span": 0x40 + text_size + data_size,
    }


# ---------------------------------------------------------------------------
# Decodificación, controles y rangos
# ---------------------------------------------------------------------------
def test_decode_candidate_filters():
    assert decode_candidate("こんにちは".encode("cp932")) == "こんにちは"
    assert decode_candidate("「引用」と、①ｎ次②".encode("cp932")) == (
        "「引用」と、①ｎ次②")
    assert decode_candidate(b"plain ascii") is None
    assert decode_candidate("あ".encode("cp932"), min_chars=2) is None
    assert decode_candidate("設定".encode("cp932")) is None  # kanji corto: ruido
    assert decode_candidate(b"\x81") is None  # CP932 truncado
    assert decode_candidate(b"\xff\xff") is None
    assert decode_candidate(b"\x01\x82\xa0") is None  # control no permitido


def test_ui_control_codes():
    assert ui_control_codes("あ①ｎい②③④う①Ｓ１え①ｚお") == [
        "①ｎ", "②", "③", "④", "①Ｓ１", "①ｚ"]
    # Un ① sin secuencia conocida no es control.
    assert ui_control_codes("①正解と①") == []
    assert ui_control_codes("①②①") == ["②"]
    assert ui_control_codes("") == []


def test_detect_format_and_parse_ranges():
    elf, meta = _build_elf()
    overlay, ov_meta = _build_overlay()
    assert detect_format(elf) == "elf"
    assert detect_format(overlay) == "overlay"
    assert detect_format(b"cualquier cosa") == "raw"

    ranges = parse_elf_load_ranges(elf)
    assert ranges == [LoadRange(0x180, 0x100000, meta["payload_len"])]
    assert parse_overlay_load_range(overlay) == LoadRange(
        0, ov_meta["load"], ov_meta["span"])

    with pytest.raises(UiExtractError, match="no es un ELF"):
        parse_elf_load_ranges(b"nope")
    with pytest.raises(UiExtractError, match="ELF32"):
        parse_elf_load_ranges(b"\x7fELF\x02\x01" + b"\x00" * 60)
    with pytest.raises(UiExtractError, match="little-endian"):
        parse_elf_load_ranges(b"\x7fELF\x01\x02" + b"\x00" * 60)
    with pytest.raises(UiExtractError, match="sin program headers"):
        parse_elf_load_ranges(build_elf32([], total_size=0x80))
    bad_ph = bytearray(elf)
    struct.pack_into("<I", bad_ph, 52 + 4, 0x100000)  # p_offset enorme
    with pytest.raises(UiExtractError, match="fuera"):
        parse_elf_load_ranges(bytes(bad_ph))
    with pytest.raises(UiExtractError, match="no es un overlay"):
        parse_overlay_load_range(b"NOPE" + b"\x00" * 0x40)
    with pytest.raises(UiExtractError, match="truncado"):
        parse_overlay_load_range(overlay[:-10])


def test_elf_without_data_loads_is_rejected():
    empty_load = build_elf32(
        [{"offset": 0x100, "vaddr": 0x1000, "filesz": 0, "memsz": 0x10}],
        total_size=0x200)
    with pytest.raises(UiExtractError, match="sin segmentos PT_LOAD"):
        parse_elf_load_ranges(empty_load)


# ---------------------------------------------------------------------------
# Escaneo, punteros y clústeres
# ---------------------------------------------------------------------------
def test_scan_elf_candidates_references_and_clusters():
    elf, meta = _build_elf()
    scan = scan_bytes(elf, source="synthetic.elf")
    assert scan.format == "elf"
    assert scan.source == "synthetic.elf"
    assert scan.file_size == len(elf)

    texts = [item.text for item in scan.candidates]
    for text in TEXT_A + TEXT_B + TEXT_C:
        assert text in texts
    assert "ascii-only" not in texts
    assert "・" not in texts

    by_text = {item.text: item for item in scan.candidates}
    for index, text in enumerate(TEXT_A):
        item = by_text[text]
        assert item.format == "elf"
        assert item.file_offset == (
            meta["load_off"] + item.address - meta["load_va"])
        assert item.reference_count == 1
        assert item.references == [meta["table_va"] + index * 4]
        assert item.strong is True
        assert item.cluster_size == 3
    assert by_text[TEXT_A[0]].cluster_avg_chars == pytest.approx(2.67)
    assert by_text["こんにちは①ｎ世界②"].control_codes == ["①ｎ", "②"]
    assert by_text["設定を①ｚ保存しました"].control_codes == ["①ｚ"]
    assert by_text["枠①Ｓ１と④です"].control_codes == ["①Ｓ１", "④"]
    for text in TEXT_B:
        assert by_text[text].reference_count == 0
        assert by_text[text].strong is True
        assert by_text[text].cluster_id == 2
    for text in TEXT_C:
        assert by_text[text].reference_count == 0
        assert by_text[text].strong is False
        assert by_text[text].cluster_id == 3

    # Consistencia de direcciones: address = vaddr + (file_offset - 0x180).
    for item in scan.candidates:
        assert item.address == meta["load_va"] + item.file_offset - meta["load_off"]
        assert item.byte_length == len(item.text.encode("cp932"))
        assert item.char_length == len(item.text)

    report = build_report([scan])
    assert report["selector"] == "strong"
    assert report["totals"]["sources"] == 1
    assert len(report["items"]) == 6
    assert {item["text"] for item in report["items"]} == set(TEXT_A + TEXT_B)
    assert report["sources"][0]["clusters"] == 3
    assert report["sources"][0]["strong_clusters"] == 2
    assert report["sources"][0]["referenced"] == 3
    assert report["sources"][0]["items_exported"] == 6
    assert report["totals"]["referenced_candidates"] == 3
    assert report["totals"]["referenced_items"] == 3

    all_report = build_report([scan], include_all=True)
    assert all_report["selector"] == "all"
    assert len(all_report["items"]) == 8
    assert {item["text"] for item in all_report["items"]} == set(
        TEXT_A + TEXT_B + TEXT_C)


def test_scan_initializes_strong_and_reference_fields():
    raw = bytearray(0x80)
    texts = ["こんにちは", "さようなら", "おやすみなさい"]
    addresses = []
    for offset, text in zip((0x10, 0x20, 0x30), texts):
        encoded = text.encode("cp932")
        raw[offset:offset + len(encoded)] = encoded
        addresses.append(0x200000 + offset)
    struct.pack_into("<I", raw, 0x50, addresses[1])

    scan = scan_bytes(bytes(raw), source="raw.bin", fmt="raw", base=0x200000)
    assert scan.format == "raw"
    assert scan.load_ranges == [LoadRange(0, 0x200000, len(raw))]
    assert len(scan.candidates) == 3
    by_text = {item.text: item for item in scan.candidates}
    assert by_text["さようなら"].references == [0x200050]
    assert by_text["さようなら"].reference_count == 1
    assert by_text["こんにちは"].reference_count == 0
    # Sin referencias pero media >= 4: clúster fuerte.
    assert all(item.strong for item in scan.candidates)

    weak = scan_bytes(bytes(raw), source="raw.bin", fmt="raw", base=0x200000,
                      min_avg_chars=20.0, min_cluster=4)
    assert not any(item.strong for item in weak.candidates)
    assert build_report([weak])["items"] == []


def test_cluster_gap_and_thresholds():
    raw = bytearray(0x400)
    offsets = [0x10, 0x30, 0x150]  # el tercero supera el hueco de 0x100
    texts = ["こんにちは", "さようなら", "ありがとう"]
    for offset, text in zip(offsets, texts):
        encoded = text.encode("cp932")
        raw[offset:offset + len(encoded)] = encoded

    scan = scan_bytes(bytes(raw), source="raw", fmt="raw")
    assert {item.cluster_size for item in scan.candidates} == {2, 1}
    assert not any(item.strong for item in scan.candidates)

    merged = scan_bytes(bytes(raw), source="raw", fmt="raw",
                        cluster_gap=DEFAULT_CLUSTER_GAP * 3)
    assert {item.cluster_size for item in merged.candidates} == {3}
    assert all(item.cluster_id == 1 and item.strong for item in merged.candidates)

    grouped = cluster_candidates(merged.candidates, gap=0, min_cluster=1,
                                 min_avg_chars=1.0)
    assert [item.cluster_size for item in grouped] == [1, 1, 1]
    assert all(item.strong for item in grouped)


def test_scan_references_empty_targets():
    assert scan_references(b"\x00" * 16, [LoadRange(0, 0, 16)], set()) == {}
    assert scan_references(b"\x01\x00", [LoadRange(0, 0, 2)], {0x100}) == {}


def test_scan_overlay():
    overlay, meta = _build_overlay()
    scan = scan_bytes(overlay, source="TESTR.BIN")
    assert scan.format == "overlay"
    assert scan.load_ranges == [LoadRange(0, meta["load"], meta["span"])]
    assert len(scan.candidates) == 3
    for item in scan.candidates:
        assert item.format == "overlay"
        assert item.address == meta["load"] + item.file_offset
        assert item.strong is True
    first = next(item for item in scan.candidates if item.text == "おはよう①ｎございます")
    assert first.address == meta["first_va"]
    assert first.file_offset == meta["first_file_offset"]
    assert first.control_codes == ["①ｎ"]
    assert first.references == [meta["table_va"]]
    assert first.reference_count == 1
    other = next(item for item in scan.candidates if item.text == "またね②")
    assert other.control_codes == ["②"]
    assert other.references == []


def test_scan_invalid_options_and_files(tmp_path: Path):
    with pytest.raises(UiExtractError, match="min_chars"):
        scan_bytes(b"abc", fmt="raw", min_chars=0)
    with pytest.raises(UiExtractError, match="cluster_gap"):
        scan_bytes(b"abc", fmt="raw", cluster_gap=-1)
    with pytest.raises(UiExtractError, match="min_cluster"):
        scan_bytes(b"abc", fmt="raw", min_cluster=0)
    with pytest.raises(UiExtractError, match="formato desconocido"):
        scan_bytes(b"abc", fmt="pe")
    with pytest.raises(UiExtractError, match="no se pudo leer"):
        scan_file(tmp_path / "no_existe.bin")


# ---------------------------------------------------------------------------
# CLI y formatos de salida
# ---------------------------------------------------------------------------
def test_cli_json_out_atomic_and_forced_format(tmp_path: Path, capsys):
    elf, _ = _build_elf()
    elf_path = tmp_path / "test.elf"
    elf_path.write_bytes(elf)
    out = tmp_path / "nested" / "ui.json"

    assert main([str(elf_path), "--out", str(out)]) == 0
    stdout = capsys.readouterr().out
    assert "Exportados 6 item(s) de 8 candidata(s) en 1 fuente(s)" in stdout
    assert "ui.json (json)" in stdout

    raw = out.read_bytes()
    assert not raw.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw
    assert raw.endswith(b"\n")
    report = json.loads(raw.decode("utf-8"))
    assert report["schema_version"] == 1
    assert report["encoding"] == "cp932"
    assert report["thresholds"]["cluster_gap"] == DEFAULT_CLUSTER_GAP
    assert len(report["items"]) == 6
    assert report["sources"][0]["format"] == "elf"
    assert not (out.parent / "ui.json.part").exists()

    # --all y --min-avg-chars cambian la selección; --input-format fuerza raw.
    assert main([str(elf_path), "--all", "--out", str(out)]) == 0
    capsys.readouterr()
    assert len(json.loads(out.read_text(encoding="utf-8"))["items"]) == 8

    assert main([str(elf_path), "--min-avg-chars", "20",
                 "--out", str(out)]) == 0
    capsys.readouterr()
    report = json.loads(out.read_text(encoding="utf-8"))
    assert {item["text"] for item in report["items"]} == set(TEXT_A)

    plain = tmp_path / "plain.bin"
    plain.write_bytes(b"hello world\x00")
    raw_out = tmp_path / "raw.json"
    assert main([str(plain), "--input-format", "raw", "--base", "0x100",
                 "--out", str(raw_out)]) == 0
    capsys.readouterr()
    report = json.loads(raw_out.read_text(encoding="utf-8"))
    assert report["sources"][0]["format"] == "raw"
    assert report["sources"][0]["load_ranges"][0]["vaddr"] == 0x100
    assert report["items"] == []


def test_cli_tsv_jsonl_stdout_and_multi_source(tmp_path: Path, capsys):
    elf, _ = _build_elf()
    overlay, _ = _build_overlay()
    elf_path = tmp_path / "test.elf"
    ov_path = tmp_path / "test.bin"
    elf_path.write_bytes(elf)
    ov_path.write_bytes(overlay)

    assert main([str(elf_path), "--format", "tsv"]) == 0
    stdout = capsys.readouterr().out
    lines = stdout.splitlines()
    assert lines[0].startswith("source\tformat\taddress\tfile_offset\t")
    assert len(lines) == 7
    assert any(
        "\telf\t0x00100100\t0x280\t" in line and "あおい" in line
        for line in lines)
    dialog_line = next(line for line in lines if "こんにちは①ｎ世界②" in line)
    fields = dialog_line.split("\t")
    assert fields[12] == "①ｎ ②"  # control_codes separados por espacio
    assert fields[7] == ""        # sin referencias

    jsonl_path = tmp_path / "all.jsonl"
    assert main([str(elf_path), str(ov_path), "--format", "jsonl",
                 "--out", str(jsonl_path)]) == 0
    capsys.readouterr()
    records = [
        json.loads(line)
        for line in jsonl_path.read_text(encoding="utf-8").splitlines()
    ]
    assert len(records) == 6 + 3
    sources = {record["source"] for record in records}
    assert sources == {str(elf_path), str(ov_path)}
    overlay_items = [r for r in records if r["source"] == str(ov_path)]
    assert all(r["format"] == "overlay" for r in overlay_items)
    assert all(r["strong"] for r in overlay_items)


def test_cli_csv_quoting_and_columns(tmp_path: Path, capsys):
    raw = bytearray(0x100)
    texts = [
        'テスト,"引用",カンマ',
        "こんにちは①ｎ世界②",
        "さようなら、またね",
    ]
    offsets = [0x10, 0x40, 0x70]
    addrs = _put_strings(raw, offsets, texts, 0x300000)
    struct.pack_into("<I", raw, 0xE0, addrs[0])
    struct.pack_into("<I", raw, 0xE4, addrs[0])  # dos referencias a la misma

    source = tmp_path / "ui_raw.bin"
    source.write_bytes(bytes(raw))
    out = tmp_path / "ui.csv"
    assert main([str(source), "--input-format", "raw", "--base", "0x300000",
                 "--min-avg-chars", "1", "--format", "csv",
                 "--out", str(out)]) == 0
    capsys.readouterr()
    raw_out = out.read_bytes()
    assert not raw_out.startswith(b"\xef\xbb\xbf")
    assert b"\r" not in raw_out
    rows = list(csv.reader(raw_out.decode("utf-8").splitlines()))
    assert rows[0][:4] == ["source", "format", "address", "file_offset"]
    assert len(rows) == 4
    by_text = {row[-1]: row for row in rows[1:]}
    row = by_text[texts[0]]
    assert row[2] == "0x00300010"
    assert row[3] == "0x10"
    assert row[6] == "2" and row[7] == "0x003000E0,0x003000E4"
    assert row[11] == "1" and row[12] == ""
    other = by_text[texts[1]]
    assert other[12] == "①ｎ ②"
    assert other[13] == "こんにちは①ｎ世界②"


def test_cli_fatal_errors(tmp_path: Path, capsys):
    assert main([str(tmp_path / "missing.bin")]) == 2
    assert "error:" in capsys.readouterr().err

    bad = tmp_path / "bad.elf"
    bad.write_bytes(b"\x7fELF\x01\x01" + b"\x00" * 60)
    out = tmp_path / "bad.json"
    assert main([str(bad), "--out", str(out)]) == 2
    err = capsys.readouterr().err
    assert "error:" in err
    assert not out.exists()
    assert not (tmp_path / "bad.json.part").exists()

    overlay = tmp_path / "bad.bin"
    overlay.write_bytes(build_mwo3(text_size=0x100, data_size=0x80)[:-10])
    assert main([str(overlay), "--out", str(out)]) == 2
    assert "truncado" in capsys.readouterr().err
    assert not out.exists()

    with pytest.raises(SystemExit) as exc:
        main(["x", "--format", "xml"])
    assert exc.value.code == 2
    capsys.readouterr()
