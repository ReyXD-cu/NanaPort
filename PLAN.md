# Plan de Port Nativo de Nana (PS2) a PC con Traducción al Español

**Juego:** Nana (ナナ)  
**Serial:** SLPM-65914 (Japón, Konami, 2005)  
**ISO verificada:** SHA-256 `4491920966F6CC5412AB5E58D01E4BA7EABB1FC4E677C7D58254D3FAE8120419`  
**Plataforma objetivo inicial:** Windows x64  
**Variante de español:** Neutro (España + Latinoamérica)  
**Voces:** Japonés original (sin redoblar)

---

## Resumen de la Estrategia

Este proyecto sigue un enfoque **híbrido y por hitos**:

1. **Recompilación estática** (PS2Recomp) para avanzar rápido en código ejecutable.
2. **Decompilación selectiva** (REA + Ghidra + Rizin) para entender y reemplazar subsistemas críticos.
3. **Runtime nativo** en C++20 que sustituye el hardware de PS2 (GS, VU, IOP, SPU2, CDVD, PAD, Memory Card).
4. **Extracción y traducción de textos** en paralelo, reutilizable tanto en el port como en un parche para ISO.
4. **Vertical slice** como primer objetivo de aceptación: menú + una escena jugable en español.
5. **Juego completo** tras validar la arquitectura.

El proyecto **no distribuye** ISO, BIOS, recursos extraídos ni ejecutables originales. El usuario final aporta su propia copia legal de `Nana.iso`.

---

## FASE 0 — Preparación del Entorno y Preservación

### 0.1 Principios de trabajo
- La ISO original (`Nana.iso`) **nunca se modifica ni se sube al repositorio**.
- Todo trabajo de extracción se hace en directorios locales excluidos por `.gitignore`.
- El repositorio contiene **solo código reconstruido, herramientas, documentación y metadatos**.
- Licencias a respetar:
  - Código reconstruido: MIT (propio).
  - PS2Recomp: GPL-3.0 → si se distribuyera, el port completo sería GPL-3.0; al ser **proyecto personal y no distribuido** (ADR-011) no se requiere aislamiento DLL, se conservan avisos por higiene.
  - REA, Ghidra, Rizin: sus respectivas licencias (MIT/Apache/BSD/GPL).
  - Assets del juego: copyright Konami/KCEJ; **no se incluyen**.

### 0.2 Estructura del repositorio sugerida
```
nana-pc/
├── .github/                    # CI, issues, PR templates
├── docs/                       # Documentación técnica, decisiones (ADR)
├── tools/                      # Scripts Python, utilidades de extracción
├── src/                        # Runtime nativo (C++20)
│   ├── common/                 # Tipos, macros, shims Sony/Konami
│   ├── ee/                     # CPU Emotion Engine, syscalls, memoria
│   ├── iop/                    # IOP, IRX, RPC, SIF
│   ├── gs/                     # GS + backend Vulkan
│   ├── vu/                     # VU0/VU1 microcode, VIF
│   ├── audio/                  # SPU2, RWA driver, ADPCM
│   ├── video/                  # IPU, PSS/MPEG-2, subtítulos
│   ├── input/                  # PAD, DualShock 2, mapeo teclado/mando
│   ├── storage/                # Memory Card, guardado nativo
│   ├── disc/                   # ISO 9660, NKP, overlays MWo3
│   ├── ui/                     # Ventana, swapchain, Dear ImGui (debug)
│   └── main.cpp                # Entry point, bucle principal
├── decomp/                     # Código decompilado (referencia, no compilado directo)
│   ├── elf/                    # Funciones reconstruidas del ELF principal
│   └── overlays/               # Overlays MWo3
├── translation/                # Pipeline de traducción
│   ├── extract/                # Extracción de scripts .cg, NKF, NKT
│   ├── workspace/              # Archivos editables (UTF-8, JSON/PO)
│   ├── insert/                 # Catálogo y validación (ADR-004)
│   └── fonts/                  # Fuente TTF/OTF con glifos latinos + kana
├── assets/                     # Solo placeholders y shaders; assets reales en runtime
├── build/                      # CMake, toolchains, presets
├── tests/                      # Unit tests, difftests, regression
├── third_party/                # Submódulos: PS2Recomp, ps2kit, etc.
├── CMakeLists.txt
├── LICENSE                     # MIT (código propio) + NOTICE terceros
├── README.md
└── .gitignore                  # Excluye *.iso, *.elf, bios/, extracted/, *.rom, build/
```

### 0.3 Herramientas a instalar

#### En Windows (host principal)
| Herramienta | Versión mínima | Instalación | Uso | Estado 2026-12-19 |
|---|---|---|---|---|
| Git | 2.40+ | winget / installer | Control de versiones | ✅ Instalado |
| CMake | 3.25+ | winget / installer | Build system | ✅ 4.1.1-msvc1 (incluido en VS 2026) |
| Ninja | 1.11+ | winget / choco | Generador rápido | ✅ 1.12.1 (incluido en VS 2026) |
| Visual Studio 2022 / Build Tools | 17.8+ (MSVC 19.38+) | VS Installer | Compilador C++20 | ✅ VS Professional 2026 18.2 (MSVC 19.50.35723 x64) |
| Windows SDK | 10.0.22621+ | VS Installer | Headers/librerías sistema | ✅ 10.0.26100.0 |
| Vulkan SDK | 1.3.275+ | LunarG installer | Gráficos | ✅ 1.4.370.0 (`C:\VulkanSDK\1.4.370.0`; `VULKAN_SDK`/`VK_SDK_PATH` en env de máquina) |
| Python | 3.11+ | winget / python.org | Herramientas, extracción | ✅ 3.13.17 (instalación por usuario; en PATH de usuario) |
| 7-Zip | 23+ | winget / 7-zip.org | Listar/extraer ISO | ✅ 26.06 (`C:\Program Files\7-Zip\7z.exe`) |
| Play! (emulador) | 0.77+ / latest CI | GitHub Actions artifacts | Referencia dinámica sin BIOS | ⏳ Pendiente |
| (Opcional) PCSX2 | 2.0+ | pcsx2.net | Solo si se necesita su depurador | — |
| (Opcional) VS Code / CLion | — | — | IDE | VS Code ya instalado |

> **Nota:** el compilador (MSVC 19.50), CMake y Ninja se invocan desde el entorno de
> Visual Studio (`vcvars64.bat`) o mediante el generador Visual Studio de CMake; no
> están en el `PATH` global. Añadir su ruta o usar `cmd /c "...vcvars64.bat && ..."`.
> VS 2026 18.x es posterior y compatible con el mínimo requerido VS 2022 17.8+.

#### En WSL2 (Ubuntu 24.04+) — Análisis estático
> **Estado 2026-12-20:** WSL2 operativo con **Ubuntu 26.04.1 LTS** (kernel 6.6.87.2)
> instalado vía `wsl --install -d Ubuntu --no-launch`, además de `docker-desktop`.
> Stack de análisis instalado y verificado dentro de Ubuntu (ver tabla). El ELF
> `SLPM_659.14` se importa en Ghidra headless como `r5900:LE:32:default` (extensión
> EE Reloaded activa) y `rea doctor --provider ghidra` reporta el proveedor sano.

