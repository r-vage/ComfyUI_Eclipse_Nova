"""Plan, review and dispatch a single disk-backed video render loop."""
from comfy_api.latest import io

from ..core import CATEGORY
from ..core.h3_guidance_template import load_template, template_revision
from ..core.image_helpers import flatten_images, unwrap_value
from ..core.loop import missing_input
from ..core.minimax_h3_clips import CLIP_PLAN_TYPE, clip_at, clip_conditioning
from ..core.minimax_h3_prompts import segment_prompt
from ..core.video_scene_transitions import TRANSITIONS_TYPE
from ..core.video_source_guidance import (
    AUDIO_MODELS,
    GUIDANCE_TYPE,
    GUIDE_AUDIO,
    GUIDED_MODELS,
    H3_VIDEO,
    MODEL_AUDIO,
)
from ..core.video_timeline import (
    AUTO_SHOT_TIMINGS,
    DEFAULT_GAP_SEARCH_SECONDS,
    DURATIONS,
    GUIDES,
    IMAGE_ASSIGNMENTS,
    MAX_GROUP_SECONDS,
    MIN_GROUP_SECONDS,
    MODEL_BRANCH,
    NATIVE_MODES,
    NATIVE_SOURCE_AUDIO,
    SHOT_MODES,
    TIMELINE_MODELS,
    TIMELINE_TYPE,
    WRITER_MODES,
    model_path,
    plan_timeline,
)
from ..core.wan_timeline import WAN_KIND, resolve_wan_part, wan_motion_frames, wan_parts

_CATEGORY = CATEGORY.MAIN.value + CATEGORY.VIDEO_TIMELINE.value


def _optional_prompts(values):
    # A bypassed socket can produce [None]. An active writer returning [] still
    # needs the usual prompt-count diagnostic.
    return None if missing_input(values) else values


class RvVideo_TimelineAudio(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Timeline Audio [Eclipse Nova]", display_name="Video Timeline Audio",
            category=_CATEGORY, inputs=[io.Combo.Input("source", options=[
                "Recording or video", "Recording", "Reference video", "Isolated vocals", "None"]),
                io.Audio.Input("recording", optional=True, lazy=True), io.Video.Input("video", optional=True, lazy=True),
                io.Audio.Input("vocals", optional=True, lazy=True)], outputs=[io.Audio.Output("audio")],
                hidden=[io.Hidden.dynprompt, io.Hidden.unique_id])

    @classmethod
    def check_lazy_status(cls, source, **values):
        fields = {"Recording or video": ("recording", "video"), "Recording": ("recording",),
                  "Reference video": ("video",), "Isolated vocals": ("vocals",), "None": ()}
        connected = cls.hidden.dynprompt.get_node(cls.hidden.unique_id)["inputs"]
        return [key for key in fields[source] if key in connected and values.get(key) is None]

    @classmethod
    def execute(cls, source, recording=None, video=None, vocals=None):
        if source in ("Recording or video", "Recording") and recording is not None:
            return io.NodeOutput(recording)
        if source in ("Recording or video", "Reference video") and video is not None:
            from ..core.video_stream import video_frame_source

            track = video_frame_source(video)
            if track.has_audio and getattr(video, "eclipse_source_has_audio", True):
                return io.NodeOutput(track.audio())
        return io.NodeOutput(vocals if source == "Isolated vocals" else None)


