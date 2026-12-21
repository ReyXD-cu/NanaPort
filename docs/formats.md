# Formatos verificados de Nana (PS2)

Evidencia obtenida el 2026-12-19/20 sobre la copia local de `Nana.iso`
(SHA-256 `4491920966F6CC5412AB5E58D01E4BA7EABB1FC4E677C7D58254D3FAE8120419`).
Solo se documentan estructuras, tamaños y recuentos; **ningún asset del juego
se versiona**. Los enteros son little-endian salvo indicación expresa (`BE`).
Este documento prevalece sobre notas genéricas de referencia cuando difieren.

## Herramientas relacionadas

| Herramienta | Uso |
|---|---|
| `tools/iso_explore.py` | Leer/listar/extraer la ISO en solo lectura y verificar SHA-256 |
| `tools/elf_analyze.py` | Cabecera, segmentos, secciones, `$gp`, strings y rastros de código del ELF |
| `tools/functions_csv.py` | Aplanar el mapa Rizin de 2 348 funciones a CSV |
| `tools/parse_mwo3.py` | Cabecera de overlays `OVL/*.BIN` y cruce con huecos del ELF |
| `tools/parse_nkp.py` | Inspeccionar/extraer NKP (planos, anidados o FAT embebida en ELF) |
| `tools/parse_cg.py` | Decodificar/parsear scripts `.cg` y separar controles de texto |
| `tools/translate_extract.py` | Extraer los diálogos de `STORY/ALLSC.NKP` a JSON/JSONL con informe |
| `tools/translate_export.py` | Exportar el workspace a CSV o PO gettext editables |

Los datos extraídos y los informes JSON van a directorios ignorados (`out/`,
`extracted/`, `work/`). Las pruebas usan exclusivamente datos sintéticos.

## 1. Imagen ISO 9660

- Se admite ISO 9660 plano de 2048 bytes por sector (formato de la ISO de Nana)
  y volcados `MODE1/2352` o `MODE2/2352` sin CUE.
- Detección: sector 16 con `CD001` en `+1..+5` (plano), o cabecera de 12 bytes
  `00 FF*10 00` + modo en `+15` (MODE2 → datos de usuario en `+24`; MODE1 →
  `+16`).
- El volumen de Nana expone `SYSTEM.CNF` con `BOOT2 = cdrom0:\SLPM_659.14;1`,
  `VER = 1.01`, `VMODE = NTSC`.
- `tools/iso_explore.py` abre la imagen en `rb`, nunca la modifica, y rechaza
  rutas de extracción vacías, absolutas, con `..` o `:`.

## 2. ELF principal (`SLPM_659.14`)

| Campo | Valor verificado |
|---|---|
| Tamaño | 4 864 752 bytes |
| Clase / endianness | ELF32, little-endian, `e_type=2`, `e_machine=8` (MIPS R5900) |
| `e_flags` | `0x20924000` |
| Entry point | `0x00100008` |
| `$gp` (`.reginfo`) | `0x005AB270` |
| Compilador (`.comment`) | `MW MIPS C Compiler (2.4.1.01)` / `PlayStation2` |
| Símbolos (`.symtab`) | 0 (stripped) |

- Segmento `PT_LOAD` principal: offset `0x180`, `vaddr 0x00100000`,
  `filesz 0x04A3680`, `memsz 0x0A7F800` (~6 MB de BSS contigua).
- Hay 8 segmentos `PT_LOAD` de relleno (`filesz=0`) en `vaddr 0x00B7F800`
  reservados para overlays, más un segmento RW vacío en `0x01A7F900`.
- `elf_analyze.py` cuenta 28 258 `jal`, 3 297 `jr $ra` y 2 062 `addiu sp,sp,-N`
  en segmentos ejecutables; 32 405 strings imprimibles, 2 790 de interés
  (nombres de assets, IRX, símbolos `sce*`/`PsII*`, etc.).

## 3. Overlays Metrowerks (`MWo3`, `OVL/*.BIN`)

Cabecera de 0x40 bytes:

