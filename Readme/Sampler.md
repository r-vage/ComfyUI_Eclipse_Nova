# Samplers and sampler settings

**Smart Sampler Settings**, **Eclipse KSampler (Kargim)** and **Detailer (SEGS/pipe)** use the new Eclipse Nova layout in classic canvas and Nodes 2.0. Themed controls and collapsible option bars follow the panel approach inspired by DaSiWa. Choose the palette in [Node designs](Node_Design.md); the panel uses that design’s node background.

## Smart Sampler Settings

![Smart Sampler Settings with selective Include controls and searchable sampler and scheduler fields](assets/nova-sampler-settings.png)

Use **Include** to select exactly which parameters enter the output `PIPE`. Sampler, scheduler, steps, CFG and denoise start enabled, with **Euler** and **Simple** selected by default. Guidance, seed, noise injection, upscale and overwrite policy can be enabled independently.

Disabled settings keep their values in the workflow editor, so enabling them again restores the values you entered. They contribute no pipe keys while disabled. Collapsing Include only folds the bar; it does not change the selected settings.

- **Sampler / Scheduler:** searchable menus populated from this ComfyUI installation. Unavailable saved selections stay visible rather than being replaced silently.
- **Noise injection:** includes both `sigmas_denoise` and `noise_strength`.
- **Upscale:** includes `upscale_value` for a compatible downstream node. This settings node does not upscale images itself.
- **Overwrite:** the Include button directly enables `_allow_overwrite=True`, letting direct inputs take priority in **IO Sampler Settings**. Turning the button off omits the policy from the pipe. There is no separate checkbox.

Connect the output to **IO Sampler Settings** to extract individual values, or combine it with a model/context pipe using a pipe merge node.

## Eclipse KSampler Advanced

[Eclipse KSampler Advanced](Advanced_Sampler.md) takes a single `PIPE` and returns
the result through a `PIPE`. Use **IO KSampler** to connect individual inputs
and outputs. Turn **Two-stage** off for a standard sampling pass.

