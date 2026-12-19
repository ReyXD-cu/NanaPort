# docs/ — Documentación técnica

## Contenido previsto

| Archivo | Descripción |
|---|---|
| `adr/` | Architecture Decision Records (ADR-001 … ADR-013) |
| `architecture.md` | Visión general de la arquitectura del runtime |
| `formats.md` | Formatos: NKP, MWo3, `.cg`, RWS, PSS |
| `translation.md` | Pipeline de traducción, glosario y convenciones |
| `building.md` | Instrucciones de build detalladas (Windows, WSL2) |
| `debugging.md` | Herramientas de depuración: difftest, trazas, ImGui |

## Decisiones de arquitectura (ADRs)

Tabla resumen (el detalle vive en [`../PLAN.md`](../PLAN.md) y, cuando se creen, en `adr/`):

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

## Estado

🚧 Pendiente de redacción durante las fases 0–2. Las decisiones vigentes están en [`../PLAN.md`](../PLAN.md).
