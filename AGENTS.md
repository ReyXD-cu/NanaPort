# AGENTS.md — NanaPort

Guía persistente para agentes que trabajen en este repositorio. La fuente de verdad del proyecto es [`PLAN.md`](PLAN.md): léelo antes de proponer cambios de arquitectura o iniciar una fase.

## Contexto

- **Proyecto:** port nativo para Windows x64 del juego PS2 **Nana (ナナ)** (SLPM-65914, Konami, 2005) + traducción al **español neutro** (voces japonesas originales).
- **Estado:** Fases 0 y 1 cerradas (2026-12-24); próximo hito: Fase 2 (runtime mínimo headless).
- **Alcance:** proyecto estrictamente personal y no distribuido (ADR-011).

## Reglas críticas (no negociables)

1. **`Nana.iso` es de solo lectura.** Nunca modificarla. Está en `.gitignore` y nunca debe commitearse.
2. **Nunca commitear assets del juego** (ni extraídos ni copiados): ELF, overlays `OVL/*.BIN`, `*.NKP`, `*.cg`, `*.nkf`, `*.nkt`, `*.RWS`, `*.PSS`, TIM2, texturas, fuentes originales, BIOS, saves, etc. Todo se extrae a directorios locales ignorados (`extracted/`, `work/`, `~/work/nana_extracted/...`) o se carga en runtime desde la ISO que aporta el usuario.
3. No hacer `git add -f` de archivos ignorados. No debilitar el `.gitignore` estricto.
4. Cualquier ISO parcheada va a una copia (p. ej. `Nana_patched.iso`, también ignorada).
5. Comandos destructivos requieren confirmación (ver skill `safety-guard`).
6. Documentación y comunicación en **español**; código, nombres de archivos y símbolos en **inglés**.

## Estructura del repositorio

| Ruta | Contenido |
|---|---|
| `src/` | Runtime nativo C++20 (`common/`, `ee/`, `iop/`, `gs/`, `vu/`, `audio/`, `video/`, `input/`, `storage/`, `disc/`, `ui/`, `main.cpp`) |
| `decomp/` | Código decompilado de referencia (`elf/`, `overlays/`); no se compila directo |
| `tools/` | Scripts Python de extracción/análisis (`parse_nkp.py`, `parse_mwo3.py`, `parse_cg.py`, `translate_*.py`, `iso_explore.py`, `elf_analyze.py`) |
| `translation/` | Pipeline de traducción (`extract/`, `workspace/`, `insert/`, `fonts/`); workspace ignorado salvo `glossary.yml`, `tm.json`, `README.md` |
| `assets/` | Solo placeholders/shaders/fuentes descargables; nunca assets del juego |
| `tests/` | Unit tests, difftests, regression |
| `third_party/` | Submódulos: `PS2Recomp`, `ps2kit`, `PS2-NANA-decomp`, `ghidra-emotionengine-reloaded` |
| `docs/` | Documentación técnica y ADRs en `docs/adr/` |
| `build/` | Configuración de build (presets CMake) |
| `opencode.json` | Config de OpenCode del proyecto (skills ECC precargadas) |

## Convenciones

- **C++20**, CMake ≥3.25, Ninja, MSVC 19.38+ (VS 2022 17.8+ o superior; el entorno actual usa VS 2026 18.x / MSVC 19.50), Vulkan SDK 1.3.275+. Seguir C++ Core Guidelines (skill `cpp-coding-standards`).
- **Python 3.11+** para `tools/`: `pathlib`, UTF-8 explícito, type hints, `argparse`; tests con pytest (skills `python-patterns`, `python-testing`).
- **Commits:** Conventional Commits (`feat:`, `fix:`, `docs:`, `chore:`, `refactor:`, `test:`), con scope cuando aplique (`ee`, `gs`, `audio`, `disc`, `tools`, `translation`, `docs`...).
- **ADRs:** toda decisión técnica relevante se registra en `docs/adr/ADR-XXX-*.md` (o se actualiza la tabla de ADRs de `PLAN.md`).
- **Progreso:** marcar hitos en `PLAN.md` → «PRÓXIMOS PASOS INMEDIATOS».
- **UTF-8** sin BOM; finales de línea LF (`.gitattributes`).

