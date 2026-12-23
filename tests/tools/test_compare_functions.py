"""Tests unitarios de tools/compare_functions.py con mapas sintéticos."""
from __future__ import annotations

import csv
import json
from pathlib import Path

import pytest

from compare_functions import (
    CompareError,
    FunctionRange,
    compare,
    find_overlaps,
    has_entry_differences,
    load_ghidra,
    load_rizin,
    load_supplements,
    main,
    merge_supplements,
    validate_supplements,
)


def _write_rizin_json(tmp_path: Path, functions: list[dict]) -> Path:
    path = tmp_path / "functions.json"
    path.write_text(json.dumps(functions), encoding="utf-8")
    return path


def _write_rizin_csv(tmp_path: Path, rows: list[dict[str, str]]) -> Path:
    path = tmp_path / "functions.csv"
    columns = ["offset", "offset_hex", "name", "size", "realsz"]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _write_ghidra_csv(tmp_path: Path, rows: list[dict[str, str]]) -> Path:
    path = tmp_path / "ghidra.csv"
    columns = [
        "entry", "name", "size", "body_min", "body_max",
        "thunk", "external", "noreturn", "param_count",
    ]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def _rizin_function(entry: int, size: int, name: str | None = None) -> dict:
    return {
        "offset": entry,
        "name": name or f"fcn.{entry:08x}",
        "size": size,
        "realsz": size,
    }


def _ghidra_row(entry: int, size: int, name: str | None = None) -> dict:
    return {
        "entry": f"0x{entry:08X}",
        "name": name or f"FUN_{entry:08x}",
        "size": str(size),
        "body_min": f"0x{entry:08X}",
        "body_max": f"0x{entry + size - 1:08X}",
        "thunk": "false",
        "external": "false",
        "noreturn": "false",
        "param_count": "0",
    }


def test_compare_matches_entries(tmp_path: Path):
    rizin = [
        FunctionRange(0x1000, "a", 16),
        FunctionRange(0x2000, "b", 32),
    ]
    ghidra = [
        FunctionRange(0x1000, "FUN_1000", 16),
        FunctionRange(0x2000, "FUN_2000", 32),
    ]
    report = compare(rizin, ghidra)
    assert report["summary"] == {
        "matched_entries": 2,
        "rizin_only": 0,
        "ghidra_only": 0,
        "size_mismatches": 0,
        "rizin_overlaps": 0,
        "ghidra_overlaps": 0,
    }
    assert not has_entry_differences(report)


def test_compare_reports_missing_and_extra_entries():
    rizin = [FunctionRange(0x1000, "a", 16), FunctionRange(0x2000, "b", 16)]
    ghidra = [FunctionRange(0x1000, "FUN_1000", 16),
              FunctionRange(0x3000, "FUN_3000", 8)]
    report = compare(rizin, ghidra)
    assert [f["entry"] for f in report["rizin_only"]] == [0x2000]
    assert [f["entry"] for f in report["ghidra_only"]] == [0x3000]
    assert has_entry_differences(report)


def test_compare_reports_size_mismatch():
    rizin = [FunctionRange(0x1000, "a", 16)]
    ghidra = [FunctionRange(0x1000, "FUN_1000", 24)]
    report = compare(rizin, ghidra)
    assert report["summary"]["size_mismatches"] == 1
    mismatch = report["size_mismatches"][0]
    assert mismatch["rizin_size"] == 16
    assert mismatch["ghidra_size"] == 24
    assert mismatch["delta"] == 8
    # Un tamaño distinto no implica entradas distintas.
    assert not has_entry_differences(report)


def test_find_overlaps_detects_nested_range():
    functions = [
        FunctionRange(0x1000, "outer", 0x100),
        FunctionRange(0x1040, "inner", 0x40),
        FunctionRange(0x1100, "next", 0x10),
    ]
    overlaps = find_overlaps(functions)
    assert len(overlaps) == 1
    assert overlaps[0]["first"] == 0x1000
    assert overlaps[0]["second"] == 0x1040
    assert overlaps[0]["overlap_bytes"] == 0xC0


