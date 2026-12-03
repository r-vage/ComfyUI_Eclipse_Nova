"""Source-clip image assignment and video-led timing for native H3 generation."""
import math
from bisect import bisect_left
from fractions import Fraction
from itertools import pairwise

from .minimax_h3_clips import FPS
from .minimax_h3_segment_plan import audio_shape


def source_spans(video, duration, *, timing=None):
    """Use loader provenance or, when supplied, the clip spans of a native video playlist."""
    rows = getattr(video, "eclipse_source_clips", None)
    if not rows:
        if getattr(timing, "spans", ()):
            times = (*timing.timestamps, duration)
            return tuple((identity, times[first], times[first + count]) for identity, first, count in timing.spans)
        return (("video", Fraction(), duration),)
    spans = tuple((str(row["id"]), Fraction(row["start"]), Fraction(row["end"])) for row in rows)
    previous = Fraction()
    for _, start, end in spans:
        if start != previous or end <= start:
            raise ValueError("Source clip timing must be contiguous and positive.")
        previous = end
    # Encoders may round the tail to the output frame grid.
    if abs(previous - duration) > Fraction(1, 2):
        raise ValueError("Source clip timing does not match the loaded video.")
    return spans


def fit_soundtrack(audio, total_frames, fps=FPS):
    if audio is None:
        return None
    waveform, rate = audio_shape(audio)
    if (waveform.ndim != 3 or waveform.shape[0] != 1 or waveform.shape[1] not in (1, 2)
            or waveform.shape[-1] == 0):
        raise ValueError("Selected audio excerpt must contain nonempty mono or stereo audio.")
    count = round(Fraction(total_frames, fps) * rate)
    repeats = math.ceil(count / waveform.shape[-1])
    fitted = waveform.repeat(1, 1, repeats) if repeats > 1 else waveform
    return {**audio, "waveform": fitted[..., :count]}


def add_source_boundaries(scene_plan, video):
    """Insert playlist cuts after scene-cut limiting and before LLM sampling."""
    from .scene_analysis import ScenePlan

    if not isinstance(scene_plan, ScenePlan):
        raise TypeError("Expected a Scene Detector plan.")
    timing = scene_plan.source.timing
    times = (*timing.timestamps, timing.duration)
    spans = source_spans(video, timing.duration)
    cuts = {scene["start_frame"] for scene in scene_plan.scenes}
    cuts.update(bisect_left(times, start) for _, start, _ in spans)
    boundaries = sorted(cuts | {len(timing)})
    scenes = tuple({"scene_id": i, "start_frame": start, "end_frame_exclusive": end,
                    "start_seconds": float(times[start]), "end_seconds": float(times[end]),
                    "start_time": str(times[start]), "end_time": str(times[end])}
                   for i, (start, end) in enumerate(pairwise(boundaries)))
    return ScenePlan(scene_plan.source, {**scene_plan.metadata, "source_clip_boundaries": True}, scenes)
