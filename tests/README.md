# tests/ - Unit Tests, Difftests, Regression

## Tipos de Tests

| Tipo | Descripción | Herramienta |
|------|-------------|-------------|
| **Unit tests** | Módulos aislados (decodificador ADPCM, parser NKP/MWo3, ISO9660) | CTest + Catch2/GoogleTest |
| **Difftests** | Comparar trazas de registros entre runtime nativo y ELF original | PS2Recomp difftest |
| **Round-trip** | Traducción: extraer → insertar → verificar checksum | Python (`translate_insert.py --verify`) |
| **Regression** | Escenarios jugables (menú, evt_001) con capturas | Playwright / capturas GS |

## Estructura Prevista

```
tests/
├── unit/
│   ├── test_adpcm.cpp        # Decodificador RWS ADPCM
│   ├── test_nkp.cpp          # Parser NKP
│   ├── test_mwo3.cpp         # Parser overlay MWo3
│   ├── test_iso9660.cpp      # Reader ISO
│   └── test_cg.cpp           # Parser scripts .cg
├── difftest/
│   └── checkpoints.json      # Puntos de control (0x13B8B0, 0x141D90, 0x177FD0...)
├── fixtures/
│   └── README.md             # Datos sintéticos de prueba (NO assets del juego)
└── scripts/
    └── run_regression.py
```

## Principios

- **NO** incluir assets del juego en fixtures; usar datos sintéticos mínimos.
- Ejecutar todo con `ctest --test-dir build/Release --output-on-failure`.
- Los difftests requieren la ISO del usuario (ruta pasada por variable de entorno, no versionada).

## Estado

🚧 Pendiente (Fase 2–3). Se crean tests a medida que se implementan módulos.
