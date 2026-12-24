# Formatos verificados de Nana (PS2)

Evidencia obtenida el 2026-12-19/24 sobre la copia local de `Nana.iso`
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
| `tools/compare_functions.py` | Cruzar Rizin con Ghidra y fusionar los suplementos verificados en el mapa canónico (valida rangos, duplicados y solapamientos) |
| `tools/parse_mwo3.py` | Cabecera de overlays `OVL/*.BIN` y cruce con huecos del ELF |
| `tools/parse_nkp.py` | Inspeccionar/extraer NKP (planos, anidados o FAT embebida en ELF) |
| `tools/parse_cg.py` | Decodificar/parsear scripts `.cg` y separar controles de texto |
| `tools/translate_extract.py` | Extraer los diálogos de `STORY/ALLSC.NKP` a JSON/JSONL con informe |
| `tools/translate_export.py` | Exportar el workspace a CSV o PO gettext editables |
| `tools/extract_ui_strings.py` | Extraer cadenas UI/menú CP932 del ELF y overlays con referencias y clústeres |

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

### 2.1 Mapa canónico de funciones

El mapa de referencia de `PS2-NANA-decomp` (Rizin, 2 348 funciones) se
reemplazó como base por el export de **Ghidra 12.2 + Emotion Engine Reloaded
v2.1.39** (importado como `r5900:LE:32:default`): **2 692 funciones**, 0
solapamientos, fin máximo `0x001C5EE8`. Sobre ese base se añadieron **583
funciones suplementarias** verificadas en los huecos del ELF (región de código
`0x00100000..0x001C5EE8`), formando un **mapa canónico de 3 275 funciones**
con 0 solapamientos y 0 duplicados.

- Los suplementos son 418 hojas, 87 stubs de `syscall`, 49 prólogos, 17
  «otros», 7 trampolines y 5 rutinas de excepción/syscall del kernel
  (`0x00118680..0x001189DC`): entrada de excepción, stub de transición,
  handler del `syscall` `0x54`, segunda entrada de excepción y dispatch; se
  documentan con direcciones/tamaños/evidencia en
  `tools/ghidra/function_supplements.json` y `.csv` (sin bytes ni código del
  juego). La tabla de `(id, puntero)` en `0x001C4D48..0x001C4E08` y los
  bloques de datos/relleno contiguos se rechazaron explícitamente (16
  candidatos datos/relleno/código inalcanzable) y otros 3 candidatos se
  reemplazaron por 7 entradas divididas; de los 595 candidatos iniciales se
  conservaron 576.
- `tools/compare_functions.py` valida los suplementos (rango, duplicados,
  solapamientos internos y contra Ghidra) antes de fusionar; `--supplements
  tools/ghidra/function_supplements.json` genera el informe canónico. Sobre el
  ELF real (Rizin 2 348 vs canónico 3 275): 1 868 entradas coinciden por
  dirección, 480 quedan solo en Rizin, 1 407 solo en el canónico, 1 349
  discrepancias de tamaño, 474 solapamientos Rizin y 0 del mapa canónico. Las
  293 entradas Rizin por encima de `0x001C5EE8` se rechazan por ser falsos
  positivos; `0x001000F0` es datos/arranque, no función.
- Única referencia directa sin resolver en los suplementos: `jal 0x000741E8`
  en `0x001C50D0` (llamada a kernel externo al ELF).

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
`.bss` ocupa `load + 0x40 + text + data` durante `bss_size` bytes. Por tanto,
un byte en el offset de archivo `off` tiene dirección virtual `load + off`;
confirmado con referencias absolutas del código (`lui`/`addiu`) a cadenas de
`MYROOMR` (offset `0x6AC0` → VA `0x00B862C0`), `SHOP2R` (`0x3D30` →
`0x00B83530`) y `JOBFND2R` (`0x26A0` → `0x00B81EA0`).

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

