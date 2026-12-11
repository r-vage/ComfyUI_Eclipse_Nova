# Shared final text resolution for conditioning and saved-part prompt review.
import re

from .h3_guidance_template import load_template, validate_template
from .minimax_h3_segment_plan import (
    H3_FPS,
    task_uses_intentional_camera_cut,
    technical_cut_prompt_for_task,
)
from .scene_motion_text import AnalyzedMotionDirection, compact_shot_observation

_AUDIO_LABEL = re.compile(r"^[ \t]*(overall_soundscape|non_diegetic_music)[ \t]*:[ \t]*", re.MULTILINE | re.IGNORECASE)
_AUDIO_ORDER = ("overall_soundscape", "non_diegetic_music")
_SHOT_VISUAL = re.compile(r"^[ \t]*(?:integrated_multimodal_description|detailed_description)[ \t]*:", re.MULTILINE | re.IGNORECASE)
_FIRST_SHOT = re.compile(r"^\[shot\s*1\]\s*", re.IGNORECASE)
_SHOT_CUE = re.compile(r"\[shot\s*\d+\](?:\s*At\s+\d+:\d{2}(?:\.\d+)?\s*,?\s*(?:the shot cuts\.\s*)?)?\s*", re.IGNORECASE)
_REFERENCE_DEFINITIONS = re.compile(r"^[ \t]*subject_definitions[ \t]*:", re.MULTILINE | re.IGNORECASE)
_REFERENCE_SHOT = re.compile(r"(?:^|(?<=[.!?\]]))\s*(\[shot[ \t]*\d+\](?:[ \t]+At \d+:\d{2}(?:\.\d+)?, the shot cuts\.)?)",
                             re.MULTILINE | re.IGNORECASE)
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
    audio = dict(existing) | overrides
    sections = [visual] if visual else []
    sections.extend(f"{key}: {audio[key] or 'N/A'}" for key in _AUDIO_ORDER if key in audio)
    return "\n\n".join(sections)


def reference_motion_prompt(prompt, *, pictured, outlines=False, video_reference=True, audio_reference=False, template=None):
    """Bind the motion donor and the target across the shots of a Ref2VA render."""
    visual, audio = _split_audio_sections(prompt)
    if _REFERENCE_DEFINITIONS.search(visual):
        return prompt  # A fully authored Ref2VA prompt owns its subject labels.
    if not (pictured or video_reference or audio_reference):
        return prompt
    if template is None:
        template = load_template()
    if not (video_reference or audio_reference):
        # A ControlNet supplies motion separately. Keep the plain visual prompt and any audio sections.
        directions = template["control_guidance"]["picture"].strip()
        if not directions or directions in visual:
            return prompt
        body = _append_instruction(visual.rstrip(), directions)
        return "\n\n".join(part for part in (body, prompt[len(visual):].strip()) if part)
    body = _SHOT_VISUAL.sub("", visual, count=1).strip()
    roles = template["subject_definitions"]
    rules = template["retention_analysis"]
    actions = template["detailed_description"]
    definitions, retention = [], []
    if pictured:
        definitions.append(roles["picture"])
        retention.extend((rules["subject"], rules["background"]))
        summary = template["summary"]["picture"]
        action = actions["picture_video" if video_reference else "picture_control"]
    else:
        summary = template["summary"]["video" if video_reference else "audio"]
        action = actions["video" if video_reference else "control"]
    if video_reference:
        definitions.append(roles["outlines" if outlines else "video"])
        retention.append(rules["video"])
    if audio_reference:
        definitions.append(roles["audio"])
        retention.append(rules["audio"])
        action = " ".join(filter(None, (action, actions["audio"])))
    body, shots = _REFERENCE_SHOT.subn(lambda cue: f"\n{cue[1]} {action}".rstrip(), body)
    body = body.strip()
    if not shots:
        body = _append_instruction(body, action)
    sections = ["subject_definitions:\n" + "\n".join(filter(None, definitions)), "summary:\n" + summary,
                "retention_analysis:\n" + "\n".join(filter(None, retention)), "detailed_description:\n" + body]
    if audio:
        sections.append(prompt[len(visual):].strip())
    return "\n\n".join(sections)


def _direction_pattern(direction):
    if not direction:
        return None
    # Move a standalone instruction, keeping matching words inside the scene description.
    end = r"(?!\w)" if direction.endswith((".", "!", "?")) else r"(?=[ \t]*(?:\n|$))"
    return re.compile(r"(?:^|(?<=[.!?:\]]))[ \t]*" + re.escape(direction) + end, re.MULTILINE)


def _visual_prompt(visual, direction, *, native, supplied_audio):
    """Place the direction before the action, inside any supplied visual heading and shot cue."""
    label = _SHOT_VISUAL.search(visual)
    action = (visual[label.end():] if label else visual).strip()
    first = _FIRST_SHOT.match(action)
    if first:
        action = action[first.end():]
    if native and not label and not first and not _SHOT_CUE.search(action):
        separator = " " if direction.endswith((".", "!", "?")) else "\n\n"
        return separator.join(part for part in (direction, action) if part)
    if not label and not first and not supplied_audio:
        return "\n\n".join(part for part in (direction, visual) if part.strip())

    header = visual[:label.end()] if label else ""
    shot = first[0].rstrip() if first else ""
    if supplied_audio and not label:
        header = "integrated_multimodal_description:"
        shot = shot or "[Shot 1]"
    return " ".join(part for part in (header, shot, _append_instruction(direction, action)) if part)


