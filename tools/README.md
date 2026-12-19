# tools/ — Herramientas de extracción y análisis

Scripts Python (3.11+) para análisis estático, extracción de assets y pipeline de traducción.

## Scripts previstos

| Script | Propósito |
|---|---|
| `parse_nkp.py` | Extraer/inspeccionar paquetes NKP (FAT embebida o archivo suelto) |
| `parse_mwo3.py` | Analizar overlays MWo3 (header, secciones, relocations, entry points) |
| `parse_cg.py` | Parsear scripts narrativos `.cg` (Shift-JIS + códigos de control) |
| `parse_nkf_nkt.py` | Extraer menús/UI de `.nkf` y `.nkt` |
| `translate_extract.py` | Extraer todo el texto jugable a `translation/workspace/` (JSON/JSONL) |
| `translate_export.py` | Exportar el workspace a CSV/PO/JSONL para edición humana |
| `translate_insert.py` | Reinsertar traducciones verificando checksum/round-trip |
| `translate_coverage.py` | Reporte de cobertura de traducción |
| `translate_check_overflow.py` | Detectar desbordes de texto (ancho en px frente al cuadro de diálogo) |
| `iso_explore.py` | Listar/extraer archivos de la ISO en modo solo lectura |
| `elf_analyze.py` | Análisis básico de ELF: entry, secciones, segmentos, strings, imports |

## Uso típico (Fase 1)

```bash
# 1. Extraer ELF + overlays + NKP de muestra (fuera del repo)
python3 tools/iso_explore.py --iso Nana.iso --extract SLPM_659.14 OVL/SHOP2R.BIN OVL/JOBFND2R.BIN EPI_TXT.NKP INTERIOR.NKP SHIFTBG.NKP --out ../nana_extracted

# 2. Analizar el ELF
python3 tools/elf_analyze.py ../nana_extracted/SLPM_659.14 --functions-csv functions.csv

# 3. Parsear overlays MWo3
python3 tools/parse_mwo3.py ../nana_extracted/OVL/*.BIN --info

# 4. Extraer textos de NKP
python3 tools/parse_nkp.py ../nana_extracted/EPI_TXT.NKP --extract ../nana_extracted/epi_txt_out
python3 tools/parse_cg.py ../nana_extracted/epi_txt_out/evt_001.cg --show

# 5. Pipeline de traducción completo
python3 tools/translate_extract.py --iso Nana.iso --out translation/workspace --format json
python3 tools/translate_export.py --in translation/workspace --out translation/workspace/dialogues.csv
# ... editar CSV ...
python3 tools/translate_insert.py --in translation/workspace --iso-src Nana.iso --iso-dst Nana_patched.iso --verify
```

## Dependencias Python

```text
lief>=0.13.0        # Parseo ELF
capstone>=5.0       # Desensamblado MIPS
pyelftools>=0.29    # ELF/DWARF
chardet>=5.0        # Detección de encoding
pandas>=2.0         # Exportación CSV/Excel (opcional)
polib>=1.1          # Archivos PO
tqdm>=4.66          # Barras de progreso (opcional)
```

Instalación: `pip install -r tools/requirements.txt` (pendiente de crear).