Evidencia de sondeo sobre 18 NKP extraídos (hojas `.nkf`, `.nkt`, `.tmf`,
`.txt`, `.vag`, `.bat`) y sobre `STORY/ALLSC.NKP` (`.bin`/`.txt`); los
recuentos completos de hojas están en el catálogo de §4.

| Tipo | Evidencia | Estado |
|---|---|---|
| `.cg` | Texto CP932 con CRLF y padding NUL final (ver §6) | Decodificado y parseado |
| `NKT\x1A` (`.nkt`) | 5 301/5 301 hojas válidas: `+04 u32 total == span`; 5 pares `(offset, size)` en `+10..+38`; primera sección en `0x40`; la última termina en `total`. Secciones 0/1/2 fijas de 16/256/80 B; sección 3 de 1 024 B (4 653) o 64 B (648); sección 4 de tamaño potencia de 2 (256 B ×1 142, 16 KiB ×1 086, 1 KiB ×704, 4 KiB ×555, 512 B ×448, 2 KiB ×369, 128 KiB ×339, 8 KiB ×237, ...); valores de píxel 0..255; 650 de las 4 653 con sección 3 de `0x400` tienen canal alfa `4n+3=0x80` en las 256 entradas; 107 carreras de kana ≥3 (todas falsos positivos) | Contenedor validado; payload sin decodificar |
| `NF2\x1A` (`.nkf`) | 926/926 hojas válidas: `+04..+0F` a cero; 5 pares `(offset, size)` en `+10..+38`; `+3C` a cero; primera sección en `0x40`; la última termina en el tamaño del blob. La sección final contiene un nombre ASCII en 915/926 (p. ej. `clo_005a0001`), bytes de `float 1.0` en 926/926 y 0 carreras de kana ≥3 | Contenedor validado; payload sin decodificar |
| `VAGp` (`.vag`) | Cabecera estándar PS2 de `0x30` bytes; `u32 BE` en `+0C` = tamaño de datos; `0x30 + data_size == span` (54/54 en `RWA_SE1.NKP`) | Cabecera validada; audio ADPCM pendiente de decodificador |
| `.tmf` | 132 hojas, spans de 16 B (27) o 32 B (105), solo valores de byte `{0,1,2}`; longitudes no nulas `{1:3, 2:17, 3:1, 8:1, 9:2, 10:2, 11:1, 23:42, 24:21, 25:42}`; muestras `02 00…`, `02 01…`, `01 02…`; sin texto | Selector/blob pequeño sin decodificar |
| `.txt` / `.bin` | 195 `.txt` en 18 NKP: spans `{16:24, 32:162, 48:7, 80:1, 224:1}`, 0/195 con carreras ASCII ≥4; tablas de punteros/índices de 16 B con centinelas `ff ff ff ff` (p. ej. `CHMAKE.NKP:p01_pointers.txt` = `90 85 08 00 00 00 00 00 ff ff ff ff 00 00 00 00`). En `ALLSC`: 2 184 `.bin` y 2 184 `.txt`, spans idénticos `{16:1523, 32:359, 48:123, 64:15, 80:41, 96:91, 112:16, 128:6, 160:3, 176:2, 224:3, 240:2}`, 0/4 368 con carreras ASCII ≥4; nombres `objtbl.bin`/`setbl.bin` y `obj_pointers.txt`/`se_pointers.txt`, primeros bytes `ff ff ff ff 00…`; algunos `.bat` sí son texto | Tablas de punteros/IDs/metadatos sin decodificar |

Los payloads internos de `.nkf`, `.nkt`, `.tmf` y de las tablas `.txt`/`.bin`
no están decodificados. La evidencia local (cabeceras, secciones de tamaño
fijo o potencia de 2, nombre ASCII y `float 1.0` en `.nkf`, ausencia de kana o
texto legible) apunta a contenedores gráficos/paletas y tablas de
punteros/IDs, no a diálogo ni configuración.
`third_party/PS2-NANA-decomp/docs/asset-formats.md` los etiqueta como «NKF /
NKT — Dialog / Config» citando `yesno1.nkf` y `konami.nkt`; esa etiqueta no se
sostiene con los binarios locales y prevalece este documento. No se implementa
un parser (`parse_nkf_nkt.py`) hasta entender el payload; ver §8.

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

