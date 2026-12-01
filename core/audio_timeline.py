"""Shared audio-timeline validation and encoded-activity helpers."""

import math
from fractions import Fraction
from typing import Any

import torch  # type: ignore
import torch.nn.functional as F  # type: ignore

ENCODED_ACTIVITY_FPS = 50.0


def waveform_audio_activity(audio: dict) -> torch.Tensor:
    """Measure 20 ms RMS activity without copying a whole recording to CPU."""
    duration = audio_duration_seconds(audio)
    waveform = audio["waveform"]
    rate = audio["sample_rate"]
    if type(rate) not in (int, float) or not math.isfinite(rate) or int(rate) != rate:
        raise ValueError("Activity audio sample rate must be a positive integer.")
    if waveform.ndim != 3 or waveform.shape[0] != 1 or waveform.shape[1] not in (1, 2):
        raise ValueError("Activity audio must have shape [1, 1 or 2, samples].")
    if duration <= 0 or not math.isfinite(duration):
        raise ValueError("Activity audio must not be empty.")
    count = math.ceil(Fraction(waveform.shape[-1], int(rate)) * int(ENCODED_ACTIVITY_FPS))
    activity = torch.empty(count, dtype=torch.float32)
    # Ten-second blocks bound the temporary square/pooling buffers. Both channels
    # contribute energy, so opposite-phase stereo cannot cancel the activity.
    for first in range(0, count, 500):
        stop = min(first + 500, count)
        start_sample = round(first / ENCODED_ACTIVITY_FPS * rate)
        end_sample = min(round(stop / ENCODED_ACTIVITY_FPS * rate), waveform.shape[-1])
        block = waveform[..., start_sample:end_sample].detach().to(device="cpu", dtype=torch.float32)
        if not torch.isfinite(block).all().item():
            raise ValueError("Activity audio contains non-finite samples.")
        energy = F.adaptive_avg_pool1d(block.square(), stop - first).mean(dim=(0, 1))
        activity[first:stop] = energy.sqrt()
    return activity


def audio_duration_seconds(audio: Any) -> float:
    """Return the duration of a validated ComfyUI AUDIO value."""
    if not isinstance(audio, dict):
        # Preserve the published WAN planner's validation exception type.
        raise ValueError(  # noqa: TRY004
            "audio must be a valid ComfyUI AUDIO value."
        )

    waveform = audio.get("waveform")
    sample_rate = audio.get("sample_rate")
    if not isinstance(waveform, torch.Tensor) or waveform.ndim < 1:
        raise ValueError("audio waveform is missing or invalid.")
    if not isinstance(sample_rate, (int, float)) or sample_rate <= 0:
        raise ValueError("audio sample rate must be greater than zero.")

    return waveform.shape[-1] / float(sample_rate)


