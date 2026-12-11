"""Shared scene clock and reviewed inputs for the video render pipelines."""
import math
from bisect import bisect_left, bisect_right
from dataclasses import dataclass, replace
from fractions import Fraction
from itertools import accumulate, groupby, pairwise

import torch.nn.functional as F

from .audio_timeline import align_activity_gap, waveform_audio_activity
from .h3_guidance_template import load_template
from .image_helpers import flatten_images
from .minimax_h3_clips import H3Clip, H3ClipPlan
from .minimax_h3_native_plan import fit_soundtrack, source_spans
from .minimax_h3_prompts import (
    add_picture_appearance,
    apply_native_sound,
    generation_prompt,
    native_sound_direction,
    reference_motion_prompt,
    timed_shot_prompt,
)
from .minimax_h3_segment_plan import (
    H3_FPS,
    PLAN_KIND,
    PLAN_VERSION,
    aligned_h3_length,
    audio_shape,
    build_segment_tasks,
    history_length,
    is_h3_frame_count,
    validate_segment_plan,
)
from .scene_motion_text import AnalyzedMotionDirection
from .video_reference_range import DURATIONS, reference_lengths
from .video_scene_transitions import (
    motion_regions,
    resolve_transitions,
    transition_report,
)
from .video_source_guidance import (
    AUTO_CUTS,
    EQUAL_CLIP_CUTS,
    EQUAL_OVERALL_CUTS,
    GUIDE_AUDIO,
    GUIDED_FPS,
    GUIDED_KIND,
    GUIDED_MODELS,
    H3_REFERENCES,
    H3_VIDEO,
    MODEL_AUDIO,
    MOTION_OUTLINES,
    RATE_CUTS,
    SCAIL,
    balanced_part_count,
    guide_settings,
    guided_capacity,
    guided_parts,
    is_guided,
)
from .video_timing import check_media_interrupt
from .wan_timeline import WAN_KIND, build_extension_tasks, wan_motion_frames, wan_parts

TIMELINE_TYPE = "ECLIPSE_VIDEO_TIMELINE"
MODELS = ("Native H3", "H3 lip-sync", "WAN InfiniteTalk")
NATIVE_SOURCE_AUDIO = "Native H3 with source audio"
NATIVE_MODES = (MODELS[0], NATIVE_SOURCE_AUDIO)
TIMELINE_MODELS = (*NATIVE_MODES, *MODELS[1:], *GUIDED_MODELS)
MODEL_BRANCH = {**dict.fromkeys(NATIVE_MODES, "native"), MODELS[1]: "segmented", MODELS[2]: "wan",
                **dict.fromkeys(GUIDED_MODELS, "guided")}
FRAME_PLAN_MODELS = {PLAN_KIND: MODELS[1], WAN_KIND: MODELS[2]}
GUIDES = ("First frame", "First and last", "Active reference")
PER_SOURCE = "Per source clip"
IN_ORDER = "In order at scene cuts"
CYCLE = "Cycle at scene cuts"
EQUAL_TIME = "Equal time at scene cuts"
IMAGE_ASSIGNMENTS = (PER_SOURCE, IN_ORDER, CYCLE, EQUAL_TIME)
SHOT_MODES = ("Separate at cuts", "Group timed shots")
WRITER_MODES = ("Model default", "Add target appearance")
AUTO_SHOT_TIMINGS = ("Even spacing", "Activity resumes", "Silence starts")
DEFAULT_GAP_SEARCH_SECONDS = 1.5
MIN_GROUP_SECONDS = 0.05  # Smallest hundredth of a second that can contain one 24 FPS frame.
MAX_GROUP_SECONDS = 15.0


@dataclass(frozen=True)
class Scene:
    source: int
    image: int | None
    start: int
    end: int
    prompt: str
    direction: str


@dataclass(frozen=True)
class ShotGroup:
    shots: tuple[Scene, ...]
    render_start: int


