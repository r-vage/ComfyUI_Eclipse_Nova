# Resolved render inputs, saved before sampling. Model objects are never serialized.
import json
import math
from dataclasses import asdict, dataclass, field, replace
from pathlib import Path
from uuid import uuid4

import numpy as np
import torch

from .frame_timeline import FrameTimeline
from .image_helpers import flatten_images, unwrap_value
from .json_store import read_json_object, write_json_object
from .minimax_h3_clips import (
    REFERENCE_MODES,
    H3Clip,
    H3ClipPlan,
    prepare_reference_plan,
    reference_pair,
)
from .minimax_h3_prompts import segment_prompt
from .minimax_h3_segment_plan import PLAN_KIND, audio_shape, segment_reference_count
from .video_part_prompts import apply_prompt_edits, source_key
from .video_resume import (
    PartReplacement,
    _copy_media,
    attach_saved_ending,
    plan_ranges,
    prepare_resume,
)
from .video_run import (
    UPDATE_PART_MODE,
    _contained_file,
    _save_array,
    create_run_directory,
    manifest_path,
    run_revision,
)
from .video_scene_transitions import picture_context
from .video_source_guidance import GuideMedia, capture_guide, is_guided
from .wan_timeline import WAN_KIND

CHECKPOINT = "checkpoint.json"


@dataclass(frozen=True)
class RenderInputs:
    plan: object
    width: int
    height: int
    images: object = None
    audio: object = None
    conditioning_audio: object = None
    prompts: object = ""
    first_part_prompt: str = ""
    reference_mode: str = "first_and_last"
    visual_condition_strength: float = 0.999
    caption_audio: object = None
    caption_start: float = 0.0
    prompt_source_id: str = field(default_factory=lambda: uuid4().hex)
    replacement: PartReplacement | None = field(default=None, repr=False, compare=False)
    video_loader: dict | None = None
    source_video: object = None
    caption_review: str | None = None

    @property
    def fps(self):
        return plan_ranges(self.plan)[1]