### Controles de texto: semántica de runtime

| Secuencia | Significado verificado en runtime | Recuento en los 1092 scripts |
|---|---|---:|
| `①ｎ` (U+2460 + U+FF4E) | Salto de línea: T1 `FUN_00150300` → `[0x52,1]`; T2/T3 `FUN_0014F3A0` → `[0x10,1]` | 35 483 |
| `①Ｓ１`..`①Ｓ３` (U+2460 + U+FF33 + dígito fullwidth) | Ranura de sustitución: el parser de literales `FUN_00160CA0` reconoce la constante `①Ｓ` (`0x34E940`) + dígito fullwidth (`0x34E470`, índices 0–9) y copia el contenido actual de una de las 10 ranuras RAM de 23 B (`0x17`) en `0x7C8DE0 + índice*0x17`; `SETSTR` (`FUN_00160F10`) rellena esas ranuras | 137 (65/60/12) |
| `②` (U+2461) | Glifo T1 ordinario (`87 41`, entrada 215): se dibuja por el camino genérico de glifos, **sin** rama especial en `FUN_0014F970`, `FUN_0014FEA0` ni `FUN_0014F010` | 1 090 |
| `③` (U+2462) | Glifo T1 ordinario (`87 42`, entrada 216), mismo tratamiento genérico | 378 |
| `④` (U+2463) | Glifo T1 ordinario (`87 43`, entrada 235), mismo tratamiento; no aparece en el corpus | 0 |
| `①` aislado (`①正`) | Token `①` desconocido en T1: el tokenizer consume un par de 2 bytes sin inicializar (quirk del original); en el corpus queda como texto literal | 1 |

Los renderers confirman que los códigos `<0x40` son glifos y el resto son
controles internos: `FUN_0014F970` despacha glifos `<0x40`, salto `0x52`
(`y += 5A384C*5A3830`, `x = 5A3850`), conmutación de paleta `0x51` vía
`FUN_00132270(..., 0x42, (&DAT_0030ccb0)[toggle])`, colores `0x40..0x4F`
(`5A385C..5F`, nibble `* 0x11`), `0x50` no-op y `0x60` como callback
`(*pcGpffff85d4)()` (inicializado a NULL en `FUN_00150650` y sin escritor
encontrado → no-op por defecto). `FUN_0014FEA0` repite el despacho con
`5A3858`/`5A3854` absolutos, escalas `5A3834`/`5A3830` y espaciados
`85CC/85C8/85D8/85DC/85E0`, restaurando la paleta; `FUN_0014F010` mapea
glifos con página 2 (`%0x12*7`, `/0x12`) u otras páginas (`%9*0xE`, `/9`) y
trata `0x10` como salto de línea (dibuja con `FUN_0013c6a0`). Ninguno tiene
una rama para `②`, `③` ni `④`.

El tokenizer T1 (`FUN_00150300`) usa la tabla de 1 830 entradas de 2 bytes en
`0x30B6B0..0x30C4FC` y documenta secuencias que no aparecen en el corpus:
`①ｒ` → `[0x51,1]`, `①ｃXYZ` → `[0x40|d1,...]`, `①ａXY` → `[0x50,...]`,
`①ｓn` → `[0x60,n]` (consume solo 4 bytes; quirk del original) y `①ｚ` → no
emite. El tokenizer T2/T3 (`FUN_0014F3A0`) reinicia el toggle `5A3840`,
mapea T2 (`5A3864`/`0x30C500`, 810 entradas) o T3 (`5A3860`/`0x30CB60`, 159)
según el toggle, convierte `①ｎ` en `[0x10,1]` y `①ｚ` en conmutación de
toggle con retracción de 2 bytes. El parser de literales `FUN_00160CA0`
conmuta el marcador `①ｚ` (`0x34E938`) alrededor de los tramos mapeados por
las tablas ASCII/kana `0x1CD120`/`0x1CD0A0`.