@dataclass(frozen=True)
class VideoTimeline:
    plan: H3ClipPlan | dict
    scenes: tuple[Scene, ...]
    images: list
    soundtrack: dict | None
    guide: dict | None
    report: str
    global_prompt: str
    shot_groups: tuple[ShotGroup, ...] = ()
    source_video: object = None
    writer_mode: str = WRITER_MODES[0]

    @property
    def description_scenes(self):
        if self.shot_groups:
            return tuple(shot for group in self.shot_groups for shot in group.shots)
        return self.scenes

    @property
    def uses_appearance_writer(self):
        return is_guided(self.plan) or self.writer_mode == WRITER_MODES[1]

    @property
    def target_image_slots(self):
        # Lip-sync and InfiniteTalk store one render image per scene. Native and
        # guided plans store the input pictures in their original order.
        per_scene = isinstance(self.plan, dict) and self.plan.get("kind") in FRAME_PLAN_MODELS
        slots = {}
        for i, scene in enumerate(self.scenes):
            if scene.image is not None:
                slots.setdefault(scene.image, i if per_scene else scene.image)
        return slots

    @property
    def target_image_indices(self):
        return tuple(self.target_image_slots)

    def generation_prompts(self, descriptions=None, *, sound_description="", writer_results=None):
        shots = self.description_scenes
        appearances = {}
        if writer_results is not None:
            if self.uses_appearance_writer:
                targets = self.target_image_indices
                if len(writer_results) != len(targets) or any(not isinstance(text, str) or not text.strip() for text in writer_results):
                    raise ValueError(f"Supply one nonempty appearance description per assigned target picture ({len(targets)} expected). "
                                     "In Smart LM choose Frames, Together off and a vision-capable model.")
                appearances = {index: " ".join(text.split()) for index, text in zip(targets, writer_results, strict=True)}
            elif descriptions is None:
                descriptions = writer_results
        directions = [s.direction for s in shots] if descriptions is None else descriptions
        if len(directions) != len(shots):
            raise ValueError("Supply one description per planned shot in display order "
                             f"({len(shots)} expected, {len(directions)} received). "
                             "For a SmartLLM writer after the planner, set Story clips to 1.")
        if any(not isinstance(text, str) for text in directions):
            raise ValueError("Each planned shot description must be text.")
        family = model_path(self.plan)
        supplied_audio = family == MODELS[1]
        global_prompt = self.global_prompt
        audio = {}
        h3_visual = family in (*NATIVE_MODES, H3_VIDEO)
        if h3_visual:
            global_prompt, audio = native_sound_direction(global_prompt, sound_description)
        user_direction = bool(global_prompt.strip())
        footage = family == H3_VIDEO and self.plan["settings"]["guide"] in H3_REFERENCES
        audio_reference = family == H3_VIDEO and self.plan["settings"].get("audio_mode") == GUIDE_AUDIO
        # A text-only writer has no local scene evidence when only global direction was supplied.
        directions = ["" if user_direction and s.image is None and not s.direction.strip() else text
                      for s, text in zip(shots, directions, strict=True)]
        # Guided renders bind appearance to their reference definitions below. Other
        # families share it after the global direction, ahead of the timed actions.
        shot_appearances = {} if is_guided(self.plan) else appearances
        if self.shot_groups:
            metadata = self.plan.source_metadata if isinstance(self.plan, H3ClipPlan) else self.plan.get("source_metadata", {})
            continuous = {row["frame"] for row in metadata.get("scene_transitions", ()) if row["continue"]}
            prompts = []
            offset = 0
            for group in self.shot_groups:
                texts = directions[offset:offset + len(group.shots)]
                if supplied_audio and descriptions is not None:
                    texts = [shot.direction if text == shot.direction else
                             AnalyzedMotionDirection(text, getattr(shot.direction, "camera", ()))
                             for shot, text in zip(group.shots, texts, strict=True)]
                prompts.append(timed_shot_prompt(
                    texts, [s.start - group.render_start for s in group.shots], global_prompt,
                    supplied_audio=supplied_audio, continuations=[s.start in continuous for s in group.shots],
                    appearance=shot_appearances.get(group.shots[0].image, "")))
                offset += len(group.shots)
        else:
            prompts = [generation_prompt(text, global_prompt, supplied_audio=supplied_audio, native=h3_visual,
                                         appearance=shot_appearances.get(shot.image, ""))
                       for shot, text in zip(shots, directions, strict=True)]
        if family == H3_VIDEO:
            settings = self.plan["settings"]
            outlines = settings["guide"] == MOTION_OUTLINES and not settings.get("prepared_guide")
            prompts = [reference_motion_prompt(prompt, pictured=scene.image is not None, outlines=outlines,
                                               video_reference=footage, audio_reference=audio_reference,
                                               template=settings.get("prompt_template"))
                       for prompt, scene in zip(prompts, self.scenes, strict=True)]
        if appearances and is_guided(self.plan):
            prompts = [add_picture_appearance(prompt, appearances[scene.image]) if scene.image in appearances else prompt
                       for prompt, scene in zip(prompts, self.scenes, strict=True)]
        return [apply_native_sound(prompt, audio) for prompt in prompts] if audio else prompts

    def reviewed(self, prompts):
        if len(prompts) != len(self.scenes) or any(not isinstance(p, str) for p in prompts):
            raise ValueError("Review exactly one prompt per displayed scene or shot group, in order.")
        prompts = list(prompts)
        if isinstance(self.plan, H3ClipPlan):
            plan = replace(self.plan, clips=tuple(replace(c, prompt=prompts[c.part]) for c in self.plan.clips),
                           source_metadata={**self.plan.source_metadata, "reviewed_prompts": prompts})
        elif is_guided(self.plan):
            plan = {**self.plan, "clips": [{**c, "prompt": prompts[c["part"]]} for c in self.plan["clips"]],
                    "reviewed_prompts": prompts}
        else:
            plan = {**self.plan, "reviewed_prompts": prompts}
        return replace(self, plan=plan, scenes=tuple(replace(s, prompt=p) for s, p in zip(self.scenes, prompts)))


def model_path(plan):
    if isinstance(plan, str) and plan in TIMELINE_MODELS:
        return plan
    if isinstance(plan, H3ClipPlan):
        return NATIVE_SOURCE_AUDIO if (plan.source_metadata or {}).get("native_source_audio") else MODELS[0]
    if is_guided(plan) and plan.get("family") in GUIDED_MODELS:
        return plan["family"]
    if isinstance(plan, dict) and plan.get("kind") in FRAME_PLAN_MODELS:
        return FRAME_PLAN_MODELS[plan["kind"]]
    raise ValueError("Connect a resolved video timeline plan.")


def _reference_prefix(spans, mode, seconds, cuts, prompts):
    """Keep the active cuts and their original directions when joining clip prefixes."""
    available = tuple(end - start for _, start, end in spans)
    lengths = tuple(reference_lengths(available, mode, seconds))
    if lengths == available and (not cuts or cuts[-1] < spans[-1][2]):
        return spans, cuts, prompts
    starts = [start for _, start, _ in spans]
    # Scene analysis exports seconds to nine decimals. A serialized cut on a
    # fractional playlist join or cutoff still denotes that exact boundary.
    endpoints = [*starts, *(start + length for start, length in zip(starts, lengths))]
    exact = {Fraction(f"{float(t):.9f}"): t for t in endpoints}
    cuts = [exact.get(t, t) for t in cuts]
    scene_starts = sorted(set(starts).union(cuts))
    if cuts and len(prompts) == len(cuts) + 1:
        prompt_starts = [Fraction(), *cuts]
    elif len(prompts) == len(spans):
        prompt_starts = starts
    else:
        prompt_starts = scene_starts
    if len(prompts) > len(scene_starts):
        if cuts or len(spans) > 1:
            raise ValueError("Supply one prompt per source clip or planned scene, with cut times for additional scenes.")
        # Untimed manual lines split the selected single clip evenly in _clock.
        return ((spans[0][0], Fraction(), lengths[0]),), cuts, prompts

    joined, kept_cuts, directions = [], [], []
    offset = Fraction()
    for (identity, start, _), length in zip(spans, lengths):
        joined.append((identity, offset, offset + length))
        for moment in scene_starts[bisect_left(scene_starts, start):bisect_left(scene_starts, start + length)]:
            if moment != start:
                kept_cuts.append(offset + moment - start)
            index = bisect_right(prompt_starts, moment) - 1
            directions.append(prompts[index] if index < len(prompts) else "")
        offset += length
    return joined, kept_cuts, directions


