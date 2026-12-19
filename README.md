# ComfyUI Eclipse Nova

Eclipse Nova provides prompt editors, image tools, sampling settings
and routing utilities for ComfyUI. Its redesigned nodes use
compact panels with collapsible sections, searchable choices and resizable
previews in **classic canvas and Nodes 2.0**.

**1.0.0 is Nova’s initial release.** Nodes use `[Eclipse Nova]` IDs and the
**🌒 Eclipse Nova** menu, separate from the original Eclipse pack. Original
Eclipse workflows need their nodes replaced explicitly; Nova does not include
legacy aliases or workflow migration tools.

[![ComfyUI](https://img.shields.io/badge/tested-ComfyUI%200.48.0-orange)](https://github.com/comfyanonymous/ComfyUI)
[![Platform](https://img.shields.io/badge/tested-Linux%20Mint%2022.3-blue)](https://linuxmint.com/)
[![GPU](https://img.shields.io/badge/tested-RTX%204070%20Ti%20SUPER%20(SM89)-76b900)](https://www.nvidia.com/)
[![License](https://img.shields.io/badge/License-Apache%202.0-green)](LICENSE)

## Explore the nodes

Use **Find Node** beside **Compact IDs** to search the open workflow and its
subgraphs by node title, type, ID or variable. Click **Jump** to center the canvas
on a result and select it. For example, `getter "DURATION_H3"` finds getters for
that exact variable, even after its setter has been removed.

Start with the **[visual tour](Readme/Visual_Tour.md)** for annotated screenshots,
or use the **[documentation index](Readme/README.md)** to find a specific node.
The screenshots show the Amber theme; Neutral is the default.

![Wildcard Processor with Populate, Prompt and Result sections in the Amber theme](Readme/assets/nova-wildcard.png)

| Work with… | Guides |
| --- | --- |
| Prompts and text | [Smart Prompt](Readme/Smart_Prompt.md), [Wildcard Processor](Readme/Wildcard_Processor.md), [String Multiline](Readme/String_Multiline.md), [Prompt Styler](Readme/Prompt_Styler.md), [Prompt Forge](Readme/Prompt_Forge_Panel.md) |
| Sampling and dimensions | [Sampler panels](Readme/Sampler.md), [Eclipse KSampler Advanced](Readme/Advanced_Sampler.md), [Smart Folder](Readme/Smart_Folder.md), [Resolution Pipe](Readme/Resolution_Pipe.md) |
| Images | [Loaders](Readme/Image_Loaders.md), [Resize](Readme/Image_Resize.md), [Adjustments](Readme/Image_Adjustments.md), [Text/Image FX](Readme/Image_FX.md), [Selection and comparison](Readme/Image_Review.md) |
| Saving and metadata | [Save Images](Readme/Save_Images.md), [Read Prompt Files](Readme/ReadPromptFiles.md), [Save Prompt](Readme/Save_Prompt.md) |
| Routing and review | [Set/Get and Bridge](Readme/Set_Get_Bridge.md), [Get First / Get All Active](Readme/GetFirst_GetAllActive.md), [Previews and Stop](Readme/DOM_Previews.md), [Prompt Review](Readme/Prompt_Review.md), [Utilities](Readme/Utility_Nodes.md) |

**ComfyUI Eclipse Advanced** provides the dedicated video, audio and character nodes.
Nova keeps Image Filter Adjustments Advanced, Get First Image, Get Last Image,
Batch Interleave, Batch Slice, Image Batch Strip, both Image Batch Extend nodes,
RIFE Multiplier, Audio Passer, WAN Model Passer and both IO Context Video nodes.
These keep their original `[Eclipse Nova]` workflow IDs. The two context IDs
are `Context Video [Eclipse Nova]` and `Context Video (WVW) [Eclipse Nova]`.

### Opening a workflow from before the split

For moved nodes, change the suffix to `[Eclipse Advanced]`. Use these replacements
where the name or wiring also changed.

| Previous Nova name | Advanced name |
| --- | --- |
| `Append Video Clip_v2` | `Append Video Clip` |
| `H3 Image Inputs_v2` | `H3 Image Inputs` |
| `Scene Source Boundaries_v2` or `Scene Source Boundaries` | Enable **Preserve source clip boundaries** in **Scene Analysis Plan** |
| `Scene Cuts per Second` | Set **Max cuts per second** in **Scene Analysis Plan** |
| `Save Scene Analysis` | Enable **Save run** in **Scene Analysis Plan**. Connect jobs and completed descriptions directly to **Scene Analysis to H3**. |
| `Render Lyric Captions_v2` | `Render Lyric Captions (Pipe)` |
| `Render Lyric Captions` | IO Lyric Captions → Render Lyric Captions (Pipe) → IO Lyric Captions |

Connect **Scene Detector** directly to **Scene Analysis Plan** to pass detected cuts and playlist joins.

## Why the new panels?

Canvas performance was a major reason for the redesign. A panel stores its
configuration together and renders the controls it needs locally. Nova no longer
uses the old widget-visibility manager, global resize/performance helpers or
recurring canvas scans for these panels. Changes are driven by editing, loading
and execution events. Routing, pipes and dynamic-input utilities retain their
specialized controls.

The design and panel approach are **inspired by the DaSiWa node set**. Mode bars
select features; section headers show concise summaries; pins keep selected
sections open. Folding a section changes the layout, not the stored settings.
Text and preview panels fit within the node size chosen by the user.

Choose **Settings → Eclipse Nova → Appearance → Node design** for **Jade,
Neutral, Ocean, Amethyst or Amber**, plus **Neutral Jade, Neutral Ocean,
Neutral Amethyst and Neutral Amber** for lighter backgrounds and titles with
colored controls. Use **Theme editor → Edit themes** in the same settings section
to adjust colors, opacity and shadows with a preview, then **Save** or **Save As**.
You can also edit JSON themes under `themes/custom/` and reload them from settings.
Bundled themes are extracted
once from `.defaults/themes/`; edits and deletions in `themes/` survive updates.
Selecting a design or clicking **Apply current theme** resets Nova titles and
backgrounds in the whole workflow, including subgraphs. Opening a workflow keeps
its saved colors by default. **Recolor manually colored nodes** applies the selected theme immediately and
whenever you open a workflow. Turn it off to keep the applied colors and edit
individual titles and backgrounds again. Save the workflow to keep your changes.
**Theme regular nodes** and **Theme groups** extend the theme to
other nodes and to groups. **Link Nova themes** shares the selection and manual
recoloring preference with installed Eclipse Advanced, Smart Model Loader Nova
and SmartLLM Nova packs. See [Node designs](Readme/Node_Design.md).

Enable **Settings → Eclipse Nova → General → Use Sliders** to add sliders to
bounded numeric fields in the redesigned panels. The setting applies immediately
to existing and new nodes in both renderers. You can still type exact numbers;
seed fields retain their exact integer text controls.

## Install

From your ComfyUI directory:

```bash
git clone https://github.com/r-vage/ComfyUI_Eclipse_Nova.git custom_nodes/ComfyUI_Eclipse_Nova
python -m pip install -r custom_nodes/ComfyUI_Eclipse_Nova/requirements.txt
```

Use the **same Python environment that runs ComfyUI**. For Windows portable,
run this from the portable installation’s root instead:

```powershell
python_embeded\python.exe -m pip install -r ComfyUI\custom_nodes\ComfyUI_Eclipse_Nova\requirements.txt
```

Restart ComfyUI and reload the browser. Search for `[Eclipse Nova]` or open the
**🌒 Eclipse Nova** menu.

**Join** needs a torchaudio build matching your PyTorch installation only when
combining audio clips with different sample rates. See [bundled fonts](fonts/README.md)
for the fonts installed in an empty `models/fonts` directory.

The [Advanced Detailer](Readme/Integrated_Detailer.md)
supports optional YOLO detection, SAM2 or native SAM3 segmentation, and matting. The diffusion detailer engine is included in Eclipse.
Check the relevant guide
before using those features. Wildcard Processor uses Nova’s own engine and does
not require Impact Pack.

## Optional companion packs

**[Smart Model Loader Nova](https://github.com/r-vage/ComfyUI_SmartModelLoader_Nova)**
provides diffusion-model loading, CLIP/LoRA tools, model presets and the Download
Manager. Model source/integrity fields and download-to-loader integration belong
to that pack, not Eclipse Nova.

**[SmartLLM Nova](https://github.com/r-vage/ComfyUI_SmartLLM_Nova)** provides language-model
and detection tooling. Follow its setup guide. Companion packs own their node IDs, settings, model registries
and credentials; Eclipse does not install or configure them.

## Pipes and connected overrides

Nova’s `PIPE` is a dictionary of related values. **Smart Sampler Settings**
contributes only enabled settings; **Smart Folder** supplies paths and dimensions;
**Generation Data** carries information for metadata and saving. Context and
pipe tools combine or extract those values.

A `PIPE` is not interchangeable with every other pack’s tuple-based
`BASIC_PIPE` or custom context type. Follow the input labels and each node’s
guide. The Detailer, for example, takes its model/conditioning from `basic_pipe`
and optional sampling overrides from `pipe_opt`.

Where a panel has explicit input sockets, its guide explains their priority.
For example, Image Resize can use connected width/height values, and the samplers
have a **Use pipe settings** switch. Loading a file or metadata does not
implicitly replace every downstream setting: use the relevant Include controls
or pipe inputs to choose what travels through the workflow.

## Your files and settings

User-editable data lives inside this repository:

| Location | Purpose |
| --- | --- |
| `prompts/` | Smart Prompt folders and Prompt Forge tag lists |
| `styles/` | Prompt Styler CSV/JSON/TXT libraries |
| `wildcards/` | Packaged wildcard examples; the engine also reads ComfyUI wildcard folders |
| `patterns/` | Save Prompt content-rating terms |
| `presets/samplers/` | Named [Eclipse KSampler Advanced presets](Readme/Advanced_Sampler.md#sampling-presets) |
| `themes/` | Editable JSON themes and `custom/` overrides; extracted once |
| `config.json` | Private Eclipse Nova configuration |
| `.defaults/` | Distributed `.example` sources and a local installation manifest |

Startup extracts new defaults. An updated default replaces its extracted copy
only if that copy still matches the previously shipped hash. Edited files and
intentionally deleted known files stay untouched. Edit the extracted files in
`prompts/`, `styles/` and the other data folders, rather than `.defaults/`.

The `models/wildcards/smart_prompt_nova` link exposes Nova’s prompt files to
wildcard expansion without duplicating them. Startup preserves a real directory
at that location and leaves the original Eclipse `smart_prompt` link untouched.
Nova reads a working original prompt link while that checkout is available;
links to removed or disabled checkouts, or an old link pointing back into Nova,
are ignored. Use `__smart_prompt_nova/...__` for Nova’s prompt library. Back up
your custom data and workflows before reinstalling or removing a checkout.

## Help and contributing

If nodes are missing, check the ComfyUI startup log and install dependencies into
the environment actually running it. After updating Python code, restart
ComfyUI; after updating frontend code, reload the browser as well.

For a [bug report](https://github.com/r-vage/ComfyUI_Eclipse_Nova/issues), include
the ComfyUI/frontend versions, renderer (classic or Nodes 2.0), traceback and a
small reproducible workflow. Remove private paths, prompts and credentials
before sharing it.

Contributions to the nodes and [documentation](Readme/README.md) are welcome.
Licensed under [Apache 2.0](LICENSE).