class RvVideo_TimelinePlanner(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Timeline Planner [Eclipse Nova]", display_name="Video Timeline Planner",
            category=_CATEGORY, is_input_list=True,
            inputs=[io.Combo.Input("model", options=list(TIMELINE_MODELS)), io.Combo.Input("duration_source", options=list(DURATIONS)),
                    io.Float.Input("seconds", default=5, min=-1, max=86400, step=0.1,
                                   tooltip="With reference video, keep up to this many seconds per clip or in total. Use −1 for the available footage."),
                    io.Combo.Input("guidance", options=list(GUIDES),
                                   tooltip="Native H3 and H3 lip-sync use this image mode. InfiniteTalk uses one image per scene. For video-to-video choose the driving control on Video Source Guidance."),
                    io.Int.Input("h3_capacity", default=362, min=124, max=362, step=17),
                    io.Int.Input("wan_context", default=81, min=5, max=4097, step=4),
                    io.Int.Input("wan_overlap", default=9, min=1, max=33,
                                 tooltip="Motion frames carried into each WAN extension. An early cut uses a shorter available motion tail until enough frames have accumulated."),
                    io.Float.Input("opening_warmup", default=0., min=0., max=10., step=.1,
                                   tooltip="Hidden opening seconds for H3 endpoint guidance and H3 video to video. Video to video holds the opening source pose until the visible footage starts."),
                    io.Float.Input("warmup", default=0., min=0., max=10., step=.1,
                                   tooltip="Hidden seconds for later H3 renders or WAN scene transitions. H3 video to video carries the preceding motion across technical splits and holds the incoming pose at a new shot."),
                    io.Int.Input("skip_tail_frames", default=0, min=0, max=4096,
                                 tooltip="Skip a final technical continuation retaining at most this many visible frames. Zero preserves full duration."),
                    io.String.Input("global_prompt", default="", multiline=True),
                    io.String.Input("scene_prompts", optional=True, force_input=True),
                    io.String.Input("cut_times", default="", tooltip="Comma-separated cut times in source seconds when using video, otherwise in output seconds."),
                    io.Video.Input("reference_video", optional=True), io.Image.Input("images", optional=True),
                    io.Audio.Input("timing_audio", optional=True, lazy=True, tooltip="Duration for Audio track length. Native H3 can also use this track for automatic quiet-gap timing when there is no final soundtrack."),
                    io.Audio.Input("conditioning_audio", optional=True, lazy=True, tooltip="Native H3 with source audio locks this recording to each part. An empty track lets H3 generate audio. Lip-sync and source-guided H3/LTX also use this input for audio guidance."),
                    io.Audio.Input("soundtrack", optional=True, lazy=True, tooltip="Final recording. A short excerpt repeats to fit. Generate model audio in Video Source Guidance uses the H3/LTX model's own sound."),
                    io.String.Input("analysis_opening", optional=True, force_input=True,
                                    tooltip="Separate first direction from Scene Analysis to H3. A Wildcard Processor list already begins at scene 1."),
                    io.Combo.Input("image_assignment", optional=True, options=list(IMAGE_ASSIGNMENTS), default=IMAGE_ASSIGNMENTS[0],
                                   tooltip="Per source clip keeps one image across its video cuts or with all story prompts written for that still. Leave cut times empty for automatic story timing. The other options advance, cycle or distribute images over time at scene cuts. H3 First and last pairs consecutive scene images."),
                    io.Combo.Input("shot_mode", display_name="H3 shot mode", optional=True, options=list(SHOT_MODES), default=SHOT_MODES[0],
                                   tooltip="Separate at cuts starts a render at each cut. Group timed shots combines shots up to the max group duration and available render capacity. Image changes and playlist joins start a new group. H3 interprets internal cut times. WAN uses its own transitions."),
                    io.Custom(TRANSITIONS_TYPE).Input("transitions", optional=True, tooltip="Optional outgoing shot, prompt and picture settings from Video Transition to Next."),
                    io.Float.Input("max_group_seconds", display_name="Max group duration (s)", optional=True,
                                   default=MAX_GROUP_SECONDS, min=MIN_GROUP_SECONDS, max=MAX_GROUP_SECONDS, step=0.01,
                                   tooltip="Group timed shots only. Maximum visible seconds per H3 render, rounded down to whole frames at 24 FPS. Groups end at cuts when possible. A longer shot continues with its own prompt. Hidden warmup and padding use render capacity separately."),
                    io.Combo.Input("automatic_shot_timing", display_name="Automatic shot timing", optional=True,
                                   options=list(AUTO_SHOT_TIMINGS), default=AUTO_SHOT_TIMINGS[0],
                                   tooltip="Without a reference video or explicit cuts, keep evenly spaced shots, or switch at the start of a quiet gap or when activity resumes. Unmatched switches keep their even target. Connect isolated vocals to Activity audio to follow pauses in singing."),
                    io.Float.Input("quiet_search_seconds", display_name="Quiet-gap search (s)", optional=True,
                                   default=DEFAULT_GAP_SEARCH_SECONDS, min=0, max=30, step=0.1,
                                   tooltip="Seconds on either side of each automatic target to search. A gap needs at least 0.5 s of low activity and 0.2 s of resumed activity."),
                    io.Audio.Input("activity_audio", display_name="Activity audio", optional=True, lazy=True,
                                   tooltip="Optional timing guide, such as isolated vocals aligned to the same excerpt. Used only for automatic quiet-gap timing. With this disconnected, lip-sync uses Conditioning track and Native H3 uses Final soundtrack or Duration track."),
                    io.Custom(GUIDANCE_TYPE).Input("source_guidance", optional=True, lazy=True,
                        tooltip="Video-to-video guide type, part duration and control adapters. Connect Video Source Guidance or use automatic defaults."),
                    io.Combo.Input("writer_mode", display_name="Scene writer output", optional=True, options=list(WRITER_MODES), default=WRITER_MODES[0],
                                   tooltip="Add target appearance pairs each still's appearance with the motion and cuts already planned. Use Appearance Description in Smart LM. Model default writes complete shots for Native H3, H3 lip-sync and WAN InfiniteTalk. Video-to-video always adds target appearance.")],
            outputs=[io.Custom(TIMELINE_TYPE).Output("timeline"), io.String.Output("scene_prompts", is_output_list=True,
                         tooltip="Initial generation text per scene or H3 shot group, in review order."),
                     io.Image.Output("scene_images", is_output_list=True, tooltip="One assigned image per original shot, paired with description_prompts."), io.String.Output("report"),
                     io.Int.Output("total_frames"), io.Float.Output("fps"), io.Float.Output("duration"),
                     io.String.Output("model_family", tooltip="Selected render family for shared model settings."),
                     io.String.Output("description_prompts", is_output_list=True,
                                      tooltip="Scene-only requests for the optional prompt writer. Global direction is applied at final prompt review.")],
            hidden=[io.Hidden.dynprompt, io.Hidden.unique_id])

    @classmethod
    def fingerprint_inputs(cls, model=None, **_):
        # A linked model selector is unresolved when ComfyUI checks cached inputs.
        if missing_input(model) or unwrap_value(model) == H3_VIDEO:
            return template_revision(load_template())
        return None

    @classmethod
    def check_lazy_status(cls, model, duration_source, timing_audio=None, conditioning_audio=None,
                          automatic_shot_timing=None, quiet_search_seconds=None, reference_video=None, cut_times=None,
                          soundtrack=None, scene_prompts=None, analysis_opening=None, images=None, activity_audio=None,
                          source_guidance=None, **_):
        requested = []
        # ComfyUI passes (None,) for a pending link on a list-input node.
        family = unwrap_value(model)
        connected = cls.hidden.dynprompt.get_node(cls.hidden.unique_id)["inputs"]
        if (family in GUIDED_MODELS and "source_guidance" in connected and missing_input(source_guidance)
                and not isinstance(source_guidance, list)):
            # Its audio mode determines which upstream recordings are actually required.
            return ["source_guidance"]
        native = family in NATIVE_MODES or family in GUIDED_MODELS
        audio_mode = (unwrap_value(source_guidance).get("audio_mode")
                      if family in AUDIO_MODELS and not missing_input(source_guidance) else None)
        gap_timing = (unwrap_value(automatic_shot_timing, AUTO_SHOT_TIMINGS[0]) != AUTO_SHOT_TIMINGS[0]
                      and unwrap_value(quiet_search_seconds, DEFAULT_GAP_SEARCH_SECONDS) > 0
                      and missing_input(reference_video) and (missing_input(cut_times) or not unwrap_value(cut_times, "").strip())
                      and (len(_optional_prompts(scene_prompts) or ()) + bool(unwrap_value(analysis_opening)) > 1
                           or len(flatten_images(images)) > 1))
        pending_soundtrack = ("soundtrack" in connected and missing_input(soundtrack) and not isinstance(soundtrack, list)
                              and audio_mode != MODEL_AUDIO)
        if pending_soundtrack:
            requested.append("soundtrack")
        pending_stem = ("activity_audio" in connected and missing_input(activity_audio)
                        and not isinstance(activity_audio, list))
        if gap_timing and pending_stem:
            requested.append("activity_audio")
        use_timing_track = (gap_timing and native and not pending_stem and not pending_soundtrack
                            and missing_input(activity_audio) and missing_input(soundtrack))
        if (missing_input(timing_audio) and not isinstance(timing_audio, list)
                and (unwrap_value(duration_source) == DURATIONS[1] or use_timing_track)):
            requested.append("timing_audio")
        if ((not native or audio_mode == GUIDE_AUDIO or family == NATIVE_SOURCE_AUDIO)
                and missing_input(conditioning_audio) and not isinstance(conditioning_audio, list)):
            requested.append("conditioning_audio")
        return [name for name in requested if name in connected]

    @classmethod
    def execute(cls, scene_prompts=None, images=None, analysis_opening=None, **inputs):
        opening = unwrap_value(analysis_opening)
        directions = ([opening] if opening else []) + list(_optional_prompts(scene_prompts) or ())
        timeline = plan_timeline(**{k: unwrap_value(v) for k, v in inputs.items()},
                                 scene_prompts=directions, images=images)
        plan = timeline.plan
        family = model_path(plan)
        frames = flatten_images(images)
        total, fps = (plan.total_frames, 24) if family in NATIVE_MODES else (plan["total_frames"], plan["fps"])
        # A blank request activates SmartLLM's original-story mode. When the user
        # supplied only global direction, ask for composition without exposing it.
        composition = "Describe only the starting composition supported by the available reference."
        shots = timeline.description_scenes
        descriptions = [s.direction or (composition if timeline.global_prompt.strip() else "") for s in shots]
        return io.NodeOutput(timeline, [s.prompt for s in timeline.scenes],
                             [frames[s.image] for s in shots if s.image is not None],
                             timeline.report, total, float(fps), total / fps, family, descriptions)