def render_inputs(plan, width, height, **kwargs):
    plan = unwrap_value(plan)
    from .video_timeline import VideoTimeline

    if isinstance(plan, VideoTimeline):
        kwargs.update(images=plan.images, audio=plan.soundtrack, conditioning_audio=plan.guide,
                      prompts=[scene.prompt for scene in plan.scenes], first_part_prompt="", source_video=plan.source_video)
        plan = plan.plan
    kind, _, _ = plan_ranges(plan)
    if isinstance(plan, dict) and plan["kind"] == "WAN_LIPSYNC_PLAN" and "reviewed_prompts" not in plan:
        directions = [segment_prompt(kwargs.get("prompts", ""), i) for i in range(plan["image_count"])]
        if kwargs.get("first_part_prompt"):
            directions[0] = segment_prompt(kwargs.get("prompts", ""), 0, kwargs["first_part_prompt"])
        plan = {**plan, "reviewed_prompts": directions}
        if kwargs.get("conditioning_audio") is None:
            kwargs["conditioning_audio"] = kwargs.get("audio")
    if any(type(v) is not int or v < 16 for v in (width, height)):
        raise ValueError("Render width and height must be integers of at least 16 pixels.")
    if isinstance(plan, H3ClipPlan):
        plan = prepare_reference_plan(plan, kwargs.get("reference_mode", "first_and_last"))
    data = RenderInputs(plan, width, height, **kwargs)
    if data.reference_mode not in REFERENCE_MODES:
        raise ValueError("Unknown reference-image mode in the run inputs.")
    if not math.isfinite(data.visual_condition_strength) or not 0 <= data.visual_condition_strength <= 1:
        raise ValueError("Visual condition strength must be between zero and one.")
    if not isinstance(data.first_part_prompt, str) or not (
        isinstance(data.prompts, str) or isinstance(data.prompts, (list, tuple))
        and all(isinstance(item, str) for item in data.prompts)
    ):
        raise ValueError("Run prompts must be text or a list of text.")
    if is_guided(plan):
        from .video_guided_conditioning import resolve_control_weights

        if not isinstance(data.source_video, GuideMedia):
            plan = {**plan, "settings": resolve_control_weights(plan["family"], plan["settings"])}
        image_count = len(flatten_images(data.images))
        if any(index is not None and (type(index) is not int or not 0 <= index < image_count)
               for index in (part["image_index"] for part in plan["clips"])):
            raise ValueError("A source-guided part refers to an unavailable target image.")
        data = replace(data, plan=plan, source_video=capture_guide(data.source_video, plan, width, height))
    elif kind == "clips":
        if not plan.soundtrack_only and data.reference_mode == "first_middle_first":
            reference_pair(data.images, data.reference_mode, 0)
        data = replace(data, audio=plan.audio)
        if (plan.source_metadata or {}).get("native_source_audio"):
            data = replace(data, conditioning_audio=plan.conditioning_audio)
    elif isinstance(plan, dict) and "reviewed_prompts" in plan:
        waveform, rate = audio_shape(data.conditioning_audio)
        if plan["kind"] == "MINIMAX_H3_SEGMENT_PLAN" and (
            waveform.shape[-1] != plan["conditioning_sample_count"] or rate != plan["conditioning_sample_rate"]
        ):
            raise ValueError("Conditioning audio does not match the saved timeline.")
        reference_count = segment_reference_count(plan) if plan["kind"] == PLAN_KIND else plan["image_count"]
        if len(flatten_images(data.images)) != reference_count:
            raise ValueError("Reference images do not match the saved timeline.")
    else:
        for name, rate_key, count_key in (("audio", "sample_rate", "sample_count"),
                                         ("conditioning_audio", "conditioning_sample_rate", "conditioning_sample_count")):
            value = getattr(data, name)
            if value is None and name == "conditioning_audio":
                value = data.audio
                data = replace(data, conditioning_audio=value)
            waveform, rate = audio_shape(value)
            if rate != plan[rate_key] or waveform.shape[-1] != plan[count_key]:
                raise ValueError(f"Saved {name} does not match the lip-sync plan.")
        if len(flatten_images(data.images)) != segment_reference_count(plan):
            raise ValueError("Reference-image count does not match the lip-sync plan.")
    if data.caption_audio is None:
        data = replace(data, caption_audio=data.audio, caption_start=0.0)
    if not math.isfinite(data.caption_start) or data.caption_start < 0:
        raise ValueError("Caption excerpt start must be finite and nonnegative.")
    if data.caption_audio is not None:
        waveform, rate = audio_shape(data.caption_audio)
        if data.caption_start >= waveform.shape[-1] / rate:
            raise ValueError("Caption excerpt start is outside the full recording.")
    return data


def _delivery_context(audio, trim_start, plan, prompts, opening, loader, caption_review=None):
    # Export the resolved first part, including a saved Part Prompt Editor override.
    # Caption and transition consumers share this delivery pipe with IO Generation Data.
    if isinstance(plan, H3ClipPlan):
        metadata = plan.source_metadata
        first = plan.clips[0].prompt if plan.clips else ""
    else:
        metadata = plan.get("source_metadata")
        first = ""
        if clips := plan.get("clips"):
            first = clips[0].get("prompt", "")
        elif plan.get("kind") == WAN_KIND:
            first = segment_prompt(prompts, 0, opening, plan=plan, task=plan.get("base_prompt") or None)
        elif plan.get("kind") == PLAN_KIND and (tasks := plan.get("tasks")):
            first = segment_prompt(prompts, tasks[0]["prompt_index"], opening, plan, tasks[0])
    context = {"audio": audio, "trim_start": trim_start, **picture_context(metadata)}
    if caption_review:
        context["caption_review"] = caption_review
    if first:
        context["text_pos"] = first
    if loader and loader.get("model"):
        context["model_name"] = loader["model"]
    return context


def caption_context(data):
    return _delivery_context(data.caption_audio, data.caption_start, data.plan, data.prompts, data.first_part_prompt,
                             data.video_loader, data.caption_review)


