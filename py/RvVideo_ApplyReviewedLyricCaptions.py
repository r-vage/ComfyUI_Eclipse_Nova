# Apply a completed caption review to finished footage.
from comfy_api.latest import io

from ..core import CATEGORY
from ..core.cache_artifacts import artifact_fingerprint
from ..core.frame_timeline import TIMELINE_TYPE
from ..core.lyric_caption_pipe import apply_reviewed_captions


class RvVideo_ApplyReviewedLyricCaptions(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        source = io.MatchType.Template("footage", allowed_types=[io.Video, io.Custom(TIMELINE_TYPE)])
        return io.Schema(
            node_id="Apply Reviewed Lyric Captions [Eclipse Nova]", display_name="Apply Reviewed Lyric Captions",
            category=CATEGORY.MAIN.value + CATEGORY.VIDEO_CAPTIONS.value,
            description="Overlay the approved words, timings and appearance on finished footage. Uses the original dimensions and frame timestamps, including variable frame rates.",
            inputs=[io.MatchType.Input("footage", template=source),
                    io.String.Input("caption_review", force_input=True,
                                    tooltip="Reviewed settings and timings from IO Lyric Captions or a saved video run."),
                    io.Audio.Input("audio", optional=True,
                                   tooltip="Optional soundtrack starting at frame zero of this clip. VIDEO uses its own audio by default.")],
            outputs=[io.Video.Output("video"), io.String.Output("srt")],
        )

    @classmethod
    def fingerprint_inputs(cls, **_inputs):
        return artifact_fingerprint()

    @classmethod
    def execute(cls, footage, caption_review, audio=None):
        return io.NodeOutput(*apply_reviewed_captions(footage, caption_review, audio))