| Herramienta | Versión instalada | Uso | Estado |
|---|---|---|---|
| Node.js | 22.24.0 (`/opt/node-v22.24.0-linux-x64`) | Runtime de REA | ✅ |
| npm | 10.9.9 | Gestión de REA | ✅ |
| REA | 7.2.0 (`rea-agents`) | Interfaz agente–herramientas | ✅ `rea doctor --provider ghidra` sano |
| OpenJDK | 25.0.5.1 (por defecto; JDK 21 también presente) | Runtime de Ghidra 12.2 (exige Java ≥25) | ✅ |
| Ghidra | 12.2 (build 20261016, `/opt/ghidra` → `/opt/ghidra_12.2_PUBLIC`) | Decompilación interactiva/headless | ✅ |
| Emotion Engine Reloaded | v2.1.39 (SHA-256 `68a5657c…de70c6`) | Soporte R5900/VU0 en Ghidra (`Ghidra/Extensions/ghidra-emotionengine-reloaded`) | ✅ |
| Rizin | 0.9.1 (`/usr/local`) | Análisis/disassembly automatizado | ✅ |
| rz-ghidra | 0.9.0 (plugin `pdg`/`pdgx` en `/usr/local/lib/x86_64-linux-gnu/rizin/plugins`) | Descompilador Ghidra dentro de Rizin | ✅ |
| Python 3 | 3.14.4 (venv `/opt/nanaport-venv`) | Scripts de análisis | ✅ |
| capstone, lief, pyelftools | 5.0.7 / 1.0.0 / 0.33 | ELF/desensamblado | ✅ |

> **Notas de uso WSL:**
> - `GHIDRA_INSTALL_DIR=/opt/ghidra` está persistido en `~/.config/rea/rea.json`.
> - Ghidra 12.2 requiere JDK 25; el `java` por defecto del sistema ya es 25.0.5.1.
> - El ELF de PS2 no tiene section headers; Rizin lo detecta como `mips` 64-bit y
>   emite avisos de strtab. Para Rizin, fijar arquitectura explícitamente
>   (`-e asm.arch=mips -e asm.bits=32`) o usar Ghidra/EE Reloaded como referencia.
> - REA se usa como CLI dentro de WSL; no se registró su MCP/skill en el OpenCode
>   de Windows (`rea doctor` marca como informativos los proveedores no instalados
>   Hopper/IDA/JADX/Kuna y el registro de cliente).
> - REA en Windows usa el proveedor experimental de Ghidra (solo lectura) o WSL2. La configuración recomendada es ejecutar REA, Ghidra y Rizin **dentro de WSL2** con rutas Linux, y montar la carpeta del proyecto en `/mnt/c/Work/NanaPort` (y el dump local en una ruta Linux, p. ej. `~/work/nana`).

### 0.4 Configuración inicial de REA (realizada en WSL2, 2026-12-20)
```bash
# En WSL2, desde un directorio de confianza fuera del proyecto
npx rea-agents@latest setup          # alternativa interactiva; aquí se instaló con npm -g y se configuró por CLI
rea config --set GHIDRA_INSTALL_DIR=/opt/ghidra
rea doctor --provider ghidra         # healthy: true; ghidra 12.2 + JDK 25.0.5.1 detectados
/opt/ghidra/support/analyzeHeadless /tmp/ghproj NanaProbe \
  -import /mnt/c/Work/NanaPort/extracted/SLPM_659.14 -noanalysis -deleteProject
# → "Using Language/Compiler: r5900:LE:32:default:default"
```

### 0.5 Verificación de la ISO
```bash
# En Windows (PowerShell)
Get-FileHash -Algorithm SHA256 Nana.iso
# Debe coincidir: 4491920966F6CC5412AB5E58D01E4BA7EABB1FC4E677C7D58254D3FAE8120419
```

### 0.6 Submódulos de referencia (clonados 2026-12-19)

```bash
# Registrados en .gitmodules y fijados por commit:
git submodule add https://github.com/ran-j/PS2Recomp.git third_party/PS2Recomp
git submodule add https://github.com/vs-sr-dev/ps2kit.git third_party/ps2kit
git submodule add https://github.com/sayoridev/PS2-NANA-decomp.git third_party/PS2-NANA-decomp
git submodule add https://github.com/chaoticgd/ghidra-emotionengine-reloaded.git third_party/ghidra-emotionengine-reloaded
```

| Submódulo | Revisión fijada | Licencia verificada | Estado |
|---|---|---|---|
| `PS2Recomp` | `a25c97a` (v0.4-62) | GPL-3.0 | ✅ Público y activo (push 2026-12-11) |
| `ps2kit` | `f88f20d` (main) | MIT | ✅ Público y activo (push 2026-10-20) |
| `PS2-NANA-decomp` | `cc61eb5` (main) | MIT (código/docs reconstruidos; sin derechos de juego) | ✅ Público y activo (push 2026-10-20); muy relevante: docs de formato y 105 funciones reconstruidas |
| `ghidra-emotionengine-reloaded` | `4c787f8` (v2.1.39) | Apache-2.0 | ✅ Público y activo (push 2026-10-29) |

> **Hallazgo:** `ps2kit` ya implementa en Python puro lectura de discos ISO/CUE, paquetes
> MWo3, ELF/EE, ADPCM/PSS y un runtime de referencia. `PS2-NANA-decomp/docs/` documenta
> el mapa de la ISO, el formato NKP (cabecera + índice), MWo3 y el ELF principal
> (`SLPM_659.14`, 4.864.752 bytes). Usarlos como base acelera las fases 1–2.

---

## FASE 1 — Reconocimiento del Juego y Extracción de Textos

### 1.1 Exploración de la ISO (solo lectura)
```bash
# Montaje read-only (Linux/WSL2)
sudo apt install fuseiso
mkdir -p /mnt/nana_iso
fuseiso /mnt/c/Work/Nana-port/Nana.iso /mnt/nana_iso

# Listado
7z l /mnt/c/Work/Nana-port/Nana.iso
# o desde WSL2
ls -la /mnt/nana_iso/
```

**Estructura conocida (confirmada):**
```
SYSTEM.CNF              → BOOT2 = cdrom0:\SLPM_659.14;1
SLPM_659.14             → ELF principal (4.8 MB)
OVL/                    → Overlays MWo3 (*.BIN)
*.NKP                   → Paquetes Konami (assets, scripts, audio)
RWA/OPMV.PSS            → Video opening
RWAV/V###.RWS           → Voces (ADPCM 16-byte frames)
RWAB/BGM_###.RWS        → Música
```

### 1.2 Extracción selectiva para análisis
```bash
# Solo lo necesario para Fase 1–2 (fuera del repo)
mkdir -p ~/work/nana_extracted
cd ~/work/nana_extracted
7z e /mnt/c/Work/Nana-port/Nana.iso \
  SYSTEM.CNF \
  SLPM_659.14 \
  OVL/SHOP2R.BIN \
  OVL/JOBFND2R.BIN \
  -o.
# NKP de muestra (story/allsc, interior, shiftbg)
7z e /mnt/c/Work/Nana-port/Nana.iso EPI_TXT.NKP INTERIOR.NKP SHIFTBG.NKP -o.
```

### 1.3 Análisis del ELF principal
```bash
# En WSL2
file SLPM_659.14
readelf -h SLPM_659.14
readelf -S SLPM_659.14
readelf -l SLPM_659.14
readelf -p .comment SLPM_659.14   # Compiler: MW MIPS C Compiler 2.4.1.01
readelf -x .reginfo SLPM_659.14   # $gp = 0x005AB270
rizin -q -c 'aaa; aflc' SLPM_659.14   # ~2348 funciones (estimado)
rizin -q -c 'aaa; afl' SLPM_659.14 > functions_rizin.txt
strings -n 6 SLPM_659.14 | grep -iE '\.(nkp|nkt|nkf|rws|pss|irx|bin|cnf)' | sort -u
```

