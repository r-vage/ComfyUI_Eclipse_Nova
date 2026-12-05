"""Route the timeline's assigned pictures and scene requests to its optional writer."""
from comfy_api.latest import io

from ..core import CATEGORY
from ..core.image_helpers import flatten_images, unwrap_value
from ..core.video_source_guidance import is_guided
from ..core.video_timeline import TIMELINE_TYPE


class RvVideo_TimelineWriterInputs(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="Video Timeline Writer Inputs [Eclipse Nova]", display_name="Video Timeline Writer Inputs",
            category=CATEGORY.MAIN.value + CATEGORY.VIDEO_TIMELINE.value, is_input_list=True,
            inputs=[
                io.Custom(TIMELINE_TYPE).Input("timeline"),
                io.Image.Input("scene_images", optional=True),
                io.String.Input("description_prompts", optional=True, force_input=True),
            ],
            outputs=[io.Image.Output("images", is_output_list=True), io.String.Output("user_prompt", is_output_list=True)],
            description="Route each assigned target picture once for video-to-video, or a picture and local direction per planned shot for scene writing. Choose the task and enter optional guidance on Smart LM Loader.",
        )

    @classmethod
    def execute(cls, timeline, scene_images=None, description_prompts=None):
        timeline = unwrap_value(timeline)
        if is_guided(timeline.plan):
            pictures = [timeline.images[index] for index in timeline.target_image_indices]
            # An empty list leaves the loader's own Prompt field available for every picture.
            return io.NodeOutput(pictures, [])
        return io.NodeOutput(flatten_images(scene_images), description_prompts or [])
