# Lumen Vision Proxy 0.2 — reconstruction-first preview

V0.1 fragmented surfaces into floating cuboids. V0.2 replaces color/depth/normal quantization and grid fallback boxes with perspective-correct inverse-depth RANSAC plane fitting. Large surfaces are fitted first, independently of texture. Finite oriented slabs, compact residual cuboids and conservatively fitted spheres are the only geometry. No triangle meshes, cylinders, neural instance segmentation or persistent world reconstruction yet. Compact residual components are not guaranteed to be individual objects; shape fitting is approximate.

Depth is locally smoothed with RGB-aware weights. Far blue/cloud-like regions connected to the top of the image are conservatively excluded, not a learned sky segmentation system. Small, uncertain patches are discarded rather than filled with arbitrary blocks. Bright compact patches within fitted planes are potential area lights, not confirmed game light sources. This can miss lights, especially full-wall emissive surfaces; --no-emitters disables this heuristic, --no-sky-mask disables sky exclusion.

The renderer remains actual analytic Monte Carlo light transport using Torch CUDA, not native DXR. An edge-aware radiance filter uses primitive IDs, depth and normals; optional static-view sample reuse requires similar source images and matching geometry. No temporal reprojection or camera pose tracking. Hybrid/additive rendering rejects poor depth matches and falls back to the original frame when matched coverage is below 12%. Hybrid still uses a heuristic albedo estimate; additive combines indirect illumination plus a reduced amount of direct proxy lighting. This is not a physical replacement for Roblox lighting. Original shadows may remain. Full mode can still show incomplete proxy geometry; gray background indicates missing data in debug. No injected code or internal game data.

## Install
Download LumenVisionProxy-0.2-Windows-x64 from a successful V0.2 Actions run. Extract the proxy folder alongside your existing vision folder (retain vision/.venv). Replace the old proxy folder or keep a backup. Close prior Lumen programs, run Start-Proxy.bat, focus the game once. No manual AI training, additional model or reinstall if your V0.1 environment works.

Controls: 1 full, 2 hybrid, 3 additive, 4 color-coded geometry debug, F8 original comparison while game focused, C comparison in preview, Q/Esc exit. Different debug colors represent different fitted solids, not real material colors. Console shows number of solids/large planes, emitter candidates, depth-matched coverage and proxy latency. Display cycles/s is not actual path-traced FPS.

    Start-Proxy.bat --mode debug
    Start-Proxy.bat --mode hybrid
    Start-Proxy.bat --mode full --spp 4
    Start-Proxy.bat --mode additive --reflections 0.15
    Start-Proxy.bat --width 64 --fit-width 96 --objects 16 --spp 1 --bounces 1
    Start-Proxy.bat --mode debug --no-sky-mask
    Start-Proxy.bat --image screenshot.png --mode debug --output proxy.png

Reflections affect full/hybrid only; additive preserves the captured reflection. Defaults: 128 internal pixels wide, 144 fitting width, maximum 24 primitives, 2 SPP, 2 bounces, 4Hz depth target, 3Hz proxy target, 30Hz display target. Denoiser and static accumulation on by default; --no-denoise and --no-accumulate disable them. No CUDA performance measurements yet.

## CI verification
CPU tests include analytic intersections, a textured slanted-plane fit, sky exclusion and filter boundary isolation. demo.png is a predefined scene path traced by the renderer. reconstruction.png shows input / exact synthetic relative-depth proxy / color-coded reconstructed solids. This diagnostic uses synthetic exact depth, not actual neural depth on game footage. CI does not test Windows capture or live Roblox reconstruction. The source is experimental and quality remains unverified in real games.