| Offset | Tipo | Campo |
|---|---|---|
| `+00` | `char[4]` | Magic `MWo3` |
| `+04` | `u32` | Número de overlay (1-based) |
| `+08` | `u32` | Dirección de carga (`0x00B7F800` en los 7 de Nana) |
| `+0C` | `u32` | Tamaño de `.text` |
| `+10` | `u32` | Tamaño de `.data` |
| `+14` | `u32` | Tamaño de `.bss` |
| `+18` | `u32` | Inicio de `.bss` (= `load + 0x40 + text + data`) |
| `+1C` | `u32` | Inicio de `.bss` repetido (debe coincidir con `+18`) |
| `+20` | `char[32]` | Nombre original del archivo (NUL-terminado, latín-1) |

Invariantes: `file_size == 0x40 + text_size + data_size`; el archivo completo
(cabecera incluida) se carga en `load`, `.text` empieza en `load + 0x40` y
`.bss` ocupa `load + 0x40 + text + data` durante `bss_size` bytes.

| Archivo | # | `.text` | `.data` | `.bss` | `memsz` |
|---|---:|---:|---:|---:|---:|
| `clothe2R.bin` | 6 | `0x8BC0` | `0x980` | `0x1EC00` | `0x28180` |
| `endingR.bin` | 2 | `0x21C0` | `0x42BC80` | `0x180` | `0x42E000` |
| `jobfnd2R.bin` | 7 | `0x1DC0` | `0x900` | `0x200` | `0x2900` |
| `myroomR.bin` | 5 | `0x6340` | `0x10EF00` | `0x15F00` | `0x12B180` |
| `shop2R.bin` | 8 | `0x38C0` | `0x500` | `0x9700` | `0xD500` |
| `statusR.bin` | 3 | `0x3240` | `0x1D4100` | `0x200` | `0x1D7580` |
| `workingR.bin` | 4 | `0x39C0` | `0x157480` | `0x180` | `0x15B000` |

Los 7 overlays son consistentes y sus `memsz` coinciden con 7 de los 8 huecos
del ELF. El hueco `vaddr 0x00B7F800`, `memsz 0x00F00100` no coincide con
ningún overlay presente en `OVL/` (pendiente de identificar).

## 4. Paquetes NKP (`NKP\x1A`)

Cabecera de 16 bytes:

| Offset | Tipo | Campo |
|---|---|---|
| `+00` | `char[4]` | Magic `NKP\x1A` |
| `+04` | `u32` | Tamaño total del paquete |
| `+08` | `u32` | Flags (0 observado) |
| `+0C` | `u32` | Número de entradas (`count`) |

- Índice en `+0x10`: `count` pares `{ u32 name_offset, u32 data_offset }`,
  ambos offsets **absolutos desde el inicio del paquete**.
- `name_offset` apunta a una cadena NUL-terminada dentro del paquete (no es un
  id). El pool de nombres queda entre el índice y el primer `data_offset`.
- `data_offset` apunta al blob de datos. El **span** de una entrada es
  `data_offset(siguiente) - data_offset(actual)` y, para la última,
  `size - data_offset`. El span incluye el padding de alineación (habitual
  `0x800`).
- Una entrada puede ser a su vez un paquete NKP anidado (su blob empieza por
  `NKP\x1A`, a menudo con extensión `.nkp`). `parse_nkp.py` los recorre con
  límite de profundidad y extrae las hojas preservando el span exacto.

### FAT embebida en el ELF

`SLPM_659.14` contiene en `vaddr 0x39B380` (offset de archivo `0x29B500`) una
FAT NKP de `STORY/ALLSC.NKP`: cabecera + índice + pool de nombres, con
`count=1092` y `size=0x625D7800` (tamaño del contenedor externo de 1,65 GB).
Los offsets del índice apuntan al `ALLSC.NKP` externo, no al ELF. Con
`parse_nkp.py --elf --data ALLSC.NKP` se cruza la FAT contra el contenedor y
se valida que cabecera, número de entradas, nombres, `data_offset` y spans
coinciden.

### Catálogo completo de `STORY/ALLSC.NKP`

Verificado sobre los 1092 paquetes externos, 0 errores:

- 1092 entradas NKP de primer nivel; cada una contiene un `.cg` y metadatos
  (paquetes `evt_*.nkp` con `.nkf`, `.nkt` y opcionalmente `.vag`).