def _still_prompt_counts(prompts, image_count):
    """Count consecutive story prompts from each still, including plain manual lists."""
    sources = (getattr(text, "story_image_source", None) for text in prompts)
    groups = [(source, sum(1 for _ in clips)) for source, clips in groupby(sources)]
    if any(source is not None for source, _ in groups):
        # The writer identifies each still by its zero-based input index and batch size.
        if [source for source, _ in groups] != [(i, image_count) for i in range(image_count)]:
            raise ValueError("The story prompt groups do not match the planner images. Connect the same pictures "
                             "in the writer's order, or enter cut times to assign the prompts manually.")
        return tuple(size for _, size in groups)
    count, remainder = divmod(len(prompts), image_count)
    if remainder:
        raise ValueError(f"Cannot split {len(prompts)} scene prompts evenly across {image_count} images "
                         "with Per source clip. Enter cut times or select Equal time at scene cuts.")
    return (count,) * image_count


def _clock(mode, seconds, video, timing_audio, image_count, prompts, cut_times, global_prompt, fps, image_assignment,
           *, include_motion_clock=False, equal_cuts=None):
    source = None
    original_spans = ()
    still_counts = ()
    cuts = [Fraction(item.strip()) for item in cut_times.split(",")] if cut_times.strip() else []
    if cuts and (cuts != sorted(set(cuts)) or cuts[0] <= 0):
        raise ValueError("Cut times must be strictly increasing and inside the selected timeline.")
    if video is not None:
        from .video_stream import video_frame_source

        source = video_frame_source(video)
        spans = source_spans(video, source.timing.duration, timing=source.timing if include_motion_clock else None)
        original_spans = spans
        if mode in DURATIONS[2:]:
            # Fixed-FPS playlist joins have already moved to the next encoded
            # frame. Apply only the final endpoint when the loader kept these
            # prefixes, or rounding at each join would trim the same clips twice.
            encoded_from = getattr(video, "eclipse_reference_lengths", ())
            if seconds != -1 and encoded_from and tuple(reference_lengths(encoded_from, mode, seconds)) == encoded_from:
                mode, seconds = DURATIONS[3], sum(encoded_from)
            # Per-part prompts belong to the balanced output clock, after the source prefixes are joined.
            source_prompts = not equal_cuts or len(prompts) == len(spans)
            spans, cuts, kept_prompts = _reference_prefix(spans, mode, seconds, cuts, prompts if source_prompts else ())
            if source_prompts:
                prompts = kept_prompts
            mode = DURATIONS[0]
    else:
        count = max(1, image_count)
        if image_count > 1 and image_assignment == PER_SOURCE and not cuts and len(prompts) > image_count:
            still_counts = _still_prompt_counts(prompts, image_count)
        elif count == 1 and mode == DURATIONS[2] and not cuts:
            count = max(count, len(prompts))
        boundaries = accumulate(still_counts or (1,) * count, initial=0)
        spans = tuple((f"clip-{i + 1}", Fraction(a), Fraction(b)) for i, (a, b) in enumerate(pairwise(boundaries)))
    if mode == DURATIONS[0]:
        if source is None:
            raise ValueError("Source clip lengths requires a reference video.")
        total = spans[-1][2]
    elif mode == DURATIONS[1]:
        if timing_audio is None:
            raise ValueError("Audio track length requires timing audio. Choose an available source in Duration track or select a different duration source.")
        wave, rate = audio_shape(timing_audio)
        total = Fraction(wave.shape[-1], rate)
    elif mode in DURATIONS[2:]:
        if seconds == -1:
            raise ValueError("Connect a reference video to use −1 for its available duration.")
        clips = len(prompts) if still_counts else len(spans)
        total = Fraction(str(seconds)) * (clips if mode == DURATIONS[2] else 1)
    else:
        raise ValueError("Choose a duration source.")
    if not 0 < total <= 86400:
        raise ValueError("Choose a duration between zero and 24 hours, with at least one frame.")
    end_frame = math.ceil(total * fps)
    if source is None and image_assignment != PER_SOURCE and (cut_times.strip() or len(prompts) > len(spans)):
        # With no real source boundaries, the supplied shots define the scene clock.
        spans = (("clip-1", Fraction(0), Fraction(1)),)
    source_duration = spans[-1][2]

    def project(moment):
        return round(moment * total * fps / source_duration)

    edges = {0, end_frame}
    owners = []
    for i, (identity, start, end) in enumerate(spans):
        a = project(start)
        b = end_frame if i + 1 == len(spans) else project(end)
        if a >= b:
            raise ValueError("Each source clip needs at least one retained frame.")
        source_start = original_spans[i][1] if original_spans else start
        owners.append({"id": identity, "start": a, "end": b, "source_start": str(source_start),
                       "source_end": str(source_start + end - start)})
        if include_motion_clock:
            owners[-1].update(joined_start=str(start), source_seconds_per_frame=str(source_duration / (total * fps)))
        edges.add(a)
    cut_frames = []
    prompt_frames = None
    if equal_cuts:
        cut_mode, (opening_limit, later_limit) = equal_cuts
        ranges = pairwise(sorted(edges)) if cut_mode == EQUAL_CLIP_CUTS else ((0, end_frame),)
        edges = {end_frame}
        for start, end in ranges:
            length = end - start
            count = balanced_part_count(length, opening_limit if start == 0 else later_limit, later_limit)
            edges.update(start + round(Fraction(i * length, count)) for i in range(count))
        if len(prompts) == len(owners):
            prompt_frames = [row["start"] for row in owners]
        elif len(prompts) == 1:
            prompt_frames = [0]
    elif cuts:
        limit = source_duration if source else total
        if cuts[-1] >= limit:
            raise ValueError("Cut times must be strictly increasing and inside the selected timeline.")
        if source:
            source_starts = [start for _, start, _ in spans]
            exact_joins = {Fraction(f"{float(t):.9f}"): t for t in source_starts}
            cuts = [exact_joins.get(t, t) for t in cuts]
            if len(prompts) == len(cuts) + 1:
                prompt_times = [Fraction(), *cuts]
            elif len(prompts) == len(spans):
                prompt_times = source_starts
            else:
                prompt_times = sorted(set(source_starts).union(cuts))

            # Keep prompt ownership on the source clock. Several source shots can
            # start on one output frame, or at the exclusive end of the render.
            prompt_frames = [project(t) for t in prompt_times]
            cut_frames = sorted({frame for frame in map(project, cuts) if 0 < frame < end_frame})
        else:
            cut_frames = [round(t * fps) for t in cuts]
            if len(set(cut_frames)) != len(cuts) or min(cut_frames) <= 0 or max(cut_frames) >= end_frame:
                raise ValueError("Each explicit scene needs at least one retained frame.")
        edges.update(cut_frames)
    elif still_counts:
        edges.update(project(beat) for beat in range(1, len(prompts)))
    elif len(prompts) > len(spans):
        if len(spans) != 1:
            raise ValueError("Supply cut times when there are more scene prompts than source clips.")
        edges.update(round(Fraction(i * end_frame, len(prompts))) for i in range(1, len(prompts)))
    if len(prompts) > (len(prompt_frames) if prompt_frames is not None else len(edges) - 1):
        raise ValueError("There are more scene prompts than planned scenes.")
    scenes = []
    starts = [row["start"] for row in owners]
    for i, (a, b) in enumerate(pairwise(sorted(edges))):
        owner = bisect_right(starts, a) - 1
        prompt_index = i
        if prompt_frames is not None:
            prompt_index = bisect_right(prompt_frames, a) - 1
        elif len(prompts) == len(cut_frames) + 1 and cut_frames:
            prompt_index = bisect_right(cut_frames, a)
        elif len(prompts) == len(owners):
            prompt_index = owner
        direction = prompts[prompt_index] if prompt_index < len(prompts) else ""
        text = "\n\n".join(p for p in (global_prompt, direction) if p.strip())
        scenes.append(Scene(owner, owner % image_count if image_count else None, a, b, text, direction))
    return tuple(scenes), owners, source is not None and (bool(cut_frames) or len(owners) > 1)


