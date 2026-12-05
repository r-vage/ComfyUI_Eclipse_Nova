"""BiRefNet foreground extraction for image batches and timed video."""

from itertools import islice

import numpy as np
import torch
from comfy_api.latest import io
from comfy_execution.graph import ExecutionBlocker

from ..core import CATEGORY
from ..core.birefnet_weights import MODEL_REPOS, resolve_checkpoint
from ..core.cache_artifacts import artifact_fingerprint
from ..core.devices import DEVICE_OPTIONS, DEVICE_TIP
from ..core.image_helpers import hex_to_rgb_float
from ..core.video_stream import encode_processed_video, video_frame_source
from ..core.video_timing import check_media_interrupt, media_progress

_MAX_FRAMES_PER_BATCH = 64


class RvImage_BiRefNetBackgroundRemoval(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        media = io.MatchType.Template("media", allowed_types=[io.Image, io.Video])
        return io.Schema(
            node_id="BiRefNet Background Removal [Eclipse Nova]", display_name="BiRefNet Background Removal",
            category=CATEGORY.MAIN.value + CATEGORY.VIDEO_GUIDANCE.value,
            description="Remove the background from images or footage in adjustable batches at automatically aligned dimensions. Video retains its source dimensions, timing and audio.",
            inputs=[
                io.MatchType.Input("media", template=media, display_name="images / video"),
                io.Combo.Input("model", options=list(MODEL_REPOS), default="General",
                               tooltip="Missing weights download on first use from ZhengPeng7’s original Hugging Face repository into the BiRefNet model folder."),
                io.Boolean.Input("fill_background", default=True,
                                 tooltip="Composite onto the selected color for use with a guide preprocessor. Switch off to output RGBA images or video with transparency."),
                io.Color.Input("background_color", default="#000000"),
                io.Float.Input("mask_threshold", default=0.0, min=0.0, max=1.0, step=0.001, advanced=True,
                               tooltip="Discard foreground opacity at or below this value. Higher opacity values keep their soft edges."),
                io.Int.Input("blur_size", default=90, min=1, max=255, advanced=True,
                             tooltip="First pass window for foreground edge color estimation."),
                io.Int.Input("blur_size_two", default=6, min=1, max=255, advanced=True,
                             tooltip="Second pass window for foreground edge color estimation."),
                io.Combo.Input("device", options=DEVICE_OPTIONS, default="default", advanced=True, tooltip=DEVICE_TIP),
                io.Combo.Input("precision", options=["float32", "float16"], default="float32", advanced=True,
                               tooltip="Inference precision on GPU. CPU uses float32."),
                io.Boolean.Input("video_mask_batch", default=False, advanced=True,
                                 tooltip="Also collect a MASK for every video frame in RAM. Leave off when sending only the foreground video to a preprocessor. Images always return a mask."),
                io.Int.Input("frames_per_batch", display_name="Frames per batch", optional=True, default=1,
                             min=1, max=_MAX_FRAMES_PER_BATCH, step=1, display_mode=io.NumberDisplay.slider,
                             tooltip="Maximum number of frames processed together by BiRefNet. The default of 1 uses the least memory. Larger batches use more RAM and VRAM."),
            ],
            outputs=[
                io.MatchType.Output(media, id="foreground", display_name="images / video"),
                io.Mask.Output("mask", tooltip="White marks the foreground. For video, enable video_mask_batch to return all frames as one mask batch."),
            ],
        )

    @classmethod
    def fingerprint_inputs(cls, **_inputs):
        return artifact_fingerprint()

    @classmethod
    @torch.inference_mode()
    def execute(cls, media, model="General", fill_background=True, background_color="#000000",
                mask_threshold=0.0, blur_size=90, blur_size_two=6, device="default", precision="float32",
                video_mask_batch=False, frames_per_batch=1):
        from ..core.birefnet_model import load_model, remove_background_batch

        if type(frames_per_batch) is not int or not 1 <= frames_per_batch <= _MAX_FRAMES_PER_BATCH:
            raise ValueError(f"Frames per batch must be an integer between 1 and {_MAX_FRAMES_PER_BATCH}.")
        background = np.array(hex_to_rgb_float(background_color), dtype=np.float32) if fill_background else None
        is_image = isinstance(media, torch.Tensor)
        if is_image:
            if media.ndim != 4 or media.shape[-1] not in (3, 4) or not all(media.shape):
                raise ValueError("BiRefNet requires a nonempty RGB or RGBA image batch.")
            count, height, width = media.shape[:3]
        else:
            source = video_frame_source(media, preserve_audio_format=True, allow_alpha=True)
            count, height, width = len(source.timing), source.height, source.width
        path = resolve_checkpoint(model)
        batch_size = min(frames_per_batch, count)
        with load_model(path, device, precision, width, height, batch_size) as network:
            masks = torch.empty((count, height, width), device="cpu") if is_image or video_mask_batch else None

            def processed(frames):
                index = 0
                try:
                    while chunk := tuple(islice(frames, batch_size)):
                        check_media_interrupt()
                        for result, mask in remove_background_batch(chunk, network, background, (blur_size, blur_size_two), mask_threshold):
                            if masks is not None:
                                masks[index].copy_(mask)
                            index += 1
                            del mask
                            yield result
                        del chunk
                finally:
                    if close := getattr(frames, "close", None):
                        close()

            if is_image:
                images = torch.empty((count, height, width, 3 if fill_background else 4), device="cpu")
                progress = media_progress(count, stage="Removing background")
                frames = (media[index] for index in range(count))
                for i, result in enumerate(processed(frames)):
                    images[i].copy_(result)
                    if progress:
                        progress.update_absolute(i + 1)
                return io.NodeOutput(images, masks)
            video = encode_processed_video(media, source, processed(source.frames()), "EclipseBiRefNet_")
        if masks is None:
            masks = ExecutionBlocker("Enable video_mask_batch on BiRefNet Background Removal to use the MASK output for video.")
        return io.NodeOutput(video, masks)
