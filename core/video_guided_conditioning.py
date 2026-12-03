"""Model-native conditioning and decoding for one source-guided render part."""
from functools import lru_cache
from pathlib import Path

import torch

from .image_helpers import flatten_images
from .minimax_h3_continuation import guide_continuation
from .minimax_h3_segment_plan import fit_h3_vae_audio, history_length
from .video_source_guidance import (
    AUTO_FILE,
    GUIDE_AUDIO,
    H3_REFERENCES,
    H3_VIDEO,
    LOADED_LORA,
    LTX_VIDEO,
    MOTION_OUTLINES,
    SCAIL,
    VACE,
    part_audio,
    part_frames,
)


def _file(category, selected, words):
    import folder_paths

    names = folder_paths.get_filename_list(category)
    if selected != AUTO_FILE and selected in names:
        return selected
    if selected == AUTO_FILE:
        matches = [name for name in names if all(w in name.lower() for w in words)]
        if len(matches) == 1:
            return matches[0]
        if len(matches) > 1:
            raise ValueError(f"Several {category} files match {' '.join(words)}. Select the file in Video Source Guidance.")
    raise ValueError(f"Missing {' '.join(words)} in models/{category}. Install the compatible weights or select their filename in Video Source Guidance.")


def resolve_control_weights(family, settings):
    if family == H3_VIDEO and settings["guide"] not in H3_REFERENCES:
        name = _file("model_patches", settings["h3_patch"], ("h3", "control", "union"))
        return {**settings, "h3_patch": name}
    if family == LTX_VIDEO and settings["ltx_lora"] != LOADED_LORA:
        name = _file("loras", settings["ltx_lora"], ("union", "control", "ltx"))
        return {**settings, "ltx_lora": name}
    return settings


@lru_cache(maxsize=1)
def _patch(name, version):
    from comfy_extras.nodes_model_patch import ModelPatchLoader

    return ModelPatchLoader().load_model_patch(name)[0]


@lru_cache(maxsize=1)
def _lora_loader(name, version):
    from nodes import LoraLoaderModelOnly

    return LoraLoaderModelOnly()


def _version(category, name):
    import folder_paths

    return Path(folder_paths.get_full_path_or_raise(category, name)).stat().st_mtime_ns


def _preprocessor(node_id, **inputs):
    from nodes import NODE_CLASS_MAPPINGS

    node = NODE_CLASS_MAPPINGS.get(node_id)
    if node is None:
        raise ValueError(f"Install the preprocessor providing {node_id}, or use Prepared control video.")
    result = getattr(node(), node.FUNCTION)(**inputs)
    return (result["result"] if isinstance(result, dict) else result)[0]


def _control_frames(mode, family, frames):
    if mode in ("Canny edges", MOTION_OUTLINES):
        from comfy_extras.nodes_canny import Canny

        return Canny.execute(frames, 0.4, 0.8).result[0]
    if mode == "Depth":
        return _preprocessor("DepthAnythingV2Preprocessor", image=frames)
    if family != SCAIL:
        return _preprocessor("DWPreprocessor", image=frames)
    import folder_paths
    from nodes import NODE_CLASS_MAPPINGS

    names = folder_paths.get_filename_list("nlf") if "nlf" in folder_paths.folder_names_and_paths else []
    converted = next((name for name in names if name.endswith(".safetensors")), None)
    scripted = next((name for name in names if name.endswith(".torchscript")), None)
    if converted and "NLFModelLoader" in NODE_CLASS_MAPPINGS:
        nlf = _preprocessor("NLFModelLoader", nlf_model=converted)
        poses = _preprocessor("NLFPredictPoses", nlf_model=nlf, images=frames, per_batch=1)
    elif scripted and "LoadNLFModel" in NODE_CLASS_MAPPINGS:
        nlf = _preprocessor("LoadNLFModel", nlf_model=scripted, warmup=False)
        poses = _preprocessor("NLFPredict", model=nlf, images=frames, per_batch=1)
    else:
        raise ValueError("SCAIL Pose needs NLF weights in models/nlf and their loader from SCAIL-Pose or WanVideoWrapper. You can also load a rendered SCAIL pose video and select Prepared control video.")
    if "RenderNLFPoses" in NODE_CLASS_MAPPINGS:
        return _preprocessor("RenderNLFPoses", nlf_poses=poses, width=frames.shape[2], height=frames.shape[1], render_backend="torch")
    return _preprocessor("DrawNLFPoses", poses=poses, width=frames.shape[2], height=frames.shape[1], style="scail")