def _assign_images(scenes, count, assignment, total):
    if count < 2 or assignment == PER_SOURCE:
        return scenes
    if assignment == EQUAL_TIME:
        # Reserve one whole scene for each remaining image. Ties use the earlier cut.
        groups = min(len(scenes), count)
        starts = [s.start for s in scenes]
        switches = []
        earliest = 1
        for i in range(1, groups):
            latest = len(scenes) - (groups - i)
            target = Fraction(i * total, groups)
            right = bisect_left(starts, target, earliest, latest)
            cut = min(range(max(earliest, right - 1), right + 1), key=lambda j: abs(starts[j] - target))
            switches.append(cut)
            earliest = cut + 1
        indices = (bisect_right(switches, i) for i in range(len(scenes)))
    elif assignment == CYCLE:
        indices = (i % count for i in range(len(scenes)))
    else:
        indices = (min(i, count - 1) for i in range(len(scenes)))
    return tuple(replace(scene, image=image) for scene, image in zip(scenes, indices, strict=True))


def _align_automatic_shots(scenes, sources, audio, track, fps, mode, window, first_minimum):
    """Move automatic boundaries and their synthetic source spans together."""
    label = f"Automatic shot timing · {mode}"
    if len(scenes) == 1:
        return scenes, f"{label} · One shot spans the timeline."
    if audio is None or window == 0:
        reason = "no audio available" if audio is None else "search window is zero"
        return scenes, f"{label} · Even targets kept ({reason})."
    total = scenes[-1].end
    wave, rate = audio_shape(audio)
    sample_limit = math.ceil(Fraction(total * rate, fps))
    check_media_interrupt()
    activity = waveform_audio_activity({**audio, "waveform": wave[..., :sample_limit]})
    edge = "activity_resume" if mode == "Activity resumes" else "silence_start"
    positions = {0: 0, total: total}
    minimum = first_minimum
    matched = 0
    window_frames = math.floor(Fraction(str(window)) * fps)
    silence_seconds, resume_seconds = 0.5, 0.2
    for scene in scenes[1:]:
        check_media_interrupt()
        # Evidence can extend past the search radius. Only the switch has to fit.
        # Reserve the following even target in case it has no qualifying gap.
        found, _ = align_activity_gap(
            activity, scene.start, fps, edge, window + silence_seconds, silence_seconds, resume_seconds,
            minimum_frame=max(minimum, scene.start - window_frames),
            maximum_frame=min(scene.end - 1, scene.start + window_frames),
        )
        frame = scene.start if found is None else found
        positions[scene.start] = frame
        matched += found is not None
        minimum = frame + 1
    for source in sources:
        source["start"], source["end"] = positions[source["start"]], positions[source["end"]]
    aligned = tuple(replace(s, start=positions[s.start], end=positions[s.end]) for s in scenes)
    report = (f"{label} · {track} · Quiet gaps matched {matched} of {len(scenes) - 1} switches "
              f"within ±{window:g} s. Unmatched switches keep their even timing.")
    return aligned, report


def scene_image_report(metadata):
    starts = metadata.get("scene_images")
    if not isinstance(starts, list) or not starts or any(type(i) is not int or i < 0 for i in starts):
        return ""
    ends = metadata.get("scene_end_images")
    if isinstance(ends, list) and len(ends) == len(starts) and all(type(i) is int and i >= 0 for i in ends):
        slots = [f"{a + 1}→{b + 1}" for a, b in zip(starts, ends)]
    else:
        slots = [str(i + 1) for i in starts]
    return f"Scene images ({metadata.get('image_assignment', PER_SOURCE)}) · " + ", ".join(slots)


def _group_frame_limit(seconds, fps):
    if type(seconds) not in (int, float) or not MIN_GROUP_SECONDS <= seconds <= MAX_GROUP_SECONDS:
        raise ValueError(f"Max group duration must be between {MIN_GROUP_SECONDS:g} and {MAX_GROUP_SECONDS:g} seconds.")
    return math.floor(Fraction(str(seconds)) * fps)


