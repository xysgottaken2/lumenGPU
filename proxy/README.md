# Lumen Vision Proxy 0.1 — experimental analytic primitive rendering

No LNR model training. No generated triangle meshes, game injection, client memory access, camera pose tracking, persistent scene reconstruction, or game input forwarding. Uses the OS-selected game window, the existing public Depth Anything V2 Small model, and a camera-relative proxy rebuilt from each accepted snapshot. The actual renderer uses PyTorch CUDA batched analytic ray/solid intersections, not native DXR; the old LumenGPU bridge is not required. It shoots a primary ray through each pixel of the selected internal render resolution, samples rectangular emissive faces with shadow visibility, then traces diffuse secondary rays for GI. Optional approximate glossy reflections are calculated from the proxy solids, with user-controlled uniform roughness and reflection strength. This is a small experimental Monte Carlo renderer, not a production physically complete renderer.

## Install

Download LumenVisionProxy-0.1-Windows-x64 from a successful Proxy CI run, extract the proxy folder beside the existing vision folder, retain vision/.venv. Close the old Lumen programs. Double-click Start-Proxy.bat, focus Roblox once, keep the captured window unminimized. No LNR weights, no training, no bridge/server, no reinstall if the old environment works. Set PROXY_PYTHON to a compatible existing Python executable if the launcher cannot find it. The previously downloaded Depth Anything model is reused if its cache is available.

## Modes
- 1 Full: display the ray-traced approximate solids, without original textures.
- 2 Hybrid: approximate removal of low-frequency original shading, then apply path-traced direct/indirect lighting to estimated albedo. This is a simple luminance heuristic, not a learned intrinsic-image decomposition; baked shadows may remain.
- 3 Additive (default): keep the original pixels and add confidence-weighted diffuse GI. No replacement of original shadows.
- 4 Debug: show the fitted primitive surfaces.
- F8 while game focused or C in preview toggles original. Q/Esc in preview exits.

## Useful commands (run in the proxy folder)
    Start-Proxy.bat --demo --mode full --spp 32 --width 192 --output demo.png
    Start-Proxy.bat --mode full
    Start-Proxy.bat --mode hybrid --reflections 0.15 --roughness 0.4
    Start-Proxy.bat --mode additive --strength 1.5 --exposure 2
    Start-Proxy.bat --width 64 --objects 24 --spp 1 --bounces 1
    Start-Proxy.bat --image screenshot.png --mode debug --output proxy.png
    Start-Proxy.bat --window-title "Exact game title"

Default 128 internal pixels wide, 1 SPP, 2 diffuse bounces, 40 solids max, 4Hz neural depth target, 3Hz proxy generation target, 30Hz display target. None of these rates have been benchmarked on RTX 2060. Asynchronous depth and proxy rendering are independent of display, which falls back to original if the fitted proxy is stale or does not match. Confidence masks reduce color changes in depth-mismatched areas. Low-SPP lighting can be noisy; no temporal accumulation or denoiser yet. Glossy reflections are optional in full/hybrid only; additive preserves the original reflection. Disable heuristic emitter detection with --no-emitters.

## Limitations
Oriented cuboids, thin finite plane slabs and spheres are the only primitive types in 0.1; no cylinders yet. Planes/boxes fitted from depth regions may be fragmented, approximate or overlapping. Sphere detection is conservative and may rarely activate. No absolute metric scale; FOV defaults to 70 vertical degrees and can be overridden. Off-screen geometry is unknown. Light/material/emissive classification is heuristic from visible RGB; bright non-emissive objects can be misclassified and invisible lights cannot be recovered. Reflection roughness is a global control, not real game material extraction. Additive mode does not remove shadows; hybrid cannot reliably recover albedo. Preview is external, not a game overlay. Actual game rendering and GPU speed require testing.

CI runs CPU synthetic tests and renders a small offline analytic demo; it does not validate Windows capture, actual neural-depth fitting, or CUDA performance. Package is Python scripts using the existing Vision environment, not a standalone executable.
