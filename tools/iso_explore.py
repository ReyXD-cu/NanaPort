#!/usr/bin/env python3
"""Listado y extracción acotada de la ISO de PS2 de Nana (solo lectura).

Soporta ISO 9660 plano (sectores de 2048 bytes, DVD de PS2) y volcados
MODE1/2352 o MODE2/2352 sin CUE. Nunca modifica la imagen: la abre en modo
``rb`` y toda extracción va a un directorio de salida (por defecto
``extracted/``, ignorado por Git).

Ejemplos:
    python tools/iso_explore.py --iso Nana.iso --info
    python tools/iso_explore.py --iso Nana.iso --list
    python tools/iso_explore.py --iso Nana.iso --list --json
    python tools/iso_explore.py --iso Nana.iso --extract SYSTEM.CNF SLPM_659.14 \
        --out extracted
    python tools/iso_explore.py --iso Nana.iso --verify-sha256
"""
from __future__ import annotations

import argparse
import hashlib
import json
import struct
import sys
from dataclasses import asdict, dataclass
from pathlib import Path

SECTOR = 2048
RAW_SECTOR = 2352
EXPECTED_SHA256 = "4491920966f6cc5412ab5e58d01e4ba7eabb1fc4e677c7d58254d3fae8120419"
EXPECTED_SIZE = 3_169_124_352


class IsoError(Exception):
    """Error de formato o de acceso a la imagen ISO."""


@dataclass(frozen=True)
class Record:
    path: str
    lba: int
    size: int
    is_dir: bool
    extra: str = ""