def _group_shots(shots, model, guidance, cap, max_visible_frames, opening, later, closing, keep_source_joins, boundaries, motion):
    """Pack whole shots. A shot longer than one render keeps its normal continuations."""
    segmented = model == MODELS[1]
    prefix = later if segmented and guidance == GUIDES[2] else opening
    first = 0
    groups = []
    for i, shot in enumerate(shots[1:], 1):
        start = shots[first]
        endpoint = segmented and guidance == GUIDES[1] and (i + 1 < len(shots) or closing is not None)
        visible_limit = min(max_visible_frames, cap - prefix - int(endpoint))
        row = boundaries.get(shot.start, {})
        if (row.get("previous_prompt") or boundaries.get(start.start, {}).get("previous_prompt")
                or (row.get("picture", "cut") != "cut" and row.get("seconds"))
                or shot.image != start.image or (keep_source_joins and shot.source != start.source)
                or shot.end - start.start > visible_limit):
            groups.append(ShotGroup(shots[first:i], start.start - prefix))
            first, prefix = i, motion.get(str(shot.start), {}).get("incoming") or later
    groups.append(ShotGroup(shots[first:], shots[first].start - prefix))
    return tuple(groups)


def shot_group_report(metadata):
    groups = metadata.get("shot_start_frames")
    if not isinstance(groups, list) or not groups or any(not isinstance(group, list) or not group for group in groups):
        return ""
    seconds = metadata.get("max_group_seconds")
    limit = ""
    if type(seconds) in (int, float) and MIN_GROUP_SECONDS <= seconds <= MAX_GROUP_SECONDS:
        limit = f" · Max {seconds:g} s"
    return f"{SHOT_MODES[1]}{limit} · Shots per prompt · " + ", ".join(str(len(group)) for group in groups)


def _fit_guide(audio, total, fps, *, purpose="Lip-sync"):
    if audio is None:
        raise ValueError(f"{purpose} requires conditioning audio. In Conditioning track, choose a recording, isolated vocals or an unmuted reference video with audio.")
    wave, rate = audio_shape(audio)
    if wave.ndim != 3 or wave.shape[0] != 1 or wave.shape[1] not in (1, 2) or not wave.shape[-1]:
        raise ValueError("Connect a nonempty mono or stereo conditioning track.")
    count = max(1, round(Fraction(total * rate, fps)))
    wave = wave[..., :count]
    return {**audio, "waveform": F.pad(wave, (0, count - wave.shape[-1])) if wave.shape[-1] < count else wave}


def _native_parts(scenes, cap, max_visible_frames, opening, warmup, guidance, motion):
    parts = []
    for i, scene in enumerate(scenes):
        pos = scene.start
        region = motion.get(str(scene.start), {})
        while pos < scene.end:
            prefix = opening if not parts else warmup
            explicit = region.get("incoming", 0) if pos == scene.start else 0
            if pos > scene.start and (guidance != GUIDES[2] or region.get("technical")):
                prefix = history_length(pos - scene.start)
                if guidance == GUIDES[2]:
                    explicit = prefix
            if explicit:
                prefix = explicit
            keep = min(scene.end - pos, cap - prefix, max_visible_frames)
            parts.append(H3Clip(pos, keep, aligned_h3_length(prefix + keep), i, scene.prompt,
                                source_index=scene.source, crop_start=prefix, motion_frames=explicit))
            pos += keep
    return parts


def _segmented(scenes, guide, soundtrack, cap, max_visible_frames, opening, warmup, guidance, closing_image_index, motion):
    total = scenes[-1].end
    wave, rate = audio_shape(soundtrack if soundtrack is not None else guide)
    vocals, vocal_rate = audio_shape(guide)
    ref = guidance == GUIDES[2]
    settings = {
        "transition_frames": [s.start for s in scenes[1:]], "continuation_frames": [],
        "total_frames": total, "image_count": len(scenes), "sample_count": wave.shape[-1], "sample_rate": rate,
        "conditioning_sample_count": vocals.shape[-1], "conditioning_sample_rate": vocal_rate,
        "conditioning_family": "ref2va_active_reference" if ref else "fl2va_keyframes",
        "segment_strategy": "first_last_bridge" if guidance == GUIDES[1] else "warmup_reset",
        "warmup_frames": warmup, "opening_warmup_frames": opening, "reset_anchor": "first_only",
        "technical_split_source": "original_image_reset" if ref else "generated_continuation",
        "technical_seam_style": "plain_reset", "ref_image_size": "match", "max_render_frames": cap,
    }
    if closing_image_index is not None:
        settings["closing_image_index"] = closing_image_index
    if motion:
        settings["motion_regions"] = {str(s.start): motion[str(s.start)] for s in scenes if str(s.start) in motion}
    tasks, _ = build_segment_tasks(**settings, max_visible_frames=max_visible_frames)
    return {"kind": PLAN_KIND, "version": PLAN_VERSION, "fps": 24, **settings, "tasks": tasks}


def _h3_layout(model, scenes, guide, sound, cap, max_visible_frames, opening, later, guidance, closing_image_index, skip_tail, motion):
    total = scenes[-1].end
    if model == MODELS[0]:
        parts = _native_parts(scenes, cap, max_visible_frames, opening, later, guidance, motion)
        if len(parts) > 1 and parts[-1].part == parts[-2].part and parts[-1].keep <= skip_tail:
            total = parts.pop().start
        return parts, total
    plan = _segmented(scenes, guide, sound, cap, max_visible_frames, opening, later, guidance, closing_image_index, motion)
    tasks = plan["tasks"]
    if tasks[-1]["is_technical_seam"] and tasks[-1]["keep_frames"] <= skip_tail:
        total = tasks[-1]["output_start_frame"]
        if closing_image_index is not None:
            trimmed = (*scenes[:-1], replace(scenes[-1], end=total))
            plan = _segmented(trimmed, guide, sound, cap, max_visible_frames, opening, later, guidance, closing_image_index, motion)
        else:
            tasks.pop()
            tasks[-1]["is_final"] = True
            plan["total_frames"] = total
    validate_segment_plan(plan)
    return plan, total