def test_find_overlaps_ignores_touching_ranges():
    functions = [
        FunctionRange(0x1000, "a", 0x10),
        FunctionRange(0x1010, "b", 0x10),
    ]
    assert find_overlaps(functions) == []


def test_load_rizin_csv_prefers_realsz(tmp_path: Path):
    path = _write_rizin_csv(tmp_path, [{
        "offset": "4096",
        "offset_hex": "0x00001000",
        "name": "fcn.00001000",
        "size": "64",
        "realsz": "32",
    }])
    functions = load_rizin(path)
    assert functions == [FunctionRange(0x1000, "fcn.00001000", 32)]


def test_load_rizin_json_and_ghidra_csv(tmp_path: Path):
    rizin_path = _write_rizin_json(
        tmp_path, [_rizin_function(0x1000, 16, "main")])
    ghidra_path = _write_ghidra_csv(
        tmp_path, [_ghidra_row(0x1000, 16)])
    assert load_rizin(rizin_path) == [FunctionRange(0x1000, "main", 16)]
    assert load_ghidra(ghidra_path) == [
        FunctionRange(0x1000, "FUN_00001000", 16)]


def test_load_rejects_empty_map(tmp_path: Path):
    path = tmp_path / "functions.json"
    path.write_text("[]", encoding="utf-8")
    with pytest.raises(CompareError):
        load_rizin(path)


def test_main_writes_report(tmp_path: Path):
    rizin_path = _write_rizin_json(
        tmp_path, [_rizin_function(0x1000, 16)])
    ghidra_path = _write_ghidra_csv(
        tmp_path, [_ghidra_row(0x1000, 16)])
    out_path = tmp_path / "report.json"
    assert main([
        "--rizin", str(rizin_path),
        "--ghidra", str(ghidra_path),
        "--out", str(out_path),
    ]) == 0
    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["summary"]["matched_entries"] == 1
    assert report["rizin"]["source"] == str(rizin_path)
    assert report["ghidra"]["source"] == str(ghidra_path)


def test_main_invalid_input_returns_2(tmp_path: Path):
    bad_path = tmp_path / "bad.json"
    bad_path.write_text("{", encoding="utf-8")
    ghidra_path = _write_ghidra_csv(
        tmp_path, [_ghidra_row(0x1000, 16)])
    assert main([
        "--rizin", str(bad_path),
        "--ghidra", str(ghidra_path),
    ]) == 2


def test_fail_on_diff_returns_1_for_missing_entries(tmp_path: Path):
    rizin_path = _write_rizin_json(
        tmp_path, [_rizin_function(0x1000, 16), _rizin_function(0x2000, 16)])
    ghidra_path = _write_ghidra_csv(
        tmp_path, [_ghidra_row(0x1000, 16)])
    assert main([
        "--rizin", str(rizin_path),
        "--ghidra", str(ghidra_path),
        "--fail-on-diff",
    ]) == 1


def test_fail_on_diff_ignores_size_only_difference(tmp_path: Path):
    rizin_path = _write_rizin_json(
        tmp_path, [_rizin_function(0x1000, 16)])
    ghidra_path = _write_ghidra_csv(
        tmp_path, [_ghidra_row(0x1000, 24)])
    assert main([
        "--rizin", str(rizin_path),
        "--ghidra", str(ghidra_path),
        "--fail-on-diff",
    ]) == 0


def _write_supplements_json(tmp_path: Path, data) -> Path:
    path = tmp_path / "supplements.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def _write_supplements_csv(tmp_path: Path,
                           rows: list[dict[str, str]]) -> Path:
    path = tmp_path / "supplements.csv"
    columns = ["entry", "end", "size", "name", "kind"]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=columns, lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)
    return path


