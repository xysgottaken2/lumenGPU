# Lumen Neural Rendering 0.1 (experimental)

A small learned relighting network, independent of Lumen Lite, mesh reconstruction, camera tracking and the DXR runtime. Uses the captured RGB image and relative depth from Depth Anything V2 Small. Predicts bounded RGB residuals at low resolution and resizes the residual to the original image. The output approximates path-traced appearance; it is NOT physical path tracing during gameplay. No NVIDIA proprietary model, DLL, weights or SDK are used.

## CI training (no user training required)

The LNR 0.1 train and package workflow runs on changes to lnr/** on this branch. Standard Linux CPU runner; no paid GPU runner requested. It runs synthetic tests, generates 512 randomized analytic 3D scenes at 128x80 plus 64 held-out scenes, renders a conventional direct-lit approximation and actual Monte Carlo 3D path-traced reference (8 samples per pixel, three secondary bounces, 16 samples for validation), trains a compact residual U-Net for 10 epochs, saves the best validation checkpoint and packages it. Training is bounded to a 240-minute job; failure or timeout means there is no successful artifact. No large dataset is uploaded. The workflow can also be dispatched if GitHub exposes it in Actions (new workflows may require presence on the default branch for manual dispatch).

The conventional input uses an analytic first-hit direct-light approximation, not an actual Roblox/raster engine. Materials are colored diffuse surfaces and mixtures with ideal specular reflection; shapes are boxes, spheres and floor/walls. No texture-rich real gameplay training yet. Training uses noisy/blurred normalized inverse-depth proxies, not neural depth predictions. This is a significant domain gap. Reference renders are noisy at low sample counts. The model may fail to generalize, particularly to GUI, complex material effects, distant or hidden light sources and unseen lighting styles. No video-temporal training or motion-vector reprojection in this initial version.

The artifact contains:
- lnr.pt: trained best-validation checkpoint, not a random-weight placeholder
- validation.png: original / neural prediction / path-traced target, side by side
- metrics.json: held-out MAE, unmodified baseline MAE, sample counts and training history
- runtime and launcher

A finite checkpoint is packaged even if it fails to beat the held-out baseline, with an explicit CI warning. Inspect the metrics before trusting the model. The workflow is not a GPU/Windows performance test. Training can be resumed using train.py --resume path/to/lnr.pt with an accessible checkpoint, but automatic cross-workflow resume is not implemented.

## Windows install with existing Vision environment

1. Download LumenNeuralRendering-0.1-Windows-x64 from a successful LNR workflow run, not the repository source ZIP. Extract its lnr folder beside your old vision folder so vision/.venv stays intact.
2. Close old Lumen Bridge, DXR and Vision processes. Run lnr/Start-LNR.bat. It uses the existing Python environment with torch 2.6, transformers, OpenCV, numpy, mss and windows-capture 2.0.1. No PyTorch reinstallation or model training. If windows-capture is missing use the existing Vision Update script. LNR_PYTHON can explicitly point to a compatible Python executable. The public Depth Anything V2 Small model may download on first use if the existing Hugging Face cache is missing.
3. Focus an authorized, unminimized game window titled Roblox once. The external LNR preview opens independently. F8 while the game is focused toggles original/enhanced; Q or Esc in the preview closes it. For other games pass --window-title "Exact title". Capture uses Windows Graphics Capture for the selected window, never a whole-monitor fallback. Keep the game unminimized; the OS may throttle background/occluded games.
4. Default target is 30 display cycles/s, 256-pixel neural width, 280-pixel depth long side, 4Hz depth updates, strength 0.8. These are scheduling targets, not measured FPS. Try --width 192 --depth-size 196 --depth-hz 2 --hz 20 for a lighter test. Original pixels are displayed when depth is unavailable/stale or scene difference is too large. This does not guarantee smooth relighting; capture and GPU inference may still stall or flicker. There is no overlay replacing the game display.

Still-image mode: Start-LNR.bat --image input.png --output result.png
Optional strength: --strength 0.5.

No game injection, client changes, protected process access, anti-cheat modifications, game input forwarding or remote image upload. Only capture material you have permission to use. No game data is needed by CI training.

## Verification status

Source preview. Synthetic tests and full CPU training are configured in Actions. Live Windows capture, inference speed on RTX 2060, real game image quality and successful training completion require verification. The package uses the already-installed Python environment, not a standalone EXE.

Depth model: https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf
Capture library: https://pypi.org/project/windows-capture/2.0.1/