def load_run_context(run_path, audio=None, *, include_report=False):
    from .video_run_report import checkpoint_family, saved_loader, settings_text

    root = manifest_path(run_path).parent
    manifest = read_json_object(root / "run.json")
    value = read_json_object(_contained_file(root, manifest["checkpoint"])) if manifest.get("checkpoint") else {}
    item = value.get("caption_audio")
    loader = saved_loader(root, manifest, value)
    captions = _delivery_context(_load_audio(root, item) if item is not None else audio,
                                 value.get("caption_start", 0.0) if item is not None else 0.0,
                                 value.get("plan", {}), value.get("prompts", ""), value.get("first_part_prompt", ""),
                                 loader, value.get("caption_review"))
    result = captions, checkpoint_family(value)
    return (*result, settings_text(root, manifest, value, loader=loader)) if include_report else result


def load_caption_context(run_path, audio=None):
    return load_run_context(run_path, audio)[0]


def _load_audio(root, item):
    array = np.load(_contained_file(root, item["file"]), allow_pickle=False)
    if array.dtype != np.float32 or array.ndim != 3 or array.shape[0] != 1 or min(array.shape) < 1:
        raise ValueError("Invalid checkpoint audio array.")
    rate = item["sample_rate"]
    if type(rate) is not int or rate <= 0:
        raise ValueError("Invalid checkpoint audio sample rate.")
    return {"waveform": torch.from_numpy(array), "sample_rate": rate}


def save_checkpoint(root, data, parent=None):
    root = Path(root)
    kind, fps, ranges = plan_ranges(data.plan)
    plan = ({"clips": [asdict(clip) for clip in data.plan.clips], "total_frames": data.plan.total_frames,
             "audio_source": data.plan.audio_source, "report": data.plan.report,
             "soundtrack_only": data.plan.soundtrack_only, "source_metadata": data.plan.source_metadata}
            if isinstance(data.plan, H3ClipPlan) else data.plan)
    value = {"format": "eclipse_render_checkpoint", "version": 1, "kind": kind,
             "plan": plan, "fps": fps, "width": data.width, "height": data.height,
             "total_parts": len(ranges), "total_frames": sum(count for _, count in ranges),
             "prompts": data.prompts, "first_part_prompt": data.first_part_prompt,
             "reference_mode": data.reference_mode, "visual_condition_strength": data.visual_condition_strength,
             "images": [], "audio": None, "conditioning_audio": None, "parent_run": parent,
             "caption_audio": None, "caption_start": data.caption_start}
    value["prompt_source_id"] = data.prompt_source_id
    if data.caption_review:
        value["caption_review"] = data.caption_review
    if data.video_loader is not None:
        value["video_loader"] = data.video_loader
    if is_guided(plan):
        value["motion_source"] = "motion.mp4"
        _copy_media(data.source_video.path, root / value["motion_source"])
    for index, pixels in enumerate(flatten_images(data.images)):
        file = f"reference_{index:05d}.npy"
        _save_array(root / file, pixels.detach().to(device="cpu", dtype=torch.float32).numpy())
        value["images"].append(file)
    for name in ("audio", "conditioning_audio", "caption_audio"):
        audio = getattr(data, name)
        if audio is not None:
            if name == "caption_audio" and audio is data.audio:
                value[name] = value["audio"]
                continue
            waveform, rate = audio_shape(audio)
            file = f"input_{name}.npy"
            _save_array(root / file, waveform.detach().to(device="cpu", dtype=torch.float32).numpy())
            value[name] = {"file": file, "sample_rate": rate}
    # Validate JSON before exposing this immutable checkpoint to an append node.
    json.dumps(value, allow_nan=False)
    write_json_object(root / CHECKPOINT, value)


