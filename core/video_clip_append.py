# Keep generated video and audio together in files or CPU RAM between iterations.
import os
import tempfile
import weakref
from fractions import Fraction
from pathlib import Path

import av
import folder_paths
import torch
from comfy_api.latest import Input, InputImpl, VideoComponents

from .video_helpers import TemporaryVideo
from .video_run import create_run_directory, save_run
from .video_timing import VideoTiming, encode_timed_video


class GeneratedClipVideo(InputImpl.VideoFromFile):
    # Append stores constant-rate RGB pictures and optional mono/stereo PCM.
    # Keep ComfyUI's decoder whenever it supports the installed PyAV.
    def get_components(self):
        try:
            return super().get_components()
        except AttributeError as error:
            # PyAV's Cython setter does not populate AttributeError.name or .obj.
            if str(error) != "'av.filter.graph.Graph' object has no attribute 'threads'":
                raise

        from .video_stream import video_frame_source

        source = video_frame_source(self, preserve_audio_format=True)
        images = torch.empty((len(source.timing), source.height, source.width, 3), dtype=torch.float32)
        for image, frame in zip(images, source.frames(), strict=True):
            image.copy_(torch.from_numpy(frame))
        with av.open(self.get_stream_source()) as container:
            rate, metadata = container.streams.video[0].average_rate, dict(container.metadata)
        return VideoComponents(images=images.div_(255), frame_rate=rate, audio=source.audio(), metadata=metadata)

    def as_trimmed(self, start_time=0, duration=0, strict_duration=True):
        window = super().as_trimmed(start_time, duration, strict_duration)
        if window is None:
            return None
        start, length = window.get_active_trim_window()
        trimmed = GeneratedClipVideo(window.get_stream_source(), start_time=start, duration=length)
        # A retained window can outlive the clip list owning its temporary file.
        trimmed._source_clip = self
        return trimmed


class MemoryClipVideo(Input.Video):
    def __init__(self, chunks, fps, soundtrack=None):
        self.chunks = chunks
        self.fps = fps
        self.soundtrack = soundtrack

    def get_dimensions(self):
        return self.chunks[0][0].shape[2], self.chunks[0][0].shape[1]

    def get_frame_count(self):
        return sum(len(images) for images, _ in self.chunks)

    def get_frame_rate(self):
        return Fraction(str(self.fps))

    def get_audio(self):
        audio = self.soundtrack
        if audio is None:
            first = next((part for _, part in self.chunks if part is not None), None)
            if first is None:
                return None
            rate, channels = int(first["sample_rate"]), first["waveform"].shape[1]
            samples_per_frame = rate / self.get_frame_rate()
            samples = round(self.get_frame_count() * samples_per_frame)
            waveform = first["waveform"].new_zeros((1, channels, samples), device="cpu")
            frame = start = 0
            for images, part in self.chunks:
                frame += len(images)
                end = round(frame * samples_per_frame)
                if part is not None:
                    if int(part["sample_rate"]) != rate or part["waveform"].shape[1] != channels:
                        raise ValueError("Memory clips must use the same audio sample rate and channels.")
                    count = min(end - start, part["waveform"].shape[-1])
                    waveform[..., start:start + count] = part["waveform"][..., :count].detach().cpu()
                start = end
            return {"waveform": waveform, "sample_rate": rate}
        count = round(self.get_frame_count() * audio["sample_rate"] / self.get_frame_rate())
        return {**audio, "waveform": audio["waveform"][..., :count]}

    def get_components(self):
        return VideoComponents(images=torch.cat([images for images, _ in self.chunks]),
                               frame_rate=self.get_frame_rate(), audio=self.get_audio())

    def save_to(self, path, **kwargs):
        return InputImpl.VideoFromComponents(self.get_components()).save_to(path, **kwargs)

    def as_trimmed(self, start_time=None, duration=None, strict_duration=False):
        total = self.get_frame_count() / self.fps
        start = float(start_time or 0)
        if start < 0:
            start = max(0, total + start)
        available = total - start
        if available <= 0 or (duration is not None and duration < 0):
            return None
        if strict_duration and duration and duration > available:
            return None
        count = min(float(duration), available) if duration else available
        components = self.get_components()
        first = round(start * self.fps)
        last = round((start + count) * self.fps)
        soundtrack = components.audio
        if soundtrack is not None:
            rate = soundtrack["sample_rate"]
            soundtrack = {**soundtrack, "waveform": soundtrack["waveform"][..., round(start * rate):round((start + count) * rate)]}
        return InputImpl.VideoFromComponents(VideoComponents(images=components.images[first:last],
            frame_rate=components.frame_rate, audio=soundtrack))