def _part_guide(mode, family, frames, keep):
    if mode in ("Reference footage", "Prepared control video"):
        return frames
    if mode in ("Canny edges", MOTION_OUTLINES):
        # part_frames owns this CPU buffer. Reuse it and process each visible frame once.
        for chunk in frames[:keep].split(4):
            chunk.copy_(_control_frames(mode, family, chunk))
        frames[keep:] = frames[keep - 1]
        return frames
    control = _control_frames(mode, family, frames[:keep])
    if len(control) != keep:
        raise ValueError("The motion preprocessor must return one control frame per source frame.")
    padding = len(frames) - keep
    return torch.cat((control, control[-1:].expand(padding, -1, -1, -1))) if padding else control


def _last_picture(previous, fps):
    from .video_clip_append import MemoryClipVideo

    if isinstance(previous, MemoryClipVideo):
        return previous.chunks[-1][0][-1:]
    last = previous.videos[-1]
    return last.as_trimmed((last.get_frame_count() - 1) / fps).get_components().images[-1:]


def _guide_audio(plan, part, audio_vae):
    if plan["settings"].get("audio_mode") != GUIDE_AUDIO:
        return None
    if audio_vae is None or plan.get("conditioning_audio") is None:
        raise ValueError("Audio guidance requires the matching audio VAE and the Conditioning track saved with this run.")
    from comfy.audio import resample

    excerpt = part_audio(plan["conditioning_audio"], part, plan["fps"])
    if plan["family"] == H3_VIDEO:
        return fit_h3_vae_audio(excerpt, part["render"], audio_vae)
    rate = getattr(audio_vae, "audio_sample_rate", 44100)
    wave = resample(excerpt["waveform"], excerpt["sample_rate"], rate)
    block = audio_vae.spacial_compression_encode()
    return {"waveform": torch.nn.functional.pad(wave, (0, -wave.shape[-1] % block)), "sample_rate": rate}


def _ltx(model, clip, vae, audio_vae, settings, picture, frames, part, width, height, fps):
    from comfy_extras.nodes_lt import (
        EmptyLTXVLatentVideo,
        GetICLoRAParameters,
        LTXVAddGuide,
        LTXVConcatAVLatent,
        LTXVConditioning,
        LTXVImgToVideoInplace,
    )
    from comfy_extras.nodes_lt_audio import LTXVEmptyLatentAudio

    if audio_vae is None:
        raise ValueError("Select the matching LTX audio VAE in the shared model loader.")
    if settings["ltx_lora"] != LOADED_LORA:
        name = settings["ltx_lora"]
        loader = _lora_loader(name, _version("loras", name))
        model = loader.load_lora_model_only(model, name, 1.0)[0]
    parameters, = GetICLoRAParameters.execute(model).result
    metadata = model.get_attachment("lora_metadata") or {}
    if not any(key.endswith("reference_downscale_factor") for key in metadata):
        # Union Control ref0.5 uses half resolution when the loader omits its metadata.
        parameters = {**parameters, "reference_downscale_factor": 2}
    positive = clip.encode_from_tokens_scheduled(clip.tokenize(part["prompt"]))
    negative = clip.encode_from_tokens_scheduled(clip.tokenize(""))
    positive, negative = LTXVConditioning.execute(positive, negative, fps).result
    latent, = EmptyLTXVLatentVideo.execute(width, height, part["render"], 1).result
    if picture is not None:
        latent, = LTXVImgToVideoInplace.execute(vae, picture, latent, 1.0).result
    positive, negative, latent = LTXVAddGuide.execute(positive, negative, vae, latent, frames, 0,
                                                       settings["strength"], iclora_parameters=parameters).result
    audio, = LTXVEmptyLatentAudio.execute(part["render"], fps, 1, audio_vae).result
    joint, = LTXVConcatAVLatent.execute(latent, audio).result
    return model, positive, negative, joint