class RvVideo_TimelineGenerationPrompts(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Timeline Generation Prompts [Eclipse Nova]", display_name="Video Timeline Generation Prompts",
            category=_CATEGORY, is_input_list=True,
            inputs=[
                io.Custom(TIMELINE_TYPE).Input("timeline"),
                io.String.Input("descriptions", optional=True, force_input=True,
                                tooltip="One text per planned shot, in display order. Set Story clips to 1 on a SmartLLM writer after the planner. Leave disconnected to use the original scene directions."),
                io.String.Input("sound_description", optional=True, force_input=True,
                                tooltip="Native H3 and H3 video to video. Enter ambient sound as plain text, or use overall_soundscape: and non_diegetic_music: on separate lines. Each filled section overrides the corresponding scene audio after the visuals."),
                io.String.Input("writer_results", optional=True, force_input=True, lazy=True,
                                tooltip="From Video Timeline Writer Inputs via Smart LM. With Add target appearance or video-to-video, each picture description accompanies its planned shots. A full scene writer supplies one replacement per shot."),
            ],
            outputs=[io.String.Output("prompts", is_output_list=True)],
            description="Place the global direction before the scene action. Native H3 preserves the writer's visual heading and shot cue when present. A plain single shot stays in prose. Soundscape and music follow the visuals. Grouped H3 lip-sync condenses long generated motion descriptions and cues vocal articulation in each performance shot. Its soundscape is N/A.")

    @classmethod
    def check_lazy_status(cls, timeline, descriptions=None, **inputs):
        # A pending link on a list-input node is (None,). A resolved, muted writer can return [None].
        pending = inputs.get("writer_results", ())
        if not missing_input(pending) or isinstance(pending, list):
            return []
        draft = unwrap_value(timeline)
        if draft.uses_appearance_writer:
            if not draft.target_image_indices:
                return []
        elif _optional_prompts(descriptions) is not None:
            return []
        return ["writer_results"]

    @classmethod
    def execute(cls, timeline, descriptions=None, sound_description=None, writer_results=None):
        return io.NodeOutput(unwrap_value(timeline).generation_prompts(
            _optional_prompts(descriptions), sound_description=unwrap_value(sound_description) or "",
            writer_results=_optional_prompts(writer_results)))


