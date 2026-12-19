# src/ — Runtime nativo (C++20)

Código fuente del port nativo. Cada subdirectorio implementa un subsistema de PS2:

| Directorio | Subsistema PS2 | Responsabilidad |
|---|---|---|
| `common/` | — | Tipos base, macros, shims Sony/Konami, ABI CodeWarrior |
| `ee/` | Emotion Engine | CPU MIPS R5900 recompilada, memoria plana, syscalls, fixups |
| `iop/` | IOP | Módulos IRX, RPC, SIF, HLE syscalls (`SifLoadModule`, `sceCdRead`, etc.) |
| `gs/` | Graphics Synthesizer | Backend Vulkan (Opción C: mínimo propio), GIF/VIF, sprites 2D, blending, texto |
| `vu/` | Vector Units | VU0 macro mode, microcódigo VU1 (mínimo para Nana), VIF unpack |
| `audio/` | SPU2 / RWA | Decodificador ADPCM (frames de 16 bytes), mezcla estéreo, miniaudio/WASAPI |
| `video/` | IPU / PSS | MPEG-2 + ADX (ffmpeg opcional), subtítulos; fallback: saltar vídeo |
| `input/` | PAD | DualShock 2 → XInput/teclado, vibración |
| `storage/` | Memory Card | Guardado nativo JSON + compatibilidad `.ps2` opcional (Play!/PCSX2) |
| `disc/` | CDVD | Lector ISO 9660, paquetes NKP, cargador de overlays MWo3 |
| `ui/` | — | Ventana GLFW/SDL, swapchain Vulkan, Dear ImGui (debug) |

## Punto de entrada

`main.cpp` — bucle principal (esquema previsto):

```cpp
while (running) {
    EE::step();      // Ejecuta instrucciones EE recompiladas
    IOP::poll();     // Procesa RPC, IRQs, CDVD
    GS::frame();     // Renderiza el frame (Vulkan)
    Audio::update(); // Mezcla y reproduce audio
    Input::poll();   // Lee gamepad/teclado
}
```

## Compilación (cuando exista CMakePresets.json, Fase 2)

```bash
cmake --preset=release
cmake --build build/Release --parallel
```

## Dependencias principales

- **Vulkan SDK** — gráficos.
- **miniaudio** (MIT) — salida de audio (header-only, vía submódulo/dependencia en `third_party/`).
- **GLFW** (zlib) — ventana/input (alternativa: SDL2).
- **fmt** (MIT) — logging formateado.
- **nlohmann/json** (MIT) — configuración y guardado.
- **PS2Recomp runtime** (GPL-3.0) — código EE recompilado (submódulo).
