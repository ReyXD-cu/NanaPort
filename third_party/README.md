# third_party/ - Dependencias y Submódulos

Este directorio contiene submódulos Git (se clonan con `git clone --recurse-submodules`).

## Submódulos

| Ruta | Repositorio | Licencia | Uso |
|------|-------------|----------|-----|
| `PS2Recomp/` | https://github.com/ran-j/PS2Recomp.git | GPL-3.0 | Recompilación estática EE → C++ |
| `ps2kit/` | https://github.com/vs-sr-dev/ps2kit.git | (ver repo) | Software rasteriser GS, utilities |
| `PS2-NANA-decomp/` | https://github.com/sayoridev/PS2-NANA-decomp.git | (ver repo) | Docs formato overlay MWo3, ABI CodeWarrior |
| `ghidra-emotionengine-reloaded/` | https://github.com/chaoticgd/ghidra-emotionengine-reloaded.git | Apache-2.0 | Soporte R5900/VU0 en Ghidra |

## Configuración inicial (pendiente)

```bash
git submodule add https://github.com/ran-j/PS2Recomp.git third_party/PS2Recomp
git submodule add https://github.com/vs-sr-dev/ps2kit.git third_party/ps2kit
git submodule add https://github.com/sayoridev/PS2-NANA-decomp.git third_party/PS2-NANA-decomp
git submodule add https://github.com/chaoticgd/ghidra-emotionengine-reloaded.git third_party/ghidra-emotionengine-reloaded
git submodule update --init --recursive
```

## Nota

Los directorios de los submódulos están en `.gitignore` (solo se versiona `.gitmodules`).  
`README.md` de este directorio sí se versiona.
