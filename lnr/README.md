# Lumen Neural Rendering 0.4 — GI & color bleeding

This experimental version uses the same selected-window capture and RGB + neural depth pipeline. No mesh reconstruction, camera tracking, screen-space rays, game hooks, injection, DXR at runtime or proprietary neural rendering code. The neural output is a learned image correction, not a physical path tracer. It cannot know unseen geometry, material properties or true light intensities.

## Changes from 0.3
- Reflection learning removed; retain the original frame's approximate reflections instead. Offline reference renders preserve the input's approximate specular contribution so the model is not trained to replace reflections.
- Three heads predict direct correction, diffuse GI achromatic correction, and zero-mean diffuse GI chromatic correction. The last is independent of overall brightness.
- Active/quiet-region balanced supervision, increased chroma weighting, additional loss on neutral RGB receivers, and validation selection penalizing receiver chroma errors and false positives.
- Synthetic scenes are biased toward saturated emissive panels (40% probability), more neutral diffuse receivers, and randomized panel colors. Path-traced references use 32 SPP for training, 64 for validation. Synthetic distribution is still simplified.
- All validation scenes and up to 512 images per stage use actual Depth Anything V2 predictions if model preprocessing succeeds; otherwise explicit proxy fallback is recorded.

## Automatic CI
Two stages on a CPU GitHub Actions runner. Each defaults to 1,024 synthetic training scenes at 160x96, 128 fixed validation scenes, and up to 16 epochs. Stage 2 uses different training scene seeds, lower learning rate, and starts from stage 1's best checkpoint; it reevaluates that checkpoint and retains it if refinement does not improve the composite validation score. AdamW and scheduler are restarted at stage 2 (warm start, not exact optimizer-state resume). Each stage has a 100-minute soft limit checked between epochs, and the workflow has a 240-minute hard job limit. Data generation can itself consume significant time. Stage 1 checkpoint and diagnostics are uploaded separately before refinement so weights are reusable if later stages fail. The final artifact contains the trained model, both stage metrics, visual diagnostics and runtime. No manual local training is required. Not yet verified by a completed CI run.

## Validation
- validation.png: input, neural correction, diffuse/direct path-traced reference with input specular retained.
- components.png: prediction and target pairs for direct, GI achromatic, GI chromatic. Mid-gray means zero signed correction; differences are shown at 2x intensity.
- emissive_validation.png and emissive_components.png: the subset of held-out validation scenes with large colored panels.
- metrics.json: neutral-receiver chroma MAE on significant target corrections, no-correction baseline, count of samples, inactive receiver predicted magnitude, per-head metrics and overall metrics. A receiver is an approximately neutral RGB input pixel, not a guaranteed identified physical surface. Stage 2's initial_metrics shows how the stage 1 checkpoint performs on its validation set. The emissive subset is not an independent test set. Compare against original and oracle global RGB correction (the oracle has reference access and is not a runtime baseline). Success in synthetic metrics does not establish game graphics quality.

## Installation
Download LumenNeuralRendering-0.4-Windows-x64 from a successful workflow. Extract lnr-v0.4 beside your existing vision folder; keep vision/.venv. Run Start-LNR.bat, focus the game once. Existing compatible Python environment and depth cache are reused. F8 toggles comparison, Q/Esc closes preview. V0.4 weights are incompatible with older versions.

Controls: --direct 0 to disable direct correction, --gi 1 to control both GI heads, --color-bleed 1 to independently scale GI chroma relative to GI. --reflections 0 is accepted for compatibility, other values are ignored. Each gain 0–2. Examples: Start-LNR.bat --direct 0 --gi 1 --color-bleed 1; Start-LNR.bat --direct 0.5 --gi 1 --color-bleed 1.5. Stronger gains may exaggerate artifacts; defaults match the training composite. --width 192 lowers inference cost. Still image test: Start-LNR.bat --image input.png --output result.png. No temporal training or FPS measurements yet.
