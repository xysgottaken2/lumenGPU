# Lumen Vision Hybrid v0.1 — experimental preview

Vision reconstructs approximate 3D triangles from visible screen pixels using Depth Anything V2 Small, ORB feature matching, PnP camera estimation and a bounded persistent keyframe cache. It sends meshes, UVs, estimated base-color textures and a camera pose to the existing DXR renderer. It is not screen-space ray marching: previously reconstructed triangles remain in the renderer even when they leave the current view.

## Windows quick start

1. Open the repository Actions tab and select the Windows build for branch `lumen-vision-hybrid-v0.1`. Download the artifact `LumenVisionHybrid-0.1-Windows-x64` after a successful build, extract the entire ZIP. Do not mix binaries with Universal v0.4.
2. Install Python 3.11 x64 and a compatible NVIDIA driver. Run `vision\Setup-Vision.bat` once. It creates a local virtual environment and installs CUDA PyTorch and the Python dependencies. The first run downloads public Depth Anything V2 Small weights from Hugging Face. No Roblox credentials are needed.
3. Close any existing LumenBridge and LumenGPU windows. Run `vision\Start-Vision.bat`. It starts the new bridge in explicit Vision mode and the DXR renderer. Keep the renderer and console OUTSIDE the source capture region (a second monitor is recommended). After model initialization, there is a five-second switch-to-game delay.
4. Start with an authorized, static, well-lit Roblox test scene in first person with a constant FOV. Move slowly. Inspect the reconstructed image and console keyframe/inlier counters. Ctrl+C in the Vision console stops capture; close bridge and renderer manually. Restart all three to clear the map.

By default monitor 1 is captured, 640-pixel analysis width, model long side 392, grid width 96, target 12 tracking updates/s, 18 retained keyframes, minimum 0.65 seconds between keyframe predictions, vertical FOV 70 degrees. These are targets, not measured FPS. For a lighter RTX 2060 test, from the vision folder:

```bat
Start-Vision.bat --model-size 280 --grid 64 --width 480 --hz 8 --keyframes 12
```

In the renderer try 0.5 render scale, 1 SPP, one bounce, frame generation off. The GPU must share resources with the original game and neural inference; no runtime performance is confirmed.

For monitor listing: `.venv\Scripts\python.exe vision.py --list`. Use `--monitor 2` or `--crop X Y W H` (relative to selected monitor; do not include output/desktop/private content). Use `--fov 70` to match the actual capture's vertical FOV; cropping changes effective intrinsics. The capture backend is ordinary MSS desktop capture, not a Roblox-specific integration. Some fullscreen modes may produce blank frames. A local recorded video avoids display feedback.

## Independent geometry inspection

From the vision folder, after setup:

```bat
.venv\Scripts\python.exe vision.py --offline --video recording.mp4 --export scene.ply
.venv\Scripts\python.exe -m pip install open3d==0.19.0
.venv\Scripts\python.exe View-Mesh.py scene.ply
```

Only explicitly requested exports are written to disk. The PLY contains colored triangles, not Roblox's actual model assets. You can also add `--export scene.ply` to Start-Vision.bat and inspect the mesh after stopping capture.

## Implementation and limitations

- Relative monocular depth is not metric depth. Initial scale is arbitrary; later keyframes try to align inverse depth to tracked features. No loop closure, bundle adjustment, semantic masks, reliable dynamic-object tracking, true albedo estimation, hidden surface recovery or map streaming yet. The map can drift, retain moving objects, develop seams or lose tracking. The frozen view on tracking loss is deliberate. Return to a known view or restart.
- Keyframe mesh construction rejects large depth discontinuities; coarse voxel occupancy rejects previously represented triangle centers. The cache is capped at 24 keyframes and 1.4 million vertices. Old meshes are not evicted. Colors come from the visible frame with optional mild illumination normalization, so existing lighting/UI may be baked in. Use `--raw-colors` to disable normalization.
- This is a local, opt-in vision experiment. No Roblox executable modification, injection, hooks, process memory access, network interception or anti-cheat bypass. No capture frames are sent to a remote service. Public model weights are downloaded during setup/first run; inference is local. Only capture content you have permission to use. Do not treat the preview as an official Roblox integration or proof that all games will work.
- The existing DXR renderer is used; the new bridge texture upload is available only with `--vision`, uses bounded PNG uploads on loopback and does not start Lumenus. Geometry tests are synthetic. Live model inference, desktop capture, camera tracking quality, Windows binary execution and DXR performance require actual testing.

Model: https://huggingface.co/depth-anything/Depth-Anything-V2-Small-hf (Apache-2.0 model card). 