def _h3_scene_layout(shots, transitions, protected, group_limit, has_reference_video, closing_index,
                     model, guide, sound, capacity, opening, later, guidance, skip_tail):
    boundaries = resolve_transitions(shots, transitions, h3=True, protect_source_edits=protected,
                                     has_reference_video=has_reference_video)
    continuous_splits = bool(transitions and transitions["rules"].get(0, ("Cut",))[0] != "Cut" and not protected)
    motion = motion_regions(shots, boundaries, guidance, continuous_splits,
                            paired_endpoints=model == MODELS[1] or closing_index is not None)
    groups, scenes, closing_slot = (), shots, None
    if group_limit is not None:
        if closing_index is not None:
            closing_slot = shots[closing_index].image if closing_index < len(shots) else closing_index
        groups = _group_shots(shots, model, guidance, capacity, group_limit, opening, later, closing_slot,
                              has_reference_video, boundaries, motion)
        scenes = tuple(replace(group.shots[0], end=group.shots[-1].end) for group in groups)
        if closing_slot is not None:
            closing_index = next((i for i, s in enumerate(scenes) if s.image == closing_slot), len(scenes))
    plan, total = _h3_layout(model, scenes, guide, sound, capacity, group_limit or capacity,
                             opening, later, guidance, closing_index, skip_tail, motion)
    if boundaries:
        motion_by_start = ({c.start: c.motion_frames for c in plan} if model == MODELS[0] else
                           {t["output_start_frame"]: t["crop_start_frames"] if t["has_continuity"] else 0 for t in plan["tasks"]})
        for frame, row in boundaries.items():
            if row["continue"]:
                row["motion_frames"] = motion_by_start.get(frame)
    return plan, total, scenes, groups, boundaries, closing_index, closing_slot


def _guided_timeline(model, settings, scenes, sources, frames, video, soundtrack, conditioning_audio, global_prompt, image_assignment,
                     duration_source, transitions, shot_mode, max_group_seconds, limits, render_capacity, warmups, cut_label):
    fps = GUIDED_FPS[model]
    total = scenes[-1].end
    audio_mode = settings["audio_mode"]
    guide = _fit_guide(conditioning_audio, total, fps, purpose=GUIDE_AUDIO) if audio_mode == GUIDE_AUDIO else None
    sound = None if audio_mode == MODEL_AUDIO else fit_soundtrack(soundtrack, total, fps)
    shots = _assign_images(scenes, len(frames), image_assignment, total)
    resets = {row["start"] for row in sources}
    equal_parts = cut_label in (EQUAL_CLIP_CUTS, EQUAL_OVERALL_CUTS)
    if equal_parts:
        resets.update(right.start for left, right in pairwise(shots) if left.image != right.image)
    else:
        resets.update(shot.start for shot in shots)
    boundaries = resolve_transitions(shots, transitions, h3=False, protect_source_edits=True, has_reference_video=True)
    groups = ()
    scenes = shots
    if shot_mode == SHOT_MODES[1] and model == H3_VIDEO:
        if equal_parts:
            opening, later = warmups
            groups = tuple(ShotGroup((shot,), shot.start - (later if i else opening)) for i, shot in enumerate(shots))
        else:
            groups = _group_shots(shots, MODELS[0], GUIDES[2], render_capacity, max(limits), *warmups,
                                  None, True, boundaries, {})
        scenes = tuple(replace(group.shots[0], end=group.shots[-1].end) for group in groups)
    parts = guided_parts(model, scenes, limits, warmups, sorted(resets))
    metadata = {"sources": sources, "scene_sources": [s.source for s in scenes], "scene_images": [s.image for s in scenes],
                "image_assignment": image_assignment, "duration_source": duration_source, "guidance": settings["guide"],
                "scene_boundaries": [s.start for s in shots[1:]], "scene_transitions": list(boundaries.values())}
    if groups:
        metadata["shot_start_frames"] = [[s.start for s in g.shots] for g in groups]
        metadata["max_group_seconds"] = max_group_seconds
    report = (f"{model} · {settings['guide']} · {len(sources)} source clips · {len(shots)} shots · {len(parts)} render parts\n"
              f"{total} retained frames at {fps} FPS. Maximum {max(limits)} visible frames per part.\n"
              f"Source cuts · {cut_label}\nAudio mode · {audio_mode}")
    if settings.get("prepared_guide"):
        report += f"\nPrepared guide · {settings['prepared_guide']}"
    if any(warmups):
        report += f"\nHidden warmup · {warmups[0]} opening frames · {warmups[1]} frames per later render"
    if image_report := scene_image_report(metadata):
        report += "\n" + image_report
    plan = {"kind": GUIDED_KIND, "version": 1, "family": model, "fps": fps, "total_frames": total,
            "settings": settings, "source_metadata": metadata, "clips": parts, "report": report}
    timeline = VideoTimeline(plan, scenes, frames, sound, guide, report, global_prompt, groups, video)
    return timeline.reviewed(timeline.generation_prompts())


