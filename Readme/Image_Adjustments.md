# Image Filter Adjustments Advanced

One compact panel combines softening, scaling with or without an upscale model,
reference color matching, manual adjustments, LUTs, sharpening and finishing
effects. Find it under **🌒 Eclipse Nova → Image → FX & Color**.

The Mode bar and pinnable sections use the Nova panel controls in both
classic canvas and Nodes 2.0. Click a section to open it; pin sections to keep
several open. Disabling a stage retains its settings in the workflow. No preset
or additional setting sockets are needed.

Hover over a field, its label, or a Mode switch for its purpose, neutral value
and interactions with other controls. Collapsing or pinning a section changes
only its visibility; the Mode switches enable or disable optional stages.

## Inputs and output

| Socket | Purpose |
| --- | --- |
| **images / video** (`image`) | Accepts an IMAGE, image batch or list, native SDR VIDEO, or exact frame timeline. |
| `image_ref` | Optional image, batch or list that supplies external reference colors. With this open, Color match takes its reference from the first source frame. |
| `upscale_by` | Optional FLOAT from 0 to 16. While Scale is enabled, a non-None value overrides its local target. |
| **images / video** output | Follows the input type. VIDEO keeps its frame timing and soundtrack. Image batches retain their layout, image lists can contain different sizes, and images and exact timelines retain alpha. |

A positive `upscale_by` multiplies the
**original image dimensions**, even when the chosen model has a different native
scale. For example, a 4× model with `upscale_by = 2` produces a 2× result.
Zero keeps the native model output, or the original dimensions without a model.
Scale off ignores this input. None uses the local target. Local target controls
are disabled while connected, but retain their values for disconnection.

## Processing order

![Image Filter Adjustments Advanced with optional stages and its Color and light section](assets/nova-image-adjustments.png)

Sections follow the execution order:

| Stage | Controls |
| --- | --- |
| **Soften** | Gaussian, bilateral, wavelet, median, anisotropic or edge blur. Positive strength softens; negative strength sharpens. Radius appears for the spatial methods; iterations appears for anisotropic diffusion. |
| **Scale** | Optional upscale model, factor/fixed/native target, five resampling methods, dimension divisor and optional 2×/4×/6×/8× supersampling. |
| **Color match** | Nine transfer algorithms, strength and reference pairing. |
| **Color & light** | Brightness → multiplicative contrast → saturation → temperature/tint → hue. Neutral defaults leave the image unchanged. |
| **Detail & blur** | PIL sharpness → blur passes → Gaussian blur → edge enhancement → optional Detail filter. Sharpness 1 is neutral. |
| **LUT & solarize** | Solarize, followed by a 3D `.cube` LUT with adjustable strength. Solarize 0 is off. |
| **Smart sharpen** | Choose Smart, RCAS, Adaptive USM, High Pass or Deconvolution. Each method works independently of PIL Sharpness. |
| **Lens & grain** | Vignette and its center → chromatic aberration → Classic or Film grain. Enabled grain changes on each run. |

Soften, Scale, Color match, Detail & blur and Smart sharpen are off initially.
Their Mode buttons show the corresponding section. The other three sections
start collapsed.

**Detail & blur** in Mode enables or disables the entire section. Turning it off
hides the section and bypasses its sharpness, blurs, edge enhancement and extra
Detail filter. Turning it back on restores all those settings, including after
saving and reloading the workflow. A pinned section is also hidden when disabled.
The separate **Detail filter** button is inside the section and enables the extra
PIL DETAIL operation without disabling the other controls. Existing workflows
with active detail settings keep those settings and show the section automatically.

## Film grain

Choose a **Grain mode** under **Lens & grain**. Each mode retains its own
settings. Set the active strength or power to **0** to disable grain.

**Classic** is the default and starts off. It adds noise most strongly in
midtones. **Grain strength** accepts the noise amplitude directly from 0 to 1.
Enter **0.10** for an amplitude of 0.10 or **0.20** for twice that amplitude.
The panel and API use the same value (`finish.grain`). Older workflows keep
their stored intensity. For example, a saved amplitude of **0.02** now displays
as **0.02**.

Choose **Film** for finer grain with separate control over dark and bright
areas. The starting values are useful for a light texture after RCAS.

| Film setting | Starting value | Effect |
| --- | ---: | --- |
| Grain power | 0.10 | Overall intensity, shown directly on a 0–1 scale |
| Grain scale | 0.50 | Smaller values give finer grain, larger values give coarser grain |
| Grain saturation | 0.50 | 0 gives monochrome noise and 1 gives independent color noise |
| Grain shadows | 0.60 | Raise for more grain in dark areas |
| Grain highlights | 0.20 | Lower for less grain in bright areas |

Film power and Classic strength use different noise distributions. Film
changes the grain alone. Set sharpening and vignette separately.

## Smart sharpen

Enable **Smart sharpen** in Mode and choose a **Method**. Sharpening runs
after scaling and grading, before Lens & grain. Switching methods retains each
method’s settings. Only the visible controls apply.

**RCAS** adjusts sharpening to local contrast using the center pixel and its
four direct neighbors. Start at **RCAS strength 0.50** and compare at 100%
zoom. Strength 0 bypasses this stage. RCAS uses only its strength control.

| Method | Starting values | When to use it |
| --- | --- | --- |
| **Adaptive USM** | Strength 0.50, Radius 1, Threshold 0.05 | Bring out fine details while keeping smooth areas of a portrait soft. Raise Threshold for more protection. |
| **High Pass** | Strength 0.50, Radius 1 | Increase local contrast across the whole image. Check smooth areas for extra noise. |
| **Deconvolution** | Strength 0.50, Radius 1, Iterations 10 | Reduce mild blur with Richardson–Lucy deconvolution. Higher iteration counts take longer and can introduce halos. |

