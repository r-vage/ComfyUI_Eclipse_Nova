# Eclipse Nova visual tour

These screenshots show Nova’s prompt, image, sampling and routing panels in ComfyUI.
Most use the **Amber** theme. **Neutral** is the default.

Open an image to inspect it at full size. Each section links to the guide with
settings, inputs and workflow examples.

## One design in both renderers

The same panel works in classic canvas and Nodes 2.0. Collapsible bars show the
active choices, section pins keep selected groups open, and the node size bounds
resizable text and previews. [Node designs](Node_Design.md) covers the
bundled palettes and custom JSON themes.

![Jade String Multiline panel in classic canvas](assets/nova-design-jade.png)

## Build and inspect prompts

[Smart Prompt](Smart_Prompt.md) reads your own folders and files. Enable folders,
choose entries and drag their order. Refresh updates the library; the quick
editor changes the underlying text file.

![Smart Prompt with compact file rows and a folder bar](assets/nova-smart-prompt.png)

[Wildcard Processor](Wildcard_Processor.md) expands seeded choices in Populate
mode. Fixed keeps an editable result. Prompt and Result share the available node
height; folding one gives the other more space. Play executes this node with its
required upstream inputs.

![Wildcard Processor with Populate, Prompt, Result and Seed](assets/nova-wildcard.png)

Also see [String Multiline](String_Multiline.md) for optional filtering, result
preview and Stop; [Prompt Styler](Prompt_Styler.md) for named styles; and
[Prompt Forge](Prompt_Forge_Panel.md) for an offline tag corpus with separate text
sections.

## Choose settings and dimensions

[Smart Sampler Settings](Sampler.md#smart-sampler-settings) sends only the values
enabled in Include. Disabled settings stay in the editor for later reuse. Pass
the resulting pipe to a compatible consumer or extract individual values.

![Smart Sampler Settings with selective Include controls](assets/nova-sampler-settings.png)

[Smart Folder](Smart_Folder.md) combines an output path with optional size, seed
and video settings. [Resolution Pipe](Resolution_Pipe.md) provides just the size
and optional batch count. Both offer aspect, resolution and divisibility choices
with custom dimensions.

![Smart Folder with its image-size and seed controls](assets/nova-smart-folder.png)

[Eclipse KSampler and Detailer](Sampler.md) have pipe-priority controls and
live/final previews. The KSampler’s Alpha option keeps transparency when enabled;
it defaults off for RGB output.

## Load, adjust and review images

[Load Image](Image_Loaders.md#load-image) keeps the preview within the chosen
node size. Its file picker contains grid/list views, Refresh and Delete.
Metadata reveals **Generation settings**, where you choose the sampler values,
prompts and seed to add to its pipe.

![Load Image with selective generation settings and a sample preview](assets/nova-load-image.png)

[Image Resize](Image_Resize.md), [Text/Image FX](Image_FX.md) and
[media tools](Media_Tool_Panels.md) use the same controls. Use
[Image Selector / Comparer](Image_Review.md) to choose and compare results, or
[Image Preview](DOM_Previews.md) for image/mask review with an optional Stop
checkpoint. [Batch selection and slicing](Batch_Selection_Slice_Dice.md) keeps
filenames aligned with the images you choose.

## Save outputs and reuse metadata

[Save Images](Save_Images.md) separates Output, Format and Metadata. Save and
Preview toggle independently; the final preview fits the remaining node space.
Pipe destination values can override the local path and filename controls.

![Save Images with its Format section and a saved sample preview](assets/nova-save-images.png)

## Route by shared priorities

[Get First / Get All Active](GetFirst_GetAllActive.md#visual-tour) retain their
specialized routing controls. Shared chains provide one priority order with
per-getter starting points and exclusions; the tour includes the actual editor
and member-options dialogs.

![Two current Nova Get All Active members using the same shared chain](assets/get-all-active-shared-chain.png)

Try the [model-free shared-chain example](../Workflows/README.md), or read
[Set/Get and Bridge](Set_Get_Bridge.md) for named channels and mode control.

[All guides](README.md) · [Installation and overview](../README.md)
