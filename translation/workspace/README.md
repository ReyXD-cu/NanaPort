# translation/workspace/ — Espacio de trabajo de traducción

**Este directorio está en `.gitignore`**: contiene archivos de trabajo (WIP) que
no se versionan. Solo se versionan este `README.md` y, cuando existan, los
archivos de referencia compartidos (`glossary.yml`, `tm.json`). Los datos
extraídos del juego (textos originales, CSV/PO intermedios) nunca se commitean.

## Estructura tras la extracción

```text
translation/workspace/
├── README.md               # este archivo (versionado)
├── glossary.yml            # (previsto, versionado) términos fijos
├── tm.json                 # (previsto, versionado) memoria de traducción
├── dialogues.jsonl         # salida de translate_extract.py (ignorada)
├── extract_report.json     # informe de extracción (ignorado)
├── dialogues.csv           # export CSV de translate_export.py (ignorado)
├── dialogues.po            # export gettext PO de translate_export.py (ignorado)
├── coverage_report.json    # informe de translate_coverage.py (ignorado)
├── overflow_report.json    # informe de translate_check_overflow.py (ignorado)
├── es.json                 # catálogo de traducción para el runtime (ignorado)
└── insert_report.json      # informe de translate_insert.py (ignorado)
```

`translate_extract.py --format json` escribe `dialogues.json` (matriz JSON); con
`--format jsonl` escribe `dialogues.jsonl` (un registro por línea). Ambos
formatos comparten el esquema 1 y pueden usarse como entrada de
`translate_export.py`.

## Esquema 1 de registro (`translate_extract.py`)

Cada argumento de cadena de las órdenes con texto (`MSGN`, `MSG`, `MSGD`,
`TELSELMSGN`, `EVTSELMSGN`) genera un registro:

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

| Campo | Tipo | Descripción |
|---|---|---|
| `id` | string | `<stem del .cg>:<line_no>:<string_index>`, determinista y único |
| `source_file` | string | nombre del script `.cg` (p. ej. `evt_001.cg`) |
| `line_no` | int | línea 1-based dentro del `.cg` |
| `offset` | int | offset absoluto del blob `.cg` dentro de `STORY/ALLSC.NKP` |
| `command` | string | orden que contiene la cadena (`MSGN`, `MSG`, `MSGD`, `TELSELMSGN`, `EVTSELMSGN`) |
| `role` | string | `speaker`, `dialogue`, `message`, `option` o `text` |
| `string_index` | int | índice 0-based del argumento de cadena dentro de la orden |
| `speaker_ref` | string \| null | etiqueta japonesa del hablante de la misma orden; `null` si no aplica |
| `japanese` | string | texto original en CP932 decodificado a UTF-8 |
| `segments` | array | partición de `japanese` en `text`, `line_break`, `slot`, `marker` (los glifos T1 `②`/`③` se segmentan como `marker` por compatibilidad) |
| `control_codes` | array | códigos reconocidos en orden (p. ej. `①ｎ`, `①Ｓ１`, `②`; los glifos T1 `②`/`③` se incluyen por compatibilidad) |
| `spanish` | string | traducción al español (inicialmente vacía) |
| `status` | string | `pending`, `translated`, `reviewed` o `approved` |
| `translator_notes` | string | notas para el traductor |
| `reviewer_notes` | string | notas de revisión |

- **Roles:** `speaker` es la etiqueta de hablante; `dialogue` el texto hablado;
  `message` los textos de `MSG`; `option` las opciones de `EVTSELMSGN`; `text`
  queda reservado para órdenes desconocidas con cadenas.
- **Controles de texto:** `①ｎ` = salto de línea; `①Ｓ1..3` = ranuras de
  sustitución (10 ranuras RAM de 23 B en runtime); `②`/`③` son glifos T1
  ordinarios (no controles), segmentados como `marker` por compatibilidad;
  `④` no aparece en el corpus. Semántica completa en `docs/formats.md` §6.
- **Codificación:** el original es CP932 (Shift-JIS). CP932 **no puede
  representar** `á é í ó ú ü ñ ¿ ¡`; por eso el español se renderiza por el
  hook UTF-8 del runtime (ADR-004) y no se inserta como texto CP932.

## Exportación para edición

`tools/translate_export.py` lee `dialogues.jsonl` (preferido) o
`dialogues.json`, valida el esquema 1, rechaza ids duplicados y escribe de forma
atómica en UTF-8 sin BOM con finales LF:

```bash
# CSV editable (columnas fijas; por defecto <workspace>/dialogues.csv)
python tools/translate_export.py --workspace translation/workspace

# PO gettext (msgctxt=id, msgid=japanese, msgstr=spanish; por defecto dialogues.po)
python tools/translate_export.py --workspace translation/workspace --format po

# Filtrar por capítulo (stem o nombre de source_file) y/o rol; repetibles
python tools/translate_export.py --workspace translation/workspace \
  --chapter evt_001 --role dialogue --out out/evt_001.csv
```

Columnas del CSV: `id, source_file, line_no, offset, command, role,
string_index, speaker_ref, japanese, spanish, status, control_codes,
translator_notes, reviewer_notes`. `speaker_ref` vacío equivale a `null`,
`control_codes` va separado por espacios y `offset` en decimal. En PO los
metadatos (`command`, `role`, `speaker_ref`, `control_codes`, `offset`,
`status`) van en comentarios `#.` y la referencia `source_file:line_no` en `#:`.

## Cobertura de traducción (`translate_coverage.py`)

`translate_coverage.py` lee `dialogues.jsonl` (preferido) o `dialogues.json` con
el mismo `load_records` de `translate_export.py` y escribe de forma atómica
`coverage_report.json` (o `--out ARCHIVO`); `--csv ARCHIVO` añade el desglose
por capítulo en CSV UTF-8/LF. Un registro cuenta como traducido si
`spanish.strip()` no está vacío.

- Informe: totales, porcentaje redondeado a 2 decimales, `statuses`, `roles`,
  `commands`, `status_conflicts` (`pending_with_text`,
  `nonpending_without_text`), `speakers` (etiquetas `role=speaker` con texto y
  hablantes referenciados sin traducir), `chapters` ordenados por
  `source_file`, `by_role` y `gates`.
- Gates: `--require-complete` falla si falta algún registro; `--min-coverage N`
  (0–100) falla si el porcentaje exacto es menor que `N`. Si un gate falla, el
  informe y el CSV se escriben igualmente y el código de salida es `1`.
- Códigos: `0` correcto, `1` gate no superado, `2` error fatal de
  esquema/E-S/argumentos (no se escribe informe). La entrada nunca se modifica.

```bash
python tools/translate_coverage.py --workspace translation/workspace
python tools/translate_coverage.py --workspace translation/workspace \
  --out out/coverage_report.json --csv out/coverage.csv --min-coverage 50
python tools/translate_coverage.py --workspace translation/workspace \
  --require-complete
```

## Desbordes de texto (`translate_check_overflow.py`)

`translate_check_overflow.py` lee el mismo workspace (esquema 1) y mide el
ancho en píxeles de `spanish` con las métricas horizontales de una fuente
TTF/OTF (`--font` obligatoria; p. ej. `assets/fonts/noto_sans_jp_regular.ttf`,
TTF estático `wght=400` presente localmente en `assets/fonts/` e ignorado por
Git; ver `assets/fonts/README.md`). Escribe el informe de forma atómica en
`overflow_report.json` (o `--out ARCHIVO`); `--csv ARCHIVO` añade una fila por
registro con incidencias en CSV UTF-8/LF. La entrada nunca se modifica.

- `\n` y `①ｎ` separan líneas; `\t` equivale a 4 espacios; cada ranura
  `①Ｓn` suma `--slot-width` píxeles (0 por defecto); los glifos `②`/`③` se
  reportan como `marker` y tampoco suman ancho por ahora (en runtime son
  glifos T1 ordinarios; ver `docs/formats.md` §6).
- Cada carácter usa el avance de su glifo escalado por
  `font_size / unitsPerEm`, sin kerning ni ligaduras. Si falta el glifo se
  usa `.notdef` y se informa `missing_glyphs`.
- Motivos: `line_overflow` (ancho de línea > `--max-width`),
  `too_many_lines` (líneas > `--max-lines`), `missing_glyphs` e
  `invalid_control` (controles C0 salvo `\n`/`\t`, DEL, C1 o surrogates).
- Los registros con `spanish.strip()` vacío se omiten. `--font-size` (24),
  `--max-width` (580), `--max-lines` (opcional) y `--slot-width` (0) son
  configurables; los valores por defecto son provisionales hasta medir el
  cuadro de diálogo real (también el ancho de ranuras y glifos `②`/`③`) en
  Fase 2/3.
- Validación de Fase 1 con Noto Sans JP
  (`out/noto_phase1_validation.txt`): 148 241 registros, 1 753 codepoints
  japoneses, 0 glifos faltantes; anchos del japonés a 24 px: mediana 168 px,
  p90 384, p95 432, p99 480, máx 1080; >580 px: 77 líneas (0,04 %). Con la
  fuente local sobre el workspace real (`out/overflow_report_empty_noto.json`):
  148 241 cargados, 0 medidos (sin traducciones), 0 incidencias.