**Resultados esperados (ya documentados en PS2-NANA-decomp):**
- Entry point: `0x00100008`
- $gp: `0x005AB270`
- Sección PROGBITS única fusionada en `0x00100000`
- BSS hasta ~`0x005A3680` (~6 MB)
- 8 segmentos LOAD en `0x00B7F800` → overlays MWo3
- Símbolos: efectivamente stripped (`.symtab` vacía)

**Mapa canónico cerrado (2026-12-23):** base de Ghidra 12.2 + Emotion Engine
Reloaded v2.1.39 (`r5900:LE:32:default`): 2 692 funciones, 0 solapamientos;
más 583 suplementos verificados en huecos → **3 275 funciones canónicas**
(0 solapamientos, 0 duplicados), documentadas sin código del juego en
`tools/ghidra/function_supplements.json` y validadas/fusionadas con
`tools/compare_functions.py` (ver `docs/formats.md` §2.1). El cruce con Rizin
(2 348) deja 1 868 coincidencias por dirección; las 293 entradas Rizin por
encima de `0x001C5EE8` son falsos positivos.

### 1.4 Análisis de overlays MWo3
```bash
# Formato documentado en PS2-NANA-decomp/docs/overlay-format.md
python3 tools/parse_mwo3.py OVL/*.BIN --info
# Identificar: header, load address (0x00B7F800), secciones, relocations
```

### 1.5 Identificación y extracción de textos

#### 1.5.1 Scripts narrativos (`.cg` en NKP)
```bash
# Según ResHax: allsc.nkp → unpack → evt_***.nkp → archivos .cg (Shift-JIS)
python3 tools/parse_nkp.py SLPM_659.14 0x39B380 --elf --max 20   # story/allsc FAT embebida
# O desde NKP extraído:
python3 tools/parse_nkp.py ALLSC.NKP 0 --extract ~/work/nana_extracted/allsc_out
# Buscar .cg
find ~/work/nana_extracted/allsc_out -name "*.cg" -exec file {} \;
# Verificar codificación
head -c 500 ~/work/nana_extracted/allsc_out/evt_001.cg | iconv -f SHIFT-JIS -t UTF-8
```

#### 1.5.2 Cadenas UI hardcodeadas y recursos `.nkf`/`.nkt`
```bash
# Extraer cadenas CP932 del ELF y los overlays (implementado 2026-12-21)
python tools/extract_ui_strings.py extracted/SLPM_659.14 --out out/ui_strings/elf_ui.json
$files = Get-ChildItem extracted\OVL\*.BIN | ForEach-Object FullName
python tools/extract_ui_strings.py @files --all --out out/ui_strings/ovl_ui.json
# .nkf/.nkt/.tmf y .txt/.bin: contenedores/tablas sin texto; ver docs/formats.md §4
```
- Los textos de menús, ayuda, objetos y tienda son cadenas C CP932 en
  `.rodata` del ELF y en la zona de datos de los overlays. Los contenedores
  `.nkf` (`NF2\x1A`) y `.nkt` (`NKT\x1A`) tienen 5 secciones y el resto de
  formatos (`.tmf`, `.txt`, `.bin`) son blobs o tablas de punteros/IDs; la
  evidencia local no muestra texto ni diálogo en ellos (payload sin
  decodificar; ver `docs/formats.md` §4).
- `tools/extract_ui_strings.py` recorre rangos cargados, filtra CP932, busca
  referencias de punteros LE32 y agrupa clústeres; salidas JSON/JSONL/CSV/TSV.
- Resultado real: ELF 612 candidatas (466 referenciadas, 33 clústeres, 13
  fuertes, 578 exportadas); 7 overlays 52 candidatas (1 clúster fuerte en
  `MYROOMR`, 20 textos; `JOBFND2R`/`SHOP2R` con `--all`).
- Detalle, rangos y ejemplos en [`docs/formats.md`](docs/formats.md) §7.

#### 1.5.3 Formato `.cg` (verificado)
- Texto plano CP932 (Shift-JIS), CRLF, una orden por línea, etiquetas `@...`
  y padding NUL hasta el span del paquete.
- Órdenes con texto: `MSGN`, `MSG`, `MSGD`, `TELSELMSGN` y `EVTSELMSGN`.
- Controles: `①ｎ` = salto de línea, `①Ｓ1..3` = ranuras de sustitución
  (sustituidas por `FUN_00160CA0` desde 10 ranuras RAM de 23 B), `②`/`③` =
  glifos T1 ordinarios (`8741`/`8742`), no controles de runtime; `④` (`8743`)
  no aparece en el corpus.
- Tokenizers/renderers y pipeline de diálogo (`MSGD`, typewriter, hablantes)
  localizados; detalle completo, validación de los 1092 scripts y evidencia de
  runtime en [`docs/formats.md`](docs/formats.md) §6.

### 1.6 Pipeline de traducción (herramientas Python)

**Estructura de datos por registro (esquema 1 de `translate_extract.py`):**
```json
{
  "id": "evt_001:42:1",
  "source_file": "evt_001.cg",
  "line_no": 42,
  "offset": 26624,
  "command": "MSGN",
  "role": "dialogue",
  "string_index": 1,
  "speaker_ref": "なな",
  "japanese": "「ねえ、知ってる？①ｎこの街で一番高いビル…",
  "segments": [
    {"kind": "text", "text": "「ねえ、知ってる？"},
    {"kind": "line_break", "text": "①ｎ"},
    {"kind": "text", "text": "この街で一番高いビル…"}
  ],
  "control_codes": ["①ｎ"],
  "spanish": "",
  "status": "pending",
  "translator_notes": "",
  "reviewer_notes": ""
}
```

- `role`: `speaker`, `dialogue`, `option`, `message` o `text`.
- `speaker_ref`: etiqueta japonesa del hablante de la misma orden (solo en
  registros que no son `speaker`).
- `segments`/`control_codes`: partición del texto y códigos reconocidos; los
  glifos T1 `②`/`③` se segmentan como `marker` por compatibilidad.
- `status`: `pending | translated | reviewed | approved`.

**Operaciones CLI:**
```bash
# 1. Extraer todo a workspace/ (implementado)
python tools/translate_extract.py --iso Nana.iso \
  --out translation/workspace --format jsonl

# 2. Exportar a formato editable (implementado)
python tools/translate_export.py --workspace translation/workspace --format csv
python tools/translate_export.py --workspace translation/workspace \
  --chapter evt_001 --role dialogue --format po
# 3. (Humano) Editar el CSV/JSONL en LibreOffice / VS Code / poedit
# 4. Medir cobertura y aplicar gates (implementado)
python tools/translate_coverage.py --workspace translation/workspace \
  --csv out/coverage.csv --min-coverage 50
# 5. Detectar desbordes de texto con la fuente elegida (implementado)
python tools/translate_check_overflow.py --workspace translation/workspace \
  --font assets/fonts/noto_sans_jp_regular.ttf --max-width 580
# 6. Compilar y validar el catálogo UTF-8 del runtime (implementado)
python tools/translate_insert.py --workspace translation/workspace
python tools/translate_insert.py --workspace translation/workspace \
  --check --strict --require-complete
```

