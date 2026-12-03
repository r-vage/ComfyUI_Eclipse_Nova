"""Source-guided timeline conditioning, model choices and decoding."""
import folder_paths
from comfy_api.latest import io

from ..core import CATEGORY
from ..core.video_guided_conditioning import guided_conditioning, guided_decode
from ..core.video_source_guidance import (
    AUDIO_MODES,
    AUTO_FILE,
    CUT_MODES,
    GUIDANCE_TYPE,
    GUIDE_AUDIO,
    GUIDE_TYPES,
    H3_VIDEO,
    LOADED_LORA,
    LTX_VIDEO,
)

_CATEGORY = CATEGORY.MAIN.value + CATEGORY.VIDEO_GUIDANCE.value
_DECODE = "ECLIPSE_GUIDED_VIDEO_DECODE"


class RvVideo_SourceGuidance(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        patches = folder_paths.get_filename_list("model_patches")
        loras = folder_paths.get_filename_list("loras")
        return io.Schema(node_id="Video Source Guidance [Eclipse Nova]", display_name="Video Source Guidance",
            category=_CATEGORY, accept_all_inputs=True, inputs=[
                io.Combo.Input("guide", options=list(GUIDE_TYPES), tooltip="Automatic uses motion outlines for H3 with a target picture or direction and full footage otherwise. For LTX/VACE it uses Canny edges, and for SCAIL it uses 3D pose. Choose Reference footage for full-color H3 edits."),
                io.Float.Input("part_seconds", default=5., min=0.05, max=60., step=0.05,
                               tooltip="Maximum visible seconds per source-guided render. H3 capacity and WAN context can reduce this."),
                io.Float.Input("strength", default=1., min=0.01, max=10., step=0.01,
                               tooltip="Strength of the control adapter. H3 Motion outlines and Reference footage use Ref2VA prompt roles."),
                io.Combo.Input("h3_patch", options=[AUTO_FILE, *patches], tooltip="H3 Depth, Pose, Canny edges and Prepared control video use a matching Fun ControlNet Union patch. Motion outlines use the Ref2VA model directly."),
                io.Combo.Input("ltx_lora", options=[AUTO_FILE, LOADED_LORA, *loras],
                               tooltip="LTX Union Control ref0.5 adapter. Choose already in shared model when the shared loader applies it."),
                io.Combo.Input("cut_mode", display_name="Cut mode", options=list(CUT_MODES), default=CUT_MODES[0], optional=True,
                               tooltip="Used when planner cut times are empty. None keeps playlist joins. Auto Detection keeps detected cuts. Equal modes fit the fewest evenly sized parts within the active part, model and H3 group limits. Per clip keeps each playlist join. Overall length can span joins."),
                io.Int.Input("number_of_cuts", display_name="Number of cuts", default=1, min=0, max=240, optional=True,
                             tooltip="Maximum detections to keep in each second in Cuts per second mode. Zero keeps playlist joins. Equal modes calculate the part count automatically."),
                io.Combo.Input("audio_mode", display_name="Audio mode", options=list(AUDIO_MODES), default=AUDIO_MODES[0], optional=True,
                               tooltip="Final soundtrack uses the selected recording for playback. Guide with conditioning track also sends its timed audio to H3/LTX during sampling. Generate model audio keeps the H3/LTX sound. WAN VACE and SCAIL support Final soundtrack."),
                io.Video.Input("prepared_video", optional=True, tooltip="Optional full-length guide from Video AIO Preprocessor or a matching video. Uses its pixels directly. Reference video still supplies timing and scene detection. H3 Automatic, Motion outlines and Reference footage use Ref2VA without a ControlNet patch.")],
            outputs=[io.Custom(GUIDANCE_TYPE).Output("source_guidance")])

    @classmethod
    def execute(cls, **settings):
        return io.NodeOutput(settings)


class RvVideo_GuidedConditioning(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Guided Conditioning [Eclipse Nova]", display_name="Video Guided Conditioning", category=_CATEGORY,
            inputs=[io.AnyType.Input("plan"), io.Int.Input("index", force_input=True), io.Model.Input("model"),
                    io.Clip.Input("clip"), io.Vae.Input("vae"), io.Int.Input("width", force_input=True),
                    io.Int.Input("height", force_input=True), io.Image.Input("images", optional=True),
                    io.Vae.Input("audio_vae", optional=True, lazy=True), io.Video.Input("previous", optional=True)],
            outputs=[io.Custom("PIPE").Output("pipe"), io.Custom(_DECODE).Output("decoding")])

    @classmethod
    def check_lazy_status(cls, plan, audio_vae=None, **kwargs):
        needs_audio = plan["family"] == LTX_VIDEO or plan["settings"].get("audio_mode") == GUIDE_AUDIO
        return ["audio_vae"] if needs_audio and audio_vae is None else []

    @classmethod
    def execute(cls, **inputs):
        positive, latent, crop, keep, model, negative, decoding = guided_conditioning(**inputs)
        pipe = dict(zip(("any1", "any2", "any3", "any4", "any5", "any6"),
                        (positive, latent, crop, keep, model, negative), strict=True))
        return io.NodeOutput(pipe, decoding)


class RvVideo_GuidedDecode(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(node_id="Video Guided Decode [Eclipse Nova]", display_name="Video Guided Decode", category=_CATEGORY,
            inputs=[io.Latent.Input("samples"), io.Vae.Input("vae"), io.Custom(_DECODE).Input("decoding"),
                    io.Vae.Input("audio_vae", optional=True, lazy=True)],
            outputs=[io.Image.Output("images"), io.Audio.Output("audio")])

    @classmethod
    def check_lazy_status(cls, decoding, audio_vae=None, **kwargs):
        return ["audio_vae"] if decoding["family"] in (H3_VIDEO, LTX_VIDEO) and audio_vae is None else []

    @classmethod
    def execute(cls, **inputs):
        return io.NodeOutput(*guided_decode(**inputs))
