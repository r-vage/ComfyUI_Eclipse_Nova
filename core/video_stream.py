# Bounded pixel readers for native VIDEO objects. Timing never uses average FPS.

import errno
import os
import tempfile
import weakref
from collections.abc import Callable, Iterator
from contextlib import closing
from dataclasses import dataclass
from fractions import Fraction
from itertools import chain

import numpy as np
import torch
from comfy_api.latest import InputImpl
from comfy_api.latest._util import normalize_crop_rect

from .video_decode import (
    _normalize_component_audio,
    _open,
    _pixels,
    _video_stream,
    extract_audio,
    scan_video,
)
from .video_timing import VideoTiming, check_media_interrupt, encode_timed_video


class TemporaryVideo(InputImpl.VideoFromFile):
    def __init__(self, path, *, preview_compatible=True):
        super().__init__(path)
        self.preview_compatible = preview_compatible
        self._cleanup = weakref.finalize(self, self._remove, path)

    @classmethod
    def cached_output(cls, path, *, preview_compatible=True):
        from .cache_artifacts import record_artifacts

        video = cls(path, preview_compatible=preview_compatible)
        record_artifacts(video, (path,))
        return video

    @staticmethod
    def _remove(path):
        try:
            os.unlink(path)
        except FileNotFoundError:
            pass


def encode_processed_video(media, source, frames, prefix):
    """Write processed RGB or RGBA tensors on the source's frame and audio clocks."""
    import folder_paths

    directory = folder_paths.get_temp_directory()
    path = None

    def rgb8(frame):
        return (frame * 255).round_().clamp_(0, 255).byte()

    try:
        with closing(frames):
            first = rgb8(next(frames))
            height, width = first.shape[-3:-1]
            descriptor, path = tempfile.mkstemp(prefix=prefix, suffix=".mov", dir=directory)
            os.close(descriptor)
            encode_timed_video(chain((first,), map(rgb8, frames)), source.timing, source.audio(), path,
                               width=width, height=height, preset="veryfast", lossless=True, alpha=first.shape[-1] == 4)
        result = TemporaryVideo.cached_output(path, preview_compatible=False)
        for key in ("eclipse_source_has_audio", "eclipse_source_clips", "eclipse_reference_lengths"):
            if hasattr(media, key):
                setattr(result, key, getattr(media, key))
        return result
    except BaseException as error:
        if path is not None:
            TemporaryVideo._remove(path)
        if isinstance(error, OSError) and (error.errno in (errno.ENOSPC, getattr(errno, "EDQUOT", -1))
                                          or getattr(error, "winerror", None) in (39, 112)):
            raise OSError(error.errno, f"Insufficient space for adjusted video in {directory}: {error}") from error
        raise


@dataclass
class VideoFrameSource:
    width: int
    height: int
    timing: VideoTiming
    frames: Callable[[], Iterator]
    audio: Callable[[], dict | None]
    has_audio: bool
    audio_format: tuple[int, int] = (48000, 2)


