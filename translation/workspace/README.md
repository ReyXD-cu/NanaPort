# translation/workspace/ - Espacio de Trabajo de Traducción

**Este directorio está en `.gitignore`** — contiene archivos de trabajo (WIP) que no se versionan.
Solo se versionan: `glossary.yml`, `tm.json`, y este `README.md`.

## Estructura en Runtime (tras extracción)

```
translation/workspace/
├── glossary.yml          # Términos fijos (versionado)
├── tm.json               # Memoria de traducción source→target+contexto (versionado)
├── dialogues.json        # TODO el texto extraído (JSONL, una línea por entrada)
├── dialogues.csv         # Export para edición humana (LibreOffice, VS Code, poedit)
├── dialogues.po          # Export para herramientas CAT (opcional)
├── chapters/             # Por capítulo/archivo fuente (evt_001.cg, UI_WIN.nkf, etc.)
│   ├── evt_001.json
│   ├── evt_002.json
│   └── ...
├── ui/                   # Menús, system messages, items
│   ├── menus.json
│   ├── items.json
│   └── system.json
└── compiled/             # Binario rápido para runtime (generado por translate_insert.py)
    └── dialogues.bin
```

## Formato de Entrada (JSONL)

```json
{
  "id": "evt_001_0042",
  "source_file": "evt_001.cg",
  "offset": "0x1A3C",
  "japanese": "ねえ、知ってる？\nこの街で一番高いビルの屋上から……",
  "context": "Nana Osaki, rooftop scene, night",
  "character": "NANA_O",
  "voice_id": 1324,
  "control_codes": ["WAIT_INPUT", "NEWLINE"],
  "spanish": "",
  "status": "pending",
  "translator_notes": "",
  "reviewer_notes": ""
}
```

## Flujo de Trabajo

1. **Extracción**: `translate_extract.py` → `dialogues.json` + `chapters/`
2. **Export**: `translate_export.py` → `dialogues.csv` (edición)
3. **Traducción humana**: Editar CSV con contexto (capturas, voice_id, personaje)
4. **Import**: `translate_insert.py` (valida round-trip, genera `compiled/dialogues.bin`)
5. **Runtime**: Carga `dialogues.bin` → hook en `Message__Draw` → render UTF-8

## Glosario Base (glossary.yml)

```yaml
NANA_O: "Nana (Osaki)"
NANA_K: "Nana (Komatsu)"
HACHI: "Hachi"
REN: "Ren"
TAKUMI: "Takumi"
SHOJI: "Shoji"
NOBU: "Nobu"
YASU: "Yasu"
BLACK_STONES: "Black Stones"
TRAPNEST: "Trapnest"
# ... honoríficos, lugares, términos del juego
```

## Memoria de Traducción (tm.json)

```json
{
  "ねえ、知ってる？": {
    "target": "¿Sabes una cosa?",
    "context": "NANA_O, rooftop, night",
    "frequency": 3
  }
}
```