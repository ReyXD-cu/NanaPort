# assets/fonts/ - Fuentes para Traducción

**Las fuentes TTF/OTF están en `.gitignore`** — no se versionan (aunque sean OFL, se descargan en setup). Este `README.md` sí se versiona.

## Fuente Principal

**Noto Sans JP** (Google Fonts, licencia SIL OFL 1.1)
- Cobertura: latinos con acentos (`á é í ó ú ü ñ ¿ ¡`) + kana (hiragana/katakana) + kanji
- Descargar de: https://fonts.google.com/noto/specimen/Noto+Sans+JP
- Archivo esperado: `noto_sans_jp_regular.ttf` (y opcional `bold`)

## Alternativas evaluadas

| Fuente | Licencia | Cobertura | Notas |
|--------|----------|-----------|-------|
| Noto Sans JP | OFL 1.1 | Latina + kana + kanji | ✅ Elegida (ADR-005) |
| M+ FONTS | OFL | Latina + kana | Candidata secundaria |
| BIZ UD Gothic | OFL | Latina + kana | Universal design |

## Uso en Runtime

- **Atlas dinámico** (ADR-005): el runtime rasteriza glifos bajo demanda con FreeType/stb_truetype y sube al atlas de textura Vulkan.
- El render de texto sustituye strings SHIFT-JIS por UTF-8 y mapea glifos al atlas.
- Fallback a fuente bitmap original para glifos no cubiertos.

## Instalación

```bash
# Manual: copiar noto_sans_jp_regular.ttf a este directorio
# O script de descarga (próximamente):
python3 tools/fetch_fonts.py
```