`translate_coverage.py` cuenta como traducido todo registro con `spanish.strip()`
no vacío, desglosa por capítulo, rol, estado, comando y hablante, detecta
conflictos de estado (`pending` con texto / estado avanzado sin texto) y aplica
gates `--require-complete` y `--min-coverage N` (0–100): si fallan, escribe
igual el informe y sale con código 1. Por defecto escribe
`<workspace>/coverage_report.json`; `--csv ARCHIVO` añade el desglose por
capítulo.

`translate_check_overflow.py` exige `--font` (TTF/OTF; p. ej. Noto Sans JP en
`assets/fonts/noto_sans_jp_regular.ttf`) y mide el ancho de cada línea de
`spanish` con los avances de glifo (`cmap` formatos 4/12, sin kerning ni
ligaduras): `\n` y `①ｎ` separan líneas, `\t` equivale a 4 espacios, las ranuras
`①Ｓn` suman `--slot-width` (0 por defecto) y los glifos `②`/`③` se reportan
como `marker` y tampoco suman ancho por ahora (en runtime son glifos T1
ordinarios). Informa `line_overflow`, `too_many_lines` (`--max-lines`
opcional), `missing_glyphs` e `invalid_control`; escribe
`<workspace>/overflow_report.json` (o `--out`) y un CSV opcional (`--csv`). La
validación de Fase 1 con Noto Sans JP (`out/noto_phase1_validation.txt`)
confirma 0 glifos faltantes sobre los 148 241 registros (1 753 codepoints
japoneses, ASCII completo y español con acentos) y midió los anchos del japonés
a 24 px (183 724 líneas: mediana 168 px, p90 384, p95 432, p99 480, máx 1080;
>580 px: 77 líneas, 0,04 %). Con la fuente local sobre el workspace real
(`out/overflow_report_empty_noto.json`): 148 241 cargados, 0 medidos (sin
traducciones), 0 incidencias. `--font-size` (24), `--max-width` (580) y
`--slot-width` (0) son provisionales hasta medir el cuadro real, las ranuras y
los glifos `②`/`③` en Fase 2/3.

`translate_insert.py` es la «inserción» de ADR-004: **no** escribe CP932 en
la ISO (imposible para `á é í ó ú ü ñ ¿ ¡`), sino un catálogo JSON UTF-8
(`es.json`) con segmentos canónicos de render y el mapa de hablantes. Valida
`segments`/`control_codes` contra `japanese`, ranuras `①Ｓn` (mismo
multiconjunto), glifos T1 `②`/`③` segmentados como `marker` (mismo orden y
número; en runtime son glifos ordinarios), caracteres de control y estado;
`--check` valida sin escribir el catálogo y `--strict` convierte los avisos en
fallo. La ISO original nunca se modifica.

**Glosario y memoria de traducción:**
- `translation/glossary.yml` — términos fijos (nombres, lugares, honoríficos).
- `translation/tm.json` — memoria de traducción (source → target + contexto).

### 1.7 Fuente para español
- **Noto Sans JP** (OFL 1.1, ADR-005) disponible localmente en
  `assets/fonts/noto_sans_jp_regular.ttf` (ignorada por Git): TTF estático
  `wght=400` (5 766 828 B) instanciado desde el TTF variable oficial de Google
  Fonts; `unitsPerEm=1000`, 17 936 glifos, `cmap` formato 12. Origen y detalle
  en `assets/fonts/README.md`.
- Validación de Fase 1 (`out/noto_phase1_validation.txt`): 0 glifos faltantes
  para los 148 241 registros (1 753 codepoints japoneses, ASCII completo y
  español con acentos), cobertura PASS; anchos del japonés a 24 px: 183 724
  líneas, mediana 168 px, p90 384, p95 432, p99 480, máx 1080; >580 px: 77
  líneas (0,04 %); >480 px: 272 (0,15 %).
- Las métricas de `translate_check_overflow.py` (`--font-size 24`,
  `--max-width 580`, `--slot-width 0`) son provisionales hasta medir el cuadro
  de diálogo real, las ranuras y los glifos `②`/`③` en Fase 2/3.
- El atlas dinámico en runtime y el fallback bitmap se implementarán en Fase 3;
  manejo de ancho variable vs. monospace original a medir en píxeles GS.
- Alternativas evaluadas: **M+ FONTS**, **BIZ UDPGothic**.

### 1.8 Cierre de Fase 1 (2026-12-24)

Criterios de cierre cumplidos y documentados:

1. **Mapa canónico de funciones:** 3 275 funciones (Ghidra 12.2 + EE Reloaded,
   2 692 + 583 suplementos verificados), 0 solapamientos/duplicados; cruce con
   Rizin documentado en `docs/formats.md` §2.1.
2. **Semántica de runtime de controles y diálogo:** tokenizers T1/T2/T3,
   renderers, parser de literales con ranuras, typewriter, tabla de hablantes y
   órdenes de diálogo localizados; `②`/`③`/`④` son glifos T1 ordinarios y
   `②`/`③` no tienen rama especial (`docs/formats.md` §6).
3. **Formatos `.nkf`/`.nkt`/`.tmf`/`.txt`/`.bin`:** cabeceras, secciones y
   tamaños validados con evidencia (`NF2\x1A`/`NKT\x1A` de 5 secciones, `.tmf`
   selectores pequeños, `.txt`/`.bin` tablas de punteros/IDs); el payload
   interno queda explícitamente sin decodificar y no se inventa parser; la
   discrepancia con la etiqueta upstream «Dialog / Config» queda documentada
   (`docs/formats.md` §4 y §8).
4. **Fuente y métricas:** Noto Sans JP descargada/instanciada localmente
   (ignorada por Git), cobertura PASS con 0 glifos faltantes y métricas de
   diálogo documentadas; los valores por defecto de desbordes se marcan como
   provisionales hasta medir el cuadro real en Fase 2/3
   (`assets/fonts/README.md`, `docs/formats.md` §8).

Con esto la Fase 1 queda cerrada. `CMakeLists.txt` y `src/` se crearán al
iniciar la Fase 2.

---

## FASE 2 — Prueba de Viabilidad Nativa (Vertical Slice Técnico)

### 2.1 Exportar mapa de funciones desde Ghidra
```bash
# En Ghidra (headless o GUI + script)
# File → Export → Function Map (CSV/TOML para PS2Recomp)
# O usar script de PS2Recomp:
# ps2xRecomp/tools/ghidra/ExportPS2Functions.java
```

### 2.2 Generar C++ con PS2Recomp
```bash
cd third_party/PS2Recomp
cmake -S . -B out/build
cmake --build out/build --config Release

# Configuración mínima para Nana
cat > ~/work/nana_recomp/config.toml <<'EOF'
general.input = "/mnt/c/Work/Nana-port/extracted/SLPM_659.14"
general.ghidra_output = "/mnt/c/Work/Nana-port/extracted/ghidra_functions.csv"
general.output = "/mnt/c/Work/Nana-port/extracted/recomp_out"
general.single_file_output = false
general.low_memory_mode = true
general.output_worker_threads = 0
general.patch_syscalls = false
general.patch_cop0 = false
general.patch_cache = false
general.stubs = ["printf", "memcpy", "memset", "memmove", "strlen", "strcpy", "strncpy"]
general.skip = []
EOF

./out/build/ps2_recomp ~/work/nana_recomp/config.toml
```

