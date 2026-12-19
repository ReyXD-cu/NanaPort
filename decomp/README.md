# decomp/ — Código decompilado de referencia

Este directorio contiene código decompilado **solo como referencia** para entender la lógica del juego. **No se compila directamente** en el port. Se usa para:

1. Entender algoritmos y estructuras de datos.
2. Identificar funciones críticas para reimplementar en `src/`.
3. Documentar formatos de datos (NKP, MWo3, `.cg`, RWS, etc.).
4. Validar el comportamiento del runtime nativo mediante difftests.

## Estructura prevista

```text
decomp/
├── elf/                      # Funciones reconstruidas del ELF principal (SLPM_659.14)
│   ├── bootstrap.cpp         # crt0 → bootstrap → _start → main (0x0013B8B0)
│   ├── game_loop.cpp         # Game__Init, Game__Main, Scene__Update
│   ├── overlay_mgr.cpp       # Carga/descarga de overlays MWo3 en 0x00B7F800
│   ├── message.cpp           # Message__Draw, códigos de control de texto
│   ├── voice.cpp             # Voice__Play, g_VoiceBankTable (0x001F6070)
│   ├── bgm.cpp               # BGM_table (0x001F5E5C), llamadas al driver RWA
│   ├── pad.cpp               # Input, DualShock 2
│   └── save.cpp              # Operaciones de Memory Card
└── overlays/                 # Código de overlays MWo3 clave
    ├── SHOP2R/               # Tienda / personalización
    ├── JOBFND2R/             # Minijuego de búsqueda de empleo
    ├── CHMAKE/               # Character maker
    ├── INTERIOR/             # Fondos interiores
    ├── SELECT2/              # Selección de capítulo/personaje
    ├── TITLE/                # Pantalla de título
    ├── UI_WIN/               # Ventanas de UI
    └── WORK/                 # Juego principal
```

## Herramientas de análisis

- **Ghidra + Emotion Engine Reloaded** — decompilación interactiva R5900/VU0.
- **REA (Reconnaissance Engineering Agent)** — análisis asistido por agentes.
- **Rizin + rz-ghidra** — scripting automatizado y difftesting.
- **PS2-NANA-decomp** (submódulo) — documentación previa del formato.

## Flujo de trabajo

1. Analizar en Ghidra/REA → documentar en `decomp/`.
2. Identificar el subsistema crítico → reimplementar limpio en `src/`.
3. Validar con difftest contra el ELF original (PS2Recomp / Play!).
4. Eliminar la dependencia del código decompilado.

> **Nota:** `decomp/` contiene material derivado del juego (copyright Konami). No debe publicarse ni distribuirse; el proyecto es personal (ADR-011).
