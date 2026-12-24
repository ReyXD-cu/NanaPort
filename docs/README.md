# docs/ — Documentación técnica

## Contenido

| Archivo | Estado | Descripción |
|---|---|---|
| [`formats.md`](formats.md) | ✅ creado (2026-12-19/24) | Formatos verificados: ISO, ELF y mapa canónico de funciones, overlays MWo3, NKP/FAT/ALLSC, hojas, `.cg`, controles de texto y diálogo, y cadenas UI. |
| `adr/` | ⏳ pendiente | Architecture Decision Records en archivos individuales. Mientras tanto, la tabla resumen vive en [`../PLAN.md`](../PLAN.md). |
| `architecture.md` | ⏳ pendiente | Visión general del runtime nativo (EE, IOP, GS/Vulkan, VU, audio, input, storage). |
| `translation.md` | ⏳ pendiente | Pipeline de traducción, glosario, memoria de traducción y convenciones de estilo. |
| `building.md` | ⏳ pendiente | Build detallado en Windows y WSL2. |
| `debugging.md` | ⏳ pendiente | Difftest, trazas, capturas GS e ImGui. |

## Estado actual

- **Fase 0** cerrada: entorno Windows y WSL2 verificado, ISO con hash
  confirmado, submódulos registrados y Ghidra 12.2 + EE Reloaded + Rizin
  operativos.
- **Fase 1** cerrada (2026-12-24): las herramientas de ISO/ELF/MWo3/NKP/`.cg` y
  el pipeline de traducción (extracción, exportación, cobertura, desbordes,
  catálogo UTF-8) están implementados y probados; `translate_extract.py` extrae
  los 148 241 textos jugables con 0 errores. El mapa canónico de funciones está
  cerrado (3 275 funciones: Ghidra + 583 suplementos, 0 solapamientos). La
  semántica de runtime de controles y diálogo está documentada, los formatos
  `.nkf`/`.nkt`/`.tmf`/`.txt`/`.bin` están identificados a nivel de
  contenedor/tabla (payload explícitamente sin decodificar) y Noto Sans JP está
  validada localmente con cobertura PASS y métricas provisionales hasta medir
  el cuadro real en Fase 2/3. Próximo hito: **Fase 2** (runtime mínimo
  headless; `CMakeLists.txt` y `src/` se crearán al iniciarla).
- `formats.md` documenta solo lo **verificado** con evidencia local; los
  puntos abiertos están en su sección 8.

## Decisiones de arquitectura (ADRs)

Tabla resumen (el detalle vive en [`../PLAN.md`](../PLAN.md) y, cuando se
creen, en `adr/`):

- **ADR-001:** Runtime en C++20, Windows x64 primero.
- **ADR-002:** PS2Recomp para código EE; decompilación manual para subsistemas críticos.
- **ADR-003:** Play! como referencia dinámica (sin BIOS).
- **ADR-004:** Traducción externa UTF-8 con hook en el render de texto.
- **ADR-005:** Fuente Noto Sans JP (OFL) + atlas dinámico en runtime.
- **ADR-006:** Audio con miniaudio (MIT) + decodificador ADPCM propio.
- **ADR-007:** Vídeo con ffmpeg (LGPL) de carga dinámica opcional; el vertical slice salta vídeo.
- **ADR-008:** Guardado nativo en JSON primero; compatibilidad `.ps2` opcional después.
- **ADR-009:** Licencia MIT para código propio + GPL-3.0 documental por el runtime PS2Recomp.
- **ADR-010:** Backend GS propio mínimo (Opción C) para el vertical slice.
- **ADR-011:** Proyecto personal y no distribuido.
- **ADR-012:** Gestión con OpenCode + ECC (`opencode.json` + `AGENTS.md`).
- **ADR-013:** Build local primero; GitHub Actions (windows-latest) después.
