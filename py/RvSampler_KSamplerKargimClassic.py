# Kargim's native-widget sampler from Eclipse 4.4.28.
from comfy.samplers import KSampler
from comfy_api.latest import io

from ..core import CATEGORY
from ..core.sampler_execution import new_random_seed, sample_kargim


class RvSampler_KSamplerKargimClassic(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="Eclipse KSampler (Kargim Classic) [Eclipse Nova]",
            display_name="Eclipse KSampler (Kargim Classic)",
            category=CATEGORY.MAIN.value + CATEGORY.SAMPLER.value,
            description="Sample and decode an image or latent using Kargim’s classic controls. Direct connections take priority. Enable allow_overwrite to use sampling settings from a PIPE.",
            inputs=[
                io.Custom("PIPE").Input("pipe", optional=True, tooltip="Context pipe with model, VAE, conditioning and sampling settings."),
                io.Boolean.Input("allow_overwrite", default=False, label_on="yes", label_off="no",
                                 tooltip="Give supplied pipe settings priority over local widget values."),
                io.Model.Input("model", optional=True),
                io.Vae.Input("vae", optional=True),
                io.Int.Input("steps", default=8, min=1, max=10000),
                io.Float.Input("cfg", default=1.0, min=0.0, max=100.0, step=0.1),
                io.Combo.Input("sampler_name", options=KSampler.SAMPLERS, default="res_multistep"),
                io.Combo.Input("scheduler", options=KSampler.SCHEDULERS, default="simple"),
                io.Conditioning.Input("positive", optional=True),
                io.Conditioning.Input("negative", optional=True),
                io.Latent.Input("latent", optional=True),
                io.Image.Input("image", optional=True, tooltip="An available image is VAE-encoded before sampling."),
                io.Float.Input("denoise", default=1.0, min=0.0, max=1.0, step=0.01),
                io.Boolean.Input("tiled_decode", default=False, label_on="enable", label_off="disable",
                                 tooltip="Use tiled VAE encoding and decoding."),
                io.Int.Input("tile_size", default=512, min=64, max=4096, step=32),
                io.Combo.Input("preview_mode", options=["Preview", "None"], default="Preview",
                               tooltip="Show live sampling and the final decoded image."),
                io.Int.Input("seed", default=42, min=-3, max=2**64 - 1, control_after_generate=True,
                             tooltip="Use -1 for random, -2 to increment the last queued seed, or -3 to decrement it."),
            ],
            outputs=[
                io.Custom("PIPE").Output("pipe"), io.Model.Output("model"), io.Vae.Output("vae"),
                io.Conditioning.Output("positive"), io.Conditioning.Output("negative"),
                io.Latent.Output("latent"), io.Image.Output("image"),
            ],
            hidden=[io.Hidden.prompt, io.Hidden.extra_pnginfo, io.Hidden.unique_id],
            is_output_node=True,
        )

    @classmethod
    def fingerprint_inputs(cls, seed=0, **kwargs):
        return new_random_seed() if seed in (-1, -2, -3) else seed

    @classmethod
    def execute(cls, steps, cfg, sampler_name, scheduler, denoise, seed,
                model=None, vae=None, positive=None, negative=None, preview_mode="Preview",
                tiled_decode=False, tile_size=512, latent=None, image=None, pipe=None, allow_overwrite=False):
        return sample_kargim(
            steps, cfg, sampler_name, scheduler, denoise, seed,
            model=model, vae=vae, positive=positive, negative=negative, preview_mode=preview_mode,
            tiled_decode=tiled_decode, tile_size=tile_size, latent=latent, image=image,
            pipe=pipe, allow_overwrite=allow_overwrite, classic=True,
            prompt=cls.hidden.prompt, extra_pnginfo=cls.hidden.extra_pnginfo, unique_id=cls.hidden.unique_id,
        )
