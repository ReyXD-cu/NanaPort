# docs/ — Documentación técnica

## Contenido

| Archivo | Estado | Descripción |
|---|---|---|
| [`formats.md`](formats.md) | ✅ creado (2026-12-19/20) | Formatos verificados: ISO, ELF, overlays MWo3, NKP/FAT/ALLSC, hojas, `.cg` y controles de texto. |
| `adr/` | ⏳ pendiente | Architecture Decision Records en archivos individuales. Mientras tanto, la tabla resumen vive en [`../PLAN.md`](../PLAN.md). |
| `architecture.md` | ⏳ pendiente | Visión general del runtime nativo (EE, IOP, GS/Vulkan, VU, audio, input, storage). |
| `translation.md` | ⏳ pendiente | Pipeline de traducción, glosario, memoria de traducción y convenciones de estilo. |
| `building.md` | ⏳ pendiente | Build detallado en Windows y WSL2. |
| `debugging.md` | ⏳ pendiente | Difftest, trazas, capturas GS e ImGui. |

## Estado actual

- **Fase 0** prácticamente cerrada: entorno Windows verificado, ISO con hash
  confirmado y submódulos registrados. Queda configurar REA/Ghidra/Rizin y
  Emotion Engine Reloaded en WSL2.
- **Fase 1** en curso: las herramientas de ISO/ELF/MWo3/NKP/`.cg` están
  implementadas y probadas; `translate_extract.py` extrae los 148 241 textos
  jugables con 0 errores. Falta decodificar el interior de `.nkf`/`.nkt` y
  escribir el exportador/reinsertor del pipeline de traducción.
- `formats.md` documenta solo lo **verificado** con evidencia local; los
  puntos abiertos están en su sección 7.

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
