# Lumen Neural Rendering 0.3 — multi-component neural lighting

V0.2 learned mainly brightness/contrast and edge darkening, with weak color bleeding. V0.3 is a separate experiment, not simply additional epochs. The shared U-Net has pooled global scene attention and three independently supervised RGB residual heads. Offline Monte Carlo path tracing generates primary/direct, diffuse indirect, and first-specular-event radiance buffers. These are converted into signed display-space corrections by replacing the corresponding approximate input components in sequence, so all three reference corrections sum to the path-traced target minus the input. The heads learn those corrections individually. The diffuse head replaces the fake ambient term with learned diffuse indirect lighting; the specular head replaces approximate environment reflection. The direct head includes visible area-light and shadow correction. They are not perfectly separable physical radiance at display time.

Runtime remains RGB + relative neural depth + network inference + addition to the original image. No geometry reconstruction, ray marching, camera tracking, DXR, Lumen Lite shaders, injection, client modification or proprietary NVIDIA models. This approximates path-traced appearance; it cannot reliably infer hidden objects, lights, material properties or off-screen reflections from a screenshot. No temporal training yet.

## Automatic training
CI defaults to 1,536 training scenes, 128 held-out scenes, 160x96 images, 32 reference SPP and 64 validation SPP, three secondary bounces and up to 24 epochs. New scene distribution includes saturated emissive back walls, neutral receivers, colored side panels, varied exposure and tone curves. Training uses 256 actual Depth Anything V2 Small predictions and all 128 validation predictions if the public pretrained model can be downloaded/inferred; remaining training pairs use proxy depth with augmentation. If this fails, CI explicitly records the failure and uses the original proxy depths. No game footage or proprietary DLLs required. The 200-minute trainer budget is checked between epochs; the job has a hard 240-minute limit. The reduced scene count versus V0.2 is deliberate to accommodate double reference SPP, new supervision, depth preprocessing and CPU time. No paid GPU runner is configured. Smoke training and component consistency tests run before the full job.

## Validation
- validation.png: input / neural relighting / path-traced reference.
- components.png: six columns, direct prediction / direct target, diffuse prediction / diffuse target, specular prediction / specular target. Mid gray means no signed correction; brighter/darker than gray means positive/negative correction, amplified 2x for visibility. Colored pixels indicate RGB changes. This is a diagnostic image, not a game render.
- metrics.json: overall/spatial/chromatic MAE, oracle global RGB benchmark and per-head MAE including nontrivial regions (absolute target correction >0.05). Each head is compared with a zero-correction baseline. Check active_count; low counts make a metric unreliable. Composite checkpoint score emphasizes spatial and component accuracy. Failure to improve spatial, diffuse, or specular metrics produces warnings rather than silently claiming success. These synthetic scores are not proof of good game visuals.

## Install
Download LumenNeuralRendering-0.3-Windows-x64 from a successful V0.3 Actions run. Extract the lnr-v0.3 folder beside your existing vision folder, keep vision/.venv, close old Lumen processes, run Start-LNR.bat and focus Roblox once. Same Windows Graphics Capture and PyTorch CUDA environment as V0.2; no manual training or dependency reinstall if the existing environment works. The included V0.3 weights are not compatible with V0.1/V0.2. F8 toggles original/enhanced; Q/Esc closes preview.

Optional command line controls (default 1 for each):
- Start-LNR.bat --direct 0 --gi 1 --reflections 0 : isolate diffuse indirect correction.
- Start-LNR.bat --direct 0 --gi 0 --reflections 1 : isolate specular correction.
- Start-LNR.bat --direct 0.5 --gi 1.5 --reflections 1 : experimental gain mix.
- Start-LNR.bat --width 192 : lower inference cost.
- Start-LNR.bat --image input.png --output result.png : still image test.

Component gains range 0–2. Altering gains is not physically accurate and may exaggerate artifacts; defaults reproduce the training composite. The model still retains original pixels when depth is missing or stale. Target frame rate and visual quality on RTX 2060 are not measured. CI source tests do not verify Windows performance. No game data is uploaded by the runtime.