def generation_prompt(scene, global_prompt, *, supplied_audio, native=False, appearance=""):
    """Assemble the editable prompt after scene observation and optional rewriting."""
    direction = global_prompt.strip()
    visual, audio_fields = _split_audio_sections(scene)
    visual_end = len(visual.rstrip())
    visual = visual[:visual_end]
    repeated = _direction_pattern(direction)
    if repeated:
        visual = repeated.sub("", visual)
    visual = _visual_prompt(visual, _append_instruction(direction, appearance), native=native, supplied_audio=supplied_audio)
    if not supplied_audio:
        suffix = scene[visual_end:]
        if audio_fields and not visual_end and visual:
            suffix = "\n\n" + suffix.lstrip()
        return visual + suffix

    music = next((value or "N/A" for key, value in audio_fields if key == "non_diegetic_music"), "N/A")
    return f"{visual}\n\noverall_soundscape: N/A\n\nnon_diegetic_music: {music}"


def add_picture_appearance(prompt, description):
    """Keep the still's appearance with the reference definitions or in the plain visual direction."""
    appearance = " ".join(description.split())
    definitions = _REFERENCE_DEFINITIONS.search(prompt)
    if definitions:
        pos = definitions.end()
        return f"{prompt[:pos]}\n<Picture 1> appearance: {appearance}{prompt[pos:]}"
    return generation_prompt(prompt, appearance, supplied_audio=False, native=True)


def preview_reference_prompt(template, guide, pictured, audio, shot_text):
    """Assemble an unsaved editor draft with the same formatter used for H3 conditioning."""
    validate_template(template)
    if guide not in ("video", "outlines", "control") or type(pictured) is not bool or type(audio) is not bool:
        raise ValueError("Choose valid guide, target picture and conditioning audio options for the preview.")
    if not isinstance(shot_text, str) or len(shot_text) > 8192 or "\0" in shot_text:
        raise ValueError("Use up to 8192 characters of plain text for the shot preview.")
    # Each shot can repeat a visual instruction and an audio instruction from the draft.
    actions = template["detailed_description"]
    longest_action = max(map(len, actions.values())) + (len(actions["audio"]) if audio else 0)
    if len(_REFERENCE_SHOT.findall(shot_text)) * longest_action > 2 * 1024 * 1024:
        raise ValueError("The expanded preview is too large. Shorten the shot instructions or preview fewer shots.")
    shot = generation_prompt(shot_text, "", supplied_audio=False, native=True)
    return {"prompt": reference_motion_prompt(shot, pictured=pictured, outlines=guide == "outlines",
                                              video_reference=guide != "control", audio_reference=audio,
                                              template=template)}


def timed_shot_prompt(descriptions, frame_offsets, global_prompt, *, supplied_audio, continuations=(), compact_shots=(), appearance=""):
    """Compile scene descriptions on the local 24 FPS render clock."""
    if len(descriptions) == 1 and not supplied_audio:
        return generation_prompt(descriptions[0], global_prompt, supplied_audio=False, native=True, appearance=appearance)
    direction = global_prompt.strip()
    repeated_direction = _direction_pattern(direction)
    shots = []
    audio = {}
    continuous_take = not supplied_audio and bool(continuations) and all(continuations[1:])
    header = "" if continuous_take else "integrated_multimodal_description:"
    opening_cue = "[Shot 1]"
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
        if index == 0 and continuous_take:
            # Timed beats within one take can use the writer's opening format.
            first = _FIRST_SHOT.match(visual.lstrip())
            opening_cue = first[0].rstrip() if first else ""
        if repeated_direction:
            visual = repeated_direction.sub("", visual)
        generated = isinstance(text, AnalyzedMotionDirection) or bool(compact_shots and compact_shots[index])
        if len(descriptions) == 1 and not generated:
            # A manual prompt can already contain its own shot sequence and timestamps.
            visual = _FIRST_SHOT.sub("", visual.lstrip(), count=1).strip()
        else:
            visual = _SHOT_CUE.sub("", visual).strip()
        if supplied_audio:
            visual = visual.replace(_VOCAL_CUE, "").strip()
            if generated:
                visual = compact_shot_observation(visual, getattr(text, "camera", ()))
            if visual.rstrip(".").casefold() != "black screen" and (index or _VOCAL_CUE not in direction):
                visual = _append_instruction(visual, _VOCAL_CUE)
        if index == 0:
            shots.append(" ".join(part for part in (opening_cue, visual) if part))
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
    body = " ".join(part for part in (header, "\n".join(shots)) if part)
    visual = "\n\n".join(part for part in (preamble, body) if part)
    sections = [_visual_prompt(visual, _append_instruction(direction, appearance), native=not supplied_audio, supplied_audio=supplied_audio)]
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
