# A native VIDEO loop accumulator retaining both decoded streams.
from comfy_api.latest import io

from ..core import CATEGORY
from ..core.video_clip_append import append_video_clip
from ..core.video_run import STORAGE_TYPE


class RvVideo_AppendClip(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="Append Video Clip_v2 [Eclipse Nova]", display_name="Append Video Clip",
            category=CATEGORY.MAIN.value + CATEGORY.VIDEO_TIMELINE.value,
            description="Discard the warmup from decoded video and audio, then append the retained frames. A selected soundtrack starts at frame zero of the assembled video.",
            inputs=[io.Image.Input("images", tooltip="Decoded frames from this loop iteration."),
                    io.Int.Input("keep_frames", default=124, min=1, max=1000000,
                                 tooltip="Number of frames to retain after crop_start. Connect the conditioning node's keep_frames output."),
                    io.Float.Input("fps", default=24, min=1, max=120, tooltip="H3 uses 24 FPS. This also determines each clip's exact audio duration."),
                    io.Audio.Input("audio", optional=True, tooltip="Decoded audio for this clip. Preserved in the assembled VIDEO when Save Video has no overriding soundtrack."),
                    io.Video.Input("previous", optional=True, tooltip="Previous loop VIDEO; leave disconnected at the first iteration."),
                    io.Audio.Input("soundtrack", optional=True, tooltip="Full soundtrack from Video Loop Start, aligned to output frame zero. Leave disconnected to retain decoded audio."),
                    io.Custom(STORAGE_TYPE).Input("storage", optional=True, tooltip="Connect Video Run Storage to choose RAM, temporary files or persistent output with a reloadable manifest."),
                    io.Int.Input("generation_seed", optional=True, force_input=True, min=0, max=2**64-1,
                        tooltip="Exact seed used by RandomNoise for this part. Recorded in persistent run metadata without affecting conditioning."),
                    io.Int.Input("crop_start", optional=True, default=0, min=0, max=1000000,
                                 tooltip="Discard this many leading frames and the matching decoded audio. Leave at zero to keep the opening.")],
            outputs=[io.Video.Output("video", tooltip="Accumulated clips with audio, suitable for loop state, Preview Video and Save Video Data."),
                     io.String.Output("run_path")],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo],
        )

    @classmethod
    def execute(cls, images, keep_frames, fps, audio=None, previous=None, soundtrack=None, storage=None, generation_seed=None,
                crop_start=0):
        metadata = None
        if storage and storage.mode == "persistent":
            metadata = {"workflow": (getattr(cls.hidden, "extra_pnginfo", None) or {}).get("workflow"),
                        "prompt": getattr(cls.hidden, "prompt", None)}
        result = append_video_clip(images, keep_frames, fps, audio, previous, soundtrack, storage, metadata, generation_seed,
                                   crop_start=crop_start)
        run = getattr(result, "_eclipse_run_directory", None)
        return io.NodeOutput(result, f"{run}/run.json" if run else "")