def test_validate_supplements_accepts_clean_list():
    supplements = [
        FunctionRange(0x00100220, "supp_00100220", 16, "syscall_stub"),
        FunctionRange(0x00102AE8, "supp_00102ae8", 20, "leaf"),
    ]
    ghidra = [
        FunctionRange(0x00100008, "entry", 528),
        FunctionRange(0x00100230, "FUN_00100230", 400),
    ]
    assert validate_supplements(supplements, ghidra) == []


def test_validate_supplements_flags_invalid_and_out_of_bounds():
    supplements = [
        FunctionRange(0x00101000, "zero", 0),
        FunctionRange(0x00001000, "low", 16),
        FunctionRange(0x001C5EE0, "cross", 16),
    ]
    issues = validate_supplements(supplements, [])
    kinds = {issue["kind"] for issue in issues}
    assert kinds == {"invalid_range", "out_of_bounds"}
    out_of_bounds = [i for i in issues if i["kind"] == "out_of_bounds"]
    assert len(out_of_bounds) == 2
    assert {i["entry"] for i in out_of_bounds} == {0x1000, 0x1C5EE0}


def test_validate_supplements_flags_duplicates_and_overlaps():
    supplements = [
        FunctionRange(0x00101000, "a", 32),
        FunctionRange(0x00101000, "dup", 32),
        FunctionRange(0x00101010, "overlap", 16),
        FunctionRange(0x00102000, "in_ghidra", 16),
    ]
    ghidra = [FunctionRange(0x00102000, "FUN_00102000", 32)]
    issues = validate_supplements(supplements, ghidra)
    kinds = [issue["kind"] for issue in issues]
    assert kinds.count("duplicate_supplement") == 1
    assert kinds.count("duplicate_ghidra") == 1
    assert "overlap_supplement" in kinds
    assert "overlap_ghidra" in kinds
    overlap_ghidra = next(
        issue for issue in issues if issue["kind"] == "overlap_ghidra")
    assert overlap_ghidra["overlap_bytes"] == 16


def test_merge_supplements_sorts_and_rejects_invalid():
    supplements = [FunctionRange(0x00102000, "supp", 16)]
    ghidra = [FunctionRange(0x00101000, "FUN_00101000", 16)]
    merged = merge_supplements(supplements, ghidra)
    assert [f.entry for f in merged] == [0x00101000, 0x00102000]

    with pytest.raises(CompareError, match="suplementos inválidos"):
        merge_supplements(
            [FunctionRange(0x00101008, "bad", 16)], ghidra)


def test_load_supplements_json_and_csv(tmp_path: Path):
    json_path = _write_supplements_json(tmp_path, {
        "schema": 1,
        "entries": [{
            "entry": "0x00100220",
            "end": "0x00100230",
            "size": 16,
            "name": "supp_00100220",
            "kind": "syscall_stub",
            "evidence": "texto",
        }],
    })
    assert load_supplements(json_path) == [
        FunctionRange(0x00100220, "supp_00100220", 16, "syscall_stub")]

    list_path = _write_supplements_json(tmp_path, [{
        "entry": 0x00102AE8,
        "size": 20,
        "kind": "leaf",
    }])
    assert load_supplements(list_path) == [
        FunctionRange(0x00102AE8, "supp_00102ae8", 20, "leaf")]

    csv_path = _write_supplements_csv(tmp_path, [{
        "entry": "0x00103000",
        "end": "0x00103010",
        "size": "16",
        "name": "supp_csv",
        "kind": "leaf",
    }])
    assert load_supplements(csv_path) == [
        FunctionRange(0x00103000, "supp_csv", 16, "leaf")]


