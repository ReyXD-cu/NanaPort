# build/ — Directorio de build local

Directorio para los artefactos de CMake (`build/Release/`, `build/Debug/`, etc.). Su contenido está ignorado por git salvo este `README.md`.

Los archivos de configuración del proyecto viven en la raíz: `CMakeLists.txt`, `CMakePresets.json` y, si aplica, `cmake/` (toolchains y scripts).

## Presets previstos (`CMakePresets.json`)

| Preset | Descripción |
|---|---|
| `release` | MSVC Release x64, Ninja, optimizaciones máximas |
| `debug` | MSVC Debug x64, símbolos, assertions |
| `relwithdebinfo` | Release + símbolos (profiling) |
| `ci` | Configuración de CI (GitHub Actions) |

## Requisitos

- CMake 3.25+
- Ninja 1.11+
- Visual Studio 2022 17.8+ (MSVC 19.38+)
- Vulkan SDK 1.3.275+
- Windows SDK 10.0.22621+

## Uso

```bash
cmake --preset=release
cmake --build build/Release --parallel
ctest --test-dir build/Release --output-on-failure
```

## Nota

Los artefactos compilados (`build/Release/`, `*.exe`, `*.obj`, etc.) están en `.gitignore`.