def load_checkpoint(run_path):
    from .video_run_report import saved_loader

    manifest = manifest_path(run_path)
    root = manifest.parent
    recorded = read_json_object(manifest)
    if not recorded.get("checkpoint"):
        raise ValueError("This run has no resolved render checkpoint. It can still be loaded/exported; start a new run with Video Loop Start to enable resume.")
    value = read_json_object(_contained_file(root, recorded["checkpoint"]))
    if value.get("format") != "eclipse_render_checkpoint" or value.get("version") != 1:
        raise ValueError("Unsupported render checkpoint.")
    audios = {}
    for name in ("audio", "conditioning_audio", "caption_audio"):
        item = value.get(name)
        if item is None:
            audios[name] = None
            continue
        audios[name] = _load_audio(root, item)
    images = []
    for file in value["images"]:
        array = np.load(_contained_file(root, file), allow_pickle=False)
        if array.dtype != np.float32 or array.ndim != 4 or array.shape[0] != 1 or array.shape[-1] not in (1, 3, 4):
            raise ValueError("Invalid checkpoint reference image.")
        images.append(torch.from_numpy(array))
    plan = value["plan"]
    source_video = None
    if is_guided(plan):
        source_video = GuideMedia(_contained_file(root, value["motion_source"]))
    elif value["kind"] == "clips":
        metadata = plan.get("source_metadata") or {}
        plan = H3ClipPlan(tuple(H3Clip(**item) for item in plan["clips"]), plan["total_frames"],
                          plan["audio_source"], audios["audio"], plan["report"],
                          soundtrack_only=plan.get("soundtrack_only", False),
                          source_metadata=plan.get("source_metadata"),
                          conditioning_audio=audios["conditioning_audio"] if metadata.get("native_source_audio") else None)
    elif value["kind"] != "frames":
        raise ValueError("Unsupported checkpoint render kind.")
    data = render_inputs(plan, value["width"], value["height"], images=images or None, source_video=source_video, **audios,
                         prompt_source_id=source_key(value), video_loader=saved_loader(root, recorded, value),
                         caption_start=value.get("caption_start", 0.0), caption_review=value.get("caption_review"),
                         **{name: value[name] for name in ("prompts", "first_part_prompt", "reference_mode", "visual_condition_strength")})
    kind, fps, ranges = plan_ranges(data.plan)
    if (kind != recorded["kind"] or fps != recorded["fps"] or data.width != recorded["width"]
            or data.height != recorded["height"] or len(ranges) != value["total_parts"]
            or sum(n for _, n in ranges) != value["total_frames"]):
        raise ValueError("Render checkpoint and saved media metadata disagree.")
    return data