def test_load_supplements_rejects_bad_documents(tmp_path: Path):
    bad_json = tmp_path / "bad.json"
    bad_json.write_text("{", encoding="utf-8")
    with pytest.raises(CompareError):
        load_supplements(bad_json)

    empty = _write_supplements_json(tmp_path, {"entries": []})
    with pytest.raises(CompareError):
        load_supplements(empty)

    missing_entry = _write_supplements_json(tmp_path, {"entries": [{"size": 4}]})
    with pytest.raises(CompareError):
        load_supplements(missing_entry)

    inconsistent = _write_supplements_json(tmp_path, {
        "entries": [{
            "entry": "0x00100220",
            "end": "0x00100240",
            "size": 16,
        }],
    })
    with pytest.raises(CompareError, match="end inconsistente"):
        load_supplements(inconsistent)

    empty_csv = tmp_path / "empty.csv"
    empty_csv.write_text("entry,size\n", encoding="utf-8")
    with pytest.raises(CompareError):
        load_supplements(empty_csv)

    txt = tmp_path / "supplements.txt"
    txt.write_text("x", encoding="utf-8")
    with pytest.raises(CompareError):
        load_supplements(txt)


def test_compare_with_supplements_reports_canonical():
    ghidra = [
        FunctionRange(0x00100008, "entry", 528),
        FunctionRange(0x00100230, "FUN_00100230", 400),
    ]
    supplements = [
        FunctionRange(0x00100220, "supp_00100220", 16, "syscall_stub"),
    ]
    rizin = sorted([*ghidra, *supplements], key=lambda f: f.entry)
    report = compare(rizin, ghidra, supplements)
    assert report["supplements"]["count"] == 1
    assert report["supplements"]["validation"]["issues"] == 0
    assert report["canonical"]["count"] == 3
    assert report["summary"]["matched_entries"] == 3
    assert report["summary"]["canonical_only"] == 0
    assert not has_entry_differences(report)

    rizin_missing = [f for f in rizin if f.entry != 0x00100220]
    report_missing = compare(rizin_missing, ghidra, supplements)
    assert report_missing["summary"]["canonical_only"] == 1
    assert has_entry_differences(report_missing)


def test_compare_with_invalid_supplements_raises():
    ghidra = [FunctionRange(0x00100220, "FUN_00100220", 16)]
    supplements = [FunctionRange(0x00100220, "dup", 16)]
    with pytest.raises(CompareError):
        compare([], ghidra, supplements)


def test_main_with_supplements_and_fail_on_diff(tmp_path: Path):
    rizin_path = _write_rizin_json(tmp_path, [
        _rizin_function(0x00100008, 528),
        _rizin_function(0x00100220, 16),
    ])
    ghidra_path = _write_ghidra_csv(tmp_path, [
        _ghidra_row(0x00100008, 528),
    ])
    supplements_path = _write_supplements_json(tmp_path, {
        "entries": [{
            "entry": "0x00100220",
            "size": 16,
            "kind": "syscall_stub",
        }],
    })
    out_path = tmp_path / "canonical.json"
    assert main([
        "--rizin", str(rizin_path),
        "--ghidra", str(ghidra_path),
        "--supplements", str(supplements_path),
        "--out", str(out_path),
        "--fail-on-diff",
    ]) == 0
    report = json.loads(out_path.read_text(encoding="utf-8"))
    assert report["canonical"]["count"] == 2
    assert report["supplements"]["source"] == str(supplements_path)
    assert report["summary"]["matched_entries"] == 2
    assert report["summary"]["canonical_only"] == 0


def test_main_with_invalid_supplements_returns_2(tmp_path: Path):
    rizin_path = _write_rizin_json(
        tmp_path, [_rizin_function(0x00100008, 16)])
    ghidra_path = _write_ghidra_csv(
        tmp_path, [_ghidra_row(0x00100008, 16)])
    supplements_path = _write_supplements_json(tmp_path, {
        "entries": [{
            "entry": "0x00100008",
            "size": 16,
        }],
    })
    assert main([
        "--rizin", str(rizin_path),
        "--ghidra", str(ghidra_path),
        "--supplements", str(supplements_path),
    ]) == 2
