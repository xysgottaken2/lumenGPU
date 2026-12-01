# Lumen Vision Hybrid 0.2 — responsiveness preview

This is an experimental source update for Vision 0.1. Existing DXR shaders and Go bridge protocol are unchanged. V0.2 separates camera tracking/publishing from the neural depth and immutable mesh upload worker. It uses short-baseline Lucas–Kanade optical flow, PnP and ORB relocalization. After 0.8 seconds of tracking failure it resets the local map and requests fresh depth instead of indefinitely waiting for a match to an old keyframe. Generation IDs reject late results from a reset map. Tracking is still approximate and recovery can temporarily show an empty scene.

## Upgrade from 0.1

Close all Lumen programs. Download the artifact LumenVisionHybrid-0.2-Windows-x64 from a successful Windows build of this branch and extract it over your existing Lumen folder, retaining vision/.venv. Run vision/Update-Vision.bat once, then Start-Vision.bat. You do not need to reinstall PyTorch or download the model again if its cache is intact. New installations use Setup-Vision.bat.

Alternatively, with your existing 0.1 binaries, copy the Python and BAT files from this branch's vision folder over the old vision folder and run Update-Vision.bat. No new renderer binary is necessary for these changes.

## Test

1. Open a permitted Roblox experience. Start-Vision.bat, wait until the CUDA model initializes, then focus the Roblox game window once. The exact default window title is Roblox. The capture uses the selected HWND through Windows Graphics Capture (not a process hook or full monitor capture). Keep Roblox open and unminimized. Some windows may throttle while occluded/unfocused; this does not bypass capture restrictions.
2. F8 while the game is focused pauses/resumes reconstruction. F9 clears active geometry and tracking without restarting, until the session allocation limit is reached. The same window can remain the capture source while you inspect Lumen. No automatic desktop fallback.
3. Start with slow first-person movement and a consistent 70-degree vertical FOV. Read the status console: capture cycles Hz, successful tracking Hz, publisher Hz, inliers, busy flag and upload errors. Render FPS is independent. Publisher rate is the most recently measured rate and can be stale during intentional pauses; it is not game FPS.
4. If WGC fails, try Start-Vision.bat --foreground-capture, which captures only the foreground game's client rectangle using MSS. This fallback pauses when you switch to Lumen, and cannot guarantee other always-on-top windows do not overlap the game.

Defaults: 480px analysis width, 280px neural model long side, 64 grid width, 24Hz tracking target, 8 active keyframes, minimum 0.7s between neural requests. Try --hz 15 --grid 48 --keyframes 5 for lower CPU cost. Renderer settings: 0.5 scale, 1 SPP, 1 bounce, denoising on, frame generation off. No FPS promises.

## Scope and limitations

- New keyframes replace nearby similarly oriented views and retain up to eight active views by default. This is coarse replacement, not full dynamic object tracking or SLAM loop closure. Geometry, colors, HUD and lighting remain estimates.
- The legacy bridge/native renderer has immutable mesh/texture slots and append-only resource caches. Active mesh removal does not free all old GPU/server resources. A session is limited to 120 uploads or 1.4M uploaded vertices, whichever comes first. On reaching the limit restart all components. F9 resets the active map, not the underlying immutable resource budget.
- No ONNX migration yet, to retain the existing CUDA PyTorch install. No client injection, memory access, anti-cheat bypass or game input forwarding. Only capture authorized visible content through the OS.
- Windows capture, tracking recovery, CUDA inference and actual performance have not been runtime-tested. CI tests cover geometry and synthetic optical flow, not actual game rendering. Use the same binary version of the bridge and renderer as one another.