### 2.3 Compilar runtime mínimo + código recompilado (Windows)
```cmake
# CMakeLists.txt raíz del port
cmake_minimum_required(VERSION 3.25)
project(nana_pc LANGUAGES CXX C)

set(CMAKE_CXX_STANDARD 20)
set(CMAKE_CXX_STANDARD_REQUIRED ON)

# Opciones
option(BUILD_TESTS "Build unit tests" ON)
option(ENABLE_VULKAN "Enable Vulkan renderer" ON)

# Subdirectorios
add_subdirectory(third_party/PS2Recomp/ps2xRuntime)  # si se usa como subproyecto
add_subdirectory(src)
add_subdirectory(tests)
```

**Runtime mínimo (src/):**
- `ee/` — modelo de memoria plano 64-bit, tabla de funciones por dirección, syscall dispatcher.
- `iop/` — stubs HLE para `SifLoadModule`, `SifCallRpc`, `sceCdRead`, `sceMpeg*`, `RWA.IRX` interface.
- `disc/` — lector ISO 9660 simple (solo `file::read(offset, size)`), resolver `cdrom0:\PATH;1`.
- `gs/` — backend **headless** primero (sin dibujar), luego Vulkan.
- `audio/` — decodificador ADPCM (VAG-like 16-byte frames), mixer estéreo, salida WASAPI/miniaudio.
- `video/` — stub IPU/PSS (reproducir como vídeo externo o saltar).
- `input/` — mapeo teclado/XInput → estado PAD PS2.
- `main.cpp` — bucle: `EE::step() → IOP::poll() → GS::frame() → Audio::update() → Input::poll()`.

### 2.4 Primer arranque (headless)
```bash
# Compilar
cmake --preset=release
cmake --build build/Release

# Ejecutar con ISO como "disco"
./build/Release/nana_pc.exe --iso "C:\Work\Nana-port\Nana.iso" --headless --trace 1 --seconds 10
```
**Criterios de éxito:**
- ELF carga en `0x00100000`, `$gp` correcto.
- `crt0` → `bootstrap` → `_start` → `main` (`0x0013B8B0`).
- `Game__Init` → `Game__Main` loop arranca.
- Syscalls y RPC básicos responden (aunque sea `ret0`).
- Overlay `SHOP2R` / `JOBFND2R` se mapean en `0x00B7F800` y sus entry points se llaman.
- No crash en 10 s simulados.

### 2.5 Difftesting contra PS2Recomp / Rizin
```bash
# Comparar trazas de registros en puntos de control
# PS2Recomp incluye difftest; integrar en CI
./build/Release/difftest.exe --elf SLPM_659.14 --checkpoints 0x13B8B0,0x141D90,0x177FD0
```

### 2.6 Resolver bloqueos críticos (iterativo)
| Bloqueo | Solución |
|---|---|
| Syscalls no implementadas | Añadir a `ps2xRuntime` o stubs HLE en `src/iop/syscalls.cpp` |
| Overlays no cargan | Implementar cargador MWo3 en `src/disc/overlay_mwo3.cpp` |
| ABI CodeWarrior (`$t0–$t3` para args 5–8) | Ver `src/common/ee_custom_abi.h` de PS2-NANA-decomp; replicar en runtime |
| GS/VU instrucciones | Primero stubs; luego backend Vulkan real (Fase 4) |
| Audio RWA | Decodificar frames 16-byte ADPCM; reproducir vía miniaudio |
| PSS video | Saltar inicialmente; luego integrar libav/ffmpeg para MPEG-2 + ADX |

---

## FASE 3 — Vertical Slice Jugable (Menú + Una Escena en Español)

### 3.1 Renderizador GS/VU (Vulkan)
- **Opción A:** `paraLLEl-GS` (Vulkan, usado en halogen) — maduro, probado.
- **Opción B:** `gs` de `ps2kit` (software rasteriser + Vulkan path) — más control.
- **Opción C (ELEGIDA para el vertical slice, ADR-010):** Escribir backend mínimo propio (solo lo que Nana usa: sprites 2D, texto, blending, sin 3D complejo). Migrar/evaluar A o B si aparece algo no soportado.

**Nana es 2D/visual novel:** principalmente **sprites, backgrounds, texto, transiciones, blending alpha**. No requiere VU1 microcode complejo. Prioridad: `GIF` path 2 (VIF1 → GIF directo) para sprites; `VU0` macro mode para transformaciones 2D.

**Hitos gráficos:**
1. Frame en blanco → clear + present.
2. Dibujar un quad texturado (logo Konami / opening).
3. Renderizar texto con fuente propia (atlas dinámico).
4. Blending aditivo/alpha para transiciones (fade in/out).
5. Sincronía VBlank (60 Hz NTSC) → frame pacing.

### 3.2 Audio completo
- **SPU2 / RWA.IRX:** El juego usa driver Konami `RWA.IRX` (no SPU2 estándar).
- **Formato RWS:** frames ADPCM de 16 bytes (byte[1] = 0x02 constante), sin TOC.
- **Tablas en ELF:**
  - `g_VoiceBankTable` @ `0x001F6070` — 25 bancos × 500 líneas = 12 311 voces.
  - `BGM_table` @ `0x001F5E5C` — 30 entradas BGM.
- **Implementación:**
  - Decodificador ADPCM propio (basado en VAG/PS-ADPCM).
  - Cargar `RWAV/V###.RWS` y `RWAB/BGM_###.RWS` desde ISO a demanda.
  - Mezclador estéreo 48 kHz → miniaudio / WASAPI.
  - `Voice__Play(id)` → buscar banco → stream archivo → decodificar en hilo audio.

### 3.3 Input y UI
- Mapeo: `DualShock 2` → `XInput` / `Teclado`.
- Vibración: `Pad__SetOutputs` → `XInputSetState` (motor fuerte/débil).
- Menú debug (Dear ImGui): selector de escena, visor de memoria, logs.

### 3.4 Integración de traducción
- Cargar `translation/workspace/dialogues_compiled.bin` (formato binario rápido) en runtime.
- Hook en función que renderiza texto (identificada en decomp: `Message__Draw` o similar).
- Sustituir string SHIFT-JIS por UTF-8 → atlas de glifos → draw.
- Manejar códigos de control: espera, velocidad, nombre personaje, choices, voice ID.
- **Prueba:** escena `evt_001` (opening) con 10–20 líneas traducidas.

### 3.5 Criterios de aceptación del Vertical Slice
- [ ] `nana_pc.exe` arranca sin PCSX2/Play!.
- [ ] Carga `Nana.iso` proporcionada por usuario (ruta CLI o diálogo).
- [ ] Muestra logo Konami / opening movie (PSS o saltado).
- [ ] Llega al menú principal (Start, Load, Options, Gallery).
- [ ] Permite iniciar nueva partida.
- [ ] Juega la **primera escena narrativa** (evt_001) con:
  - [ ] Texto en español neutro legible.
  - [ ] Fuente con acentos y `ñ ¿ ¡`.
  - [ ] Saltos de línea y áreas de diálogo correctos.
  - [ ] Voces japonesas sincronizadas.
  - [ ] Transiciones (fade) funcionando.
  - [ ] Input responde (avanzar texto, menú choices).
- [ ] Comparación visual lado a lado con Play! (capturas automáticas).
- [ ] 60 FPS estables en hardware medio (GTX 1060 / RX 580 / iGPU moderna).