For these three methods, **Radius** is the Gaussian standard deviation in
pixels, from 0.5 to 5. Adaptive USM and High Pass emphasize broader features
as Radius increases. Their **Strength** ranges from 0 to 3. Adaptive USM
uses local contrast to vary the amount of sharpening. At **Threshold 0** it
matches High Pass with the same strength and radius.

For **Deconvolution**, set Radius to the estimated blur and choose 1–100
iterations. **Strength** blends the original at 0 with the full result at 1.
Setting Strength to 0 skips processing for all three methods.

**Smart** is the default. It mixes a fixed **3×3 sharpening filter** with
bilateral noise reduction.

- **Amount** above 1 increases fine edge contrast. 1 is neutral, values between
  0 and 1 soften, and 0 skips sharpening. Increasing Amount strengthens the same
  small filter; it does not widen its radius or restore missing detail.
- **Blend** selects between noise reduction at 0 and sharpening at 1. At 0,
  Amount has no effect. At 1, Noise radius and Preserve edges have no effect.
  At 0.75, the output is 75% sharpened original and 25% noise-reduced original.
  This is not an overall effect opacity: disable **Smart sharpen** in Mode to
  bypass the entire stage. Amount 0 alone can still leave noise reduction active.
- **Noise radius** changes the bilateral smoothing neighborhood. 1 skips that
  smoothing. Increasing it can soften the result; it is not a sharpening radius.
- **Preserve edges** reduces smoothing across color boundaries as it increases.
  It does not add sharpening. Its influence becomes smaller as Blend approaches
  1, and the strongest protection is reached at 0.95.

For a controlled comparison, keep the source and other settings fixed, set
**Blend to 1**, then compare **Amount 1 and 6** at **100% zoom**. A fitted preview
of a large image can hide changes to details only a few pixels wide. Add noise
reduction by lowering Blend afterward. The separate **Detail & blur → Sharpness**
control and **Detail filter** also affect detail, so hold them fixed during the
comparison. Sharpening before a later sampling pass may be altered by that pass;
use the final adjustments node to judge output sharpening.

## Scaling

Choose an installed model from `models/upscale_models`, or **None** to use only
resampling. Supported single-image RGB model formats are loaded through Spandrel;
models with extra architectures can use the optional `spandrel-extra-arches`
package. Model inference uses tiling and releases its model after processing,
including failures or interruption.

- **Factor** multiplies the original dimensions.
- **Fixed size** sets width and height directly, stretching to that size.
- **Native model size** keeps the model output, or the original size without a model.

Factor/fixed targets round each axis to the nearest selected divisor, with ties
rounded up and a minimum of one divisor. **Supersample** temporarily resamples
above that target before the final resize. It is skipped for native output,
including a connected factor of 0. Supersampling processes small regions on
demand, so even 8× does not create a complete intermediate image with 64 times
the target's pixel count. Higher factors still take more processing time.

Resizing checks **Interrupt/Cancel** between regions and filter passes. A stop
request discards the incomplete result and releases a loaded upscale model.
The final output still needs RAM; requests that exceed the available working
memory fail before allocating that output, with guidance to reduce its size.

Alpha follows the final dimensions through resampling; it is neither inferred by
the model nor color graded. Grayscale input is expanded to RGB for processing.

## Color matching and batches

Available methods: `mkl`, `hm`, `reinhard`, `mvgd`, `hm-mvgd-hm`, `hm-mkl-hm`,
`reinhard_lab_gpu`, `wavelet` and `scattersort`. The first six use `color-matcher`;
the others use Torch/Kornia on ComfyUI's selected device. Numerical checks keep
invalid matcher results from propagating; a failed numerical transfer logs a
warning and keeps that frame's target colors. Inputs and references are not mutated.

With **Color match** enabled and **image_ref** open, the first source frame supplies
the colors for the entire clip. Its own colors pass through the matching stage.
Each new input clip gets its own first-frame reference. Connect **image_ref** to
choose an external reference and use the pairing control.

- **First reference for all frames** is the default.
- **Match frames; repeat last reference** pairs by index and reuses the final
  reference when targets outnumber references.

**Per frame** defaults on. Turn it off to set **Frames per batch** from 1 to 32
(default 4). **CPU threads** can run eligible CPU effects on up to four frames
within that batch. Model upscaling and an active supersampled resize automatically
process one frame at a time to limit peak memory. Your chosen batch size resumes
when those operations are disabled. The selected 3D LUT is shared across batches.

Neutral controls pass the original video through. Active adjustments stream SDR
RGB frames to a temporary lossless RGB8 video. Connect the output to **Preview Video**
or **Save Video Data**. Branch it to **Get Video Components** if you also need an IMAGE batch.

## Files

Place 3D `.cube` LUTs in `models/luts`. Domain bounds are honored; 1D LUTs are not
supported. Model and LUT menus are searchable. Refresh ComfyUI's node definitions
after adding files. A missing saved selection remains visible as unavailable and
reports its filename when used. A disabled stage does not require its file; LUT
strength 0 skips the LUT. Changed files invalidate cached results.

Install or update this repository's `requirements.txt` for `color-matcher`,
Kornia and Spandrel. The seven former standalone filter, color-match, soften,
rescale and image-upscale implementations have been replaced by this node.