`parse_cg.py` sigue dividiendo cada cadena en segmentos `text`, `line_break`,
`slot` y `marker` (`②`/`③`) por compatibilidad y estadísticas; `marker` no
implica un control de runtime. Cualquier `①` que no vaya seguido de `ｎ` o de
`Ｓ<1-3>` permanece como texto literal. El pipeline de diálogo está localizado:
`FUN_00162210` (dispatcher `MSGD`, estados 0–3 y modos 0–4), tokenización
`FUN_001523D0`/`FUN_00152400`, typewriter `FUN_00152370..` (incrementa los
caracteres visibles cada 3 llamadas, tope 1000, dibuja con `FUN_0014F970` y
marca listo cuando `(token_bytes>>1)+6 <= visible`) y tabla de hablantes
`0x1CD460` (entradas de 13 B) o `V_PCH_%04d` para argumentos `>= 0xC350`.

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

## 7. Cadenas UI hardcodeadas (CP932 en ELF y overlays)

Aparte de los `.cg`, parte de la interfaz (nombres de personajes, teléfono y
mail, ajustes, consejos, objetos/ropa, descripciones de barrios y avisos de
tienda) está como cadenas C terminadas en NUL, codificadas en CP932, dentro de
`.rodata` del ELF y de la zona de datos de los overlays, sin una tabla central
de recursos.

`tools/extract_ui_strings.py` las localiza y clasifica:

- Recorre los rangos cargados (`PT_LOAD` con `filesz > 0` del ELF32 o el
  archivo completo de un overlay `MWo3`, donde `VA = load + offset`).
- Parte por NUL, decodifica cada trozo en CP932 estricto y aplica una lista de
  caracteres permitidos más una heurística de texto japonés (descarta ASCII
  puro, kanji corto sin kana y ruido binario).
- Busca referencias de 4 bytes little-endian alineadas a 4 que apunten a la VA
  de cada candidata (tablas de punteros).
- Agrupa candidatas separadas por un hueco `<= 0x100` y marca como fuertes los
  clústeres con `>= 3` candidatas y media `>= 4` caracteres o alguna referencia.
  Por defecto solo exporta los clústeres fuertes; `--all` exporta todo.
- Salidas `json`, `jsonl`, `csv` y `tsv` (UTF-8 sin BOM, LF, escritura atómica
  con `--out`); código `0` si termina bien y `2` ante error fatal.

```bash
python tools/extract_ui_strings.py extracted/SLPM_659.14 \
  --out out/ui_strings/elf_ui.json
# En PowerShell los comodines no se expanden para ejecutables nativos:
$files = Get-ChildItem extracted\OVL\*.BIN | ForEach-Object FullName
python tools/extract_ui_strings.py @files --format tsv --out out/ui_strings/ovl_ui.tsv
python tools/extract_ui_strings.py extracted/OVL/MYROOMR.BIN --all
```

Resultado sobre la copia local (2026-12-21):

| Fuente | Candidatas | Con referencias | Clústeres / fuertes | Exportadas por defecto |
|---|---:|---:|---:|---:|
| `SLPM_659.14` (`PT_LOAD` `0x180` → VA `0x00100000`, `0x4A3680` B) | 612 | 466 | 33 / 13 | 578 |
| 7 overlays `OVL/*.BIN` | 52 | 0 | 20 / 1 | 20 |

Clústeres fuertes creíbles del ELF (los otros 2 son falsos positivos del
código en `0x0013F25E..0x0013F3E6` y `0x001BD246..0x001BD2AA`):

