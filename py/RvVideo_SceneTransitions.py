from comfy_api.latest import io

from ..core import CATEGORY
from ..core.image_blending import BLEND_MODES
from ..core.video_scene_transitions import (
    PICTURE_PLACEMENTS,
    SHOT_CHANGES,
    TRANSITIONS_TYPE,
    transition_settings,
)
from ..core.video_transitions import render_scene_transitions

_CATEGORY = CATEGORY.MAIN.value + CATEGORY.VIDEO_SCENE.value


class RvVideo_TransitionToNext(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="Video Transition to Next [Eclipse Nova]", display_name="Video Transition to Next", category=_CATEGORY,
            description="Choose how a scene leads into the next. Chain additional nodes for individual outgoing scenes.",
            inputs=[
                io.Int.Input("after_scene", display_name="After scene", default=0, min=0, max=1000000,
                             tooltip="0 sets the default. 1 selects the transition from scene 1 to scene 2."),
                io.Combo.Input("shot", display_name="Shot", options=list(SHOT_CHANGES), default="Cut",
                               tooltip="Continue shot carries motion across compatible H3 parts. Continue within source starts a fresh shot when the assigned picture or reference clip changes. Native H3 can also continue generated sound with the audio VAE connected. Lip-sync preserves source-video edits."),
                io.Int.Input("previous_prompt", display_name="Previous prompt influence (%)", default=0, min=0, max=100,
                             tooltip="20 mixes 20% of the previous reviewed prompt with 80% of the new one in its first render."),
                io.Combo.Input("picture", display_name="Picture transition", options=["cut", *BLEND_MODES], default="cut"),
                io.Float.Input("seconds", display_name="Picture transition seconds", default=0.5, min=0, max=60, step=0.1),
                io.Custom(TRANSITIONS_TYPE).Input("previous", optional=True, tooltip="Connect another Transition to Next to add an override."),
                io.Custom("PIPE").Input("image_timeline", optional=True,
                                        tooltip="Inherit Blend to next on changes of assigned image. An explicit scene override takes precedence."),
                io.Boolean.Input("reset_prompt_on_source_change", display_name="Reset influence on source change",
                                 optional=True, default=False, tooltip="Use only the incoming H3 prompt when the assigned picture changes or another reference video clip starts. The selected percentage resumes within that source. Motion and picture effects follow their own settings."),
                io.Combo.Input("picture_placement", display_name="Picture transitions at", options=list(PICTURE_PLACEMENTS),
                               optional=True, default=PICTURE_PLACEMENTS[0],
                               tooltip="Source changes only applies the picture effect when the assigned image changes or another input video clip begins. Every scene boundary also applies it at cuts within the same source."),
            ],
            outputs=[io.Custom(TRANSITIONS_TYPE).Output("transitions")],
        )

    @classmethod
    def execute(cls, after_scene, shot, previous_prompt, picture, seconds, previous=None, image_timeline=None,
                reset_prompt_on_source_change=False, picture_placement=PICTURE_PLACEMENTS[0]):
        return io.NodeOutput(transition_settings(after_scene, shot, previous_prompt, picture, seconds, previous,
                                                 image_timeline, reset_prompt_on_source_change=reset_prompt_on_source_change,
                                                 picture_placement=picture_placement))


class RvVideo_ApplySceneTransitions(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="Apply Video Timeline Transitions [Eclipse Nova]", display_name="Apply Video Timeline Transitions",
            category=_CATEGORY, description="Apply the planned picture transitions to the assembled or loaded output.",
            inputs=[io.AnyType.Input("source"), io.Custom("PIPE").Input("context", optional=True,
                      tooltip="The caption_context from Video Loop End or Load Video Run includes saved picture transitions."),
                    io.Audio.Input("audio", optional=True, tooltip="Selected final soundtrack. Native video can supply its own audio.")],
            outputs=[io.AnyType.Output("source")],
        )

    @classmethod
    def execute(cls, source, context=None, audio=None):
        return io.NodeOutput(render_scene_transitions(source, context, audio))