def video_frame_source(video, *, preserve_audio_format=False, allow_alpha=False):

    def audio_format(audio):
        return (audio["sample_rate"], audio["waveform"].shape[1]) if preserve_audio_format and audio else (48000, 2)

    def component_audio(audio, duration):
        return audio if preserve_audio_format else _normalize_component_audio(audio, duration)

    reader = getattr(video, "eclipse_frame_source", None)
    if callable(reader):
        source = reader(preserve_audio_format=preserve_audio_format, allow_alpha=allow_alpha)
        return VideoFrameSource(source.width, source.height, VideoTiming(tuple(source.timing.durations)),
                                source.frames, source.audio, source.has_audio, source.audio_format)
    if isinstance(video, InputImpl.VideoFromList):
        parts = [video_frame_source(item, preserve_audio_format=preserve_audio_format, allow_alpha=allow_alpha)
                 for item in video.videos]
        if len({(item.width, item.height) for item in parts}) != 1:
            raise ValueError("VIDEO clips must have matching dimensions before grading")
        timing = VideoTiming(tuple(duration for item in parts for duration in item.timing.durations))
        has_audio = video.complete_audio is not None or any(item.has_audio for item in parts)
        formats = {item.audio_format for item in parts if item.has_audio}
        rate, channels = (next(iter(formats)) if video.complete_audio is None and len(formats) == 1
                          else audio_format(video.complete_audio))

        def frames():
            for item in parts:
                yield from item.frames()

        def audio():
            if video.complete_audio is not None:
                return component_audio(video.complete_audio, timing.duration)
            if not has_audio:
                return None
            waveform = torch.zeros((1, channels, round(timing.duration * rate)))
            position = Fraction()
            for item in parts:
                start = round(position * rate)
                position += item.timing.duration
                end = round(position * rate)
                part = item.audio()
                if part is not None:
                    if item.audio_format != (rate, channels):
                        part = _normalize_component_audio(part, item.timing.duration)
                    count = min(end - start, part["waveform"].shape[-1])
                    waveform[..., start:start + count] = part["waveform"][..., :count]
                del part
            return {"waveform": waveform, "sample_rate": rate}

        return VideoFrameSource(parts[0].width, parts[0].height, timing, frames, audio, has_audio, (rate, channels))

    if isinstance(video, InputImpl.VideoFromFile):
        source = video.get_stream_source()
        scan = scan_video(source, allow_alpha=allow_alpha)
        start_time, duration = video.get_active_trim_window()
        start = int(start_time / scan.time_base) * scan.time_base
        end = int((start_time + duration) / scan.time_base) * scan.time_base if duration else None
        indices = [index for index, moment in enumerate(scan.times)
                   if moment >= start and (end is None or moment < end)]
        if not indices:
            raise ValueError("VIDEO trim contains no frames")
        first, stop = indices[0], indices[-1] + 1
        durations = list(scan.durations[first:stop])
        if end is not None:
            durations[-1] = min(durations[-1], end - scan.times[stop - 1])
        timing = VideoTiming(tuple(durations))
        # ComfyUI exposes trim publicly, but its file crop has no public getter.
        # Qualify the known native representation instead of calling get_components,
        # which would allocate the entire movie. Unknown representations fail below.
        crop = getattr(video, "_VideoFromFile__crop", None)
        rect = None
        crop_dimensions = (scan.width, scan.height)
        with _open(source) as container:
            has_audio = bool(container.streams.audio)
            rate, channels = 48000, 2
            if preserve_audio_format and has_audio:
                codec = container.streams.audio[0].codec_context
                if codec.channels in (1, 2) and codec.sample_rate:
                    rate, channels = codec.sample_rate, codec.channels
            if crop is not None:
                # Native crop coordinates address rotated decoded pixels, before
                # any display-aspect correction. Match that native view exactly.
                first_frame = next(container.decode(_video_stream(container)))
                crop_dimensions = (first_frame.width, first_frame.height)
                if round(first_frame.rotation / 90) % 2:
                    crop_dimensions = crop_dimensions[::-1]
                rect = normalize_crop_rect(*crop, *crop_dimensions)
        width, height = rect[2:] if rect else crop_dimensions

        def frames():
            # Keep the owning VIDEO alive until its final source read completes.
            source = video.get_stream_source()
            with _open(source) as container:
                stream = _video_stream(container)
                stream.codec_context.thread_count = 2
                for index, frame in enumerate(container.decode(stream)):
                    check_media_interrupt()
                    if index >= stop:
                        break
                    if index < first:
                        continue
                    rgba = allow_alpha and (frame.format.name == "pal8" or any(c.is_alpha for c in frame.format.components))
                    if crop is not None:
                        array = frame.to_ndarray(format="rgba" if rgba else "rgb24")
                        if frame.rotation:
                            array = np.rot90(array, k=round(frame.rotation / 90) % 4)
                        if rect:
                            x, y, w, h = rect
                            array = array[y:y + h, x:x + w]
                        array = np.ascontiguousarray(array)
                    else:
                        array = _pixels(frame, stream, allow_alpha=rgba)
                    yield array

        def audio():
            return extract_audio(video.get_stream_source(), scan.times[first], timing.duration,
                                 rate=rate, channels=channels) if has_audio else None

        return VideoFrameSource(width, height, timing, frames, audio, has_audio, (rate, channels))

    if isinstance(video, InputImpl.VideoFromComponents):
        components = video.get_components()
        images = components.images
        if (components.alpha is not None and not allow_alpha) or video.get_color_space() not in ("sRGB", "auto"):
            raise ValueError("Video adjustments require SDR RGB; convert HDR or composite alpha first")
        if images.ndim != 4 or images.shape[-1] not in ((3, 4) if allow_alpha else (3,)) or not len(images):
            raise ValueError("VIDEO components must contain a nonempty RGB image batch")
        timing = VideoTiming.constant(len(images), components.frame_rate)

        def frames():
            if components.alpha is None:
                yield from images
                return
            for image, alpha in zip(images, components.alpha, strict=True):
                yield torch.cat((image[..., :3], alpha.reshape(*image.shape[:2], 1)), dim=-1)

        return VideoFrameSource(
            images.shape[2], images.shape[1], timing, frames,
            lambda: component_audio(components.audio, timing.duration),
            components.audio is not None, audio_format(components.audio),
        )
    raise ValueError("Unsupported VIDEO implementation; use native file, component or concatenated VIDEO")
