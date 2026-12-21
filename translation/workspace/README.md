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
└── dialogues.po            # export gettext PO de translate_export.py (ignorado)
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
| `segments` | array | partición de `japanese` en `text`, `line_break`, `slot`, `marker` |
| `control_codes` | array | tokens de control reconocidos en orden (p. ej. `①ｎ`, `①Ｓ１`, `②`) |
| `spanish` | string | traducción al español (inicialmente vacía) |
| `status` | string | `pending`, `translated`, `reviewed` o `approved` |
| `translator_notes` | string | notas para el traductor |
| `reviewer_notes` | string | notas de revisión |

- **Roles:** `speaker` es la etiqueta de hablante; `dialogue` el texto hablado;
  `message` los textos de `MSG`; `option` las opciones de `EVTSELMSGN`; `text`
  queda reservado para órdenes desconocidas con cadenas.
- **Controles de texto:** `①ｎ` = salto de línea; `①Ｓ1..3` = ranuras de
  sustitución; `②`/`③` = marcadores de runtime aún sin semántica confirmada.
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

## Flujo de trabajo

1. **Extracción:** `translate_extract.py` → `dialogues.jsonl` +
   `extract_report.json` (implementado).
2. **Exportación:** `translate_export.py` → `dialogues.csv` / `dialogues.po`
   (implementado).
3. **Traducción humana:** editar `spanish` y `status` en el CSV/PO con contexto
   (capítulo, hablante, controles de texto).
4. **Importación:** `translate_insert.py` (previsto) validará round-trip,
   controles y longitud; el español no se inserta como CP932.
5. **Runtime:** carga de traducciones y hook de render UTF-8 (Fase 3).

## Glosario y memoria de traducción (previstos)

- `glossary.yml`: términos fijos (nombres, lugares, honoríficos).
- `tm.json`: memoria de traducción (`source` → `target` + contexto).