def guided_conditioning(plan, index, model, clip, vae, width, height, images=None, audio_vae=None, previous=None):
    from nodes import ConditioningZeroOut

    family, settings = plan["family"], plan["settings"]
    part = plan["clips"][index]
    crop, preroll = part.get("crop_start", 0), part.get("source_preroll", 0)
    if preroll and (previous is None or previous.get_frame_count() != part["start"]):
        raise ValueError("H3 video-to-video warmup needs the preceding rendered parts at this timeline position.")
    excerpt = _guide_audio(plan, part, audio_vae)
    frames = part_frames(plan["motion_source"], part, plan["fps"])
    picture = flatten_images(images)[part["image_index"]] if part["image_index"] is not None else None
    mode = settings["guide"]
    control = frames if settings.get("prepared_guide") else _part_guide(mode, family, frames, crop + part["keep"])
    trim = 0
    if family == H3_VIDEO:
        from comfy_extras.nodes_minimax_h3 import (
            MiniMaxH3FunControlNetApply,
            MiniMaxH3ReferenceToVideo,
        )

        video_reference = mode in H3_REFERENCES
        positive, latent = MiniMaxH3ReferenceToVideo.execute(
            clip, part["prompt"], width, height, part["render"], vae=vae,
            audio_vae=audio_vae if excerpt is not None else None,
            ref_videos={"ref_video_0": control} if video_reference else None,
            ref_video_audios={"ref_video_audio_0": excerpt} if excerpt is not None and video_reference else None,
            ref_audios={"ref_audio_0": excerpt} if excerpt is not None and not video_reference else None,
            ref_images={"ref_image_0": picture} if picture is not None else None).result
        if preroll:
            history = history_length(preroll)
            positive = guide_continuation(positive, latent, previous, history, vae, None, frame_idx=crop - history)
        negative, = ConditioningZeroOut().zero_out(positive)
        if not video_reference:
            name = settings["h3_patch"]
            patch = _patch(name, _version("model_patches", name))
            model, = MiniMaxH3FunControlNetApply.execute(model, patch, vae, settings["strength"], 0., 1.,
                                                        control_video=control).result
    elif family == LTX_VIDEO:
        if not part["opening"] and previous is not None:
            picture = _last_picture(previous, plan["fps"])
        model, positive, negative, latent = _ltx(model, clip, vae, audio_vae, settings, picture, control,
                                                 part, width, height, plan["fps"])
    else:
        positive = clip.encode_from_tokens_scheduled(clip.tokenize(part["prompt"]))
        negative = clip.encode_from_tokens_scheduled(clip.tokenize(""))
        if family == VACE:
            from comfy_extras.nodes_wan import WanVaceToVideo

            positive, negative, latent, trim = WanVaceToVideo.execute(positive, negative, vae, width, height,
                part["render"], 1, settings["strength"], control_video=control, reference_image=picture).result
        elif family == SCAIL:
            from comfy_extras.nodes_scail import WanSCAILToVideo

            positive, negative, latent, _ = WanSCAILToVideo.execute(positive, negative, vae, width, height,
                part["render"], 1, settings["strength"], 0., 1., 0, 1, reference_image=picture, pose_video=control).result
        else:
            raise ValueError(f"Unsupported source-guided family: {family}")
    if excerpt is not None:
        from comfy_extras.nodes_lt import LTXVConcatAVLatent

        if family == H3_VIDEO:
            # The last Ref2VA block holds our paired or standalone audio, already encoded by the H3 VAE.
            encoded = positive[0][1]["minimax_refs"][-1]["audio_latent"]
        else:
            from comfy_extras.nodes_lt_audio import LTXVAudioVAEEncode

            encoded = LTXVAudioVAEEncode.execute(excerpt, audio_vae).result[0]["samples"]
        fixed_audio = {"samples": encoded, "noise_mask": torch.zeros_like(encoded)}
        latent, = LTXVConcatAVLatent.execute(latent, fixed_audio).result
    decoding = {"family": family, "trim": trim}
    if family == LTX_VIDEO:
        decoding.update(positive=positive, negative=negative)
    return positive, latent, crop, part["keep"], model, negative, decoding


def guided_decode(samples, vae, decoding, audio_vae=None):
    from nodes import VAEDecode

    family = decoding["family"]
    audio = None
    if family == LTX_VIDEO:
        from comfy_extras.nodes_lt import LTXVCropGuides, LTXVSeparateAVLatent
        from comfy_extras.nodes_lt_audio import LTXVAudioVAEDecode

        samples, sound = LTXVSeparateAVLatent.execute(samples).result
        _, _, samples = LTXVCropGuides.execute(decoding["positive"], decoding["negative"], samples).result
        audio, = LTXVAudioVAEDecode.execute(sound, audio_vae).result
    elif family == H3_VIDEO:
        from comfy_extras.nodes_audio import VAEDecodeAudio

        if audio_vae is None:
            raise ValueError("Select the H3 audio VAE in the shared model loader.")
        audio, = VAEDecodeAudio.execute(audio_vae, samples).result
    elif decoding["trim"]:
        from comfy_extras.nodes_wan import TrimVideoLatent

        samples, = TrimVideoLatent.execute(samples, decoding["trim"]).result
    return VAEDecode().decode(vae, samples)[0], audio
