# third_party/ — Dependencias y submódulos

Este directorio contiene submódulos Git fijados a commits concretos (se clonan con
`git clone --recurse-submodules` o `git submodule update --init --recursive`).

## Submódulos registrados (2026-12-19)

| Ruta | Repositorio | Revisión fijada | Licencia | Uso |
|------|-------------|-----------------|----------|-----|
| `PS2Recomp/` | https://github.com/ran-j/PS2Recomp | `a25c97a` (v0.4-62) | GPL-3.0 | Recompilador estático EE → C++ y runtime (`ps2xRecomp`, `ps2xRuntime`, `ps2xIOP`) |
| `ps2kit/` | https://github.com/vs-sr-dev/ps2kit | `f88f20d` (main) | MIT | Toolkit PS2 en Python puro: `disc`, `mwo3`, `elf`, `ee`, `recomp`, `runtime`, ADPCM/PSS/GS/VU |
| `PS2-NANA-decomp/` | https://github.com/sayoridev/PS2-NANA-decomp | `cc61eb5` (main) | MIT (código/docs reconstruidos) | Decompilación de referencia de Nana: `docs/disc-map.md`, `overlay-format.md`, `asset-formats.md`, `executable.md`, símbolos y notas |
| `ghidra-emotionengine-reloaded/` | https://github.com/chaoticgd/ghidra-emotionengine-reloaded | `4c787f8` (v2.1.39) | Apache-2.0 | Extensión Ghidra para R5900/VU0, `.mdebug`, analizadores EE |

> **Nota sobre licencias:** el MIT de `PS2-NANA-decomp` aplica solo al código
> reconstruido y documentación original; no otorga derechos sobre el juego ni sus
> assets. Ningún submódulo incluye la ISO ni datos extraídos del juego. Ver
> [`../LICENSES.txt`](../LICENSES.txt).

## Flujo habitual

```bash
# Clonar el repo con submódulos
git clone --recurse-submodules https://github.com/ReyXD-cu/NanaPort.git

# Actualizar/restaurar submódulos al commit fijado
git submodule update --init --recursive

# Consultar estado y revisiones
git submodule status
```

## Notas de uso

- Los directorios de los submódulos están registrados como *gitlinks*; sus contenidos
  no se commitean en el repo padre. No editar directamente dentro de un submódulo
  desde NanaPort: los cambios van en el repo propio de cada submódulo y se actualiza
  el pin deliberadamente.
- `ps2kit/` es Python puro para las capas 1–4 (sin dependencias) y puede usarse ya
  desde Windows con Python 3.13 (`python -m ps2kit.disc Nana.iso --info`, etc.).
- `PS2-NANA-decomp/` aporta la referencia más detallada del formato de Nana:
  - `docs/disc-map.md` — inventario de la ISO (rutas, tamaños, roles)
  - `docs/overlay-format.md` — MWo3 (`OVL/*.BIN`, base `0x00b7f800`)
  - `docs/asset-formats.md` — NKP (cabecera + índice FAT), RWS/ADPCM, NKF/NKT (la etiqueta upstream «Dialog / Config» no se sostiene con los binarios locales; ver `docs/formats.md` §4)
  - `docs/executable.md` — ELF `SLPM_659.14` (entry `0x00100008`, `$gp=0x005ab270`)
- `PS2Recomp/` se compila con CMake + MSVC; `ghidra-emotionengine-reloaded/` se
  compila con Gradle contra una instalación de Ghidra (`-PGHIDRA_INSTALL_DIR=...`).