- Códigos: `0` sin incidencias, `1` con incidencias (informe y CSV escritos),
  `2` error fatal de entrada/fuente/argumentos (sin informe).

```bash
python tools/translate_check_overflow.py --workspace translation/workspace \
  --font assets/fonts/noto_sans_jp_regular.ttf --max-width 580
python tools/translate_check_overflow.py --workspace translation/workspace \
  --font assets/fonts/noto_sans_jp_regular.ttf --max-lines 3 \
  --csv out/overflow.csv
```

## Flujo de trabajo

1. **Extracción:** `translate_extract.py` → `dialogues.jsonl` +
   `extract_report.json` (implementado).
2. **Exportación:** `translate_export.py` → `dialogues.csv` / `dialogues.po`
   (implementado).
3. **Traducción humana:** editar `spanish` y `status` en el CSV/PO con contexto
   (capítulo, hablante, controles de texto).
4. **Cobertura:** `translate_coverage.py` (implementado) informa cobertura por
   capítulo, rol, estado, comando y hablante, con gates opcionales.
5. **Desbordes:** `translate_check_overflow.py` (implementado) mide el ancho
   de las líneas traducidas con la fuente elegida y marca posibles desbordes,
   exceso de líneas, glifos faltantes y controles inválidos.
6. **Compilación/validación:** `translate_insert.py` (implementado) valida el
   esquema y compila el catálogo UTF-8 `es.json` que consume el runtime.
7. **Runtime:** carga de `es.json` y hook de render UTF-8 (Fase 3).

## Catálogo de inserción (`translate_insert.py`, ADR-004)

`translate_insert.py` **no modifica la ISO** ni inserta CP932: CP932 no puede
representar `á é í ó ú ü ñ ¿ ¡`, así que el español se renderiza desde un
catálogo externo. Salida por defecto: `es.json` + `insert_report.json`.

```json
{
  "schema_version": 1,
  "kind": "nana-translation-catalog",
  "locale": "es",
  "generated_by": "tools/translate_insert.py",
  "source_schema": 1,
  "entries": [
    {
      "id": "evt_001:1:1",
      "source_file": "evt_001.cg",
      "line_no": 1,
      "string_index": 1,
      "command": "MSGN",
      "role": "dialogue",
      "speaker_ref": "なな",
      "japanese": "こんにちは①ｎ元気？",
      "spanish": "Hola,\n¿qué tal?",
      "status": "translated",
      "controls": [],
      "segments": [
        {"kind": "text", "text": "Hola,"},
        {"kind": "line_break", "text": "\n"},
        {"kind": "text", "text": "¿qué tal?"}
      ]
    }
  ],
  "speakers": {"なな": "Nana"}
}
```

- Solo se incluyen registros con `spanish` no vacío; el runtime hace fallback
  al texto japonés para el resto.
- `segments` es la forma canónica de render: `①ｎ` y `\n` se normalizan a
  `line_break` con `"\n"`; `①Ｓn` queda como `slot` y los glifos T1 `②`/`③`
  como `marker` (en runtime se dibujan como glifos ordinarios). `spanish`
  conserva el texto original del traductor.
- `speakers` traduce las etiquetas `role=speaker` (misma etiqueta → misma
  traducción; etiquetas distintas pueden compartir nombre en español).
- Validación bloqueante: `segments`/`control_codes` deben coincidir con
  `japanese`; mismas ranuras `①Ｓn` (multiconjunto, se permite reordenar);
  mismos glifos `②`/`③` (`marker`) y en el mismo orden; sin CR/NUL/controles C0
  (salvo LF) ni surrogates; `status` distinto de `pending` exige texto.
- Avisos: `pending` con texto, NFC no normalizado, caracteres japoneses
  residuales, `①` literal y hablantes referenciados sin traducir.
- `--check` valida sin escribir `es.json`; `--strict` hace fallar los avisos;
  `--require-complete` exige el 100 % traducido; `--allow-japanese` silencia
  el aviso de caracteres japoneses.
- Códigos: `0` correcto, `1` errores de validación o avisos con `--strict`,
  `2` error fatal de esquema/E-S/argumentos.

```bash
python tools/translate_insert.py --workspace translation/workspace
python tools/translate_insert.py --workspace translation/workspace \
  --check --strict --require-complete
```

## Glosario y memoria de traducción (previstos)

- `glossary.yml`: términos fijos (nombres, lugares, honoríficos).
- `tm.json`: memoria de traducción (`source` → `target` + contexto).