---

## FASE 4 — Juego Completo

### 4.1 Cobertura de overlays y modos
| Overlay / Módulo | Función | Estado |
|---|---|---|
| `SHOP2R` | Tienda / customización | |
| `JOBFND2R` | Minijuego búsqueda empleo | |
| `CHMAKE` | Character maker | |
| `CLOTHES2` | Ropa / vestuario | |
| `INTERIOR` | Fondos interiores | |
| `MISC_BG` | Fondos misceláneos | |
| `ROLL` | Créditos / ending roll | |
| `SELECT2` | Selección capítulo / personaje | |
| `SHIFTBG` | Transiciones de fondo | |
| `TITLE` | Pantalla título | |
| `UI_WIN` | Ventanas UI | |
| `WORK` | Work / juego principal | |
| `ACCE`, `MEMOCA`, `EPI_TXT` | Accesorios, memory card, episodios | |

Cada overlay:
1. Cargar MWo3 en `0x00B7F800`.
2. Resolver relocations.
3. Llamar entry point (exportado en tabla del overlay).
4. Verificar que no pisa memoria del ELF principal.

### 4.2 Capítulos, rutas y elecciones
- Identificar máquina de estados de historia (`Scene__Update`, `Mode__Update`).
- Mapear flags/banderas de decisiones → rutas (Nana O / Nana K / otras).
- Probar **todas las rutas** con saved games de referencia (Play! exporta memory cards `.ps2`).

### 4.3 Minijuegos y sistemas auxiliares
- Búsqueda de empleo (simulación stats).
- Character maker (sprites compuestos).
- Tienda / guardarropa.
- Gallery / extras (CGs, música, voces desbloqueables).

### 4.4 Vídeos PSS y subtítulos
- `RWA/OPMV.PSS` → MPEG-2 + ADX audio.
- Opciones:
  - Reproducir con `libavcodec` / `ffmpeg` en hilo separado → textura Vulkan.
  - Extraer frames offline → texturas + audio ADPCM → reproducir nativo.
- Subtítulos: superponer líneas traducidas sincronizadas (timestamps de PSS o cues en script).
- **Decisión vertical slice (ADR-007 actualizado):** el fallback «saltar vídeo» es aceptable; la reproducción real con ffmpeg de carga dinámica queda para después del vertical slice.

### 4.5 Guardado nativo
- Formato propio (JSON / sqlite / binario) con versión.
- Compatibilidad opcional: leer `.ps2` memory card de Play!/PCSX2 (formato conocido).
- Auto-guardado en decisiones clave + guardado manual en menú.
- **Decisión (ADR-008 actualizado):** prioridad formato nativo JSON para el vertical slice; compat `.ps2` después.

### 4.6 Mejoras de PC (post-equivalencia)
- Resolución nativa (1080p, 1440p, 4K) + escalado entero / FSR.
- Panorámico 16:9 (letterbox original 4:3 → expandir backgrounds si arte lo permite).
- Filtros: CRT, scanlines, bilinear, nearest-neighbor.
- Re-mapeo completo de teclado/mando.
- Velocidad de texto configurable, auto-advance, log de diálogo.
- Saltar escenas ya vistas (skip read).
- Capturas de pantalla / compartir.

---

## FASE 5 — Traducción Completa y QA

### 5.1 Alcance estimado
- Scripts principales: ~15 000–25 000 líneas (visual novel largo).
- Menús, UI, items, system messages: ~2 000 líneas.
- **Total:** ~20 000–30 000 entradas.

### 5.2 Flujo de trabajo
1. **Extracción completa** → `translation/workspace/` (JSON por archivo).
2. **Pre-traducción automática** (opcional): MT (DeepL, Google, local LLM) + glosario → borrador.
3. **Traducción humana** — por capítulos/archivos, con contexto (capturas, voice ID, personaje).
4. **Revisión cruzada** — segundo par de ojos, consistencia terminológica, tono.
5. **Inserción y build** → `nana_pc.exe` + assets de texto.
6. **QA jugado** — *playthrough* completo por ruta, logging de:
   - Desbordes de texto (overflow).
   - Fuentes faltantes (glifos no cubiertos).
   - Choques de código de control.
   - Desincronización voz/texto.
   - Errores de encoding (mojibake).
7. **Corrección y repetición** hasta 0 issues críticos.

### 5.3 Herramientas de QA
```bash
# Verificar cobertura (implementado)
python3 tools/translate_coverage.py --workspace translation/workspace
python3 tools/translate_coverage.py --workspace translation/workspace \
  --csv out/coverage.csv --min-coverage 100 --require-complete

# Detectar overflows (implementado; métricas TTF/OTF, informe JSON + CSV opcional)
python3 tools/translate_check_overflow.py --workspace translation/workspace --font assets/fonts/noto_sans_jp_regular.ttf --max-width 580
python3 tools/translate_check_overflow.py --workspace translation/workspace \
  --font assets/fonts/noto_sans_jp_regular.ttf --font-size 24 --max-width 580 \
  --max-lines 3 --csv out/overflow.csv

# Compilar y validar el catálogo de traducción para el runtime (ADR-004)
python3 tools/translate_insert.py --workspace translation/workspace
python3 tools/translate_insert.py --workspace translation/workspace \
  --check --strict --require-complete
```

### 5.4 Glosario base (ejemplo)
```yaml
# translation/glossary.yml
NANA_O: "Nana (Osaki)"        # Nana Osaki
NANA_K: "Nana (Komatsu)"      # Nana Komatsu
HACHI: "Hachi"                # Apodo de Nana K.
REN: "Ren"
TAKUMI: "Takumi"
SHOJI: "Shoji"
NOBU: "Nobu"
YASU: "Yasu"
BLACK_STONES: "Black Stones"
TRAPNEST: "Trapnest"
```

---

## FASE 6 — Empaquetado, Distribución y Documentación

### 6.1 Instalador / Release
- **Portable:** ZIP con `nana_pc.exe`, `assets/`, `shaders/`, `fonts/`, `README.txt`, `LICENSES.txt`.
- **Instalador opcional:** Inno Setup / NSIS (asociar `.iso`, crear accesos directos).
- **Actualizaciones:** GitHub Releases + auto-updater (opcional).

### 6.2 Documentación de usuario
- `README.md` — cómo jugar: "Arrastra tu `Nana.iso` al ejecutable o usa `--iso ruta`".
- `CONTROLS.md` — mapeo default + cómo cambiarlo.
- `TROUBLESHOOTING.md` — errores comunes, logs, Vulkan validation layers.
- `TRANSLATION.md` — créditos traductores, cómo reportar erratas.

### 6.3 Cumplimiento legal
- **Ningún asset del juego en el repo ni en releases.**
- **Proyecto personal, sin distribución de binarios ni assets (ADR-011):** el repositorio de código en GitHub es público únicamente como fuente (código, docs y herramientas), sin releases, binarios ni assets del juego; se simplifican obligaciones de distribución, pero se mantiene higiene de licencias y avisos.
- Código propio: **MIT**.
- PS2Recomp runtime (GPL-3.0): al no distribuirse, no se exige aislamiento DLL ni liberar el port; documentado en `LICENSES.txt`/`NOTICE`.
- `LICENSES.txt` con todas las licencias de terceros.
- `NOTICE` con copyrights.