def encoded_audio_activity(
    audio_encoder_output: Any,
) -> tuple[torch.Tensor | None, str]:
    """Derive a smoothed activity curve from InfiniteTalk Wav2Vec features."""
    if not isinstance(audio_encoder_output, dict):
        return None, "encoder output is missing or is not a dictionary"

    layers = audio_encoder_output.get("encoded_audio_all_layers")
    if not isinstance(layers, (list, tuple)) or len(layers) < 2:
        return None, "encoded_audio_all_layers must contain at least two layers"

    normalized_layers: list[torch.Tensor] = []
    expected_shape: tuple[int, ...] | None = None
    for layer in layers:
        if not isinstance(layer, torch.Tensor):
            return None, "encoded audio layers must be tensors"
        if layer.ndim == 2:
            layer = layer.unsqueeze(0)
        if layer.ndim != 3 or layer.shape[1] < 2 or layer.shape[2] < 1:
            return None, (
                "encoded audio layers must have shape [batch, time, features]"
            )
        current_shape = tuple(layer.shape)
        if expected_shape is None:
            expected_shape = current_shape
        elif current_shape != expected_shape:
            return None, "encoded audio layers do not share one shape"
        normalized_layers.append(layer)

    # InfiniteTalk excludes the first hidden layer. Analyze the final third of
    # the same remaining stack so a connected encoder result can be reused.
    remaining_layers = normalized_layers[1:]
    selected_layers = remaining_layers[(2 * len(remaining_layers)) // 3 :]

    try:
        stacked = torch.stack(selected_layers, dim=0).float()
        cosine = F.cosine_similarity(
            stacked[:, :, 1:, :], stacked[:, :, :-1, :], dim=-1, eps=1e-8
        )
        changes = (1.0 - cosine).clamp_min(0.0).mean(dim=(0, 1))
        activity = torch.cat((changes[:1], changes), dim=0).detach().cpu()

        # Five native 50 Hz samples equal a 100 ms smoothing span.
        padded = F.pad(activity.view(1, 1, -1), (2, 2), mode="replicate")
        smoothed = F.avg_pool1d(padded, kernel_size=5, stride=1).view(-1)
    except (RuntimeError, TypeError, ValueError) as error:
        return None, f"failed to derive encoded activity: {error}"

    if smoothed.numel() < 2 or not torch.isfinite(smoothed).all().item():
        return None, "encoded activity is empty or contains non-finite values"
    return smoothed, ""


def _gap_resume(
    activity: torch.Tensor, start: int, stop: int, quiet: float, high: float, hold: int,
) -> tuple[int, int] | None:
    """Return the end of the quiet interval and the first sustained onset after it."""
    gap_end = onset = None
    has_peak = False
    # A long pause may continue beyond the cut search window. Bound temporary
    # storage and stop as soon as the resumed activity meets the hold.
    for offset in range(start, stop, 500):
        levels = activity[offset:min(offset + 500, stop)].tolist()
        for index, level in enumerate(levels, offset):
            if level <= quiet:
                onset, has_peak = None, False
                continue
            if onset is None:
                onset = index
            if gap_end is None:
                gap_end = index
            has_peak = has_peak or level >= high
            if has_peak and index - onset + 1 >= hold:
                return gap_end, onset
    return None


def align_activity_gap(
    activity: torch.Tensor,
    ideal_frame: int,
    fps: float,
    transition_edge: str,
    search_window_seconds: float,
    min_silence_duration: float,
    resume_hold_duration: float,
    *,
    minimum_frame: int | None = None,
    maximum_frame: int | None = None,
) -> tuple[int | None, str]:
    """Find a nearby encoded-activity gap and return its requested edge."""
    ideal_sample = ideal_frame / fps * ENCODED_ACTIVITY_FPS
    search_samples = search_window_seconds * ENCODED_ACTIVITY_FPS
    window_start = max(0, math.floor(ideal_sample - search_samples))
    window_end = min(activity.numel(), math.ceil(ideal_sample + search_samples) + 1)
    # Capacity bounds constrain the selected cut, not the evidence used to
    # recognize its gap/onset. A valid resume can follow a gap that starts
    # before minimum_frame, or be confirmed after maximum_frame.

    local_activity = activity[window_start:window_end]
    if local_activity.numel() < 2:
        return None, "activity search window is empty"

    silence_threshold = torch.quantile(local_activity, 0.30).item()
    resume_threshold = torch.quantile(local_activity, 0.60).item()
    if silence_threshold == resume_threshold:
        # A steady vocal with a short pause can put both quantiles on the loud
        # plateau. Separate the quieter samples so the return can be detected.
        silence_threshold = (silence_threshold + local_activity.min().item()) / 2
    low_mask = local_activity <= silence_threshold
    silence_samples = max(1, math.ceil(min_silence_duration * ENCODED_ACTIVITY_FPS))
    hold_samples = max(1, math.ceil(resume_hold_duration * ENCODED_ACTIVITY_FPS))

    candidates: list[tuple[int, int, int, float, int]] = []
    index = 0
    while index < low_mask.numel():
        if not bool(low_mask[index].item()):
            index += 1
            continue

        run_start = index
        while index < low_mask.numel() and bool(low_mask[index].item()):
            index += 1
        run_end = index
        if run_end - run_start < silence_samples:
            continue

        global_start = window_start + run_start
        if (transition_edge == "silence_start" and run_start == 0 and window_start > 0
                and activity[window_start - 1].item() <= silence_threshold):
            continue  # The pause was already in progress before this window.
        stop = activity.numel() if transition_edge == "silence_start" else window_end
        resume = _gap_resume(activity, window_start + run_end, stop, silence_threshold, resume_threshold, hold_samples)
        if resume is None:
            continue
        global_end, global_resume = resume
        selected_sample = (
            global_start if transition_edge == "silence_start" else global_resume
        )
        frame_position = selected_sample * fps / ENCODED_ACTIVITY_FPS
        selected_frame = math.ceil(frame_position) if transition_edge == "activity_resume" else round(frame_position)
        if minimum_frame is not None and selected_frame < minimum_frame:
            continue
        if maximum_frame is not None and selected_frame > maximum_frame:
            continue
        if ideal_sample < global_start:
            interval_distance = global_start - ideal_sample
        elif ideal_sample >= global_end:
            interval_distance = ideal_sample - (global_end - 1)
        else:
            interval_distance = 0.0
        candidates.append((global_start, global_end, global_resume, interval_distance, selected_frame))

    if not candidates:
        return (
            None,
            "no activity gap met both the silence and sustained-resume requirements",
        )

    def candidate_key(candidate: tuple[int, int, int, float, int]) -> tuple[float, float]:
        selected_sample = (
            candidate[0] if transition_edge == "silence_start" else candidate[2]
        )
        return candidate[3], abs(selected_sample - ideal_sample)

    selected = min(candidates, key=candidate_key)
    details = (
        f"gap {selected[0] / ENCODED_ACTIVITY_FPS:.3f}s-"
        f"{selected[1] / ENCODED_ACTIVITY_FPS:.3f}s, resume "
        f"{selected[2] / ENCODED_ACTIVITY_FPS:.3f}s, thresholds "
        f"{silence_threshold:.6f}/{resume_threshold:.6f}"
    )
    return selected[4], details
