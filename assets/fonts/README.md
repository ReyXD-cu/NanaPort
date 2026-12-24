# assets/fonts/ — Fuentes para traducción

**Las fuentes TTF/OTF están en `.gitignore`** — no se versionan (aunque sean OFL, se descargan en setup). Este `README.md` sí se versiona.

## Fuente principal

**Noto Sans JP** (Google Fonts, licencia SIL OFL 1.1) — ADR-005.

- Cobertura: latinos con acentos (`á é í ó ú ü ñ ¿ ¡`) + kana (hiragana/katakana) + kanji.
- Archivo local esperado: `noto_sans_jp_regular.ttf` (ignorado por Git).
- Origen verificado (Fase 1): TTF variable oficial de Google Fonts
  `https://raw.githubusercontent.com/google/fonts/main/ofl/notosansjp/NotoSansJP%5Bwght%5D.ttf`
  (9 589 900 B, eje `wght` 100–900, default Thin), instanciado localmente a
  `wght=400` con fontTools en `out/_fonttools` (herramienta local ignorada, no
  es dependencia del proyecto) → `noto_sans_jp_regular.ttf` estático de
  5 766 828 B.
- Metadatos verificados: `Noto Sans JP` / `Regular`,
  `NotoSansJP-Regular`; `unitsPerEm=1000`; 17 936 glifos y métricas
  horizontales; `cmap` formato 12. Licencia OFL 1.1 ya incluida en
  [`../../LICENSES.txt`](../../LICENSES.txt); el archivo de fuente no se
  commitea.
- Copia local alternativa: `out/NotoSansJP-Regular.otf` (4 533 028 B, `OTTO`),
  también ignorada.

### Validación de cobertura (Fase 1)

Evidencia local en `out/noto_phase1_validation.txt` (generada con
`out/validate_noto_phase1.py`; ambos ignorados):

- 148 241 registros del corpus: 1 753 codepoints japoneses distintos, **0
  faltantes**; ASCII imprimible completo; conjunto español + ASCII completo;
  acentos `á é í ó ú ü ñ Á É Í Ó Ú Ü Ñ ¿ ¡` presentes.
- Anchos de línea del japonés a 24 px (sin tokens de control): 183 724 líneas,
  mediana 168 px, p90 384, p95 432, p99 480, máx 1080; >580 px: 77 líneas
  (0,04 %); >480 px: 272 (0,15 %); >440 px: 6 085 (3,31 %); longitud en
  caracteres: mediana 7, p95 18, máx 45.
- Resultado global: **PASS**.

`translate_check_overflow.py` carga esta fuente sin errores sobre el workspace
real (`out/overflow_report_empty_noto.json`: 148 241 registros cargados, 0
medidos porque aún no hay traducciones, 0 incidencias). Las métricas por
defecto (`--font-size 24`, `--max-width 580`, `--slot-width 0`, `--max-lines`
opcional) son **provisionales** hasta medir el cuadro de diálogo real en
Fase 2/3.

## Alternativas evaluadas

| Fuente | Licencia | Cobertura | Notas |
|--------|----------|-----------|-------|
| Noto Sans JP | OFL 1.1 | Latina + kana + kanji | ✅ Elegida (ADR-005) |
| M+ FONTS | OFL | Latina + kana | Candidata secundaria |
| BIZ UD Gothic | OFL | Latina + kana | Universal design |

## Uso en runtime

- **Atlas dinámico** (ADR-005): el runtime rasteriza glifos bajo demanda con FreeType/stb_truetype y sube al atlas de textura Vulkan.
- El render de texto sustituye strings SHIFT-JIS por UTF-8 y mapea glifos al atlas.
- Fallback a fuente bitmap original para glifos no cubiertos.

## Instalación

```bash
# En este entorno ya existe assets/fonts/noto_sans_jp_regular.ttf (ignorado).
# En otra máquina: copiar el TTF estático wght=400 o descargar el TTF variable
# oficial y instanciarlo con fontTools; el archivo no debe commitearse.
# Script de descarga previsto (opcional, aún no implementado):
python3 tools/fetch_fonts.py
```
