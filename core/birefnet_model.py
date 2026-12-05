"""Inference for the original ZhengPeng7 BiRefNet and Lite checkpoint families."""

from contextlib import contextmanager

import cv2
import numpy as np
import torch
from comfy import model_management as mm
from comfy import ops
from comfy.background_removal import birefnet
from safetensors.torch import load_file
from torch import nn
from torch.nn import functional as F

from .devices import resolve_device
from .video_timing import check_media_interrupt


class _Decoder(birefnet.Decoder):
    def get_patches_batch(self, x, p):
        # Published weights expect channels, grid rows, then grid columns.
        batch, channels, height, width = x.shape
        h, w = p.shape[-2:]
        patches = x.reshape(batch, channels, height // h, h, width // w, w)
        return patches.permute(0, 1, 2, 4, 3, 5).reshape(batch, -1, h, w)


class _BiRefNet(birefnet.BiRefNet):
    def __init__(self, *, lite):
        nn.Module.__init__(self)
        embed = 96 if lite else 192
        heads = embed // 32
        kwargs = {"device": "meta", "dtype": torch.float32, "operations": ops.manual_cast}
        self.bb = birefnet.SwinTransformer(
            embed_dim=embed, depths=(2, 2, 6 if lite else 18, 2),
            num_heads=(heads, heads * 2, heads * 4, heads * 8), window_size=7 if lite else 12, **kwargs,
        )
        channels = [16 * embed, 8 * embed, 4 * embed, 2 * embed]
        self.squeeze_module = nn.Sequential(birefnet.BasicDecBlk(sum(channels), channels[0], **kwargs))
        self.decoder = _Decoder(channels, **kwargs)


def _padding(model, height, width):
    # Each 4-pixel Swin patch is merged three times before the decoder.
    stride = model.bb.patch_embed.patch_size[0] * 2 ** (model.bb.num_layers - 1)
    return -height % stride, -width % stride


@contextmanager
def load_model(path, device_name, precision, width, height, frames_per_batch=1):
    device = resolve_device(device_name)
    if device.type not in ("cpu", "cuda"):
        # torchvision's deformable convolution kernels support CPU and CUDA.
        device = torch.device("cpu")
    dtype = torch.float16 if precision == "float16" and device.type == "cuda" else torch.float32
    state = load_file(str(path), device="cpu")
    embed = state["bb.patch_embed.proj.weight"].shape[0]
    if embed not in (96, 192):
        raise ValueError(f"{path.name} uses an unsupported BiRefNet backbone width ({embed}).")
    with torch.device("meta"):
        model = _BiRefNet(lite=embed == 96)
    model.load_state_dict(state, strict=True, assign=True)
    del state
    try:
        if device.type != "cpu":
            elements = sum(parameter.numel() for parameter in model.parameters())
            pad_h, pad_w = _padding(model, height, width)
            activations = frames_per_batch * (width + pad_w) * (height + pad_h) * 192
            mm.free_memory((elements + activations) * mm.dtype_size(dtype), device)
        model.to(device=device, dtype=dtype).eval()
        yield model
    finally:
        if device.type != "cpu":
            model.to("meta")
            mm.soft_empty_cache()


@torch.inference_mode()
def predict_mask(model, rgb):
    # Accept both HWC images and BHWC batches. Preserve the leading dimensions.
    h, w = rgb.shape[-3:-1]
    pad_h, pad_w = _padding(model, h, w)
    pixels = rgb.reshape(-1, h, w, 3).movedim(-1, 1)
    mean = pixels.new_tensor((0.485, 0.456, 0.406)).view(1, 3, 1, 1)
    std = pixels.new_tensor((0.229, 0.224, 0.225)).view(1, 3, 1, 1)
    pixels = (pixels - mean) / std
    if pad_h or pad_w:
        pixels = F.pad(pixels, (0, pad_w, 0, pad_h), mode="replicate")
    weights = model.bb.patch_embed.proj.weight
    logits = model(pixels.to(weights))
    masks = logits[:, 0, :h, :w].sigmoid().to(device="cpu", dtype=torch.float32)
    return masks.reshape(rgb.shape[:-1])


def _frame_tensor(frame):
    image = torch.as_tensor(frame).detach().cpu()
    if image.ndim == 4 and image.shape[0] == 1:
        image = image[0]
    if image.ndim != 3 or image.shape[-1] not in (3, 4):
        raise ValueError("BiRefNet requires RGB or RGBA frames.")
    return image.float().div_(255) if image.dtype == torch.uint8 else image.float().clamp(0, 1)


def _apply_mask(image, mask, background, blur_sizes, threshold):
    if image.shape[-1] == 4:
        mask = mask * image[..., 3]
    if threshold:
        mask = torch.where(mask > threshold, mask, 0)

    # Two-pass foreground colour estimation from the reference node (Photoroom).
    alpha = mask.numpy()[..., None]
    original = image[..., :3].numpy()
    foreground = backdrop = original
    for size in blur_sizes:
        kernel = (size, size)
        coverage = cv2.blur(alpha, kernel)[..., None]
        local_foreground = cv2.blur(foreground * alpha, kernel) / (coverage + 1e-5)
        backdrop = cv2.blur(backdrop * (1 - alpha), kernel) / (1 - coverage + 1e-5)
        foreground = np.clip(local_foreground + alpha * (original - alpha * local_foreground - (1 - alpha) * backdrop), 0, 1)
    if background is None:
        return torch.from_numpy(np.concatenate((foreground, alpha), axis=-1)), mask
    return torch.from_numpy(foreground * alpha + background * (1 - alpha)), mask


def remove_background(frame, model, background, blur_sizes, threshold):
    image = _frame_tensor(frame)
    mask = predict_mask(model, image[..., :3])
    return _apply_mask(image, mask, background, blur_sizes, threshold)


def remove_background_batch(frames, model, background, blur_sizes, threshold):
    if len(frames) == 1:
        yield remove_background(frames[0], model, background, blur_sizes, threshold)
        return
    # A playlist may mix RGB/RGBA and byte/float frames within the same batch.
    images = [_frame_tensor(frame) for frame in frames]
    masks = predict_mask(model, torch.stack([image[..., :3] for image in images]))
    for image, mask in zip(images, masks, strict=True):
        check_media_interrupt()
        yield _apply_mask(image, mask, background, blur_sizes, threshold)