class RvVideo_TimelineIO(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Timeline I/O [Eclipse Nova]", display_name="Video Timeline I/O",
            category=_CATEGORY, is_input_list=True,
            inputs=[io.Custom(TIMELINE_TYPE).Input("timeline"), io.String.Input("reviewed_prompts", force_input=True),
                    io.AnyType.Input("timing_review", optional=True,
                                     tooltip="Wait for the enabled transcript timing preview before starting a new run.")],
            outputs=[io.Custom(TIMELINE_TYPE).Output("timeline"), io.Audio.Output("soundtrack"),
                     io.Audio.Output("conditioning_audio")])

    @classmethod
    def execute(cls, timeline, reviewed_prompts, timing_review=None):
        reviewed = unwrap_value(timeline).reviewed(reviewed_prompts)
        return io.NodeOutput(reviewed, reviewed.soundtrack, reviewed.guide)


class RvVideo_TimelineSelect(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Timeline Select [Eclipse Nova]", display_name="Video Timeline Select",
            category=_CATEGORY, description="Request only the branch selected by the current or restored render plan.",
            inputs=[io.AnyType.Input("plan", tooltip="Resolved render plan or model_family from Video Timeline Planner or Load Video Run."), *[io.AnyType.Input(k, optional=True, lazy=True)
                                               for k in ("native", "segmented", "wan", "guided")]],
            outputs=[io.AnyType.Output("value")], hidden=[io.Hidden.dynprompt, io.Hidden.unique_id])

    @classmethod
    def check_lazy_status(cls, plan, **values):
        key = MODEL_BRANCH[model_path(plan)]
        connected = cls.hidden.dynprompt.get_node(cls.hidden.unique_id)["inputs"]
        if key not in connected:
            raise ValueError(f"Connect or enable the {model_path(plan)} input of Video Timeline Select.")
        return [key] if values.get(key) is None else []

    @classmethod
    def execute(cls, plan, native=None, segmented=None, wan=None, guided=None):
        branches = {"native": native, "segmented": segmented, "wan": wan, "guided": guided}
        return io.NodeOutput(branches[MODEL_BRANCH[model_path(plan)]])