class IsoImage:
    """Lector mínimo de ISO 9660 en modo solo lectura."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        if not self.path.is_file():
            raise IsoError(f"no existe la imagen: {self.path}")
        self.file_size = self.path.stat().st_size
        self._fh = self.path.open("rb")
        self.sector_size, self.user_offset, self.mode = self._detect_sector_mode()
        if self.sector_size == 0:
            self._fh.close()
            raise IsoError("tamaño de imagen incompatible con 2048/2352 bytes por sector")
        self.volume = self._parse_pvd()
        self.system_cnf = self._parse_system_cnf()

    def close(self) -> None:
        self._fh.close()

    def __enter__(self) -> "IsoImage":
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    # -- acceso a sectores -------------------------------------------------
    def _detect_sector_mode(self) -> tuple[int, int, str]:
        if self.file_size % SECTOR == 0:
            self._fh.seek(16 * SECTOR)
            if self._fh.read(6)[1:6] == b"CD001":
                return SECTOR, 0, "ISO9660/2048"
        if self.file_size % RAW_SECTOR == 0:
            self._fh.seek(16 * RAW_SECTOR)
            raw = self._fh.read(RAW_SECTOR)
            if len(raw) == RAW_SECTOR:
                if raw[:12] == b"\x00" + b"\xff" * 10 + b"\x00":
                    mode2 = raw[15] == 2
                    user_off = 24 if mode2 else 16
                    if raw[user_off + 1:user_off + 6] == b"CD001":
                        return RAW_SECTOR, user_off, "MODE2/2352" if mode2 else "MODE1/2352"
                elif raw[1:6] == b"CD001":
                    return SECTOR, 0, "ISO9660/2048-en-2352"
        return 0, 0, "desconocido"

    def read_sectors(self, lba: int, count: int) -> bytes:
        if lba < 0 or count < 0:
            raise IsoError(f"sector inválido: lba={lba} count={count}")
        self._fh.seek(lba * self.sector_size)
        raw = self._fh.read(count * self.sector_size)
        if self.user_offset == 0:
            return raw
        chunks = []
        for i in range(0, len(raw), self.sector_size):
            sector = raw[i:i + self.sector_size]
            chunks.append(sector[self.user_offset:self.user_offset + SECTOR])
        return b"".join(chunks)

    def read_file(self, rec: Record) -> bytes:
        if rec.is_dir:
            raise IsoError(f"es un directorio: {rec.path}")
        need = (rec.size + SECTOR - 1) // SECTOR
        data = self.read_sectors(rec.lba, need)
        if len(data) < rec.size:
            raise IsoError(f"lectura truncada de {rec.path}: {len(data)} < {rec.size}")
        return data[:rec.size]

    # -- ISO 9660 ----------------------------------------------------------
    def _parse_pvd(self) -> dict[str, object]:
        pvd = self.read_sectors(16, 1)
        if len(pvd) < 190 or pvd[1:6] != b"CD001":
            raise IsoError("no hay Primary Volume Descriptor en el sector 16")

        def text(lo: int, hi: int) -> str:
            return pvd[lo:hi].decode("latin-1").strip()

        root = pvd[156:190]
        root_lba = struct.unpack_from("<I", root, 2)[0]
        root_size = struct.unpack_from("<I", root, 10)[0]
        return {
            "system_id": text(8, 40),
            "volume_id": text(40, 72),
            "volume_space_size": struct.unpack_from("<I", pvd, 80)[0],
            "volume_set": text(190, 318),
            "publisher": text(318, 446),
            "preparer": text(446, 574),
            "application": text(574, 702),
            "created": text(813, 830),
            "root_lba": root_lba,
            "root_size": root_size,
        }

    def _parse_system_cnf(self) -> dict[str, str]:
        try:
            rec = self.find("SYSTEM.CNF")
        except IsoError:
            return {}
        raw = self.read_file(rec).decode("latin-1")
        fields: dict[str, str] = {}
        for line in raw.splitlines():
            if "=" in line:
                key, value = line.split("=", 1)
                fields[key.strip().upper()] = value.strip()
        return fields

    def listdir(self, lba: int, size: int, base: str) -> list[Record]:
        data = self.read_sectors(lba, (size + SECTOR - 1) // SECTOR)
        out: list[Record] = []
        pos = 0
        while pos < len(data):
            length = data[pos]
            if length == 0:
                pos = (pos // SECTOR + 1) * SECTOR
                continue
            rec = data[pos:pos + length]
            if len(rec) < 34:
                raise IsoError(f"registro de directorio truncado en {base or '/'}")
            extent = struct.unpack_from("<I", rec, 2)[0]
            dsize = struct.unpack_from("<I", rec, 10)[0]
            flags = rec[25]
            name_len = rec[32]
            raw_name = rec[33:33 + name_len]
            pos += length
            if raw_name in (b"\x00", b"\x01"):
                continue
            name = raw_name.decode("latin-1").split(";")[0].rstrip(".")
            is_dir = bool(flags & 0x02)
            extra = ""
            su = rec[33 + name_len + (1 - name_len % 2):]
            if len(su) >= 8 and su[6:8] == b"XA":
                extra = f"XA attr=0x{struct.unpack('>H', su[4:6])[0]:04X} file={su[8]}"
            path = f"{base}/{name}" if base else f"/{name}"
            out.append(Record(path=path, lba=extent, size=dsize, is_dir=is_dir, extra=extra))
        return out

    def walk(self) -> list[Record]:
        volume = self.volume
        records: list[Record] = []
        stack = [(int(volume["root_lba"]), int(volume["root_size"]), "")]
        while stack:
            lba, size, base = stack.pop()
            entries = self.listdir(lba, size, base)
            records.extend(entries)
            for entry in reversed(entries):
                if entry.is_dir:
                    stack.append((entry.lba, entry.size, entry.path))
        return sorted(records, key=lambda r: r.path.lower())

    def find(self, path: str) -> Record:
        wanted = "/" + path.replace("\\", "/").strip("/")
        wanted_lower = wanted.lower()
        for rec in self.walk():
            if rec.path.lower() == wanted_lower and not rec.is_dir:
                return rec
        raise IsoError(f"archivo no encontrado en la ISO: {path}")

    # -- integridad --------------------------------------------------------
    def sha256(self) -> str:
        digest = hashlib.sha256()
        with self.path.open("rb") as fh:
            while chunk := fh.read(4 * 1024 * 1024):
                digest.update(chunk)
        return digest.hexdigest()


def safe_relative(path: str) -> Path:
    """Convierte una ruta de la ISO en una ruta relativa sin escapes."""
    parts = [p for p in path.replace("\\", "/").split("/") if p and p != "."]
    if not parts or any(p == ".." or ":" in p for p in parts):
        raise IsoError(f"ruta de extracción no permitida: {path!r}")
    return Path(*parts)


def cmd_info(iso: IsoImage) -> int:
    v = iso.volume
    print(f"Imagen      : {iso.path}")
    print(f"Tamaño      : {iso.file_size:,} bytes")
    print(f"Modo        : {iso.mode}")
    print(f"Volumen     : {v['volume_id']!r}  sistema={v['system_id']!r}")
    print(f"Publisher   : {v['publisher']!r}  preparer={v['preparer']!r}")
    print(f"Application : {v['application']!r}  creado={v['created']!r}")
    print(f"Sectores    : {v['volume_space_size']:,}")
    if iso.system_cnf:
        fields = "  ".join(f"{k}={val}" for k, val in iso.system_cnf.items())
        print(f"SYSTEM.CNF  : {fields}")
    records = iso.walk()
    files = [r for r in records if not r.is_dir]
    dirs = [r for r in records if r.is_dir]
    print(f"Contenido   : {len(files)} archivos en {len(dirs)} directorios")
    return 0


def cmd_list(iso: IsoImage, as_json: bool) -> int:
    records = iso.walk()
    if as_json:
        payload = {
            "image": str(iso.path),
            "file_size": iso.file_size,
            "mode": iso.mode,
            "volume": iso.volume,
            "system_cnf": iso.system_cnf,
            "records": [asdict(r) for r in records],
        }
        print(json.dumps(payload, ensure_ascii=False, indent=2))
        return 0
    for rec in records:
        if rec.is_dir:
            print(f"{rec.path:<44} {'<dir>':>12}  lba {rec.lba:>7}")
        else:
            print(f"{rec.path:<44} {rec.size:>12,}  lba {rec.lba:>7}")
    return 0


def cmd_extract(iso: IsoImage, paths: list[str], out_dir: Path, force: bool) -> int:
    out_root = out_dir.resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    extracted = 0
    for item in paths:
        rec = iso.find(item)
        rel = safe_relative(rec.path)
        dest = (out_root / rel).resolve()
        if out_root not in dest.parents:
            raise IsoError(f"destino fuera del directorio de salida: {dest}")
        if dest.exists() and not force:
            if dest.is_file() and dest.stat().st_size == rec.size:
                print(f"= {rel} (ya existe, {rec.size:,} bytes)")
                continue
            raise IsoError(f"el destino existe y difiere: {dest} (usa --force para sobrescribir)")
        dest.parent.mkdir(parents=True, exist_ok=True)
        data = iso.read_file(rec)
        tmp = dest.with_suffix(dest.suffix + ".part")
        tmp.write_bytes(data)
        tmp.replace(dest)
        digest = hashlib.sha256(data).hexdigest()
        print(f"+ {rel} ({rec.size:,} bytes, sha256 {digest[:16]}…)")
        extracted += 1
    print(f"{extracted} archivo(s) extraído(s) en {out_root}")
    return 0


def cmd_verify(iso: IsoImage, expected: str | None, size_only: bool) -> int:
    expected_hash = (expected or EXPECTED_SHA256).lower()
    if size_only:
        ok = iso.file_size == EXPECTED_SIZE
        print(f"tamaño {'OK' if ok else 'MISMATCH'}: {iso.file_size:,} (esperado {EXPECTED_SIZE:,})")
        return 0 if ok else 1
    actual = iso.sha256()
    ok = actual == expected_hash
    print(f"sha256 {'OK' if ok else 'MISMATCH'}: {actual}")
    if not ok:
        print(f"esperado: {expected_hash}")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--iso", default="Nana.iso", help="ruta de la ISO (por defecto Nana.iso)")
    group = ap.add_mutually_exclusive_group()
    group.add_argument("--info", action="store_true", help="resumen del volumen y SYSTEM.CNF")
    group.add_argument("--list", action="store_true", help="lista todos los archivos")
    group.add_argument("--extract", nargs="+", metavar="RUTA", help="extrae archivos concretos de la ISO")
    group.add_argument("--verify-sha256", nargs="?", const=EXPECTED_SHA256, metavar="HASH",
                       help="verifica el SHA-256 de la imagen (por defecto el hash conocido)")
    ap.add_argument("--out", default="extracted", help="directorio de salida para --extract (ignorado por Git)")
    ap.add_argument("--force", action="store_true", help="sobrescribir archivos existentes al extraer")
    ap.add_argument("--json", action="store_true", help="salida JSON para --list")
    ap.add_argument("--size-only", action="store_true", help="con --verify-sha256, comprobar solo el tamaño")
    return ap


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        with IsoImage(Path(args.iso)) as iso:
            if args.list:
                return cmd_list(iso, args.json)
            if args.extract:
                return cmd_extract(iso, args.extract, Path(args.out), args.force)
            if args.verify_sha256 is not None:
                return cmd_verify(iso, args.verify_sha256, args.size_only)
            return cmd_info(iso)
    except IsoError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
