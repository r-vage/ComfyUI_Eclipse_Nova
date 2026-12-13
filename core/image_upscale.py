"""Tiled RGB model upscaling for the image adjustments node."""
import torch
from comfy import model_management as mm
from comfy import utils

from .logger import log
from .video_timing import check_media_interrupt

_LOG_PREFIX = "ImageAdjustments"


class PyTorchUpscaler:
    def __init__(self, path, width, height, batch_size, device, tile_size):
        from spandrel import MAIN_REGISTRY, ImageModelDescriptor, ModelLoader

        try:
            from spandrel_extra_arches import EXTRA_REGISTRY
        except ImportError:
            pass
        else:
            MAIN_REGISTRY.add(*EXTRA_REGISTRY, ignore_duplicates=True)
        self.model = None
        self.device = torch.device("cpu") if device == "cpu" else mm.get_torch_device()
        self.tile_size = tile_size
        state = utils.load_torch_file(path, safe_load=True)
        if "module.layers.0.residual_group.blocks.0.norm1.weight" in state:
            state = utils.state_dict_prefix_replace(state, {"module.": ""})
        model = ModelLoader().load_from_state_dict(state).eval()
        if not isinstance(model, ImageModelDescriptor) or model.input_channels != 3 or model.output_channels != 3:
            raise ValueError("Choose a single-image RGB upscale model with three input and output channels")
        self.scale = model.scale
        self.model = model
        del state
        try:
            if self.device.type != "cpu":
                required = mm.module_size(model.model) + tile_size ** 2 * 3 * 4 * max(self.scale, 1) * 384
                required += batch_size * width * height * 3 * 4
                mm.free_memory(required, self.device)
            model.to(device=self.device, dtype=torch.float32)
        except BaseException:
            self.close()
            raise

    @torch.inference_mode()
    def upscale(self, images):
        inputs = images.movedim(-1, 1).to(self.device)

        def infer(tile):
            check_media_interrupt()
            return self.model(tile)

        while True:
            try:
                result = utils.tiled_scale(inputs, infer, tile_x=self.tile_size, tile_y=self.tile_size,
                                           overlap=min(32, self.tile_size // 4), upscale_amount=self.scale,
                                           output_device="cpu")
                return result.movedim(1, -1)
            except Exception as error:
                mm.raise_non_oom(error)
                if self.tile_size <= 128:
                    raise
                self.tile_size //= 2
                log.warning(_LOG_PREFIX, f"Reducing PyTorch tile size to {self.tile_size} after an out-of-memory error")

    def close(self):
        if self.model is not None:
            self.model.to("cpu")
            self.model = None