class RvVideo_TimelineNativeConditioning(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Timeline Native Conditioning [Eclipse Nova]",
            display_name="Video Timeline Native Conditioning", category=CATEGORY.MAIN.value + CATEGORY.MINIMAX.value,
            inputs=[io.Custom(CLIP_PLAN_TYPE).Input("plan"), io.Int.Input("index", force_input=True),
                    io.Clip.Input("clip"), io.Vae.Input("vae"), io.Int.Input("width", force_input=True),
                    io.Int.Input("height", force_input=True), io.Image.Input("images", optional=True),
                    io.Video.Input("previous", optional=True, tooltip="The retained parts supply motion and generated sound for a continued shot."),
                    io.Vae.Input("audio_vae", optional=True, tooltip="Encodes the conditioning track for Native H3 with source audio. Also carries generated sound across a motion-guided join when no soundtrack or guide is selected."),
                    io.AnyType.Input("reference_mode", optional=True)],
            outputs=[io.Conditioning.Output("positive"), io.Latent.Output("latent"),
                     io.Int.Output("keep_frames"), io.Int.Output("crop_start")])

    @classmethod
    def execute(cls, plan, index, clip, vae, width, height, images=None, previous=None,
                audio_vae=None, reference_mode="first_and_last"):
        positive, latent, keep, _ = clip_conditioning(plan, index, clip, vae, width, height, 0,
                                                     reference_mode, images, audio_vae, previous)
        return io.NodeOutput(positive, latent, keep, clip_at(plan, index).crop_start)


class RvVideo_TimelineWanStep(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Timeline WAN Step [Eclipse Nova]", display_name="Video Timeline WAN Step",
            category=CATEGORY.MAIN.value + CATEGORY.VIDEO_WAN.value,
            inputs=[io.Custom(WAN_KIND).Input("plan"), io.Int.Input("index", force_input=True),
                    io.Image.Input("images"), io.AnyType.Input("previous", optional=True),
                    io.Combo.Input("blend_mode", options=["linear", "pyramid"])],
            outputs=[io.Image.Output("start_image"), io.Image.Output("motion_tail"), io.Int.Output("keep_frames"),
                     io.Int.Output("crop_start"), io.Int.Output("audio_start"), io.Int.Output("context_length"),
                     io.Int.Output("motion_frame_count"), io.String.Output("prompt")])

    @classmethod
    def execute(cls, plan, index, images, previous=None, blend_mode="linear"):
        step = resolve_wan_part(plan, index, images, previous, blend_mode)
        part = wan_parts(plan)[index]
        motion_frames = wan_motion_frames(part["start_frame"], plan["overlap_frames"])
        return io.NodeOutput(*step, plan["context_length"], motion_frames,
                             segment_prompt("", part["image_index"], plan=plan, task=part))
