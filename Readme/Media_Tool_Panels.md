# Image conversion and mask cropping

**Image Convert** and **Image Crop by Mask** use
Nova's selected design in both classic canvas and Nodes 2.0. Their serialized
IDs end in `[Eclipse Nova]`.

Bars collapse to a summary of the selected options. Collapsing a bar or section
does not disable its settings. Section pins keep several sections open;
presentation and values survive workflow save/reload.

## Image Convert

Connect an IMAGE to `images`. The Conversion bar independently enables **RGB**,
**Grayscale** and **Composite alpha**. With all three disabled and Style set to
`none`, the image passes through unchanged.

Composite alpha reveals a native background color picker. Operations run in this
order: composite transparency, convert to RGB, convert to grayscale, then apply
the selected style. Grayscale produces three equal channels for ComfyUI IMAGE
compatibility. RGB without compositing discards alpha. The searchable Style menu
contains the existing pilgram filters; all images in a batch are processed.

## Image Crop by Mask

Connect `image` and `mask`. The Mirror bar offers None, Horizontal, Vertical and
Both. The sections contain:

- **Output size:** width, height, divisibility, resampling and device. Optional
  `target_width` and `target_height` inputs override the corresponding local
  value when non-None. Dimensions round upward to the selected multiple;
  divisibility `0` disables rounding.
- **Framing:** zoom and rotation. Zoom `1` fits the mask, values below `1` include
  more context, and values above `1` crop closer. Positive rotation is clockwise.
- **Mask:** threshold and output blur. Threshold determines the crop bounds;
  blur softens the final mask without changing the image framing.

An empty mask frames the full image. A single mask can serve an image batch, and
a single image can serve a mask batch. Each output list item retains its batch
dimension. Areas outside the source image are black and remain masked for
inpainting. The existing tensor resampler uses Bicubic for the Lanczos option.