## Flujo por fase

1. **Fase 0 (cerrada):** entorno, repo, hash ISO, submódulos.
2. **Fase 1 (cerrada):** extracción/análisis (ISO → ELF/overlays/NKP → `.cg` Shift-JIS → workspace JSON) y pipeline de traducción; cierre documentado en `PLAN.md` §1.8.
3. **Fase 2 (siguiente):** PS2Recomp + runtime mínimo headless (boot hasta `main` @ `0x0013B8B0`).
4. **Fase 3:** vertical slice: menú + `evt_001` en español, GS propio mínimo, audio RWA, input.
5–6. Juego completo, traducción total, QA, empaquetado.

Antes de cambios de alto riesgo (formato, memoria, traducción insertada): skill `change-impact`. Tras cambios: verificación con builds/tests/round-trip (`verification-loop`, `tdd-workflow`).

## Herramientas ECC/OpenCode disponibles

Precargadas por proyecto vía `opencode.json` (siempre activas):

- `cpp-coding-standards`, `cpp-testing` — C++ runtime y tests GoogleTest/CTest
- `python-patterns` — herramientas Python
- `leanrea` — ingeniería inversa de formatos/ELF/overlays con inspección local acotada
- `i18n-sync` — pipeline de traducción/glosarios
- `architecture-decision-records` — ADRs
- `change-impact`, `safety-guard`, `conventional-commit-review`, `documentation-lookup`

> **Nota de configuración:** el array `instructions` de `opencode.json` reemplaza al del
> `~/.config/opencode/opencode.json` global para precargar solo las skills relevantes al
> proyecto (evita inyectar skills de frontend/otros lenguajes). El catálogo global de
> skills, agentes y comandos sigue disponible bajo demanda mediante la tool `skill`.

Bajo demanda (disponibles vía la tool `skill` o comandos):

- Skills: `python-testing`, `git-workflow`, `search-first`, `blueprint`, `windows-desktop-e2e`, `module-regression`, `osint-investigation`, `code-tour`, `codebase-onboarding`, `council`, `eval-harness`, `verification-loop`, `tdd-workflow`, `security-review`, `coding-standards`, `strategic-compact`
- Agentes: `cpp-reviewer`, `cpp-build-resolver`, `python-reviewer`, `security-reviewer`, `planner`, `architect`, `doc-updater`, `refactor-cleaner`, `code-reviewer`, `tdd-guide`
- Comandos: `/cpp-build`, `/cpp-review`, `/cpp-test`, `/python-review`, `/plan`, `/orchestrate`, `/verify`, `/tdd`, `/code-review`, `/security`, `/build-fix`, `/learn`, `/checkpoint`, `/update-docs`, `/update-codemaps`, `/test-coverage`
- Orquestación multi-PR: `orch-add-feature`, `orch-fix-defect`, `orch-refine-code`, `orch-build-mvp`, `orch-pipeline`, `orch-review`

## Comandos (se irán añadiendo al crear cada componente)

```bash
# Build (cuando exista CMakeLists.txt)
cmake --preset=release
cmake --build build/Release --parallel
ctest --test-dir build/Release --output-on-failure

# Ejecución del port
./build/Release/nana_pc.exe --iso "C:\Work\NanaPort\Nana.iso"

# Pipeline de traducción (Fase 1)
python3 tools/translate_extract.py --iso Nana.iso --out translation/workspace --format json
```

## Referencias rápidas

- Plan maestro: `PLAN.md`
- Licencias: `LICENSE`, `LICENSES.txt`, `NOTICE`
- Hash ISO verificado: `4491920966F6CC5412AB5E58D01E4BA7EABB1FC4E677C7D58254D3FAE8120419`
- Entry point ELF: `0x00100008`; `$gp`: `0x005AB270`; `main`: `0x0013B8B0`
