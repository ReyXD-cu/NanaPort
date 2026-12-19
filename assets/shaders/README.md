# assets/shaders/ - Shaders Vulkan

Shaders compilados (`.spv`) y fuentes (`.vert`, `.frag`, `.glsl`) para el backend GS/Vulkan.

## Shaders Previstos (Fase 3)

| Shader | Uso |
|--------|-----|
| `sprite.vert/frag` | Quads texturados 2D (sprites, backgrounds, UI) |
| `text.vert/frag` | Atlas de glifos dinámico, alpha blending |
| `fade.vert/frag` | Transiciones (fade in/out) — blend aditivo |
| `present.vert/frag` | Blit framebuffer final a swapchain |

## Convenciones

- GLSL 450 (Vulkan 1.1+)
- Compilar offline con `glslc` → `.spv` (se generan en build, no se commitean)
- Uniform buffers con layout std140
- Push constants para transforms por draw

## Estado

🚧 Pendiente (Fase 3). Los `.spv` se generan en tiempo de build vía CMake.
