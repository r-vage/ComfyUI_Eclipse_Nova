# Ordered RGB finishing pipeline with separate alpha and bounded CPU concurrency.
import math
import os
from concurrent.futures import ThreadPoolExecutor
from contextlib import closing, nullcontext
from itertools import islice
from typing import Protocol, runtime_checkable

import torch
from comfy import model_management, utils
from comfy_api.latest import Input
from PIL import Image, ImageEnhance, ImageFilter

from . import image_adjustment_effects as effects
from .cache_artifacts import record_artifacts
from .image_adjustments_configuration import (
    EXTERNAL_FACTOR,
    grain_strength,
    group_defaults,
    selected_path,
    validate_configuration,
)
from .image_color_match import CPU_METHODS, match_color, sanitize
from .image_helpers import (
    flatten_images,
    pil2tensor,
    prepare_image_output,
    tensor2pil,
    unwrap_value,
    was_input_batch,
)
from .image_resampling import check_resize_memory, resize_image
from .image_soften import _gaussian_blur, _pad, soften
from .resolution_sizing import require_number

TIMELINE_TYPE = "ECLIPSE_FRAME_TIMELINE"


@runtime_checkable
class FrameTimeline(Protocol):
    """The timeline owner writes exact chunks and preserves their generation seeds."""
    width: int
    height: int
    channels: int

    def __iter__(self): ...
    def __len__(self): ...
    def with_transformed_frames(self, frames, batch_size): ...


def target_dimensions(original, settings, external=None):
    if external is not None:
        if external == 0:
            return None
        values = [value * external for value in original]
    elif settings["target"] == "native":
        return None
    elif settings["target"] == "factor":
        values = [value * settings["factor"] for value in original]
    else:
        values = [settings["width"], settings["height"]]
    divisor = int(settings["divisor"])
    # Nearest multiple, ties round up; never produce zero-sized images.
    result = tuple(max(1, math.floor(value / divisor + .5)) * divisor for value in values)
    if max(result) > 48000:
        raise ValueError("Scaled dimensions exceed 48000 pixels per edge.")
    return result


def resample(image, width, height, method):
    return resize_image(image, width, height, method)


def scale_image(rgb, alpha, settings, external, backend):
    target = target_dimensions((rgb.shape[2], rgb.shape[1]), settings, external)
    if backend is not None:
        check_resize_memory(rgb.shape[2] * backend.scale, rgb.shape[1] * backend.scale, batch=len(rgb))
        rgb = sanitize(backend.upscale(rgb))
        model_management.throw_exception_if_processing_interrupted()
    if target is not None:
        width, height = target
        if settings["supersample"]:
            factor = int(settings["supersample_factor"])
            rgb = resize_image(rgb, width, height, settings["resampling"], supersample=factor)
        else:
            rgb = resample(rgb, width, height, settings["resampling"])
    if alpha is not None:
        alpha = resample(alpha, rgb.shape[2], rgb.shape[1], settings["resampling"])
    return rgb, alpha


def color_and_detail(rgb, color, detail, detail_enhance):
    if color["brightness"] != 0:
        rgb = (rgb + color["brightness"]).clamp(0, 1)
    if color["contrast"] != 1:
        rgb = (rgb * color["contrast"]).clamp(0, 1)
    if color["saturation"] != 1:
        rgb = pil2tensor(ImageEnhance.Color(tensor2pil(rgb)).enhance(color["saturation"]))
    rgb = effects.adjust_temperature_and_tint(rgb, color["temperature"], color["tint"])
    rgb = effects.adjust_hue(rgb, color["hue"])
    if (detail["sharpness"] == 1 and not any(detail[key] for key in ("blur", "gaussian", "edge")) and not detail_enhance):
        return rgb
    pil = tensor2pil(rgb)
    if detail["sharpness"] != 1:
        pil = ImageEnhance.Sharpness(pil).enhance(detail["sharpness"])
    for _ in range(int(detail["blur"])):
        model_management.throw_exception_if_processing_interrupted()
        pil = pil.filter(ImageFilter.BLUR)
    if detail["gaussian"]:
        pil = pil.filter(ImageFilter.GaussianBlur(detail["gaussian"]))
    if detail["edge"]:
        pil = Image.blend(pil, pil.filter(ImageFilter.EDGE_ENHANCE_MORE), detail["edge"])
    if detail_enhance:
        pil = pil.filter(ImageFilter.DETAIL)
    return pil2tensor(pil)


