# Lumen Universal Lite 0.1 — monitor relighting preview

Standalone Windows Graphics Capture + Direct3D 11 GPU post-process. No game mods, game injection, memory inspection, game input forwarding, network connection, or anti-cheat modification. Captured frames stay in transient GPU resources. Use with applications and content you are allowed to capture; protected content may be blank. This is not a general geometry capture system or genuine 3D path tracing.

## Run
Requires Windows 10 2004 or Windows 11, a D3D11 feature-level 11 GPU, and the matching Visual C++ runtime. Download the successful LumenLite-0.1-Windows-x64 CI artifact, extract it, and run LumenLite.exe with lite.hlsl beside it. Default source is the primary monitor. To list monitors: LumenLite.exe --list. To capture another: LumenLite.exe 1. Windows may show a capture border. The app opens its output on the next monitor if one exists and requests Windows capture exclusion for its own window. If the exclusion request fails it refuses to capture. Single-monitor window exclusion, recursion behavior, HDR, monitor changes and exclusive fullscreen have not been tested; stop immediately if feedback occurs. Use a second monitor for interactive gameplay while the game retains focus. This preview is a viewer, not a click-through overlay or frame replacement; a fullscreen preview on the only monitor will interfere with game controls. Run games in windowed/borderless mode. Only SDR is targeted.

## Controls (when Lite is focused)
- 1: performance, 33% internal scale, 2 rays x 5 steps
- 2: balanced (default), 50% scale, 4 rays x 8 steps
- 3: quality, 67% scale, 6 rays x 10 steps
- 4: ultra, 100% scale, 8 rays x 12 steps
- F1 original capture comparison; F2 pseudo-depth debug
- F3 edge-aware prefilter; F4 diffuse color bleed; F5 occlusion; F6 approximate reflections; F7 temporal accumulation
- Plus/minus: strength; P pause capture copying; F11 fullscreen; Esc leave fullscreen
- Internal dimensions capped at 1920x1080. Output scales bilinearly to the window. Processed FPS is the viewer's measured update rate, not game FPS. VSync is enabled.

## Technique and limitations
Monitor BGRA pixels are copied on GPU, lightly bilateral-filtered in linear color space, and assigned a deliberately simple brightness/vertical-position pseudo-depth. Gradients supply approximate surface normals. Randomized screen-space rays search nearby pixels for proxy depth discontinuities and estimate diffuse color bleed, ambient occlusion and weak directional reflections. A same-pixel temporal history reduces stochastic noise and rejects major luminance changes. No actual geometry, material, G-buffer or motion vectors are available; effects may be incorrect, ghost or follow image edges instead of physical surfaces. Hidden/off-screen objects are unavailable. The prefilter cannot recover a clean unlit game image or reliably remove original shadows. There is no AI model, neural depth estimation, real multi-bounce path tracing, DLSS, DXR acceleration or frame generation in this release. The existing LumenGPU renderer is unchanged. Full-screen HUD/text may be affected. No GPU or game benchmark has been performed.

## Build
Install Visual Studio 2022 C++ tools, a recent Windows SDK with C++/WinRT, and CMake. From repository root:
```
cmake -S lite -B lite-build -G "Visual Studio 17 2022" -A x64
cmake --build lite-build --config Release
```
The application compiles its HLSL on launch; CI also compiles each shader using FXC. CI does not exercise interactive monitor capture or GPU output.
