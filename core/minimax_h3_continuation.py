"""Anchor the end of the retained native H3 picture and soundtrack at a render join."""
from fractions import Fraction

import torch
import torch.nn.functional as F

from .minimax_h3_segment_plan import H3_FPS, frame_to_sample

# 0.75 seconds is 18 video frames and exactly 30 H3 audio latent steps.
_AUDIO_CONTEXT_FRAMES = 18


def _retained_windows(previous, frames, with_audio):
    from .video_clip_append import MemoryClipVideo
    from .video_loader import extract_audio

    memory = isinstance(previous, MemoryClipVideo)
    for part in reversed(previous.chunks if memory else previous.videos):
        length = len(part[0]) if memory else part.get_frame_count()
        take = min(frames, length)
        if memory:
            images, audio = part
        else:
            window = part.as_trimmed((length - take) / H3_FPS, take / H3_FPS, strict_duration=False)
            components = window.get_components()
            images, audio = components.images, components.audio

        if with_audio and audio is not None:
            rate = audio["sample_rate"]
            end = frame_to_sample(length, rate)
            start = frame_to_sample(length - take, rate)
            if memory:
                # Older RAM chunks can contain render padding beyond their retained pictures.
                wave = audio["waveform"][..., start:end]
                audio = {**audio, "waveform": F.pad(wave, (0, end - start - wave.shape[-1]))}
            else:
                # ComfyUI's trimmed component audio rounds down to whole samples. Read the
                # PCM interval on its own clock so its final sample is the one actually heard.
                origin = round(part.get_active_trim_window()[0] * rate)
                audio = extract_audio(part.get_stream_source(), Fraction(origin + start, rate),
                                      Fraction(end - start, rate), rate=rate, channels=audio["waveform"].shape[1])
        yield images[-take:], audio if with_audio else None
        frames -= take
        if frames == 0:
            return
    raise ValueError("The preceding native clips have insufficient motion history.")


def _audio_tail(windows):
    from comfy_extras.nodes_minimax_h3 import AUDIO_LATENT_FPS

    latest = windows[0][1]
    if latest is None:
        return None
    rate = latest["sample_rate"]
    channels = latest["waveform"].shape[1]
    waves = []
    for _, audio in windows:
        if audio is None or audio["sample_rate"] != rate or audio["waveform"].shape[1] != channels:
            break
        waves.append(audio["waveform"])
    wave = waves[0] if len(waves) == 1 else torch.cat(waves[::-1], dim=-1)
    available = min(wave.shape[-1], frame_to_sample(_AUDIO_CONTEXT_FRAMES, rate))
    # Supply whole audio steps ending at the join, also for short 1- or 5-frame histories.
    steps = available * AUDIO_LATENT_FPS // rate
    if not steps:
        return None
    count = round(Fraction(steps * rate, AUDIO_LATENT_FPS))
    return {"waveform": wave[..., -count:], "sample_rate": rate}


def guide_continuation(positive, latent, previous, frames, vae, audio_vae):
    from comfy_extras.nodes_minimax_h3 import FRAME_RESCALE, MiniMaxH3AddGuide

    windows = list(_retained_windows(previous, frames, audio_vae is not None))
    audio = _audio_tail(windows) if audio_vae is not None else None
    images = windows[0][0] if len(windows) == 1 else torch.cat([images for images, _ in reversed(windows)])
    del windows
    if len(images) != frames:
        raise ValueError("The preceding native clip has insufficient motion history.")
    positive = MiniMaxH3AddGuide.execute(positive, latent, 0, vae=vae, image=images).result[0]
    del images
    if audio is not None:
        positive = MiniMaxH3AddGuide.execute(positive, latent, 0, audio_vae=audio_vae, audio=audio).result[0]
        # AddGuide creates a new audio-only keyframe. End its encoded steps at the first
        # retained frame on H3's 40 Hz grid, independently of the picture guide at zero.
        end_step = round(frames * FRAME_RESCALE)
        for _, metadata in positive:
            guide = metadata["minimax_keyframes"][-1]
            guide["resolved_frame_index"] = (end_step - guide["audio_latent"].shape[-1]) / FRAME_RESCALE
    return positive
