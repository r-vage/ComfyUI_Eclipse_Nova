"""Adapt ComfyUI's installed image preprocessors to a timed VIDEO."""
from itertools import islice

import torch
from comfy_api.latest import io
from comfy_extras.nodes_canny import Canny

from ..core import CATEGORY
from ..core.cache_artifacts import artifact_fingerprint
from ..core.video_stream import encode_processed_video, video_frame_source
from ..core.video_timing import check_media_interrupt


def _catalog():
    from nodes import NODE_CLASS_MAPPINGS

    catalog = {"Canny": Canny}
    aio = NODE_CLASS_MAPPINGS.get("AIO_Preprocessor")
    if aio is not None:
        schema = aio.INPUT_TYPES()
        names = {**schema.get("required", {}), **schema.get("optional", {})}["preprocessor"][0]
        for name in sorted(names):
            node = NODE_CLASS_MAPPINGS.get(name)
            if name != "none" and node is not None and "IMAGE" in node.RETURN_TYPES:
                catalog[name] = node
    return catalog


def _widgets(node):
    types = node.INPUT_TYPES()
    fields = {**types.get("required", {}), **types.get("optional", {})}
    widgets = []
    for name, spec in fields.items():
        if name == "image":
            continue
        kind = spec[0]
        options = spec[1] if len(spec) > 1 else {}
        if isinstance(kind, (list, tuple)) or kind == "COMBO":
            choices = list(kind) if isinstance(kind, (list, tuple)) else options.get("options", [])
            if choices:
                widgets.append(io.Combo.Input(name, options=choices, default=options.get("default", choices[0])))
                continue
        elif kind in ("INT", "FLOAT", "BOOLEAN", "STRING"):
            widget, keys = {
                "INT": (io.Int, ("min", "max", "step")), "FLOAT": (io.Float, ("min", "max", "step", "round")),
                "BOOLEAN": (io.Boolean, ("label_on", "label_off")), "STRING": (io.String, ("multiline",)),
            }[kind]
            widgets.append(widget.Input(name, **{k: options[k] for k in ("default", "tooltip", *keys) if k in options}))
            continue
        if name in types.get("required", {}):
            return None
    return widgets


@torch.inference_mode()
def _processed_frames(source, process, image_slot, settings, batch_size):
    frames = iter(source.frames())
    try:
        while chunk := list(islice(frames, batch_size)):
            check_media_interrupt()
            batch = torch.stack([torch.as_tensor(frame).reshape(source.height, source.width, 3) for frame in chunk])
            del chunk
            if batch.dtype == torch.uint8:
                batch = batch.float().div_(255)
            result = process(image=batch, **settings)
            if isinstance(result, dict):
                result = result["result"]
            if isinstance(result, io.NodeOutput):
                result = result.result
            images = result[image_slot]
            if not isinstance(images, torch.Tensor) or images.ndim != 4 or len(images) != len(batch) or images.shape[-1] != 3:
                raise ValueError("The selected preprocessor must return one RGB image per input frame.")
            yield from images.detach().cpu()
            del batch, images, result
    finally:
        if close := getattr(frames, "close", None):
            close()


class RvVideo_GuidancePreprocessor(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        choices = [io.DynamicCombo.Option("none", [])]
        for name, node in _catalog().items():
            widgets = _widgets(node)
            if widgets is not None:
                choices.append(io.DynamicCombo.Option(name, widgets))
        return io.Schema(node_id="Video AIO Preprocessor [Eclipse Nova]", display_name="Video AIO Preprocessor",
            category=CATEGORY.MAIN.value + CATEGORY.VIDEO_GUIDANCE.value,
            inputs=[io.Video.Input("video"), io.DynamicCombo.Input("processor", options=choices,
                    tooltip="Choose an installed AIO Aux image preprocessor or ComfyUI Canny. Its controls appear below."),
                    io.Int.Input("frames_per_batch", default=8, min=1, max=64, tooltip="Maximum frames sent to the image preprocessor at once. Lower this to use less memory.")],
            outputs=[io.Video.Output("prepared_video", tooltip="Processed frames with the source timing and audio.")])

    @classmethod
    def fingerprint_inputs(cls, **_inputs):
        return artifact_fingerprint()

    @classmethod
    def execute(cls, video, processor, frames_per_batch=8):
        name = processor["processor"]
        if name == "none":
            return io.NodeOutput(video)
        node = _catalog().get(name)
        if node is None or (widgets := _widgets(node)) is None:
            raise ValueError(f"{name} is unavailable. Select an installed processor in Video AIO Preprocessor.")
        if not 1 <= frames_per_batch <= 64:
            raise ValueError("Frames per batch must be between 1 and 64.")
        settings = {w.id: processor.get(w.id, w.default) for w in widgets}
        if name in ("Canny", "CannyEdgePreprocessor") and settings["low_threshold"] > settings["high_threshold"]:
            raise ValueError("Canny low threshold must be at most the high threshold.")
        process = node.execute if node is Canny else getattr(node(), node.FUNCTION)
        source = video_frame_source(video, preserve_audio_format=True)
        frames = _processed_frames(source, process, node.RETURN_TYPES.index("IMAGE"), settings, frames_per_batch)
        result = encode_processed_video(video, source, frames, "EclipsePreprocessor_")
        values = ", ".join(f"{key}={value}" for key, value in settings.items())
        result.eclipse_preprocessor = f"{name} ({values})" if values else name
        return io.NodeOutput(result)