- Hojas internas totales por extensión: `.nkt` 11 789, `.nkf` 7 347,
  `.txt` 2 184, `.bin` 2 184, `.cg` 1 092, `.vag` 728, `.tmf` 77.

### Tipos de hoja reconocidos

| Tipo | Evidencia | Estado |
|---|---|---|
| `.cg` | Texto CP932 con CRLF y padding NUL final (ver §6) | Decodificado y parseado |
| `NKT\x1A` (`.nkt`) | `+04 u32 total == span`; tabla de 5 pares `(offset, size)` en `+10..+38`; primera sección en `0x40`; la última termina en `total` | Contenedor validado; contenido interno sin decodificar |
| `NF2\x1A` (`.nkf`) | 16 bytes iniciales (`+04..+0F` a cero); 5 pares `(offset, size)` en `+10..+38`; `+3C` a cero; la última sección termina en el tamaño del blob | Contenedor validado; contenido interno sin decodificar |
| `VAGp` (`.vag`) | Cabecera estándar PS2 de `0x30` bytes; `u32 BE` en `+0C` = tamaño de datos; `0x30 + data_size == span` (54/54 en `RWA_SE1.NKP`) | Cabecera validada; audio ADPCM pendiente de decodificador |
| `.tmf` | 16 bytes: `02 01 00 00` + 12 ceros (interior) o `01 02 00 00` + 12 ceros (título) | Sin decodificar |
| `.txt` / `.bin` | En `WORK`/`EPI` anidados son blobs binarios pequeños (16–32 bytes), no texto plano; algunos `.bat` sí son texto | Metadatos sin decodificar |

## 5. Relación de formatos de audio/vídeo en disco

- `RWA_SE1.NKP` contiene 54 entradas `VAGp` (efectos de sonido) y un blob de
  metadatos; cada VAG cumple la regla de tamaño anterior.
- El ELF referencia `RWAV/V###.RWS` (voces), `RWAB/BGM_###.RWS` (música) y
  `RWA/OPMV.PSS` (vídeo opening). El formato `.RWS` (ADPCM de frames de 16
  bytes) y `.PSS` (MPEG-2/ADX) se abordarán en fases posteriores.

## 6. Scripts narrativos `.cg`

- Texto plano **CP932 (Shift-JIS)**, sin cabecera binaria; líneas CRLF; una
  orden por línea; indentación con tabuladores; `//` inicia comentario.
- Padding de bytes NUL al final hasta el span del paquete (se descarta para
  calcular el tamaño lógico).
- Etiquetas: `@NOMBRE` (p. ej. `@LL_IF_000`, `@LL_UFUNC_NNN`).
- Órdenes: palabra clave + argumentos. Argumentos posibles: cadenas `"..."`
  (sin escapes), grupos equilibrados `( ... )` y átomos sueltos (números,
  registros `R0`/`G0`, etiquetas `@...`, etc.).

Ejemplo sintético (no procede del juego):

```text
// comentario
EXECMODE ( 0 )
MSGN 123 "Personaje" "Primera línea①ｎSegunda línea②"
IF R0 JMP @LL_IF_000
```

Formas verificadas de las órdenes con cadenas:

- `MSGN <id> "<personaje>" "<texto>"`
- `MSG ( 0 ) "<texto>"`
- `MSGD <id> ( G0 ) "<texto>"`
- `TELSELMSGN ( 0 ) <id> "<texto>"`
- `EVTSELMSGN ( 3 ) ( 1 ) <id> "<personaje>" "<opción1>" "<opción2>" ...`

### Controles de texto observados

| Secuencia | Significado observado | Recuento en los 1092 scripts |
|---|---|---:|
| `①ｎ` (U+2460 + U+FF4E) | Salto de línea del mensaje | 35 483 |
| `①Ｓ１`..`①Ｓ３` (U+2460 + U+FF33 + dígito fullwidth) | Marcador de sustitución/ranura | 137 (65/60/12) |
| `②` (U+2461) | Marcador suelto; semántica de runtime sin confirmar | 1 090 |
| `③` (U+2462) | Marcador suelto; semántica de runtime sin confirmar | 378 |
| `①` aislado | Sin secuencia conocida; se conserva como texto literal | 1 |