def append_video_clip(images, keep_frames, fps, audio=None, previous=None, soundtrack=None,
                      storage=None, metadata=None, generation_seed=None, *, crop_start=0):
    if not isinstance(images, torch.Tensor) or images.ndim != 4 or images.shape[-1] != 3:
        raise ValueError("Append Video Clip expects an RGB IMAGE batch.")
    if (type(crop_start) is not int or crop_start < 0 or keep_frames < 1
            or crop_start + keep_frames > images.shape[0]):
        raise ValueError("Warmup crop and keep frames must fit the decoded clip.")
    timing = VideoTiming.constant(keep_frames, fps)
    images = images[crop_start:crop_start + keep_frames]
    if crop_start and audio is not None:
        # Only the per-render generated audio follows the hidden image prefix.
        # A selected full soundtrack remains anchored at output time zero.
        rate = audio["sample_rate"]
        start = round(timing.durations[0] * crop_start * rate)
        audio = {**audio, "waveform": audio["waveform"][..., start:]}
    height, width = images.shape[1:3]
    if previous is not None and tuple(previous.get_dimensions()) != (width, height):
        raise ValueError("All clips must have the same dimensions.")
    mode = storage.mode if storage is not None else "temporary"
    previous_mode = ("memory" if isinstance(previous, MemoryClipVideo)
                     else "persistent" if getattr(previous, "_eclipse_run_directory", None) else "temporary")
    if previous is not None and previous_mode != mode:
        raise ValueError("Clip storage mode must remain unchanged within a run.")
    if previous is not None and float(previous.get_frame_rate()) != float(fps):
        raise ValueError("All clips must have the same FPS.")
    if mode == "memory":
        retained = images[:keep_frames].detach().to(device="cpu", copy=True).contiguous()
        chunk_audio = None
        if audio is not None:
            first = previous.get_frame_count() if previous is not None else 0
            samples_per_frame = timing.durations[0] * audio["sample_rate"]
            count = round((first + keep_frames) * samples_per_frame) - round(first * samples_per_frame)
            chunk_audio = {**audio, "waveform": audio["waveform"][..., :count].detach().to(device="cpu", copy=True)}
        chunks = previous.chunks if previous is not None else ()
        return MemoryClipVideo(chunks + ((retained, chunk_audio),), fps, soundtrack)
    if mode not in ("temporary", "persistent"):
        raise ValueError("Unknown clip storage mode.")
    run = (getattr(previous, "_eclipse_run_directory", None) or create_run_directory(storage)
           if mode == "persistent" else None)
    fd, path = tempfile.mkstemp(prefix="EclipseClip_", suffix=".mov", dir=run or folder_paths.get_temp_directory())
    os.close(fd)
    try:
        encode_timed_video(iter(images[:keep_frames]), timing, audio, path,
                           width=width, height=height, lossless=True, preset="ultrafast")
        video = GeneratedClipVideo(path)
        if not run:
            weakref.finalize(video, TemporaryVideo._remove, path)
        result = InputImpl.VideoFromList([previous, video] if previous is not None else [video],
                                        complete_audio=soundtrack)
        if run:
            entries = getattr(previous, "_eclipse_run_entries", ()) + (
                {"file": Path(path).name, "start": 0, "count": keep_frames,
                 **({"seed": str(generation_seed)} if generation_seed is not None else {})},)
            save_run(run, kind="clips", fps=fps, width=width, height=height, entries=entries,
                     audio=soundtrack, metadata=metadata)
            result._eclipse_run_directory = run
            result._eclipse_run_entries = entries
        return result
    except BaseException:
        TemporaryVideo._remove(path)
        raise