### 6.4 CI/CD (GitHub Actions)
```yaml
# .github/workflows/ci.yml
on: [push, pull_request]
jobs:
  build-windows:
    runs-on: windows-latest
    steps:
      - uses: actions/checkout@v4
        with: { submodules: recursive }
      - name: Setup MSVC + CMake + Ninja + Vulkan SDK
        uses: ./.github/actions/setup-build-env
      - name: Configure
        run: cmake --preset=release
      - name: Build
        run: cmake --build build/Release --parallel
      - name: Unit tests
        run: ctest --test-dir build/Release --output-on-failure
      - name: Upload artifact
        uses: actions/upload-artifact@v4
        with: { name: nana-pc-windows, path: build/Release/nana_pc.exe }
```

---

## CRONOGRAMA ESTIMADO (orientativo)

| Fase | Hitos | Duración estimada |
|---|---|---|
| 0. Entorno | Tools, WSL2, REA, Ghidra, repo, submódulos | 1–2 semanas |
| 1. Reconocimiento + Textos | ISO探索, ELF/overlay analysis, extractor textos, pipeline traducción | 3–4 semanas |
| 2. Viabilidad nativa | PS2Recomp → C++, runtime mínimo, headless boot, difftest | 4–6 semanas |
| 3. Vertical Slice | GS/Vulkan 2D, audio RWS, input, 1 escena traducida jugable | 6–8 semanas |
| 4. Juego completo | Todos overlays, capítulos, rutas, minijuegos, vídeo, guardado | 12–20 semanas |
| 5. Traducción + QA | Extracción total, traducción, revisión, playthroughs, fixes | 8–16 semanas (paralelo F4) |
| 6. Release | Empaquetado, docs, CI, legal, primer release | 2–3 semanas |
| **Total** | **Proyecto completo** | **~9–14 meses** |

> **Nota:** La traducción (Fase 5) puede avanzar en paralelo desde Fase 1. El cuello de botella técnico suele ser Fase 2–3.

---

## RIESGOS Y MITIGACIONES

| Riesgo | Probabilidad | Impacto | Mitigación |
|---|---|---|---|
| PS2Recomp no compila / genera código incorrecto para este ELF | Media | Alto | Tener `ps2kit` y decompilación manual como plan B; aislar subsistemas problemáticos |
| Overlays MWo3 con relocations complejas / código auto-modificante | Media | Alto | Analizar todos los overlays en Fase 1; escribir cargador robusto con validación |
| GS/VU: Nana usa paths no soportados por backend elegido | Baja–Media | Medio | Empezar con software rasteriser (ps2kit) para validar lógica; migrar a Vulkan después |
| Audio RWA: formato ADPCM propietario no estándar | Media | Medio | Reverse engineering del driver `RWA.IRX` en Ghidra; frames 16-byte son pista fuerte |
| Texto: códigos de control no documentados rompen reinserción | Media | Medio | Round-trip test temprano (Fase 1.6); formato intermedio con metadatos completos |
| Traducción: volumen grande, pocos revisores | Alta | Medio | Glosario + TM + MT-assisted draft; dividir por capítulos; QA automatizado |
| Legal: DMCA / takedown por distribuir assets accidentalmente | Baja | Crítico | `.gitignore` estricto, CI que falla si detecta extensiones de assets, revisión manual pre-release |
| BIOS/ISO: usuario no sabe proveer su copia | Media | Bajo | Documentación clara, drag-and-drop, auto-detección en carpetas comunes |

---

## DECISIONES TÉCNICAS CLAVE (ADRs)

| ADR | Decisión | Justificación |
|---|---|---|
| ADR-001 | Runtime en C++20, Windows x64 primero | Ecosistema maduro, Vulkan, toolchain estable |
| ADR-002 | PS2Recomp para código EE, decomp manual para subsistemas críticos | Velocidad inicial + control donde importa |
| ADR-003 | Play! como referencia dinámica (sin BIOS) | Legal, funcional para Nana (playable), cross-platform |
| ADR-004 | Traducción externa UTF-8, hook en render de texto | Separación código/datos, reutilizable en parche ISO |
| ADR-005 | Fuente Noto Sans JP (OFL) + **atlas dinámico en runtime (confirmado)** | Cobertura latina + kana, licencia permisiva, escalable |
| ADR-006 | Audio: miniaudio (MIT) + decodificador ADPCM propio | Sin dependencias pesadas, control total del formato RWS |
| ADR-007 | Vídeo: ffmpeg (LGPL) carga dinámica opcional; **vertical slice salta vídeo (confirmado)** | Evitar LGPL en binario principal; desbloquea Fase 3 |
| ADR-008 | Guardado: **formato propio JSON primero**, compat opcional `.ps2` después (confirmado) | Simplicidad, versionado, portabilidad |
| ADR-009 | Licencia del port: MIT propio + GPL-3.0 documental por PS2Recomp runtime | Sin distribución no aplica copyleft; avisos conservados |
| ADR-010 | **Backend GS del vertical slice: propio mínimo (Opción C)** | Nana es 2D (sprites/blend/texto); menor integración, más rápido de validar |
| ADR-011 | **Proyecto personal, sin distribución de binarios ni assets** (licencia/privacy relaxed); repo de código público source-only, sin releases | Uso propio; sin release público de binarios ni assets; obligación copyleft práctica no aplica al no distribuir ejecutables |
| ADR-012 | **Gestión con agentes: OpenCode + ECC con config de proyecto (`opencode.json` + `AGENTS.md`)** | `instructions` del proyecto sustituye al global y precarga solo skills relevantes; catálogo ECC global disponible bajo demanda |
| ADR-013 | **CI: build local primero; GitHub Actions (windows-latest) después** | Remote GitHub ya configurado; validar toolchain local antes |

---

## PRÓXIMOS PASOS INMEDIATOS (esta semana)

