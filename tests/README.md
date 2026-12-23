# tests/ — Tests unitarios y de regresión

## Estado actual

- **Herramientas Python (Fase 1):** 263 tests unitarios en `tests/tools/`,
  todos pasando con fixtures sintéticos (sin ISO ni assets del juego).
- **Runtime C++ (Fases 2–3):** pendiente; se añadirá `tests/unit/` con
  GoogleTest/CTest cuando existan los primeros módulos del runtime.

## Estructura

```
tests/
├── tools/                     # pytest para las herramientas Python
│   ├── builders.py            # Constructores de fixtures sintéticos
│   ├── conftest.py            # Configuración común
│   ├── test_iso_explore.py
│   ├── test_elf_analyze.py
│   ├── test_parse_mwo3.py
│   ├── test_parse_nkp.py
│   ├── test_parse_cg.py
│   ├── test_functions_csv.py
│   ├── test_translate_extract.py
│   ├── test_translate_export.py
│   ├── test_translate_insert.py
│   ├── test_translate_coverage.py
│   ├── test_translate_check_overflow.py
│   ├── test_extract_ui_strings.py
│   └── test_compare_functions.py
├── unit/                      # (previsto) GoogleTest del runtime C++
├── difftest/                  # (previsto) checkpoints de trazas
└── fixtures/                  # (previsto) datos sintéticos compartidos
```

`builders.py` genera en memoria: paquetes NKP (planos, anidados y FAT),
contenedores NKT/NF2, VAG, ELF32 con `PT_LOAD`, overlays MWo3, imágenes ISO
9660 en 2048 y 2352 bytes por sector y fuentes TTF/OTF sintéticas (métricas
horizontales, `cmap` formatos 4 y 12). `test_translate_extract.py` monta una
ISO sintética completa (ELF con FAT embebida + `STORY/ALLSC.NKP` con scripts
`.cg`) para probar la extracción de extremo a extremo, incluidos los errores
fatales y no fatales. `test_translate_insert.py` cubre la compilación del
catálogo UTF-8 (ADR-004): segmentos canónicos, ranuras/marcadores, estados,
hablantes, escritura atómica y CLI. `test_translate_coverage.py` cubre
recuentos por capítulo/rol/estado/hablante, conflictos, gates, CSV e informe
atómico. `test_translate_check_overflow.py` cubre el lector de métricas
TTF/OTF (incluidas fuentes malformadas), separación de líneas, límite exacto
de ancho, desbordes, máximo de líneas, glifos faltantes, ranuras/marcadores,
controles inválidos, informe/CSV atómicos, colisiones de rutas y CLI.
`test_compare_functions.py` cubre el cruce Rizin/Ghidra, el informe JSON, los
gates `--fail-on-diff`, la carga de suplementos JSON/CSV y la validación del
mapa canónico (rangos inválidos, límites, duplicados, solapamientos internos y
contra Ghidra, fusión ordenada y errores de CLI).

## Ejecutar

```bash
# Todos los tests de herramientas (desde la raíz del repo)
python -m pytest tests/tools

# Un archivo o un test concreto
python -m pytest tests/tools/test_translate_extract.py
python -m pytest tests/tools/test_parse_cg.py -k control
```

La configuración vive en [`../pytest.ini`](../pytest.ini): `testpaths`,
`pythonpath` (`tools/` y `tests/tools/`) y salida compacta.

## Principios

- **Nunca** incluir assets del juego (ISO, ELF, NKP, `.cg`, texturas, audio)
  en fixtures ni en el repositorio; solo datos sintéticos mínimos.
- Los tests no requieren la ISO ni red: deben pasar en cualquier máquina.
- Los errores esperados se comprueban por tipo y mensaje, no por salida de
  consola frágil.
- Los tests de C++ se ejecutarán con
  `ctest --test-dir build/Release --output-on-failure` cuando exista el
  runtime.