In two-stage mode, set **Start step** and **Stop step** to `0 / 0` to skip
either stage. **Latent upscale** can still run when both stages are skipped.
In Stage 2, `5 / 5` runs five steps at the selected Denoise, while `5 / 10`
runs steps 5 through 9 of the schedule. See [Stage 2 controls and pipe priority](Advanced_Sampler.md#modes).

## Eclipse KSampler (Kargim)

The sampler provides seven outputs: pipe, model, VAE, positive, negative, latent and image. Model, VAE, conditioning, latent and image can be supplied directly or through a pipe.

The Options bar contains four independent switches:

| Option | Effect |
|---|---|
| Use pipe settings | Supplied pipe sampling values take priority over local controls. Missing pipe values use the local values. Direct model, VAE and conditioning connections keep priority. |
| Tiled decode | Uses tiled VAE encoding/decoding and enables the tile-size field. |
| Alpha | Off by default: decoded RGBA images return RGB. Enable to retain decoded transparency. Applies to normal/tiled decoding, the image output, pipe image and final preview. |
| Preview | Shows live sampling previews and the final decoded image. Disabling it still returns the decoded image through the output. |

Local sampler controls stay visible when pipe priority is enabled. An available image is encoded before sampling; otherwise the sampler uses the available latent. The node requires a model, VAE, positive/negative conditioning and an image or latent at execution time.

Guidance, noise-injection and upscale pipe values need compatible consumers; Kargim uses standard sampling.

The final preview fills the remaining node space and resizes with the node in classic canvas and Nodes 2.0. For batches, click a thumbnail to enlarge it, click the enlarged image to advance (wrapping after the last image), and use **Close preview** to return to the grid. Live frames and final images share one viewer.

Live previews follow ComfyUI's selected preview method. **Auto/Latent2RGB** is a lightweight approximation that keeps the available latent detail. **TAESD** gives a more detailed preview when a matching preview decoder is installed. Only the first image/frame is previewed, displayed at up to 512 pixels or a smaller configured size.

At the usual 512-pixel preview size, standard SD/SDXL/SD3/Flux TAESD decoders use overlapping tiles to preserve more detail. Each tile stays within the previous reduced preview's pixel-area budget; up to 1024 pixels of source detail are decoded before resizing the image. Tiling adds some processing time per step. Video, packed Flux2 and 16x decoders, very narrow images and smaller preview settings keep the reduced-latent path.

Preview decoders load on the first sampling step and are released before final VAE decoding, including when sampling fails or is interrupted. A preview-only OOM disables live frames for the current run while sampling and progress continue. Final outputs retain full resolution.

## Eclipse KSampler (Kargim Classic)

Choose **🌒 Eclipse Nova / Sampler / Eclipse KSampler (Kargim Classic)** for the native widgets from Eclipse 4.4.28. **Eclipse KSampler (Kargim)** is the panel version. Both take an image or latent and return the updated pipe, model, VAE, positive conditioning, negative conditioning, sampled latent and decoded image.

Classic starts at 8 steps, CFG 1, **res_multistep**, **simple**, denoise 1 and seed 42. Enable **allow_overwrite** to use sampling values supplied by the pipe. A wired sampling input takes priority over both the local widget and the pipe. An available image is VAE-encoded before sampling, including when the pipe also carries a latent.

The three buttons sit directly below the numeric seed in both classic canvas and Nodes 2.0.

| Button | Action |
|---|---|
| 🌑 Randomize Each Time | Sets the field to `-1` and chooses a fresh seed for each queue. |
| 🌕 New Fixed Random | Fills the field with a random seed that repeats on subsequent queues. |
| 🌘 (Use Last Queued Seed) | Shows the last queued value when available. Click it to reuse that seed as a fixed value. |

Enter `-2` to increment the last queued seed or `-3` to decrement it. Either shortcut starts with a random seed if there is no previous queue. Saving a workflow keeps the shortcut in the editor. The queued workflow records the concrete seed. Wiring the seed hides the three buttons and preserves the connection when you save and reopen the workflow.

**Tiled decode** reveals **tile_size** (512 by default) for VAE encoding and decoding. Classic preserves any alpha channel the VAE decodes. **Preview** uses ComfyUI’s native live sampling preview and replaces it with the final decoded image. Choose **None** to hide both previews while continuing to return the image and latent.

## Detailer (SEGS/pipe)

The new [Advanced Detailer](Integrated_Detailer.md) uses image/pipe sockets with IO Detailer or IO KSampler. It accepts external detections or internal YOLO, automatically detecting the checkpoint's detection or segmentation type from one model selector spanning both folders. It can then apply SAM2 or SAM3 segmentation and edge refinement. The existing SEGS-input node below remains available.

![Detailer with its pipe inputs, Options bar and Sampler, Sizing, Mask and Seed sections](assets/nova-detailer.png)

Connect an **image**, **SEGS** and a **BASIC_PIPE** containing the model, CLIP, VAE and positive/negative conditioning. An optional scheduler-function input is also available. The node supports per-frame segment selection and coordinate scaling. Its image, SEGS and BASIC_PIPE outputs are lists.

Connect an optional **pipe_opt** to supply sampler settings from Smart Sampler Settings, a model loader or a context pipe. Enable **Use pipe settings** to take `sampler_name`, `scheduler`, `steps`, `cfg`, `denoise` and `seed` from that pipe. Missing or `None` values keep their local panel settings. The toggle starts disabled; model and conditioning continue to come from **basic_pipe**.

Controls are grouped into four collapsible sections. Each header summarizes its current values. Opening a section closes other unpinned sections; pin a section to keep it open alongside another. Section state is saved in the workflow and does not affect processing.

| Section | Controls |
|---|---|
| Sampler | Searchable sampler/scheduler menus, steps, CFG, denoise and cycle count. Includes the Detailer's additional schedulers. |
| Sizing | Guide size, maximum size, and whether the guide applies to the bounding box or crop region. |
| Mask & blending | Blend feather and noise-mask feather. |
| Seed | Exact seed value, − / + and seed actions. The last section, after Mask & blending; its header shows the seed or queue policy. |

The **Options** bar enables pipe-setting priority, noise masking, forced inpainting, inpaint-model processing, tiled encoding, tiled decoding and preview independently.

**Preview** shows live sampling of the current region and fills the available node space in both renderers. It shows or hides the live frame immediately, without another queue. Turning it off also disables preview generation for subsequent runs. The live preview clears when sampling finishes; the detailer does not create a separate final-image preview.

Completed images remain available through the outputs in their original order and dimensions. Images with no matching segments pass through unchanged. Connect a downstream preview or save node to inspect the completed images.

## Panel seed controls

The seed field preserves exact unsigned 64-bit values. Small **− / +** buttons adjust it by one. The three icon buttons randomize each run, reuse the last queued seed, or create a new fixed random seed.

The shortcuts `-1`, `-2` and `-3` select random, increment and decrement modes. Saving, cloning or inspecting a workflow does not advance the seed. Accepted queues advance local seed modes; rejected submissions leave them unchanged. When the sampler uses a seed supplied by the pipe, its last-seed action is updated after execution.

The panels save their values, disabled drafts and open sections with the workflow.
Eclipse KSampler Advanced also supports [named presets](Advanced_Sampler.md#sampling-presets).
All these panels work without Smart Model Loader.
