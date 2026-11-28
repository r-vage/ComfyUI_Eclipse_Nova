# Shared final text resolution for conditioning and saved-part prompt review.
import re

from .minimax_h3_segment_plan import (
    H3_FPS,
    task_uses_intentional_camera_cut,
    technical_cut_prompt_for_task,
)
from .scene_motion_text import AnalyzedMotionDirection, compact_shot_observation

_VISUAL_LABEL = re.compile(r"^\s*integrated_multimodal_description[ \t]*:", re.IGNORECASE)
_AUDIO_LABEL = re.compile(r"^[ \t]*(overall_soundscape|non_diegetic_music)[ \t]*:[ \t]*", re.MULTILINE | re.IGNORECASE)
_AUDIO_ORDER = ("overall_soundscape", "non_diegetic_music")
_SHOT_VISUAL = re.compile(r"^[ \t]*(?:integrated_multimodal_description|detailed_description)[ \t]*:", re.MULTILINE | re.IGNORECASE)
_SHOT_CUE = re.compile(r"\[shot\s*\d+\](?:\s*At\s+\d+:\d{2}(?:\.\d+)?\s*,?\s*(?:the shot cuts\.\s*)?)?\s*", re.IGNORECASE)
_VOCAL_CUE = "Lip-sync each audible syllable. Rest the lips during vocal pauses."


def _append_instruction(text, instruction):
    if not text or not instruction:
        return text or instruction
    separator = " " if text.endswith((".", "!", "?")) else "\n"
    return text + separator + instruction


def _split_audio_sections(text):
    fields = list(_AUDIO_LABEL.finditer(text))
    visual = text[:fields[0].start()] if fields else text
    sections = []
    for index, field in enumerate(fields):
        end = fields[index + 1].start() if index + 1 < len(fields) else len(text)
        sections.append((field[1].lower(), text[field.end():end].strip()))
    return visual, sections


def native_sound_direction(global_prompt, sound_description):
    """Read named audio from older global prompts and the dedicated manual input."""
    visual, embedded = _split_audio_sections(global_prompt)
    plain, fields = _split_audio_sections(sound_description)
    manual = {key: value for key, value in fields if value}
    if plain.strip():
        manual["overall_soundscape"] = _append_instruction(plain.strip(), manual.get("overall_soundscape", ""))
    return visual.rstrip(), {key: value for key, value in embedded if value} | manual


def apply_native_sound(prompt, overrides):
    visual, existing = _split_audio_sections(prompt)
    visual = visual.rstrip()
    if visual and not _SHOT_VISUAL.search(visual):
        visual = f"integrated_multimodal_description: {visual}"
    audio = dict(existing) | overrides
    sections = [visual] if visual else []
    sections.extend(f"{key}: {audio[key] or 'N/A'}" for key in _AUDIO_ORDER if key in audio)
    return "\n\n".join(sections)


def generation_prompt(scene, global_prompt, *, supplied_audio):
    """Assemble the editable prompt after scene observation and optional rewriting."""
    direction = global_prompt.strip()
    visual, audio_fields = _split_audio_sections(scene)
    visual = visual.rstrip()
    visual_end = len(visual)
    structured = _VISUAL_LABEL.match(visual)
    if not structured and not supplied_audio:
        return "\n\n".join(part for part in (direction, scene) if part.strip())

    if supplied_audio and not structured:
        action = visual.strip()
        if not action.startswith("[Shot 1]"):
            action = f"[Shot 1] {action}".rstrip()
        visual = f"integrated_multimodal_description: {action}"
    if direction and not re.search(r"(?<!\w)" + re.escape(direction) + r"(?!\w)", visual):
        visual = f"{visual} {direction}"
    if not supplied_audio:
        return visual + scene[visual_end:]

    music = next((value or "N/A" for key, value in audio_fields if key == "non_diegetic_music"), "N/A")
    return f"{visual}\n\noverall_soundscape: N/A\n\nnon_diegetic_music: {music}"


