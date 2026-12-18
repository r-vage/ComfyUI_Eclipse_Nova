# Eclipse KSampler Advanced

Use **Eclipse KSampler Advanced** for standard sampling or two stages with
optional latent upscale. See [Modes](#modes) to skip a stage or choose between
a step range and Denoise.

Connect **IO KSampler → Eclipse KSampler Advanced → IO KSampler**.
The first IO node assembles the input; the second exposes the resulting image,
latent, model, VAE, conditioning and sampling settings. IO KSampler can also update
an existing loader PIPE while preserving unrelated metadata. Connect
**IO Checkpoint Loader → IO KSampler** through their PIPE sockets. The loader’s
`model` is exposed as `model_1`; CLIP, audio VAE, model names, dimensions and other
loader fields remain in the PIPE even where IO KSampler has no separate output
socket. Use IO Checkpoint Loader to extract those loader-specific fields. Connected values
win, including zero. Supplying a new image clears an inherited latent; supplying
a new latent clears an inherited image. If both are present, sampling uses the latent.

Supply a latent or an image in the PIPE. Sampling requires a model and positive
conditioning. Each active stage must use CFG 1 when negative conditioning is
omitted. Skipping both stages allows latent upscale without a model or conditioning.
A VAE is required to encode an image or decode the final latent.

**Local seed** controls the base seed independently of **Use pipe settings**.
Turn it on to use the Seed section. Turn it off to use the incoming PIPE seed.
A Seed node connected to **IO KSampler** replaces the loader's seed, including
when the connected value is zero. If neither supplies a seed, the sampler uses
the saved local value and its queue policy. A supplied PIPE seed leaves that
local value and policy untouched in the editor.

| Use pipe settings | Local seed | Sampling settings | Base seed |
|---|---|---|---|
| Off | Off | Panel or preset | PIPE, with local fallback |
| Off | On | Panel or preset | Local |
| On | Off | PIPE overrides | PIPE, with local fallback |
| On | On | PIPE overrides | Local |

When opening a workflow saved before the switches were separated, **Local seed**
starts on if **Use pipe settings** was off, and off if it was on. This preserves
the previous seed choice. Save once after changing either switch.

**Use pipe settings** accepts explicit inputs from **IO KSampler** for both
stages, upscale, preview and decode. Missing values stay local.

- **Standard** mode accepts the Smart Model Loader sampler, scheduler, steps,
  CFG and denoise when **Use pipe settings** is on.
- **Two-stage** mode ignores those five inherited defaults, even if Stage 1 is
  skipped. Both stages keep their panel or preset settings. To override one,
  connect the value explicitly on **IO KSampler** or **IO Checkpoint Loader**.

This distinction requires Eclipse Nova 1.2.4 and Smart Model Loader Nova 1.0.23
or later. Earlier loaders and nodes that strip the loader metadata send ordinary
PIPE values. Turn off **Use pipe settings** to keep those values from overriding
the preset.

IO KSampler exposes the stage, upscale and decode settings. The master switch
and optional sampling sections remain local. `preview` is a boolean. The fields
`steps`, `cfg`, `sampler_name`, `scheduler` and `seed` control standard sampling
or Stage 1. Stage 2 has its own `second_*` settings. The `denoise` field controls
standard sampling and can also supply Stage 2 Denoise when explicitly connected.
On output, the basic fields describe the final stage and `sampling_stages`
retains the full configuration.
Connecting a new base seed or offset clears an inherited
Stage 2 seed unless a new Stage 2 seed is supplied at the same time.

## Sampling presets

The **Presets** bar below **Options** saves named configurations for different
models and workflows. Click the current name to search and load a preset, or
**Save…** to save the current settings. Saving over an existing name requires
enabling **Overwrite existing preset**. Deleting a preset asks for confirmation
and leaves the node's current settings intact.

Presets include standard/two-stage mode, both stages' samplers, schedulers, steps,
CFG, denoise, step ranges and noise options, plus latent upscale, Qwen schedule,
DiT guidance and Detail Daemon settings. Inactive settings are retained so they
remain available when their mode is enabled again.

Seeds, the Stage 2 seed offset, **Local seed**, **Use pipe settings**, preview and decode
preferences stay with each node. With **Use pipe settings** enabled, explicit
IO inputs take priority over preset values. The workflow supplies model and
conditioning connections.

Click **Presets** to collapse or reopen the bar. Its state and selected name are
saved in the workflow. Presets are stored in this checkout's
`presets/samplers/` folder; workflows retain their loaded settings independently
of those files.

**Moss J1b_v2**, **Moss J1b_v4**, **Moss Moody_v2.2** and **RedMOSS v3** are bundled in
`.defaults/presets/samplers/` and extracted once at startup. Existing presets,
later edits and deletions survive restarts and bundled updates.

### Moss J1b_v4 and RedMOSS v3

Both presets use the same two-stage recipe with `res_multistep` and `simple`.
Stage 1 runs all 15 steps at CFG 2.2. Stage 2 adds fresh noise and runs the
last 8 steps of a 20-step schedule at CFG 1.5. Start 12 and Stop 20 select
range mode, so the saved Denoise value of 0.20 is inactive. DiT skip guidance
uses single layer 22 from 0 to 0.5. Detail Daemon is off.

In IGEN ONE N.8, turn **Local seed** and **Use pipe settings** off to combine
**Image Seed** with the preset's sampler settings. Stage 2 uses
the base seed plus the node's offset unless you supply a separate seed.

Both presets use 1.27× bicubic latent upscaling. From a 768×1360 Flux2 latent,
this gives 976×1728. The original workflow decodes, sharpens with RCAS, resizes
to 972×1728 with RTX VSR and re-encodes between stages. Those image operations
are outside the sampler preset. Set the input size in the workflow and configure
the model, VAE and LCS in the loader.

## Stage models and high/low-noise pairs

Connect the high-noise loader's MODEL to IO KSampler's **model_1**, and the
low-noise loader's MODEL to **model_2**. With Two-stage enabled, Stage 1 uses
model_1 and Stage 2 uses model_2 when supplied. If model_2 is absent from the
PIPE or None, Stage 2 automatically reuses model_1, including its sampling patches
and preview decoder. Standard mode ignores model_2. **Use pipe settings** does not control model
selection. Both stages share the supplied conditioning and VAE.

Before sampling, the node checks that both models use the same latent format,
channel count, downscale ratios and latent scaling. This catches incompatible
latent representations; it does not certify matching conditioning or the model
creator's intended handoff. ComfyUI manages model loading/offloading at each
sampling call. The first preview decoder is released before preparing the second.
DiT guidance is applied independently to each model when enabled; Detail Daemon
and Qwen schedules operate on whichever model/stage is active.

For a continuous high/low pass, use matching total steps and schedules, stop
Stage 1 at the model's intended switch point with **Keep leftover noise** enabled,
then start Stage 2 at that point with **Add noise** disabled. Usually leave latent
upscale off for this transition. The current Moody Moss defaults are a different
re-noising/upscale recipe and are not automatically rewritten when a second model
is connected. These two model files contain no header metadata specifying the
switch point, so follow their author's sampling settings.

IO KSampler places model_2 directly below model_1 on both sides. The primary
model uses the standard PIPE `model` field; the second uses `model_2`. Both are
preserved alongside the final image/latent. Recreate or reconnect existing IO
KSampler nodes after this socket reordering.

## Modes

With **Two-stage** off, the sampler uses the standard Steps, CFG, sampler,
scheduler and Denoise controls. Turn it on to give each stage its own sampler,
scheduler, CFG, **Add noise** and **Keep leftover noise** settings.

| Start / Stop | Stage 1 | Stage 2 |
|---|---|---|
| 0 / 0 | Pass the input latent through | Skip sampling |
| 5 / 5 | Invalid. Use a range or 0 / 0 | Run 5 steps at the selected Denoise |
| 5 / 10 | Run steps 5 through 9 | Run steps 5 through 9 |
| 0 / 5 | Run the first 5 steps | Run the first 5 steps |

**Step ranges** use **Steps** for the full schedule length. When Start is below
Stop, the sampler runs from Start up to, but excluding, Stop. Start must be
below Steps. A Stop above Steps runs to the end of the schedule. A range uses
denoise 1.0 even when the loader supplies a lower value.

**Stage 2 Denoise** becomes available when Start and Stop are equal and positive.
The panel disables **Steps** because the matching values already set the count.
For example, `5 / 5` runs five steps even if **Steps** still shows 12.

With **Use pipe settings** on, Stage 2 first checks `second_denoise` on
**IO KSampler**, then an explicit `denoise` value in the PIPE, and finally the
local **Denoise** value. The loader's inherited denoise is ignored.

With **Use pipe settings** off, Stage 2 uses the local value. A Denoise of
zero skips the pass. If you previously used `0 / 4` for a four-step denoise
pass, enter `4 / 4` instead.

**To refine a loaded image without upscaling**, turn off **Latent upscale**,
set Stage 1 to `0 / 0` and Stage 2 to `5 / 5`, and leave Stage 2 **Add noise**
on. Set **Stage 2 Denoise** to `0.35` for five refinement steps, or supply
`0.35` through `second_denoise` with **Use pipe settings** enabled.

**Latent upscale** runs between stages when enabled, even if both stages are
set to 0 / 0. Disable it as well to pass the input latent through unchanged.
Upscale is on by default and supports 4D image latents and 5D single-frame
image latents, including Krea2 and Qwen Image. Only width and height change.
Multi-frame video and nested latents remain unsupported by this option.

The defaults match the configured Eclipse KSampler Advanced in the Moody Moss
workflow: Stage 1 uses 16 steps, CFG 3, er_sde/simple and range 0–12;
Stage 2 uses 25 steps, CFG 3, er_sde/beta and range 9–25. Both add noise;
only Stage 1 retains leftover noise. Bicubic latent upscale at 2× starts enabled,
and the Stage 2 seed offset is 88. Existing saved node settings remain unchanged.

Enable **Local seed** to edit the base seed or its fallback policy. The Seed
section always offers the Stage 2 seed and offset in two-stage mode.
**Use pipe settings** controls overrides of these two Stage 2 fields.
When Stage 2 seed is empty, Stage 2 uses base seed + offset, wrapping
within the unsigned 64-bit range. Offset 0 reuses the base seed. An explicit Stage 2 seed takes priority over the offset. Randomization is
resolved once per queue. Image Selector confirmation freezes that base seed.

**Decode** is on by default, including for older workflows. Turn it off to pass
the complete sampled latent to a downstream decoder. The output image is then
empty. This preserves both streams of a native H3 video/audio latent and the
noise mask and batch metadata of a supplied latent. With Decode on, the final
latent is decoded once. Alpha is off by default. The output PIPE contains the final
stage's settings and seed, plus `sampling_stages` describing the two-stage setup.
Changing either stage reruns the whole node; ComfyUI cannot cache Stage 1 separately.

The final preview resizes within the space below the controls. Batches open as a
grid: click a thumbnail to enlarge it, click the enlarged image to advance through
the batch, and use **Close preview** to return to the grid. This works in classic
canvas and Nodes 2.0. Live previews follow ComfyUI's selected method:
Auto/Latent2RGB preserves the available latent detail, while TAESD provides a
more detailed approximation when a matching preview decoder is installed.
Turning **Preview** off keeps ComfyUI step progress active and skips image decoding for live previews.
In a loop, the sampler panel clears the previous part as soon as the next sampling execution starts.
For H3, a missing `taeh3` preview decoder falls back to Latent2RGB. A continuation can show the
preceding subject throughout sampling because its first latent frame contains the motion guide.
Only the first image/frame is previewed, displayed at up to 512 pixels on its
longest side or a lower configured size. At the usual 512-pixel size, standard
SD/SDXL/SD3/Flux TAESD decoders use overlapping tiles within the previous reduced
preview's pixel-area budget. They retain up to 1024 pixels of source detail before
resizing the image, at the cost of extra processing time per step. Video, packed
Flux2 and 16x decoders, very narrow images and smaller preview settings retain the
reduced-latent path. Latent2RGB preserves its available native detail.

Each stage loads its preview decoder on its first sampling step. Preview resources
are released before the between-stage upscale and before final VAE decoding,
including on failure or interruption. Stage 2 receives the Stage 1 latent, or
the input latent if Stage 1 is skipped, after any enabled upscale. Preview
images are never used as its input. A preview-only OOM disables live frames for the rest of the run, including Stage 2, while preserving
progress and final image generation. This does not reduce actual sampling or
output resolution.
The advanced sampler processes the full batch together; its sampling memory still
increases with batch size and latent upscale.

## Optional sampling sections

The Options bar enables **Qwen schedule**, **DiT skip guidance** and
**Detail Daemon** independently. Each reveals a collapsible, pinnable section.
All three start off. Disabling a section retains its values. Hover a value or
button for its explanation. These three sections always use their local controls;
**Use pipe settings** does not override them and IO KSampler does not expose them.

- **Qwen schedule:** internally constructs Qwen Image 2.1 sigmas, replacing both
  scheduler dropdowns while enabled. Uses each stage's steps and actual 64-channel
  image latent dimensions, recalculating after latent upscale. Standard mode uses
  the resolved denoise fraction once. Two-stage mode follows the selected
  ranges and applies Stage 2 Denoise only for equal positive Start and Stop.
  Dynamic shifting interpolates between token-count anchors, with exponential or
  linear transformation. Fixed shift applies when dynamic shifting is disabled.
  Terminal sigma controls the final positive level before zero; 0 disables stretching.
  Training timestep units cancel in this normalized schedule, so no redundant
  training-timestep control is needed. No Smart Model Loader installation is required.
- **DiT skip guidance:** uses ComfyUI's SkipLayerGuidanceDiTSimple on a model clone
  during sampling, keeping the upstream and output PIPE models unchanged. Configure
  zero-based double/single-stream layer indices and a full-trajectory start/end
  fraction. The workflow's initial settings are single layer 22 and range 0–0.5.
  This affects the unconditional pass and normally has no effect at CFG 1. Valid
  layer indices and patch support depend on the model architecture.
- **Detail Daemon:** uses Eclipse’s built-in sampler wrapper; no extra custom node is required.
  Configure detail amount, active interval, peak position, exponent, endpoint offsets,
  fade, smoothing and optional detail CFG scaling. Each stage receives its own curve
  over its executed schedule. The defaults match the workflow (amount 0.15, range
  0.1–0.8). Only the model's sigma is adjusted; the underlying sampler retains
  its original schedule. The helper uses existing NumPy, PyTorch and ComfyUI
  dependencies, without importing plotting tools or registering extra nodes.

The Detail Daemon helper is adapted from
[Jonseed/ComfyUI-Detail-Daemon](https://github.com/Jonseed/ComfyUI-Detail-Daemon),
revision `39206d10849584e0b6ded943faca4dcd8747beb7`, under its
[MIT license](../licenses/detail-daemon-MIT.txt). Credits: muerrilla for the
concept and curve generation, blepping for the ComfyUI sampler and interpolation,
and Jonseed for the ComfyUI port.

## Moody Moss workflow settings

| Setting | Stage 1 | Stage 2 |
|---|---|---|
| Steps | 16 | 25 |
| Start / Stop | 0 / 12 | 9 / 25 |
| Sampler | er_sde | er_sde |
| Scheduler | simple | beta |
| CFG | 3 | 3 |
| Add noise | On | On |
| Keep leftover noise | On | Off |

Use a Stage 2 seed offset of **88**. Bicubic latent upscale at **2×** is enabled by default to reproduce the workflow's resolution increase; disable it to retain the input resolution. Without upscaling, both
stages operate at the input resolution. Sampler availability depends on the local
ComfyUI installation.

## Full render followed by a lower-denoise upscale pass

To reproduce **KSampler Advanced → Upscale Latent By → KSampler**, enable
Two-stage and Latent upscale, using bicubic at **1.5×** with these settings:

| Setting | Stage 1 | Stage 2 |
|---|---|---|
| Steps | 8 | Set by Start / Stop |
| Start / Stop | 0 / 8 | 4 / 4 |
| Sampler | er_sde | euler_ancestral |
| Scheduler | beta | beta |
| CFG | 1 | 1 |
| Denoise | 1 (internal) | 0.39 |
| Add noise | On | On |
| Keep leftover noise | Off | Off |

Use seed offset **0** if both native samplers shared the same seed. Optional
Qwen schedule, DiT guidance and Detail Daemon must be off to reproduce the
unpatched samplers. With **Use pipe settings** enabled, check any explicit
IO overrides. With **Local seed** off, check the incoming PIPE seed.

ComfyUI calculates `int(4 / 0.39) = 10` schedule steps and keeps the last four.
For this recipe, 4 steps with denoise 0.39 uses the same sigmas as 10 steps with
start 6 and stop 10. The new control expresses that lower-denoise pass directly.