1. [x] Crear repositorio `nana-pc` con estructura de §0.2 y `.gitignore` (2026-12-19; remote GitHub `ReyXD-cu/NanaPort` ya conectado).
2. [x] Instalar herramientas en Windows y WSL2 (§0.3) — 2026-12-19: VS Professional 2026 18.2 (MSVC 19.50.35723), CMake 4.1.1, Ninja 1.12.1, Windows SDK 10.0.26100.0, Vulkan SDK 1.4.370.0, Python 3.13.17, 7-Zip 26.06, OpenJDK 21, Node.js 26.13.1; WSL2 con Ubuntu 26.04.1 LTS. Pendientes en WSL: Node, REA, Ghidra, Rizin (resueltos en el punto 3).
3. [x] Configurar REA + Ghidra + Emotion Engine Reloaded en WSL2 (§0.4) — 2026-12-20: Node 22.24.0, REA 7.2.0, OpenJDK 25.0.5.1, Ghidra 12.2, EE Reloaded v2.1.39, Rizin 0.9.1 + rz-ghidra 0.9.0, venv `/opt/nanaport-venv` (capstone, lief, pyelftools); provider `ghidra` sano y ELF importado como `r5900:LE:32:default`.
4. [x] Verificar hash de la ISO (§0.5) — confirmado 2026-12-19: `4491920966F6CC5412AB5E58D01E4BA7EABB1FC4E677C7D58254D3FAE8120419`.
5. [x] Clonar submódulos (§0.6) — 2026-12-19: `PS2Recomp@a25c97a`, `ps2kit@f88f20d`, `PS2-NANA-decomp@cc61eb5`, `ghidra-emotionengine-reloaded@4c787f8`; los 4 públicos, activos y con licencia verificada (ver `third_party/README.md`).
6. [x] Extraer ELF + overlays + NKP de muestra (§1.2) — 2026-12-19/20: `extracted/` con `SLPM_659.14`, los 7 `OVL/*.BIN` y 18 NKP (incluidos anidados); catálogo completo de `STORY/ALLSC.NKP` (1092 paquetes) en `out/allsc_catalog.json`.
7. [x] Ejecutar análisis ELF básico (§1.3) y volcar función map a CSV — `tools/elf_analyze.py` + `tools/functions_csv.py` → `out/functions.csv` (2348 funciones de `PS2-NANA-decomp`).
8. [x] Escribir `tools/parse_nkp.py` y `tools/parse_mwo3.py` basados en docs de PS2-NANA-decomp — más `parse_cg.py` e `iso_explore.py`; formatos verificados y documentados en `docs/formats.md`.
9. [x] Probar extracción de un `.cg` y visualizar Shift-JIS → UTF-8 — validados los 1092 scripts (441 696 líneas, 148 241 cadenas, 0 errores de parseo/CP932).
10. [x] Definir formato JSON de línea de diálogo y escribir `translate_extract.py` esqueleto — esquema 1 e implementación completa: 148 241 registros, 1092 scripts, validación FAT ↔ ALLSC sin discrepancias y `extract_report.json` (0 errores).
11. [x] Implementar exportación editable del workspace — `tools/translate_export.py` (CSV/PO gettext, filtros por capítulo/rol, salida atómica UTF-8/LF) con 10 tests; `translation/workspace/README.md` reconciliado con el esquema 1.
12. [x] Implementar extracción de cadenas UI CP932 — `tools/extract_ui_strings.py` (ELF + overlays MWo3, punteros LE32, clústeres, JSON/JSONL/CSV/TSV) con 14 tests; ELF 612 candidatas (578 fuertes exportadas) y 7 overlays 52 candidatas; documentado en `docs/formats.md` §7.
13. [x] Implementar el compilador/validador del catálogo de traducción (ADR-004) — `tools/translate_insert.py`: esquema 1, controles/ranuras/glifos `②`/`③`, consistencia de hablantes, `--check/--strict/--require-complete`, catálogo UTF-8 `es.json` + `insert_report.json`; 20 tests (159 en total); validado sobre los 148 241 registros reales (2,0 s, 0 errores). La ISO no se modifica.
14. [x] Implementar el informe de cobertura de traducción — `tools/translate_coverage.py`: recuentos por capítulo/rol/estado/comando/hablante, conflictos de estado, gates `--require-complete`/`--min-coverage`, informe JSON atómico + CSV por capítulo; 20 tests (179 en total); validado sobre 148 241 registros / 1 092 capítulos / 61 hablantes (2,3 s).
15. [x] Implementar la detección de desbordes de texto — `tools/translate_check_overflow.py`: métricas horizontales TTF/OTF con biblioteca estándar (`head`, `hhea`, `maxp`, `hmtx`, `cmap` 4/12; sin kerning/ligaduras), líneas por `\n`/`①ｎ`, tabulador = 4 espacios, ranuras/glifos `②`/`③`, glifos faltantes y controles inválidos; informe JSON atómico + CSV opcional; 62 tests (241 en total); validado sobre 148 241 registros reales (0 traducidos), una muestra local traducida (100 registros, 100 `line_overflow` con Arial 24 px / 580 px) y Noto Sans JP local (`out/noto_phase1_validation.txt`, cobertura PASS; `out/overflow_report_empty_noto.json`).
16. [x] Cerrar el mapa canónico de funciones — `tools/compare_functions.py` + `tools/ghidra/` (`ExportNanaFunctions/Symbols/Listing.java`): Ghidra 12.2 + EE Reloaded (2 692 funciones) + 583 suplementos verificados en huecos (595 candidatos: 576 conservados, 3 divididos en 7, 16 rechazados) = 3 275 funciones canónicas con 0 solapamientos/duplicados; validación de rangos/duplicados/overlaps y fusión con `--supplements`; 10 tests nuevos (263 en total); documentado en `docs/formats.md` §2.1 y `tools/README.md`.
17. [x] Documentar la semántica de runtime de controles y diálogo (criterio 2 de cierre de Fase 1) — tokenizers T1/T2/T3, renderers, parser de literales con ranuras `0x7C8DE0`, typewriter y tabla de hablantes; `②`/`③`/`④` son glifos T1 ordinarios (`②`/`③` presentes en el corpus, `④` ausente); `docs/formats.md` §6 y comentarios de `parse_cg.py`/`translate_extract.py`.
18. [x] Identificar `.nkf`/`.nkt`/`.tmf`/`.txt`/`.bin` con evidencia y huecos explícitos (criterio 3) — contenedores `NF2\x1A`/`NKT\x1A` de 5 secciones, `.tmf` selectores pequeños y `.txt`/`.bin` tablas de punteros/IDs; payload interno sin decodificar y sin parser inventado; discrepancia con la etiqueta upstream «Dialog / Config» documentada en `docs/formats.md` §4 y §8.
19. [x] Descargar y validar Noto Sans JP y métricas de diálogo (criterio 4) — TTF estático `wght=400` local ignorado en `assets/fonts/noto_sans_jp_regular.ttf` (5 766 828 B), cobertura PASS (0 glifos faltantes en 148 241 registros; 1 753 codepoints japoneses), anchos del japonés a 24 px documentados; `--font-size 24`/`--max-width 580`/`--slot-width 0` provisionales hasta medir el cuadro real en Fase 2/3 (`assets/fonts/README.md`, `tools/README.md`, `translation/workspace/README.md`).
20. [x] Cerrar Fase 1 (criterios 1–4) — documentación sincronizada y verificada (263 tests en `pytest tests/tools`; comparación del mapa canónico sin cambios: 3 275 funciones, 0 solapamientos); sin crear `CMakeLists.txt`/`src/` hasta iniciar Fase 2.

### Decisiones confirmadas 2026-12-19

- **Licencia (ADR-009/011):** proyecto personal y no distribuido → sin aislamiento DLL ni obligaciones de release; avisos de licencia conservados.
- **Backend GS (ADR-010):** Opción C (backend mínimo propio) para el vertical slice.
- **Vídeo PSS:** fallback «saltar vídeo» aceptado para el vertical slice; ffmpeg dinámico después.
- **Fuente (ADR-005):** atlas dinámico en runtime con Noto Sans JP.
- **Guardado (ADR-008):** formato nativo JSON primero; compat `.ps2` después.
- **CI (ADR-013):** build local primero; GitHub Actions después.
- **ECC/OpenCode (ADR-012):** config de proyecto `opencode.json` + `AGENTS.md` con skills ECC relevantes.

---

## CONTACTO Y COLABORACIÓN

- **Issues:** GitHub Issues del repo `nana-pc` (plantillas: Bug, Translation, Reverse Engineering, Feature).
- **Discusiones técnicas:** GitHub Discussions / Discord del proyecto (por crear).
- **Traducción:** Hoja de cálculo compartida / Weblate / Crowdin (cuando haya volumen).
- **Revisión legal:** Consultar a abogado especializado en preservación de software / fair use antes de release público.

---

*Documento vivo. Actualizar con cada hito completado y decisión nueva. Última revisión: 2026-12-24.*