| Rango VA | Nº | Media chars | Refs | Contenido observado |
|---|---:|---:|---:|---|
| `0x0030B508..0x0030B550` | 10 | 2.30 | 10 | Tabla de nombres (`なな`, `ナナ`, ...) |
| `0x0030CD08..0x0030CD50` | 9 | 2.33 | 9 | Segunda tabla de nombres |
| `0x0034CC58..0x0034CCB0` | 7 | 4.14 | 0 | Personajes secundarios (`ハチ`, `ヤスさん`, ...) |
| `0x0034CE70..0x0034CF78` | 10 | 9.90 | 0 | Líneas de conversación |
| `0x0034D0A0..0x0034D3D0` | 19 | 17.68 | 0 | Mensajes de teléfono/mail (`①ｎ`, ...) |
| `0x0034D550..0x0034D908` | 29 | 8.66 | 0 | Ajustes (`振動`, `ＯＮ`/`ＯＦＦ`, ...) |
| `0x00350640..0x00351350` | 171 | 5.55 | 151 | Fechas, eventos y diálogo |
| `0x0035F668..0x00362690` | 283 | 17.39 | 283 | Objetos, ropa y tienda |
| `0x0039B270..0x0039B320` | 5 | 21.20 | 0 | Consejos/ayuda |
| `0x003A1CE0..0x003A1DF8` | 10 | 6.60 | 0 | Finanzas (`本日の収入`, `本日の支出`, ...) |
| `0x003A9880..0x003A9A08` | 13 | 11.00 | 12 | Descripciones de barrios/ciudades |

En los overlays, las tablas de punteros se relocalizan al cargar y el escáner
de datos no encuentra referencias de 4 bytes; aun así se confirmaron con
instrucciones `lui`/`addiu` del código:

- `MYROOMR.BIN`: 30 candidatas; un clúster fuerte en
  `0x00B862C0..0x00B86790` con 20 textos (consejos, botones `【×ボタン】`, ...).
- `JOBFND2R.BIN`: `職探しを終了しますか？` en `0x00B81EA0` (1 candidata).
- `SHOP2R.BIN`: `あ、もうこんな時間だ……` (`0x00B83530`) y
  `あ、もうこんな時間だ……　帰ろう……` (`0x00B83550`).
- `CLOTHE2R.BIN`, `ENDINGR.BIN`, `STATUSR.BIN` y `WORKINGR.BIN`: sin textos
  UI; las demás candidatas (4, 4 y 11) son ruido binario. Las cadenas reales
  de `JOBFND2R`/`SHOP2R` requieren `--all` porque son clústeres de 1–2.

## 8. Pendientes de ingeniería inversa

- Payload interno de `.nkf` (`NF2\x1A`), `.nkt` (`NKT\x1A`), `.tmf` y tablas
  `.txt`/`.bin`: las cabeceras, secciones y tamaños están validados (§4), pero
  el contenido (aparentemente gráficos/paletas y tablas de punteros/IDs) sigue
  sin decodificar; no se implementa parser hasta entenderlo.
- Localizar qué rutinas del ELF/overlays consumen cada tabla de cadenas UI del
  §7 (los clústeres están inventariados, no sus consumidores).
- Medición en el juego real (Fase 2/3) del cuadro de diálogo: tamaño de fuente,
  ancho máximo, ancho de las ranuras `①Ｓn` y de los glifos `②`/`③`, para
  sustituir los valores provisionales de `translate_check_overflow.py`
  (`--font-size 24`, `--max-width 580`, `--slot-width 0`).
- Decodificador ADPCM para `.RWS`/VAG y reproductor PSS/MPEG-2.
- Identificación del hueco de overlay `memsz 0x00F00100` sin correspondencia
  en `OVL/`.
- El mapa canónico de funciones del ELF está cerrado (§2.1); la semántica de
  los controles de texto y del diálogo está documentada (§6).
