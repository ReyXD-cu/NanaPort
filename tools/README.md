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
| `translate_insert.py` | Validar el workspace y compilar el catálogo UTF-8 del runtime (`es.json`) + informe; sin modificar la ISO (ADR-004). |
| `translate_coverage.py` | Calcular cobertura de traducción por capítulo, rol, estado y hablante, con gates `--require-complete`/`--min-coverage` e informe JSON + CSV opcional. |
| `extract_ui_strings.py` | Extraer cadenas UI CP932 del ELF o de overlays MWo3 (filtros de texto, referencias LE32, clústeres) a JSON/JSONL/CSV/TSV. |

### Previstos (aún no implementados)

| Script | Propósito |
|---|---|
| `parse_nkf_nkt.py` | Decodificar el contenido interno de `.nkf`/`.nkt` (menús, UI). |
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

# Catálogo de traducción para el runtime (ADR-004; no toca la ISO)
python tools/translate_insert.py --workspace translation/workspace
python tools/translate_insert.py --workspace translation/workspace --check --strict
python tools/translate_insert.py --workspace translation/workspace --require-complete

# Cobertura de traducción (informe JSON + CSV opcional por capítulo)
python tools/translate_coverage.py --workspace translation/workspace
python tools/translate_coverage.py --workspace translation/workspace \
  --csv out/coverage.csv --min-coverage 50
python tools/translate_coverage.py --workspace translation/workspace --require-complete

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

### Resultado real de `translate_insert.py` (2026-12-22)

Ejecutado con `--check` sobre `out/workspace_extract/dialogues.json` (148 241
registros, todos `pending`):

| Métrica | Valor |
|---|---:|
| Registros cargados / traducidos | 148 241 / 0 |
| Roles | 69 783 `dialogue`, 71 320 `speaker`, 6 292 `option`, 846 `message` |
| Segmentos/controles inconsistentes | 0 |
| Hablantes referenciados / traducidos | 61 / 0 |
| Tiempo | ~2,0 s |

`translate_insert.py` valida el esquema 1 y compila el catálogo UTF-8 que
consumirá el runtime (`es.json` por defecto, ignorado por Git):

- `segments` y `control_codes` deben coincidir con `japanese` (round-trip).
- Las ranuras `①Ｓn` de la traducción deben ser las mismas que las del
  original (se permite reordenarlas); los marcadores `②`/`③` conservan orden
  y número.
- Se rechazan CR, NUL, controles C0 (salvo LF) y surrogates solitarios.
- Un `status` distinto de `pending` exige texto; `pending` con texto, NFC no
  normalizado, caracteres japoneses residuales, `①` literal y hablantes sin
  traducir son avisos.
- `--check` valida sin escribir el catálogo; `--strict` hace fallar los
  avisos; `--require-complete` exige el 100 % traducido; `--allow-japanese`
  silencia el aviso de caracteres japoneses.
- Códigos: `0` correcto, `1` errores de validación/avisos con `--strict` (no
  se escribe catálogo), `2` error fatal de esquema/E-S/argumentos.

> **ADR-004:** la «inserción» es el catálogo externo; CP932 no puede
> representar `á é í ó ú ü ñ ¿ ¡`, así que el español nunca se escribe dentro
> de la ISO ni se modifica `Nana.iso`. El hook de render UTF-8 llega en Fase 3.

### Resultado real de `translate_coverage.py` (2026-12-22)

Ejecutado sobre `out/workspace_extract/dialogues.json` (148 241 registros,
todos `pending`) con `--out out/coverage_report_real.json --csv
out/coverage_by_chapter_real.csv`:

| Métrica | Valor |
|---|---:|
| Registros cargados / traducidos | 148 241 / 0 (0,00 %) |
| Capítulos (`source_file`) | 1 092 |
| Hablantes referenciados / etiquetas | 61 / 61 |
| Capítulos / etiquetas con texto | 0 / 0 |
| Conflictos de estado | 0 |
| Tiempo | ~2,3 s |

`translate_coverage.py` cuenta como traducido todo registro con
`spanish.strip()` no vacío. Escribe `coverage_report.json` (ignorado por Git)
con desglose por capítulo, rol, estado, comando, conflictos de estado
(`pending` con texto / estado avanzado sin texto) y hablantes; `--csv ARCHIVO`
añade el desglose por capítulo. `--require-complete` y `--min-coverage N`
(0–100) son gates: si fallan, el informe se escribe igualmente y el código de
salida es `1`.

## Códigos de salida

- `0`: correcto.
- `1`: inconsistencias detectadas (`--check`), gates de cobertura no superados
  o errores de estructura/parseo; en `translate_extract.py` la salida de
  diálogos **sí** se escribe y en `translate_coverage.py` el informe también.
- `2`: error fatal (ISO/ELF/FAT/ALLSC, archivo ilegible o argumentos);
  `translate_extract.py` no escribe salida y `translate_coverage.py` no escribe
  informe.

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