def prepare_video_loop(storage, restart_part, previous=None, run_path=None, prompt_edits=None, loader_metadata=None,
                       caption_review=None, **inputs):
    if isinstance(caption_review, str) and not caption_review.strip():
        caption_review = None
    if caption_review is not None:
        from .lyric_caption_pipe import read_caption_review

        # Reject an incomplete imported review before creating a run or copying saved parts.
        read_caption_review(caption_review)
    keep_following = storage.run_mode == UPDATE_PART_MODE
    if keep_following and storage.mode != "persistent":
        raise ValueError("Update selected run requires Disk and Keep in output.")
    if storage.run_mode == "Resume saved run" or keep_following:
        if not run_path or previous is None:
            raise ValueError("Resume requires source and run_path from Load Video Run.")
        revision = run_revision(run_path)
        loaded_revision = getattr(previous, "run_revision", None) or getattr(previous, "_eclipse_run_revision", None)
        if loaded_revision and loaded_revision != revision:
            raise ValueError("The selected run changed since it was loaded. Queue again to load its current version.")
        data = load_checkpoint(run_path)
        if run_revision(run_path) != revision:
            raise ValueError("The selected run changed while loading its inputs. Queue again.")
        if type(restart_part) is not int or restart_part < 0:
            raise ValueError("Restart part must be 0 (continue) or a one-based part number.")
        completed = len(previous.chunks) if hasattr(previous, "chunks") else len(getattr(previous, "_eclipse_run_entries", ()))
        if keep_following and not 1 <= restart_part <= completed:
            raise ValueError("Update selected run requires Restart part to select an already saved part, starting at 1.")
        data = apply_prompt_edits(data, prompt_edits, restart_part - 1 if restart_part else completed,
                                 end=restart_part if keep_following else None, revision=revision)
        if keep_following:
            target = str(manifest_path(run_path).resolve())
            data = replace(data, replacement=PartReplacement(previous, restart_part, completed, target, revision))
            from .video_run_history import update_directory

            storage = replace(storage, directory=str(update_directory(run_path)), run_directory=None)
        previous, start, remaining, report = prepare_resume(data.plan, True, restart_part, previous,
            storage, data.width, data.height, allow_complete=True, keep_following=keep_following)
        if keep_following:
            report = report.replace("The original run is unchanged.", "Update the selected run after success; save its previous version as a backup.")
    elif storage.run_mode == "New run":
        data = render_inputs(**inputs)
        previous, start = None, 0
        remaining = len(plan_ranges(data.plan)[2])
        report = f"New run: {remaining} parts."
        if isinstance(data.plan, H3ClipPlan) and data.reference_mode == "first_middle_first":
            fps = data.fps
            starts = [clip.start / fps for index, clip in enumerate(data.plan.clips)
                      if index and clip.part != data.plan.clips[index - 1].part]
            report += f" FMF images 1 → 2 → 1; scene cuts at {', '.join(f'{start:g}s' for start in starts)}. Later scenes keep image 1."
    else:
        raise ValueError("Video Loop Start is for New, Resume or Update; route Load saved run directly to output.")
    if caption_review is not None:
        data = replace(data, caption_review=caption_review)
    if remaining and loader_metadata and any(loader_metadata):
        from .video_run_report import workflow_loader
        from .video_timeline import model_path

        data = replace(data, video_loader=workflow_loader(*loader_metadata, model_path(data.plan)))
    if storage.mode == "persistent" and remaining:
        root = (getattr(previous, "run_directory", None) or getattr(previous, "_eclipse_run_directory", None)
                or create_run_directory(storage))
        save_checkpoint(root, data, run_path if storage.run_mode != "New run" else None)
        manifest = Path(root) / "run.json"
        if manifest.is_file():
            value = read_json_object(manifest)
            value.update(checkpoint=CHECKPOINT, total_parts=start + remaining,
                         total_frames=sum(n for _, n in plan_ranges(data.plan)[2]), status="partial")
            write_json_object(manifest, value)
        storage = replace(storage, run_directory=str(root))
    return data, previous, start, start + remaining, storage, report


def finish_replacement(data, values, storage):
    replacement = data.replacement
    result = attach_saved_ending(values[0], replacement, storage, data.audio)
    if replacement.target:
        from .video_run_history import commit_update

        staged = getattr(result, "run_directory", None) or result._eclipse_run_directory
        manifest, _ = commit_update(replacement.target, staged, replacement.revision, part=replacement.part)
        root = str(Path(replacement.target).parent)
        revision = run_revision(replacement.target, manifest)
        if isinstance(result, FrameTimeline):
            result = replace(result, run_directory=root, run_revision=revision)
        else:
            result._eclipse_run_directory = root
            result._eclipse_run_entries = tuple(manifest["chunks"])
            result._eclipse_run_revision = revision
    return [result], replacement.completed


def verify_part(data, values, completed, storage):
    if len(values) != 1:
        raise ValueError("Video Loop End requires one accumulated video/timeline.")
    source = values[0]
    expected = sum(count for _, count in plan_ranges(data.plan)[2][:completed])
    count = len(source) if isinstance(source, FrameTimeline) else source.get_frame_count()
    if count != expected:
        raise ValueError(f"Completed part has {count} accumulated frames; the saved plan requires {expected}.")
    root = getattr(source, "run_directory", None) or getattr(source, "_eclipse_run_directory", None)
    if storage.mode == "persistent":
        manifest = read_json_object(Path(root) / "run.json") if root else {}
        if manifest.get("frame_count") != expected or len(manifest.get("chunks", ())) != completed:
            raise ValueError("The completed part was not committed to its saved run.")
        return str(Path(root) / "run.json")
    return ""