def plan_timeline(model, duration_source, seconds, global_prompt="", scene_prompts=(), cut_times="",
                  images=None, reference_video=None, timing_audio=None, conditioning_audio=None, soundtrack=None,
                  guidance="First frame", h3_capacity=362, wan_context=81, wan_overlap=9,
                  opening_warmup=0., warmup=0., skip_tail_frames=0, image_assignment=PER_SOURCE,
                  shot_mode=SHOT_MODES[0], transitions=None, max_group_seconds=MAX_GROUP_SECONDS,
                  automatic_shot_timing=AUTO_SHOT_TIMINGS[0], quiet_search_seconds=DEFAULT_GAP_SEARCH_SECONDS,
                  activity_audio=None, source_guidance=None, writer_mode=WRITER_MODES[0]):
    if model not in TIMELINE_MODELS or guidance not in GUIDES:
        raise ValueError("Unknown video model or guidance mode.")
    if image_assignment not in IMAGE_ASSIGNMENTS:
        raise ValueError("Unknown timeline image assignment.")
    if shot_mode not in SHOT_MODES:
        raise ValueError("Choose a timeline shot mode.")
    if writer_mode not in WRITER_MODES:
        raise ValueError("Choose a scene writer mode.")
    if automatic_shot_timing not in AUTO_SHOT_TIMINGS:
        raise ValueError("Choose an automatic shot timing mode.")
    selected_model = model
    clock_fallback = ""
    if model == NATIVE_SOURCE_AUDIO:
        model = MODELS[0]
        if duration_source == DURATIONS[1] and timing_audio is None:
            timing_audio = conditioning_audio if conditioning_audio is not None else soundtrack
            if timing_audio is None:
                duration_source = DURATIONS[3]
                clock_fallback = "\nNo audio duration available. Using Total seconds."
    fps = GUIDED_FPS.get(model, 25 if model == MODELS[2] else int(H3_FPS))
    frames = flatten_images(images)
    if model in GUIDED_MODELS and reference_video is None:
        raise ValueError(f"{model} needs a motion source on Reference video.")
    if model == SCAIL and not frames:
        raise ValueError("WAN SCAIL Preview needs a target character image. WAN VACE also accepts a text-only target.")
    if model in MODELS[1:3] and not frames:
        raise ValueError("Lip-sync generation requires a reference image.")
    if guidance == GUIDES[2] and model == MODELS[0] and not frames:
        raise ValueError("Active reference guidance requires a source image.")
    global_prompt = global_prompt or ""
    cut_times = cut_times or ""
    equal_cuts = None
    if model in GUIDED_MODELS:
        prepared_video = (source_guidance or {}).get("prepared_video")
        has_target = model == H3_VIDEO and (bool(frames) or any(
            native_sound_direction(text, "")[0].strip() for text in (global_prompt, *scene_prompts)))
        source_guidance = guide_settings(model, source_guidance, has_target=has_target)
        if model == H3_VIDEO:
            source_guidance["prompt_template"] = load_template()
        if prepared_video is not None:
            source_guidance["prepared_guide"] = getattr(prepared_video, "eclipse_preprocessor", None) or "External video"
        capacity = guided_capacity(model, source_guidance, h3_capacity, wan_context)
        if model == H3_VIDEO and shot_mode == SHOT_MODES[1]:
            capacity = min(capacity, _group_frame_limit(max_group_seconds, fps))
        warmups = (round(opening_warmup * fps), round(warmup * fps)) if model == H3_VIDEO else (0, 0)
        render_capacity = h3_capacity if model == H3_VIDEO else capacity
        if min(warmups) < 0 or max(warmups) >= render_capacity:
            raise ValueError("H3 warmup must leave at least one visible frame within the render capacity.")
        limits = tuple(min(capacity, render_capacity - crop) for crop in warmups)
        cut_mode = source_guidance["cut_mode"]
        cut_label = cut_mode
        if cut_times.strip():
            cut_label = "Planner cut times"
        elif cut_mode in (EQUAL_CLIP_CUTS, EQUAL_OVERALL_CUTS):
            equal_cuts = (cut_mode, limits)
        elif cut_mode == AUTO_CUTS or (cut_mode == RATE_CUTS and source_guidance["number_of_cuts"]):
            from .scene_analysis import detect_scenes, limit_cuts_per_second

            limit = -1 if cut_mode == AUTO_CUTS else source_guidance["number_of_cuts"]
            detected = limit_cuts_per_second(detect_scenes(reference_video), limit)
            cut_times = ",".join(scene["start_time"] for scene in detected.scenes[1:])
        if cut_label == RATE_CUTS:
            cut_label += f" ({source_guidance['number_of_cuts']})"
    scenes, sources, source_edits = _clock(duration_source, seconds, reference_video, timing_audio, len(frames),
                                          scene_prompts, cut_times, global_prompt, fps, image_assignment,
                                          include_motion_clock=model in GUIDED_MODELS, equal_cuts=equal_cuts)
    if model in GUIDED_MODELS:
        visual_source = prepared_video if prepared_video is not None else reference_video
        return _guided_timeline(model, source_guidance, scenes, sources, frames, visual_source, soundtrack, conditioning_audio,
                                global_prompt, image_assignment, duration_source, transitions, shot_mode,
                                max_group_seconds, limits, render_capacity, warmups, cut_label)
    scene_count = len(scenes)
    total = scenes[-1].end
    guide = _fit_guide(conditioning_audio, total, fps) if model != MODELS[0] else None
    if selected_model == NATIVE_SOURCE_AUDIO and conditioning_audio is not None:
        guide = _fit_guide(conditioning_audio, total, fps, purpose=NATIVE_SOURCE_AUDIO)
    sound = fit_soundtrack(soundtrack, total, fps)
    timing_report = ""
    if automatic_shot_timing != AUTO_SHOT_TIMINGS[0]:
        if reference_video is not None or cut_times.strip():
            timing_report = "Automatic shot timing · Using supplied cut times or reference-video timing."
        else:
            if type(quiet_search_seconds) not in (int, float) or not 0 <= quiet_search_seconds <= 30:
                raise ValueError("Quiet-gap search must be between 0 and 30 seconds.")
            if activity_audio is not None:
                track = "Activity audio"
            elif guide is not None:
                activity_audio, track = guide, "Conditioning track"
            elif sound is not None:
                activity_audio, track = sound, "Final soundtrack"
            else:
                activity_audio, track = timing_audio, "Duration track"
            scenes, timing_report = _align_automatic_shots(
                scenes, sources, activity_audio, track, fps, automatic_shot_timing, quiet_search_seconds,
                wan_overlap if model == MODELS[2] else 1)
            if len(scenes) > 1:
                times = ", ".join(f"{s.start / fps:.3f}" for s in scenes[1:])
                timing_report += f"\nShot switches (s) · {times}"
    opening, later = round(opening_warmup * fps), round(warmup * fps)
    closing_image_index = None
    if frames and model != MODELS[2] and guidance == GUIDES[1] and image_assignment != PER_SOURCE:
        # A bridge uses the following scene's reference. Give the final shot its own destination.
        if image_assignment == CYCLE:
            closing_image_index = len(scenes) % len(frames)
        elif image_assignment == IN_ORDER:
            closing_image_index = min(len(scenes), len(frames) - 1)
        else:
            closing_image_index = len(scenes) - 1
    shot_groups = ()
    closing_slot = None
    protected = model == MODELS[1] and source_edits
    if model == MODELS[2]:
        if wan_context < 5 or wan_context % 4 != 1 or not 1 <= wan_overlap <= min(33, wan_context - 1):
            raise ValueError("WAN requires 4k+1 context frames and 1–33 overlap frames below context length.")
        cuts = [s.start for s in scenes[1:]]
        base = min(wan_context, scenes[0].end)
        tasks = build_extension_tasks(base, total, cuts, wan_context, wan_overlap, later)
        if tasks and not tasks[-1]["starts_transition"] and tasks[-1]["keep_frames"] <= skip_tail_frames:
            total = tasks.pop()["start_frame"]
        plan = {
            "kind": WAN_KIND, "version": 1, "fps": fps,
            "mode": "single_reference" if len(scenes) == 1 else "multi_reference",
            "image_count": len(scenes), "context_length": wan_context, "overlap_frames": wan_overlap,
            "total_frames": total, "transition_frames": cuts, "base_keep_frames": base,
            "tasks": tasks,
        }
        part_count = len(wan_parts(plan))
        shots = scenes = _assign_images(scenes, len(frames), image_assignment, total)
        boundaries = resolve_transitions(shots, transitions, h3=False, protect_source_edits=False,
                                         has_reference_video=reference_video is not None)
    else:
        if not is_h3_frame_count(h3_capacity) or not 0 <= max(opening, later) < h3_capacity or min(opening, later) < 0:
            raise ValueError("Use an H3 render capacity from 124 to 362 on the 17k+5 grid with room for visible frames.")
        group_limit = _group_frame_limit(max_group_seconds, fps) if shot_mode == SHOT_MODES[1] else None
        full_duration = total
        shots = _assign_images(scenes, len(frames), image_assignment, total)
        seen = set()
        while True:
            layout = _h3_scene_layout(shots, transitions, protected, group_limit, reference_video is not None,
                                      closing_image_index, model, guide, sound, h3_capacity, opening, later, guidance, skip_tail_frames)
            plan, total, render_scenes, shot_groups, boundaries, resolved_closing, closing_slot = layout
            if (total == full_duration and not seen) or not skip_tail_frames or image_assignment != EQUAL_TIME or len(frames) < 2:
                break
            reassigned = _assign_images(scenes, len(frames), image_assignment, total)
            if reassigned == shots:
                break
            seen.add(tuple(s.image for s in shots))
            if tuple(s.image for s in reassigned) in seen:
                # Conflicting tail/guide choices: retain the final part and its full-clock assignments.
                reassigned = _assign_images(scenes, len(frames), image_assignment, full_duration)
                skip_tail_frames = 0
            shots = reassigned
        scenes, closing_image_index = render_scenes, resolved_closing
        part_count = len(plan if model == MODELS[0] else plan["tasks"])
    sound = fit_soundtrack(sound, total, fps)
    starts = [s.image for s in scenes]
    metadata = {"sources": sources, "scene_sources": [s.source for s in scenes], "scene_images": starts,
                "image_assignment": image_assignment, "guidance": guidance, "duration_source": duration_source}
    if transitions and (protected or model == MODELS[2]) and any(
        shot != "Cut" or weight for shot, weight, _, _ in transitions["rules"].values()
    ):
        metadata["transition_note"] = ("H3 lip-sync follows the reference video's cuts and uses each incoming prompt at full strength."
                                       if protected else "WAN InfiniteTalk uses its own motion and prompt conditioning.")
    if boundaries:
        metadata["scene_transitions"] = [row for frame, row in boundaries.items() if frame < total]
        metadata["scene_boundaries"] = [s.start for s in shots[1:] if s.start < total]
    if shot_groups:
        metadata["shot_start_frames"] = [[s.start for s in group.shots] for group in shot_groups]
        metadata["max_group_seconds"] = max_group_seconds
    # Frame-based renderers address references by scene. Native H3 uses the input slots directly.
    selected = frames if model == MODELS[0] else [frames[i] for i in starts]
    if closing_image_index is not None:
        closing = closing_slot if closing_slot is not None else (
            starts[closing_image_index] if closing_image_index < len(scenes) else closing_image_index)
        metadata["scene_end_images"] = [*starts[1:], closing]
        if model == MODELS[1] and closing_image_index == len(scenes):
            selected.append(frames[closing])
    omitted = scenes[-1].end - total
    report = (f"{selected_model} · Source clips {len(sources)} · Scenes {scene_count} · Render parts {part_count}\n"
              f"{total} retained frames at {fps} FPS ({total / fps:.3f} s). Skipped final continuation: {omitted} frames.")
    if model == MODELS[2] and plan["tasks"] and plan["base_keep_frames"] < wan_overlap:
        start = plan["base_keep_frames"]
        report += (f"\nOpening cut at frame {start}. The next render uses {wan_motion_frames(start, wan_overlap)} "
                   f"of the selected {wan_overlap} motion frames.")
    if timing_report:
        report += "\n" + timing_report
        metadata["shot_timing_report"] = timing_report
    if image_report := scene_image_report(metadata):
        report += "\n" + image_report
    if transitions_text := transition_report(metadata):
        report += "\n" + transitions_text
    if shot_groups:
        report += "\n" + shot_group_report(metadata)
    elif model == MODELS[2] and shot_mode == SHOT_MODES[1]:
        report += "\nWAN InfiniteTalk renders its own scene transitions. Timed shot grouping applies to H3."
    if model == MODELS[2] and guidance == GUIDES[1]:
        report += "\nWAN InfiniteTalk uses one reference image per scene."
    if model == MODELS[0]:
        clips = tuple(replace(c, image_index=starts[c.part]) for c in plan)
        source = "selected soundtrack" if sound else "H3-generated audio"
        if selected_model == NATIVE_SOURCE_AUDIO:
            metadata["native_source_audio"] = True
            report += clock_fallback
            if guide is None:
                report += "\nNo conditioning track supplied. H3 generates the clip audio."
            else:
                report += "\nThe conditioning track guides each render and stays fixed during sampling."
                if sound is None:
                    source = "decoded conditioning track"
        plan = H3ClipPlan(clips, total, source, sound, report, soundtrack_only=True,
                          source_metadata=metadata, conditioning_audio=guide)
    else:
        plan["source_metadata"] = metadata
    if model == MODELS[1] and sound is not None:
        plan["sample_count"] = sound["waveform"].shape[-1]
    timeline = VideoTimeline(plan, scenes, selected, sound, guide, report, global_prompt, shot_groups, writer_mode=writer_mode)
    initial = timeline.generation_prompts() if shot_groups or model == MODELS[0] else [scene.prompt for scene in scenes]
    return timeline.reviewed(initial)
