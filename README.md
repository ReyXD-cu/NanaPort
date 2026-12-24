# NanaPort — Port nativo de Nana (PS2) a Windows x64

Port nativo en C++20 del videojuego **Nana (ナナ)** de PlayStation 2 (SLPM-65914, Konami, 2005), con traducción al **español neutro** y voces originales en japonés.

> Proyecto **personal y no distribuido** (ADR-011). El repositorio no incluye la ISO, la BIOS ni assets del juego; se requiere una copia legal propia de `Nana.iso`.

## Estado

**Fases 0 y 1 — Entorno, preservación, extracción y traducción** (cerradas). Próximo hito: **Fase 2 — runtime mínimo headless**.

- [x] Repositorio y estructura base
- [x] Hash SHA-256 de `Nana.iso` verificado
- [x] Configuración de agentes (OpenCode + ECC) en `opencode.json` y `AGENTS.md`
- [x] Herramientas de build/análisis instaladas en Windows (VS 2026/MSVC 19.50, CMake 4.1.1, Ninja 1.12.1, Vulkan SDK 1.4.370.0, Python 3.13.17, 7-Zip 26.06)
- [x] WSL2 con Ubuntu 26.04.1 LTS
- [x] Submódulos clonados y fijados (`PS2Recomp`, `ps2kit`, `PS2-NANA-decomp`, `ghidra-emotionengine-reloaded`)
- [x] REA + Ghidra + Emotion Engine Reloaded + Rizin configurados (WSL2)
- [x] Herramientas Python de extracción/análisis y pipeline de traducción (263 tests)
- [x] Corpus de 1 092 scripts `.cg` extraído (148 241 textos, 0 errores) y mapa canónico de 3 275 funciones
- [x] Semántica de runtime de controles/diálogo y formatos de hojas documentados; Noto Sans JP validada localmente (cobertura PASS)

Consulta el plan completo en [`PLAN.md`](PLAN.md).

## Estructura del repositorio

```text
NanaPort/
├── .github/          # CI, plantillas de issues/PR (Fase 6)
├── docs/             # Documentación técnica y ADRs (docs/adr/)
├── tools/            # Scripts Python de análisis, extracción y traducción
├── src/              # Runtime nativo C++20
│   ├── common/       # Tipos base, macros, shims Sony/Konami
│   ├── ee/           # CPU Emotion Engine (R5900 recompilado, syscalls, memoria)
│   ├── iop/          # IOP, IRX, RPC, SIF
│   ├── gs/           # GS + backend Vulkan (Opción C: backend mínimo propio)
│   ├── vu/           # VU0/VU1, VIF
│   ├── audio/        # SPU2, RWA, ADPCM, miniaudio
│   ├── video/        # IPU, PSS/MPEG-2 (fallback: saltar vídeo), subtítulos
│   ├── input/        # PAD, DualShock 2, teclado/mando
│   ├── storage/      # Guardado nativo JSON (compat .ps2 opcional)
│   ├── disc/         # ISO 9660, NKP, overlays MWo3
│   ├── ui/           # Ventana, swapchain, Dear ImGui (debug)
│   └── main.cpp      # Entry point y bucle principal
├── decomp/           # Código decompilado de referencia (no se compila directo)
├── translation/      # Pipeline de traducción (extract, workspace, insert, fonts)
├── assets/           # Shaders propios y placeholders (nunca assets del juego)
├── tests/            # Unit tests, difftests, round-trip, regresión
├── third_party/      # Submódulos (PS2Recomp, ps2kit, ...)
├── build/            # Directorio de build local (ignorado salvo README)
├── CMakeLists.txt    # (pendiente, Fase 2)
├── CMakePresets.json # (pendiente, Fase 2)
├── PLAN.md           # Plan maestro del proyecto
├── AGENTS.md         # Guía para agentes (reglas, convenciones, comandos)
├── opencode.json     # Configuración de OpenCode para este proyecto
└── LICENSE / LICENSES.txt / NOTICE
```

## Requisitos

- Windows 10/11 x64
- Visual Studio 2022 17.8+ o superior (en este entorno: VS Professional 2026 18.2, MSVC 19.50)
- CMake 3.25+ y Ninja (incluidos con Visual Studio; aquí 4.1.1 y 1.12.1)
- Vulkan SDK 1.3.275+ (aquí 1.4.370.0)
- Python 3.11+ (aquí 3.13.17)
- Git y 7-Zip (ISO)

Para análisis estático (WSL2 Ubuntu 24.04+; aquí Ubuntu 26.04.1): Node.js 22 LTS, REA, Ghidra 12.1+, Rizin y la extensión `ghidra-emotionengine-reloaded`.

## Puesta en marcha

```bash
git clone --recurse-submodules https://github.com/ReyXD-cu/NanaPort.git
cd NanaPort

# Cuando existan CMakeLists.txt y CMakePresets.json (Fase 2)
cmake --preset=release
cmake --build build/Release --parallel
ctest --test-dir build/Release --output-on-failure
```

## Uso

```powershell
# Requiere una copia legal propia de Nana.iso (no incluida en el repo)
.\build\Release\nana_pc.exe --iso C:\ruta\a\Nana.iso
```

## Licencia y avisos

- **Código original del port:** MIT (ver [`LICENSE`](LICENSE)).
- **Runtime PS2Recomp:** GPL-3.0. Al tratarse de un proyecto personal no distribuido (ADR-011), no se publica ningún binario; si el proyecto se distribuyera alguna vez, el binario combinado debería cumplir GPL-3.0.
- **Assets del juego:** copyright Konami Digital Entertainment / KCEJ. No se incluyen en el repositorio ni en paquetes.
- Ver [`LICENSES.txt`](LICENSES.txt) y [`NOTICE`](NOTICE).

## Documentación

- [`PLAN.md`](PLAN.md) — plan maestro (fases, hitos, decisiones y ADRs)
- [`AGENTS.md`](AGENTS.md) — reglas y convenciones para agentes de desarrollo
- [`docs/README.md`](docs/README.md) — documentación técnica prevista
