# tools/ — Herramientas de extracción y análisis

Scripts Python 3.11+ para inspeccionar la ISO de PS2, el ELF/overlays y los
paquetes NKP, y para extraer los textos del juego. **Solo usan la biblioteca
estándar** (no hay `requirements.txt`) y abren todos los archivos en modo
solo lectura: nunca modifican `Nana.iso`.

Los datos extraídos van a directorios ignorados por Git (`extracted/`,
`out/`, `translation/workspace/`). Los tests usan fixtures sintéticos y no
necesitan la ISO.

## Scripts implementados

| Script | Propósito |
|---|---|
| `iso_explore.py` | Leer ISO 9660 (sectores 2048) y volcados MODE1/2352 o MODE2/2352; listar, extraer archivos y verificar el SHA-256. |
| `elf_analyze.py` | Resumen de un ELF32 de PS2: cabecera, segmentos, secciones, `.comment`, `.reginfo` (`$gp`), símbolos y strings de interés. Sin desensamblado. |
| `functions_csv.py` | Aplanar un JSON de funciones Rizin/Ghidra (`PS2-NANA-decomp`) a CSV de 23 columnas para cruzarlo con Ghidra/REA. |
| `parse_mwo3.py` | Analizar overlays `MWo3` (`OVL/*.BIN`) y cruzar sus direcciones de carga con los `PT_LOAD` reservados del ELF. |
| `parse_nkp.py` | Parsear paquetes `NKP\x1A`, recorrer NKP anidados, listar una FAT embebida en ELF y extraer hojas `NKT`, `NF2`, VAG y `.cg`. |
| `parse_cg.py` | Parsear y validar scripts narrativos `.cg` (CP932), separando texto y códigos de control. |
| `translate_extract.py` | Extraer los diálogos de `STORY/ALLSC.NKP` a JSON/JSONL con acceso aleatorio a la ISO, validando la FAT del ELF contra el contenedor. |
| `translate_export.py` | Exportar el workspace (esquema 1) a CSV o PO gettext editables, con filtros por capítulo/rol y escritura atómica. |
| `extract_ui_strings.py` | Extraer cadenas UI CP932 del ELF o de overlays MWo3 (filtros de texto, referencias LE32, clústeres) a JSON/JSONL/CSV/TSV. |

### Previstos (aún no implementados)

| Script | Propósito |
|---|---|
| `parse_nkf_nkt.py` | Decodificar el contenido interno de `.nkf`/`.nkt` (menús, UI). |
| `translate_insert.py` | Reinsertar traducciones en una copia de la ISO con verificación round-trip. |
| `translate_coverage.py` | Informe de cobertura de traducción. |
| `translate_check_overflow.py` | Detectar desbordes de texto según el ancho del cuadro de diálogo. |

## Uso típico (Fase 1)

```bash
# ISO: información, listado y extracción acotada (fuera del repo)
python tools/iso_explore.py --iso Nana.iso --info
python tools/iso_explore.py --iso Nana.iso --list --json > out/iso.json
python tools/iso_explore.py --iso Nana.iso --extract SLPM_659.14 OVL/SHOP2R.BIN --out extracted
python tools/iso_explore.py --iso Nana.iso --verify-sha256

# ELF y mapa de funciones de referencia
python tools/elf_analyze.py extracted/SLPM_659.14 --json out/elf.json
python tools/functions_csv.py \
  third_party/PS2-NANA-decomp/docs/functions/functions_main.json --out out/functions.csv

# Overlays y paquetes
python tools/parse_mwo3.py extracted/OVL/SHOP2R.BIN --host extracted/SLPM_659.14
python tools/parse_nkp.py extracted/SELECT2.NKP --info
python tools/parse_nkp.py extracted/EPI_TXT.NKP --extract out/epi_txt --keep-archives
python tools/parse_nkp.py extracted/SLPM_659.14 0x39B380 --elf --max 20
python tools/parse_nkp.py extracted/SLPM_659.14 0x39B380 --elf --data ALLSC.NKP --check

# Scripts y diálogos
python tools/parse_cg.py <ruta>/evt_001.cg --summary
python tools/translate_extract.py --iso Nana.iso --out translation/workspace --format jsonl
python tools/translate_export.py --workspace translation/workspace --format csv
python tools/translate_export.py --workspace translation/workspace --format po

# Cadenas UI hardcodeadas (ELF y overlays)
python tools/extract_ui_strings.py extracted/SLPM_659.14 --out out/ui_strings/elf_ui.json
$files = Get-ChildItem extracted\OVL\*.BIN | ForEach-Object FullName
python tools/extract_ui_strings.py @files --all --format tsv --out out/ui_strings/ovl_ui.tsv
```

> En PowerShell 5.1 los comodines (`*.cg`, `*.BIN`) no se expanden al pasarlos
> a un ejecutable nativo: enumera los archivos o canalízalos desde
> `Get-ChildItem`. Para volcados grandes, redirige la salida de Python a un
> archivo UTF-8 en lugar de la consola.

### Resultado real de `translate_extract.py` (2026-12-20)

Ejecutado sobre `Nana.iso` con `--format json`:

| Métrica | Valor |
|---|---:|
| Paquetes ALLSC | 1 092 |
| Scripts `.cg` parseados | 1 092 (0 con errores) |
| Registros de texto | 148 241 |
| Roles | 71 320 `speaker`, 69 783 `dialogue`, 6 292 `option`, 846 `message` |
| Segmentos | 183 917 `text`, 35 483 `line_break`, 1 468 `marker`, 137 `slot` |
| Validación FAT ↔ ALLSC | 1 092 entradas, 0 discrepancias |
| Tiempo / tamaño JSON | ~4,7 s / 57,9 MB |

Siempre se escribe `extract_report.json` junto a la salida, con recuentos,
hablantes, códigos de control, validación de la FAT y lista de errores.

## Códigos de salida

- `0`: correcto.
- `1`: inconsistencias detectadas (`--check`) o errores de estructura/parseo;
  en `translate_extract.py` la salida de diálogos **sí** se escribe.
- `2`: error fatal (ISO/ELF/FAT/ALLSC, archivo ilegible o argumentos);
  `translate_extract.py` no escribe salida.

Los informes JSON/CSV se escriben en UTF-8 sin BOM y con finales de línea LF.

## API y tests

Los módulos son importables (`from parse_nkp import parse_archive`,
`from iso_explore import IsoImage`, …). `pytest.ini` añade `tools/` al
`pythonpath`, de modo que los tests pueden usarlos directamente.

```bash
python -m pytest tests/tools
```

Los fixtures se construyen con `tests/tools/builders.py` (NKP, NKT, NF2, VAG,
ELF32, MWo3 e ISO sintéticos). Nunca se incluyen assets del juego.