def timed_shot_prompt(descriptions, frame_offsets, global_prompt, *, supplied_audio, continuations=(), compact_shots=()):
    """Compile scene descriptions on the local 24 FPS render clock."""
    if len(descriptions) == 1 and not supplied_audio:
        return generation_prompt(descriptions[0], global_prompt, supplied_audio=supplied_audio)
    direction = global_prompt.strip()
    repeated_direction = re.compile(r"(?<!\w)" + re.escape(direction) + r"(?!\w)") if direction else None
    shots = []
    audio = {}
    header = "integrated_multimodal_description:"
    preamble = ""
    shot_number = 1
    for index, (text, frame) in enumerate(zip(descriptions, frame_offsets, strict=True)):
        visual, fields = _split_audio_sections(text)
        label = _SHOT_VISUAL.search(visual)
        if label:
            if index == 0:
                preamble = visual[:label.start()].strip()
                if repeated_direction:
                    preamble = repeated_direction.sub("", preamble).strip()
                header = label[0].strip()
            visual = visual[label.end():]
        if repeated_direction:
            visual = repeated_direction.sub("", visual)
        generated = isinstance(text, AnalyzedMotionDirection) or bool(compact_shots and compact_shots[index])
        if len(descriptions) == 1 and not generated:
            # A manual prompt can already contain its own shot sequence and timestamps.
            visual = re.sub(r"^\s*\[shot\s*1\]\s*", "", visual, count=1, flags=re.IGNORECASE).strip()
        else:
            visual = _SHOT_CUE.sub("", visual).strip()
        if supplied_audio:
            visual = visual.replace(_VOCAL_CUE, "").strip()
            if generated:
                visual = compact_shot_observation(visual, getattr(text, "camera", ()))
            if visual.rstrip(".").casefold() != "black screen" and (index or _VOCAL_CUE not in direction):
                visual = _append_instruction(visual, _VOCAL_CUE)
        if index == 0:
            if supplied_audio:
                shots.append(f"[Shot 1] {_append_instruction(direction, visual)}".rstrip())
            else:
                shared = f"Use this direction throughout all shots. {direction}" if direction else ""
                shots.append(" ".join(x for x in ("[Shot 1]", visual, shared) if x))
        else:
            milliseconds = round(frame * 1000 / H3_FPS)
            minute, rest = divmod(milliseconds, 60000)
            second, fraction = divmod(rest, 1000)
            stamp = f"{minute:02}:{second:02}.{fraction:03}"
            if continuations and continuations[index]:
                cue = f"At {stamp}, in the same continuous shot,"
            else:
                shot_number += 1
                cue = f"[Shot {shot_number}] At {stamp}, the shot cuts."
            shots.append(f"{cue} {visual}".rstrip())
        for name, value in fields:
            entries = audio.setdefault(name, [])
            if value and value.upper() != "N/A" and value not in entries:
                entries.append(value)
    sections = [preamble] if preamble else []
    sections.append(header + " " + "\n".join(shots))
    if supplied_audio:
        audio["overall_soundscape"] = []
    for label in _AUDIO_ORDER:
        if label in audio or supplied_audio:
            entries = audio.get(label, [])
            sections.append(f"{label}: {' '.join(entries) or 'N/A'}")
    return "\n\n".join(sections)


def prompt_items(value):
    result = []

    def collect(item):
        if isinstance(item, (list, tuple)):
            for child in item:
                collect(child)
        elif isinstance(item, str):
            result.extend(line.strip() for line in item.splitlines() if line.strip())

    collect(value)
    return result or [""]


def segment_prompt(prompts, prompt_index, first_part_prompt="", plan=None, task=None):
    if task is not None and "prompt_override" in task:
        override = task["prompt_override"]
        if not isinstance(override, str) or not override.strip():
            raise ValueError("Part prompt override must be nonblank text.")
        return override
    if plan is not None and "reviewed_prompts" in plan:
        return plan["reviewed_prompts"][prompt_index]
    lines = prompt_items(prompts)
    selected = lines[prompt_index] if 0 <= prompt_index < len(lines) else lines[0]
    opening = bool(first_part_prompt.strip())
    if task is not None and opening and "image_part_directions" in plan:
        directions = plan["image_part_directions"]
        owner = task["source_image_index"]
        direction = directions[(owner - 1) % len(directions)] if owner > 0 and directions else first_part_prompt
        # Image changes and capacity splits inside an image interval retain the
        # matching scene direction. Older saved plans keep their prior contract.
        return f"{selected.rstrip()} {' '.join(direction.split())}".strip()
    if task is not None:
        cut = task_uses_intentional_camera_cut(plan, task)
        opening = opening and task["source_image_index"] == 0 and not cut
        if cut:
            selected = f"{selected.rstrip()} {technical_cut_prompt_for_task(plan, task)}".strip()
    if opening:
        selected = f"{selected.rstrip()} {' '.join(first_part_prompt.split())}".strip()
    return selected
