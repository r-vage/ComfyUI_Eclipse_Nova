"""Read the displayed pixels and timestamped audio needed for video adjustments."""
import io as python_io
import math
from dataclasses import dataclass
from fractions import Fraction

import av
import numpy as np
import torch
from PIL import Image

from .video_timing import check_media_interrupt, media_progress


def _open(source):
    if isinstance(source, python_io.BytesIO):
        # PyAV drives the cursor itself. Independent readers can share the immutable bytes.
        source = python_io.BytesIO(source.getvalue())
    elif hasattr(source, "seek"):
        source.seek(0)
    return av.open(source)


def _video_stream(container):
    if not container.streams.video:
        raise ValueError("File contains no video stream")
    stream = container.streams.video[0]
    if int(stream.codec_context.color_trc or 0) in (16, 18):
        raise ValueError("HDR conversion is not supported; provide an SDR video")
    return stream


def _geometry(frame, stream, *, allow_alpha=False):
    if int(frame.color_trc or 0) in (16, 18):
        raise ValueError("HDR conversion is not supported; provide an SDR video")
    if not allow_alpha and any(component.is_alpha for component in frame.format.components):
        raise ValueError("Composite alpha video to RGB before grading")
    rotation = round(frame.rotation / 90) % 4 if frame.rotation else 0
    if frame.rotation and not math.isclose(frame.rotation % 90, 0, abs_tol=.01):
        raise ValueError("Only quarter-turn display rotation is supported")
    aspect = Fraction(stream.sample_aspect_ratio or 1)
    width, height = max(1, round(frame.width * aspect)), frame.height
    return (height, width, rotation, aspect) if rotation % 2 else (width, height, rotation, aspect)


def _pixels(frame, stream, *, allow_alpha=False):
    _width, _height, rotation, aspect = _geometry(frame, stream, allow_alpha=allow_alpha)
    array = frame.to_ndarray(format="rgba" if allow_alpha else "rgb24")
    if aspect != 1:
        array = np.asarray(Image.fromarray(array).resize((max(1, round(frame.width * aspect)), frame.height), Image.Resampling.LANCZOS))
    if rotation:
        array = np.rot90(array, k=rotation)
    return np.ascontiguousarray(array)


@dataclass(frozen=True)
class FrameScan:
    times: tuple[Fraction, ...]
    durations: tuple[Fraction, ...]
    width: int
    height: int
    time_base: Fraction


def scan_video(source, *, allow_alpha=False):
    times, durations = [], []
    dimensions = None
    with _open(source) as container:
        stream = _video_stream(container)
        time_base = stream.time_base
        progress = media_progress(stream.frames)
        end = (stream.start_time or 0) * stream.time_base + stream.duration * stream.time_base if stream.duration is not None else None
        for frame in container.decode(stream):
            check_media_interrupt()
            if frame.pts is None:
                raise ValueError("Video frame has no presentation timestamp")
            position = frame.pts * frame.time_base
            if times and position <= times[-1]:
                raise ValueError("Video timestamps must be strictly increasing")
            geometry = _geometry(frame, stream, allow_alpha=allow_alpha)[:2]
            if dimensions is not None and dimensions != geometry:
                raise ValueError("Video changes dimensions mid-stream")
            dimensions = geometry
            times.append(position)
            durations.append(frame.duration * frame.time_base if frame.duration else None)
            if progress:
                progress.update_absolute(len(times))
        if not times:
            raise ValueError("Video contains no frames")
        for index in range(len(times) - 1):
            durations[index] = times[index + 1] - times[index]
        if not durations[-1] and end is not None and end > times[-1]:
            durations[-1] = end - times[-1]
        if not durations[-1] or durations[-1] <= 0:
            raise ValueError("Cannot determine the last frame duration")
    return FrameScan(tuple(times), tuple(durations), *dimensions, time_base)


def extract_audio(source, start, duration, *, rate=48000, channels=2):
    # Preserve absolute audio/video offsets. Empty or short tracks leave silence.
    count = round(duration * rate)
    data = np.zeros((channels, count), dtype=np.float32)
    with _open(source) as container:
        stream = next(iter(container.streams.audio), None)
        if stream is None:
            return {"waveform": torch.from_numpy(data)[None], "sample_rate": rate}
        resampler = av.AudioResampler(format="fltp", layout="stereo" if channels == 2 else "mono", rate=rate)
        next_position = None

        def place(frame):
            nonlocal next_position
            if frame.pts is not None:
                position = frame.pts * frame.time_base
            elif next_position is not None:
                position = next_position
            else:
                raise ValueError("Audio has no usable timestamps")
            next_position = position + Fraction(frame.samples, rate)
            offset = round((position - start) * rate)
            values = frame.to_ndarray()
            left, right = max(0, offset), min(count, offset + frame.samples)
            if right > left:
                data[:, left:right] = values[:, left - offset:right - offset]

        for frame in container.decode(stream):
            check_media_interrupt()
            for output in resampler.resample(frame):
                place(output)
            if next_position is not None and next_position >= start + duration:
                break
        for output in resampler.resample(None):
            place(output)
    return {"waveform": torch.from_numpy(data)[None], "sample_rate": rate}


def _normalize_component_audio(audio, duration):
    if audio is None:
        return None
    data = audio["waveform"].detach().cpu().float()
    if data.ndim != 3 or data.shape[0] != 1 or data.shape[1] not in (1, 2):
        raise ValueError("Expected mono/stereo AUDIO with batch size one")
    # AV resampling keeps the actual PCM sample rate; never changes tempo.
    rate = int(audio["sample_rate"])
    if rate <= 0:
        raise ValueError("Audio sample rate must be positive")
    resampler = av.AudioResampler(format="fltp", layout="stereo", rate=48000)
    result = np.zeros((2, round(duration * 48000)), dtype=np.float32)
    offset = 0
    for start in range(0, data.shape[-1], 4096):
        check_media_interrupt()
        frame = av.AudioFrame.from_ndarray(data[0, :, start:start + 4096].numpy(), format="fltp", layout="mono" if data.shape[1] == 1 else "stereo")
        frame.sample_rate = rate
        for output in resampler.resample(frame):
            count = min(output.samples, result.shape[-1] - offset)
            if count > 0:
                result[:, offset:offset + count] = output.to_ndarray()[:, :count]
                offset += count
    for output in resampler.resample(None):
        count = min(output.samples, result.shape[-1] - offset)
        if count > 0:
            result[:, offset:offset + count] = output.to_ndarray()[:, :count]
            offset += count
    return {"waveform": torch.from_numpy(result)[None], "sample_rate": 48000}
