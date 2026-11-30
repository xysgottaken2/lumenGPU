# Lumen Universal Lite 0.2 — reconstruction renderer preview

Standalone Windows Graphics Capture + Direct3D 11 GPU renderer. No game mods, injection, game memory access, game input forwarding, network connection or anti-cheat modifications. Frames stay in transient GPU resources. Use only where capture is permitted. Protected content can be blank. This is single-view screen-space transport over a depth proxy, not true full-scene path tracing.

## Run

Requires Windows 10 2004 or Windows 11, D3D11 feature level 11 and the Visual C++ runtime. Download the successful LumenLite-0.2-Windows-x64 build artifact from the Lite workflow, extract all files, and launch LumenLite.exe with lite.hlsl beside it. Primary monitor is captured by default; LumenLite.exe --list lists monitors and LumenLite.exe 1 selects monitor 1. The preview is placed on a different monitor when available. The program requests Windows capture exclusion for its own window and refuses capture if that request fails. The capture border may remain visible. Stop if capture feedback occurs. Single-monitor fullscreen is a viewer, not a playable overlay. Keep the game focused and use a second display for gameplay. SDR only; exclusive fullscreen and HDR are not validated.

## How it works

1. Copy captured BGRA frames into a D3D11 texture.
2. Estimate an albedo-like color with bounded local luminance normalization and optional edge-preserving prefilter; estimate relative depth from low-frequency luminance and vertical position. These are heuristics, not AI or actual recovered G-buffers.
3. Reconstruct camera-relative surface positions using an assumed FOV. Estimate normals from adjacent positions, choosing the smaller depth discontinuity.
4. Start each radiance calculation at zero. Compute direct light from a new adjustable virtual sun and optional shadow ray; sample cosine-weighted directions, march projected rays against the estimated visible surface, evaluate one or two bounces, and use a procedural sky for misses. A weak optional specular lobe approximates reflections. Original captured RGB is used as a reflectance estimate, not copied into the new radiance buffer.
5. Accumulate newly computed lighting in a ping-pong temporal history, rejecting large changes in depth and color. The history is cleared on reset/settings changes. Present only the finished image; no intentional black flashes between frames. Static images continue accumulating at up to about 30 updates/s when the temporal option is on. Original/legacy/depth/albedo/black debug modes are available.
6. Apply simple tone mapping, gamma encoding and bilinear upscale. No neural depth, learned intrinsic decomposition, motion vectors, spatial denoiser beyond prefilter, full-scene geometry, off-screen tracing, DXR or frame generation. Existing lighting may remain baked into estimated colors; HUDs and flat text may produce bogus geometry. Motion can ghost. Shadows and bounce hits are approximate. This is an experimental renderer, not a physical reconstruction or a production-quality path tracer.

## Controls (Lite window focused)
- 1: performance — 33% internal scale, 1 SPP, 8 steps, 1 bounce
- 2: balanced (default) — 50%, 1 SPP, 12 steps, 1 bounce
- 3: quality — 67%, 2 SPP, 16 steps, 2 bounces
- 4: ultra — 100%, 2 SPP, 24 steps, 2 bounces
- B: cycle preset bounce count / forced one / forced two
- F1: original monitor image; F2: depth proxy
- F3: prefilter; F4: indirect screen-space hits (off = sky-only indirect); F5: direct shadow rays; F6: specular lobe; F7: temporal history
- F8: switch to V0.1 additive mode and back (uses original preset ray counts)
- F9: estimated albedo debug; F10: zero-radiance black debug
- Left/right and up/down: change virtual sun direction
- +/-: illumination strength (0 = black in reconstruction mode); P: freeze input; F11: fullscreen; Esc: leave fullscreen

Internal dimensions capped at 1920x1080. Processed FPS is not game FPS. VSync is on. Presets and actual quality/performance have not been benchmarked on a physical GPU. Start with preset 1 on an RTX 2060.

## Build
Visual Studio 2022 C++ tools, recent Windows SDK (C++/WinRT), CMake:
```
cmake -S lite -B lite-build -G "Visual Studio 17 2022" -A x64
cmake --build lite-build --config Release
```
CI builds the executable and compiles all HLSL entry points using FXC. The shader also compiles at runtime. CI does not exercise interactive monitor capture or GPU output. No successful build or runtime test should be assumed until verified.