`parse_cg.py` divide cada cadena en segmentos `text`, `line_break`, `slot` y
`marker`. Cualquier `①` que no vaya seguido de `ｎ` o de `Ｓ<1-3>` permanece
como texto literal. La semántica exacta de `②`, `③` y de las ranuras `Ｓx`
requiere localizar las funciones de render en el ELF (fases posteriores).

### Validación completa de los 1092 scripts

Ejecutada con `parse_cg.parse_cg_bytes` sobre los 1092 `.cg` extraídos de
`STORY/ALLSC.NKP` (script local `out/full_cg_validate.py`, informe
`out/cg_full_validation.json`, ambos ignorados):

| Métrica | Valor |
|---|---:|
| Scripts parseados | 1 092 / 1 092 (0 errores de parseo, 0 de CP932) |
| Bytes crudos / lógicos | 10 883 344 / 10 875 172 |
| Líneas totales | 441 696 |
| Líneas en blanco | 38 558 |
| Etiquetas (`@...`) | 77 530 |
| Órdenes (sentencias de comando) | 325 608 |
| Cadenas entrecomilladas | 148 241 |
| Ids `MSGN` distintos | 18 823 |
| Mnemónicos distintos | 72 observados (el parser no impone lista cerrada) |

Órdenes con más peso: `MSGN` 69 747, `JMP` 38 881, `OPE` 31 779, `EVTCH`
26 250, `CALL` 21 067, `RET` 18 733, `PUSH` 15 894, `POP` 14 877, `IF`
11 576, `WAIT` 8 503, `EVTFADE` 7 226, `EVTBG` 7 178. Las órdenes que portan
cadenas son `MSGN` 69 747, `EVTSELMSGN` 1 573, `MSG` 846, `TELSELMSGN` 24 y
`MSGD` 12.

### Extracción de diálogos (`translate_extract.py`)

`tools/translate_extract.py` lee la ISO por acceso aleatorio (nunca carga los
1,65 GB de ALLSC en memoria), localiza la FAT embebida en `SLPM_659.14`
(`vaddr 0x39B380`), la cruza con la cabecera de `STORY/ALLSC.NKP` y extrae un
registro por argumento de cadena. Resultado sobre la ISO real (2026-12-20):

| Métrica | Valor |
|---|---:|
| Paquetes / scripts | 1 092 / 1 092 |
| Scripts con errores | 0 |
| Registros de texto | 148 241 |
| `speaker` / `dialogue` / `option` / `message` | 71 320 / 69 783 / 6 292 / 846 |
| Validación FAT ↔ ALLSC | 1 092 entradas, 0 discrepancias |
| Tiempo (JSON) | ~4,7 s |

Cada registro del esquema 1 contiene `id`, `source_file`, `line_no`,
`offset` (absoluto del blob dentro de ALLSC), `command`, `role`,
`string_index`, `speaker_ref`, `japanese`, `segments`, `control_codes`,
`spanish`, `status`, `translator_notes` y `reviewer_notes`. El informe
`extract_report.json` añade recuentos por orden/rol/segmento/control,
hablantes, validación de la FAT y errores.

## 7. Pendientes de ingeniería inversa

- Contenido interno de `.nkf` (`NF2\x1A`), `.nkt` (`NKT\x1A`), `.tmf` y blobs
  de metadatos `.txt`/`.bin`.
- Semántica de runtime de `②`, `③`, `①Ｓx` y de las órdenes de diálogo
  (`MSGN`, `MSGD`, `EVTSELMSGN`, etc.) en las funciones de render del ELF.
- Decodificador ADPCM para `.RWS`/VAG y reproductor PSS/MPEG-2.
- Identificación del hueco de overlay `memsz 0x00F00100` sin correspondencia
  en `OVL/`.
- Símbolos/funciones: el mapa local de 2 348 funciones (generado en
  `out/functions.csv` a partir de la referencia Rizin de `PS2-NANA-decomp`)
  debe confirmarse con Ghidra/REA cuando termine la configuración de WSL2.
