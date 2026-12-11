# Native H3 text, reference and first-last-image clips with an optional soundtrack.
from dataclasses import dataclass, field, replace
from fractions import Fraction
from itertools import pairwise

import torch

from .image_helpers import flatten_images
from .minimax_h3_continuation import guide_continuation
from .minimax_h3_prompt_blend import transition_clip
from .minimax_h3_segment_plan import (
    aligned_h3_length,
    audio_shape,
    fit_h3_vae_audio,
)
from .video_scene_transitions import previous_influence
from .video_source_guidance import part_audio

CLIP_PLAN_TYPE = "ECLIPSE_H3_CLIP_PLAN"
REFERENCE_MODES = ("first_and_last", "first_only", "last_only", "adjacent_pairs",
                   "reference_images", "text_only", "first_per_scene", "first_middle_first")
FPS = 24


@dataclass(frozen=True)
class H3Clip:
    start: int
    keep: int
    render: int
    part: int
    prompt: str
    source_index: int | None = None
    image_index: int | None = None
    # Hidden prompt-settling frames; absent in older saved runs.
    crop_start: int = 0
    motion_frames: int = 0


@dataclass(frozen=True)
class H3ClipPlan:
    clips: tuple[H3Clip, ...]
    total_frames: int
    audio_source: str
    audio: dict | None = field(repr=False)
    report: str
    # Original directions, supplied cuts and render capacity are needed if a
    # later Loop Start selects FMF. Clear these hints once resolved; checkpoints store
    # authoritative per-clip prompts, including later manual edits.
    part_prompts: tuple[str, ...] | None = field(default=None, repr=False, compare=False)
    explicit_cuts: tuple[int, ...] | None = field(default=None, repr=False, compare=False)
    max_clip_frames: int | None = field(default=None, repr=False, compare=False)
    # V2 resolves image assignment independently of scene/technical split indices.
    soundtrack_only: bool = False
    source_metadata: dict | None = None
    conditioning_audio: dict | None = field(default=None, repr=False, compare=False)


def _plan_report(clips, total, source):
    parts = len({clip.part for clip in clips})
    return (f"{len(clips)} clips; {parts} parts; {total} frames at 24 FPS "
            f"({total / FPS:.3f}s). Audio: {source}. "
            "Render padding is removed after sampling; cut positions stay on the shared clock.")