def rcas_sharpen(rgb, strength):
    """Contrast-adaptive sharpening on a five-pixel cross, with a shared RGB gain."""
    if strength == 0:
        return rgb
    _, height, width, _ = rgb.shape
    padded = _pad(rgb.movedim(-1, 1), (1, 1, 1, 1)).movedim(1, -1)
    result = torch.empty_like(rgb)
    # Bound temporary tensors for large upscales. Each strip shares its real
    # neighbors with the next, including across strip boundaries.
    rows = max(1, 524288 // width)
    for y in range(0, height, rows):
        model_management.throw_exception_if_processing_interrupted()
        strip = padded[:, y:y + rows + 2]
        center = rgb[:, y:y + rows]
        vertical = strip[:, :-2, 1:-1], strip[:, 2:, 1:-1]
        horizontal = strip[:, 1:-1, 2:], strip[:, 1:-1, :-2]
        low = torch.minimum(center, torch.minimum(torch.minimum(*vertical), torch.minimum(*horizontal)))
        high = torch.maximum(center, torch.maximum(torch.maximum(*vertical), torch.maximum(*horizontal)))
        # Limit the contribution by the available headroom at both ends.
        contrast = torch.minimum(low / (4 * high + 1e-6), (1 - high) / (4 * (1 - low) + 1e-6))
        gain = (contrast.amax(dim=-1, keepdim=True) * strength).clamp(0, 3 / 16)
        neighbors = sum(vertical + horizontal)
        filtered = (center - gain * neighbors) * (1 - 4 * gain).reciprocal()
        result[:, y:y + rows] = filtered.clamp_(0, 1)
    return result


def _gaussian_sharpen(rgb, settings):
    method = settings["method"]
    strength = settings[f"{method}_strength"]
    if strength == 0:
        return rgb
    radius = settings[f"{method}_radius"]
    original = rgb.movedim(-1, 1)

    def blur(pixels, sigma=radius):
        model_management.throw_exception_if_processing_interrupted()
        return _gaussian_blur(pixels, sigma, truncate=3)

    if method == "deconvolution":
        # Richardson–Lucy with a symmetric Gaussian point spread function.
        # Reuse the projected image for the ratio to limit peak memory.
        estimate = original.clone()
        for _ in range(int(settings["deconvolution_iterations"])):
            ratio = blur(estimate)
            torch.div(original, ratio.add_(1e-6), out=ratio)
            estimate.mul_(blur(ratio))
        result = torch.lerp(original, estimate, strength)
    else:
        detail = original - blur(original)
        threshold = settings["adaptive_usm_threshold"] if method == "adaptive_usm" else 0
        if threshold:
            # Scale by the local RGB standard deviation. Flat areas get less
            # sharpening and textured areas reach full strength at the threshold.
            mean = blur(original, radius * 1.5)
            variance = blur(original.square(), radius * 1.5)
            variance.sub_(mean.square()).clamp_min_(0)
            weight = variance.mean(dim=1, keepdim=True).sqrt_().div_(threshold).clamp_max_(1)
            result = torch.addcmul(original, detail, weight, value=strength)
        else:
            result = original + detail * strength
    return result.clamp_(0, 1).movedim(1, -1)


def smart_sharpen(rgb, settings):
    if settings["method"] == "rcas":
        return rcas_sharpen(rgb, settings["rcas_strength"])
    if settings["method"] != "smart":
        return _gaussian_sharpen(rgb, settings)

    import cv2
    import kornia

    image = rgb[0]
    radius, edges = int(settings["noise_radius"]), settings["preserve_edges"]
    edges = max(1 - edges, .05) if edges > 0 else edges
    blurred = torch.from_numpy(cv2.bilateralFilter(image.numpy(), radius, edges, .3 * ((radius - 1) * .5 - 1) + .8)) if radius > 1 else image
    sharpened = image
    if settings["amount"] > 0:
        original = image.movedim(-1, 0).unsqueeze(0)
        # Kornia's 3x3 sharpness kernel also supports 1px inputs after padding.
        padded = _pad(original, (0, max(0, 3 - image.shape[1]), 0, max(0, 3 - image.shape[0])))
        sharpened = kornia.enhance.sharpness(padded, settings["amount"])[0, :, :image.shape[0], :image.shape[1]].movedim(0, -1)
    return torch.lerp(blurred, sharpened, settings["blend"]).clamp(0, 1).unsqueeze(0)


def _check_images(images, label):
    if not images:
        raise ValueError(f"{label}: no images provided.")
    if any(item.ndim != 4 or min(item.shape) < 1 or item.shape[-1] not in (1, 3, 4) for item in images):
        raise ValueError(f"{label}: expected non-empty BHWC images with 1, 3 or 4 channels.")


def _rgb(image):
    rgb = image[..., :3].detach().cpu().float()
    return sanitize(rgb.expand(-1, -1, -1, 3) if rgb.shape[-1] == 1 else rgb)


def _model_backend(path, sizes):
    from .image_upscale import PyTorchUpscaler

    return PyTorchUpscaler(path, max(w for w, _, _ in sizes), max(h for _, h, _ in sizes), 1, "auto", 512)


@torch.inference_mode()
def _adjusted_frames(frames, count, sizes, config, image_ref, external, limit):
    scale, match = config["scale"], config["color_match"]
    matching = bool(match and match["strength"])
    references = flatten_images(image_ref) if matching else []
    if references:
        _check_images(references, "Color match reference")
    use_source = matching and not references
    fixed_ref = _rgb(references[0]) if references and match["pairing"] == "first" else None
    lut = effects.load_lut(selected_path("luts", config["grade"]["lut"])) if config["grade"]["lut"] and config["grade"]["strength"] else None
    backend = None
    progress = utils.ProgressBar(count * 7)
    done = 0

    @torch.inference_mode()
    def stage(item, index):
        frame_index, rgb, alpha = item
        model_management.throw_exception_if_processing_interrupted()
        if index == 0 and config["soften"]:
            rgb = soften(rgb, config["soften"])
        elif index == 1 and scale:
            rgb, alpha = scale_image(rgb, alpha, scale, external, backend)
        elif index == 2 and matching and (frame_index > 0 or not use_source):
            ref = fixed_ref if fixed_ref is not None else _rgb(references[min(frame_index, len(references) - 1)])
            rgb = match_color(rgb, ref, match["method"], match["strength"])
        elif index == 3:
            rgb = color_and_detail(rgb, config["color"], config["detail"], config["processing"]["detail_enhance"])
        elif index == 4:
            rgb = effects.apply_solarize(rgb, config["grade"]["solarize"])
            if lut is not None:
                rgb = effects.apply_lut(rgb, lut, config["grade"]["strength"])
        elif index == 5 and config["sharpen"]:
            rgb = smart_sharpen(rgb, config["sharpen"])
        elif index == 6:
            finish = config["finish"]
            rgb = effects.apply_vignette(rgb, finish["vignette"], finish["center_x"], finish["center_y"])
            rgb = effects.apply_chromatic_aberration(rgb, finish["aberration"])
            if finish["grain_mode"] == "film":
                rgb = effects.apply_film_texture(rgb, finish)
            else:
                rgb = effects.apply_film_grain(rgb, finish["grain"], finish["grain_size"], finish["grain_color"])
        return frame_index, rgb, alpha

    def prepare(index, frame):
        nonlocal fixed_ref
        frame = torch.as_tensor(frame)
        if frame.ndim == 3:
            frame = frame.unsqueeze(0)
        if frame.dtype == torch.uint8:
            frame = frame.float().div_(255)
        rgb = _rgb(frame)
        if use_source and index == 0:
            # Keep the decoded colors before any effect, for this entire clip.
            fixed_ref = rgb.clone()
        return index, rgb, frame[..., 3:4].detach().cpu().float() if frame.shape[-1] == 4 else None

    def advance(count):
        nonlocal done
        done += count
        progress.update_absolute(done)

    def finish(item):
        _, rgb, alpha = item
        return torch.cat((rgb, alpha), dim=-1) if alpha is not None else rgb

    iterator = iter(frames)
    try:
        if scale:
            # Validate final dimensions before loading a model or allocating its output.
            for width, height, channels in sizes:
                target = target_dimensions((width, height), scale, external)
                if target is not None:
                    check_resize_memory(*target, channels=channels, batch=min(limit, count))
            if scale["model"]:
                backend = _model_backend(selected_path("upscale_models", scale["model"]), sizes)
        workers = min(limit, count, os.cpu_count() or 1, 4) if config["processing"]["cpu_threads"] else 1
        # GPU/model stages remain serial. Reference pairing spans every batch.
        indexed = enumerate(iterator)
        with ThreadPoolExecutor(max_workers=workers) if workers > 1 else nullcontext() as pool:
            while items := [prepare(i, frame) for i, frame in islice(indexed, limit)]:
                for index in range(7):
                    if pool and (index in (3, 5) or (index == 2 and match and match["method"] in CPU_METHODS)):
                        items = list(pool.map(lambda item, index=index: stage(item, index), items))
                    else:
                        items = [stage(item, index) for item in items]
                    advance(len(items))
                for item in items:
                    yield finish(item)
                del items, item
    finally:
        if backend is not None:
            backend.close()
        if close := getattr(iterator, "close", None):
            close()


def _neutral(config):
    match, grade, finish = config["color_match"], config["grade"], config["finish"]
    sharpen = config["sharpen"]
    sharpening = sharpen and (sharpen["method"] == "smart" or sharpen[f"{sharpen['method']}_strength"])
    return (not (config["soften"] or config["scale"] or sharpening)
            and not (match and match["strength"]) and not config["processing"]["detail_enhance"]
            and all(config[key] == group_defaults(key) for key in ("color", "detail"))
            and not grade["solarize"] and not (grade["lut"] and grade["strength"])
            and not (finish["vignette"] or finish["aberration"] or grain_strength(finish)))


def _adjust_media(media, config, image_ref, external, limit):
    if _neutral(config):
        return media
    if isinstance(media, FrameTimeline):
        sizes = [(media.width, media.height, media.channels)]
        with closing(_adjusted_frames(media, len(media), sizes, config, image_ref, external, limit)) as frames:
            result = media.with_transformed_frames(frames, limit)
        record_artifacts(result, (chunk.path for chunk in result.chunks))
        return result

    from .video_stream import encode_processed_video, video_frame_source

    source = video_frame_source(media, preserve_audio_format=True)
    frames = _adjusted_frames(source.frames(), len(source.timing), [(source.width, source.height, 3)],
                              config, image_ref, external, limit)
    return encode_processed_video(media, source, frames, "EclipseAdjustments_")


def _input_items(value):
    if isinstance(value, (list, tuple)):
        for item in value:
            yield from _input_items(item)
    else:
        yield value


@torch.inference_mode()
def execute_configuration(image, raw, image_ref=None, upscale_by=None):
    model_management.throw_exception_if_processing_interrupted()
    config = validate_configuration(raw)
    scale = config["scale"]
    external = unwrap_value(upscale_by) if scale else None
    if external is not None:
        require_number(external, EXTERNAL_FACTOR)
    limit = 1 if config["processing"]["per_frame"] else config["processing"]["batch_size"]
    if scale:
        resizing = scale["target"] != "native" if external is None else external > 0
        if scale["model"] or (scale["supersample"] and resizing):
            limit = 1
    items = list(_input_items(image))
    for media_type in (Input.Video, FrameTimeline):
        if any(isinstance(item, media_type) for item in items):
            if not all(isinstance(item, media_type) for item in items):
                raise ValueError("Connect images, native videos or frame timelines of one type.")
            return [_adjust_media(item, config, image_ref, external, limit) for item in items]
    frames = flatten_images(image)
    _check_images(frames, "Image adjustments")
    sizes = {(frame.shape[2], frame.shape[1], frame.shape[3]) for frame in frames}
    output = list(_adjusted_frames(frames, len(frames), sizes, config, image_ref, external, limit))
    if was_input_batch(image) and all(frame.shape[1:] == output[0].shape[1:] for frame in output):
        return prepare_image_output(torch.cat(output), True)
    return output
