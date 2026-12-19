# Native ComfyUI interactive SAM3/SAM3.1 segmentation for selected detailer regions.
from contextlib import contextmanager

import cv2
import numpy as np
import torch

from .detailer_models import _LOCK, device_and_dtype, sam3_path

_SIZE = 1008  # Native decoder uses pixel coordinates at this resolution.
_BOX_BATCH = 8


def _load(path, device, dtype):
    from safetensors import safe_open

    try:
        import comfy.sd
        from comfy.ldm.sam3.detector import SAM3Model
    except ImportError as error:
        raise RuntimeError('SAM3 requires ComfyUI with native SAM3 support. Update ComfyUI or select SAM2.') from error
    if not hasattr(SAM3Model, 'forward_segment'):
        raise RuntimeError('Update ComfyUI for SAM3 box guidance or select SAM2.')

    # Check the detector and interactive decoder before invoking the general model loader.
    with safe_open(str(path), framework='pt', device='cpu') as weights:
        keys = set(weights.keys())
    multiplex = 'detector.backbone.vision_backbone.propagation_convs.0.conv_1x1.weight' in keys
    prompt = 'tracker.model.interactive_sam_prompt_encoder.' if multiplex else 'tracker.sam_prompt_encoder.'
    if not {'detector.backbone.vision_backbone.trunk.blocks.0.attn.qkv.weight',
            'detector.transformer.decoder.query_embed.weight', prompt + 'point_embeddings.0.weight'} <= keys:
        raise ValueError(f'{path.name} lacks the native SAM3 or SAM3.1 interactive segmentation weights.')
    options = {'load_device': device, 'offload_device': torch.device('cpu'), 'dtype': dtype}
    return comfy.sd.load_diffusion_model(str(path), model_options=options, disable_dynamic=device.type == 'cpu')


@contextmanager
def _session(parameters):
    import comfy.model_management as mm

    path = sam3_path(parameters['sam3_model'])
    device, dtype = device_and_dtype(parameters['detection_device'], parameters['precision'])
    managed = device.type != 'cpu'
    if managed and not hasattr(mm, 'unload_model_and_clones'):
        raise RuntimeError('Update ComfyUI for native SAM3 model management or select SAM2.')
    with _LOCK, torch.inference_mode():
        mm.throw_exception_if_processing_interrupted()
        patcher = _load(path, device, dtype)
        try:
            if managed:
                mm.load_model_gpu(patcher)
            else:
                # Forced CPU on a GPU host can otherwise retain half-precision linear weights.
                patcher.model.diffusion_model.float()
            yield patcher.model.diffusion_model, device
        finally:
            if managed:
                mm.unload_model_and_clones(patcher)


def _box_components(mask: np.ndarray, box) -> np.ndarray:
    # A detached prediction on a neighboring object would become another sampling pass.
    # Keep every component touching the prompt, including its edges outside the box.
    x1, y1, x2, y2 = (max(0, int(v)) for v in box)
    if not mask[y1:y2, x1:x2].any():
        return np.zeros(mask.shape, dtype=np.float32)
    if not (mask[:y1].any() or mask[y2:].any() or mask[:, :x1].any() or mask[:, x2:].any()):
        return mask.astype(np.float32)
    count, labels = cv2.connectedComponents(mask)
    keep = np.zeros(count, dtype=np.float32)
    keep[labels[y1:y2, x1:x2]] = 1.
    keep[0] = 0.
    return keep[labels]


def _frame_masks(model, device, frame, boxes, center):
    import comfy.model_management as mm
    import comfy.utils

    height, width = frame.shape[1:3]
    rgb = frame[..., :3].movedim(-1, 1)
    image = comfy.utils.common_upscale(rgb, _SIZE, _SIZE, 'bilinear', crop='disabled').to(device, model.dtype)
    scale = torch.tensor([_SIZE / width, _SIZE / height], device=device)
    # Share the frame embedding within each batch while keeping a separate prompt per region.
    for start in range(0, len(boxes), _BOX_BATCH):
        mm.throw_exception_if_processing_interrupted()
        batch = boxes[start:start + _BOX_BATCH]
        corners = torch.as_tensor(batch, dtype=torch.float32, device=device).reshape(-1, 2, 2) * scale
        points = None
        if center:
            points = {'point_coords': corners.mean(dim=1, keepdim=True),
                      'point_labels': torch.ones((len(batch), 1), dtype=torch.int32, device=device)}
        logits = model.forward_segment(image, box_inputs=corners.to(model.dtype), point_inputs=points)
        if logits.ndim != 4 or logits.shape[:2] != (len(batch), 1):
            raise ValueError('SAM3 must return one mask per selected box.')
        for box, mask in zip(batch, logits, strict=True):
            mm.throw_exception_if_processing_interrupted()
            resized = torch.nn.functional.interpolate(mask[None].float(), size=(height, width),
                                                      mode='bilinear', align_corners=False)
            yield _box_components((resized[0, 0] > 0).byte().cpu().numpy(), box)


def sam3_masks(images, boxes, parameters, *, combine=True):
    center = parameters.get('sam_guidance') == 'Box + center'
    masks = []
    with _session(parameters) as (model, device):
        for frame, frame_boxes in zip(images, boxes, strict=True):
            if not frame_boxes:
                masks.append(np.zeros(frame.shape[1:3], dtype=np.float32) if combine else [])
                continue
            selected = list(_frame_masks(model, device, frame, frame_boxes, center))
            masks.append(np.maximum.reduce(selected) if combine else selected)
    return masks