def prepare_reference_plan(plan, mode):
    # FMF assigns images by scene, never by a technical render-capacity split.
    if plan.soundtrack_only:
        return plan
    if mode not in REFERENCE_MODES:
        raise ValueError("Unknown reference image mode.")
    if mode != "first_middle_first":
        return plan
    scenes = [clip for index, clip in enumerate(plan.clips)
              if not index or clip.part != plan.clips[index - 1].part]
    cuts = list(plan.explicit_cuts) if plan.explicit_cuts is not None else [scene.start for scene in scenes[1:]]
    if len(cuts) >= 2:
        if plan.part_prompts:
            clips = tuple(replace(clip, prompt=plan.part_prompts[min(clip.part, len(plan.part_prompts) - 1)])
                          for clip in plan.clips)
            return replace(plan, clips=clips, part_prompts=None, explicit_cuts=None, max_clip_frames=None)
        return plan
    total = plan.total_frames
    if not cuts:
        if total < 3:
            raise ValueError("FMF needs at least three retained frames for image 1 → image 2 → image 1.")
        cuts = [total // 3, 2 * total // 3]
        detail = "No scene cuts: divided the duration into three equal sections."
    else:
        first_cut = cuts[0]
        if total - first_cut < 2:
            raise ValueError("FMF needs room after the first cut for the middle image and return. Move that cut earlier.")
        cuts = [first_cut, first_cut + (total - first_cut) // 2]
        detail = "Kept the first cut and divided the remaining duration between the middle image and return."
    # Keep the selected render limit. Older externally constructed plans have
    # no planning hints; their largest render is a conservative fallback.
    capacity = plan.max_clip_frames or max(clip.render for clip in plan.clips)
    clips = []
    for part, (start, end) in enumerate(pairwise([0, *cuts, total])):
        original = max((scene for scene in scenes if scene.start <= start), key=lambda scene: scene.start)
        prompt = plan.part_prompts[min(part, len(plan.part_prompts) - 1)] if plan.part_prompts else original.prompt
        for position in range(start, end, capacity):
            keep = min(capacity, end - position)
            clips.append(H3Clip(position, keep, aligned_h3_length(keep), part, prompt))
    report = _plan_report(clips, total, plan.audio_source) + " FMF: " + detail
    if plan.part_prompts and len(plan.part_prompts) > 3:
        report += f" {len(plan.part_prompts) - 3} extra scene prompts are unused."
    return replace(plan, clips=tuple(clips), report=report, part_prompts=None, explicit_cuts=None, max_clip_frames=None)


def clip_at(plan, index):
    if not isinstance(plan, H3ClipPlan):
        raise TypeError("Expected a MiniMax H3 Clip Plan.")
    if index < 0 or index >= len(plan.clips):
        raise ValueError("Clip index is outside the plan.")
    item = plan.clips[index]
    if (type(item.crop_start) is not int or item.crop_start < 0
            or item.crop_start + item.keep > item.render):
        raise ValueError("The planned warmup and retained frames must fit the render window.")
    if item.crop_start and not plan.soundtrack_only:
        raise ValueError("Clip warmup requires a native H3 plan with a separate final soundtrack.")
    if (type(item.motion_frames) is not int or item.motion_frames not in (0, 1, 5, 22)
            or (item.motion_frames and (item.motion_frames != item.crop_start or item.start < item.motion_frames))):
        raise ValueError("The planned motion guide must fit the preceding frames and hidden warmup.")
    return item


def reference_pair(images, mode, part):
    if mode not in REFERENCE_MODES:
        raise ValueError("Unknown reference image mode.")
    if mode in ("reference_images", "text_only"):
        return None, None
    frames = flatten_images(images)
    if mode == "first_middle_first":
        if len(frames) != 2:
            raise ValueError("FMF requires exactly two reference images, used in the order 1 → 2 → 1.")
        return frames[1 if part == 1 else 0], None
    if not frames:
        return None, None
    if mode == "first_only":
        return frames[0], None
    if mode == "last_only":
        return None, frames[-1]
    if mode == "first_per_scene":
        return frames[min(part, len(frames) - 1)], None
    if mode == "adjacent_pairs":
        index = min(part, len(frames) - 1)
        return frames[index], frames[index + 1] if index + 1 < len(frames) else None
    return frames[0], frames[-1] if len(frames) > 1 else None


def clip_conditioning(plan, index, clip, vae, width, height, seed,
                      reference_mode="first_and_last", images=None, audio_vae=None, previous=None):
    # Keep the installed native H3 tokenization, joint latent and guide encoding.
    from comfy_extras.nodes_minimax_h3 import (
        MiniMaxH3AddGuide,
        MiniMaxH3ImageToVideo,
        MiniMaxH3ReferenceToVideo,
    )

    item = clip_at(plan, index)
    if not plan.soundtrack_only and reference_mode == "first_middle_first" and len({item.part for item in plan.clips}) < 3:
        raise ValueError("FMF needs three planned scenes. Select first_middle_first in Video Loop Start before conditioning.")
    if plan.soundtrack_only:
        frames = flatten_images(images)
        if item.image_index is not None and not 0 <= item.image_index < len(frames):
            raise ValueError("The planned reference image is missing from the saved inputs.")
        first = frames[item.image_index] if item.image_index is not None else None
        last = None
    else:
        first, last = reference_pair(images, reference_mode, item.part)
    metadata = plan.source_metadata or {}
    if index:
        clip = transition_clip(clip, plan.clips[index - 1].prompt, item.prompt, previous_influence(metadata, item.start))
    guidance = metadata.get("guidance")
    continuation = guidance and index > 0 and plan.clips[index - 1].part == item.part
    endpoint = guidance == "First and last" and (index + 1 == len(plan.clips) or plan.clips[index + 1].part != item.part)
    ends = metadata.get("scene_end_images") if plan.soundtrack_only else None
    if endpoint:
        last = first
        if ends is not None:
            if not 0 <= item.part < len(ends) or type(ends[item.part]) is not int or not 0 <= ends[item.part] < len(frames):
                raise ValueError("The planned end image is missing from the saved inputs.")
            last = frames[ends[item.part]]
    active_reference = first if guidance == "Active reference" else None
    if continuation or (item.motion_frames and guidance != "First and last") or active_reference is not None:
        first = None
    if item.keep == 1 and first is not None and ends is None:
        last = None
    references = flatten_images(images) if reference_mode == "reference_images" and not plan.soundtrack_only else []
    if active_reference is not None:
        references = [active_reference]
    if references:
        if len(references) > 9:
            raise ValueError("H3 reference_images supports at most 9 images; select fewer timeline slots.")
        prompt = item.prompt
        if "<Picture " not in prompt:
            tags = ", ".join(f"<Picture {i + 1}>" for i in range(len(references)))
            prompt = f"Use {tags} as visual references. {prompt}".strip()
        positive, latent = MiniMaxH3ReferenceToVideo.execute(
            clip, prompt, width, height, item.render, vae=vae,
            ref_images={f"image_{i + 1}": image for i, image in enumerate(references)},
        ).result
    else:
        positive, latent = MiniMaxH3ImageToVideo.execute(
            clip, vae, item.prompt, width, height, item.render,
            first_frame=first, last_frame=last,
        ).result
    # A one-frame shot keeps its opening and steers toward the end image in the next, discarded frame.
    first_index = item.motion_frames if first is not None else 0
    last_index = max(first_index + int(first is not None), item.crop_start + item.keep - 1)
    if first_index or (last is not None and last_index != item.render - 1):
        # Keep both supplied endpoints on the visible shot when a motion lead-in is present.
        indices = {0: first_index, item.render - 1: last_index}
        positive = [[embedding, {**metadata, "minimax_keyframes": [
            {**guide, "resolved_frame_index": indices.get(guide["resolved_frame_index"], guide["resolved_frame_index"])}
            for guide in metadata.get("minimax_keyframes", [])
        ]}] for embedding, metadata in positive]
    if item.motion_frames or (item.crop_start and continuation and guidance != "Active reference"):
        if previous is None or previous.get_frame_count() != item.start:
            raise ValueError("Native H3 continuation needs the preceding rendered part.")
        carry_sound = plan.audio is None and plan.conditioning_audio is None
        positive = guide_continuation(positive, latent, previous, item.crop_start, vae,
                                      audio_vae if carry_sound else None)
    if plan.conditioning_audio is not None:
        from comfy_extras.nodes_lt import LTXVConcatAVLatent, LTXVSeparateAVLatent

        if audio_vae is None:
            raise ValueError("Connect the H3 audio VAE to use the conditioning track.")
        preroll = item.crop_start if continuation or item.motion_frames else 0
        excerpt = part_audio(plan.conditioning_audio, {"start": item.start, "crop_start": item.crop_start,
                             "render": item.render, "keep": item.keep, "source_preroll": preroll}, FPS)
        fitted = fit_h3_vae_audio(excerpt, item.render, audio_vae)
        positive, = MiniMaxH3AddGuide.execute(positive, latent, 0, audio_vae=audio_vae, audio=fitted).result
        # Reuse the same source latent for the audio guide and the sampler's fixed audio stream.
        encoded = positive[0][1]["minimax_keyframes"][-1]["audio_latent"]
        video, _ = LTXVSeparateAVLatent.execute(latent).result
        latent, = LTXVConcatAVLatent.execute(video, {"samples": encoded, "noise_mask": torch.zeros_like(encoded)}).result
    elif plan.audio is not None and not plan.soundtrack_only:
        if audio_vae is None:
            raise ValueError("An audio VAE is required to guide H3 with the selected soundtrack.")
        waveform, rate = audio_shape(plan.audio)
        start = round(Fraction(item.start, FPS) * rate)
        end = round(Fraction(item.start + item.keep, FPS) * rate)
        guide = waveform[..., start:end]
        padded = torch.zeros((*waveform.shape[:-1], round(Fraction(item.render, FPS) * rate)),
                             dtype=waveform.dtype, device=waveform.device)
        padded[..., :guide.shape[-1]] = guide
        positive = MiniMaxH3AddGuide.execute(
            positive, latent, 0, audio_vae=audio_vae,
            audio={"waveform": padded, "sample_rate": rate},
        ).result[0]
    return positive, latent, item.keep, (seed + index) % (2**64)
