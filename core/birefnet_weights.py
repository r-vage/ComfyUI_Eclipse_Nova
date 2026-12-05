"""Published checkpoint names and download sources used by ComfyUI_BiRefNet_ll."""

import os
from pathlib import Path
from tempfile import NamedTemporaryFile
from urllib.error import URLError
from urllib.request import Request, urlopen

import folder_paths
from filelock import FileLock
from safetensors import safe_open

from .logger import log

# https://github.com/lldacing/ComfyUI_BiRefNet_ll/blob/main/birefnetNode.py
MODEL_REPOS = {
    "General": "BiRefNet",
    "General-HR": "BiRefNet_HR",
    "Matting-HR": "BiRefNet_HR-matting",
    "General-Lite": "BiRefNet_lite",
    "General-Lite-2K": "BiRefNet_lite-2K",
    "General-reso_512": "BiRefNet_512x512",
    "Portrait": "BiRefNet-portrait",
    "Matting": "BiRefNet-matting",
    "Matting-Lite": "BiRefNet_lite-matting",
    "DIS": "BiRefNet-DIS5K",
    "HRSOD": "BiRefNet-HRSOD",
    "COD": "BiRefNet-COD",
    "DIS-TR_TEs": "BiRefNet-DIS5K-TR_TEs",
    "General-legacy": "BiRefNet-legacy",
    "General-dynamic": "BiRefNet_dynamic",
}


def checkpoint_paths(name):
    if name not in MODEL_REPOS:
        raise ValueError(f"Unknown BiRefNet model {name!r}. Select a model from the list.")
    folders = folder_paths.folder_names_and_paths.get("birefnet", ([], set()))[0]
    roots = [Path(folder) for folder in folders]
    roots.append(Path(folder_paths.models_dir) / "BiRefNet")
    return [root / f"{name}.safetensors" for root in dict.fromkeys(roots)]


def _download_checkpoint(url, destination):
    from .video_timing import check_media_interrupt, media_progress

    check_media_interrupt()
    request = Request(url, headers={"User-Agent": "ComfyUI-Eclipse-Nova/BiRefNet"})
    with urlopen(request, timeout=30) as response, destination.open("wb") as target:
        expected = int(response.headers.get("Content-Length", 0))
        progress = media_progress(expected, stage="Downloading BiRefNet")
        written = 0
        while chunk := response.read(1024 * 1024):
            check_media_interrupt()
            written += target.write(chunk)
            if progress:
                progress.update_absolute(written)
        if expected and written != expected:
            raise OSError(f"Incomplete BiRefNet download. Received {written} of {expected} bytes.")


def resolve_checkpoint(name):
    paths = checkpoint_paths(name)
    for path in paths:
        if path.is_file():
            return path
    target = paths[0]
    target.parent.mkdir(parents=True, exist_ok=True)
    url = f"https://huggingface.co/ZhengPeng7/{MODEL_REPOS[name]}/resolve/main/model.safetensors"
    with FileLock(target.with_name(f".{target.name}.lock")):
        if target.is_file():
            return target
        log.msg("BiRefNet", f"Downloading {name} from {url} to {target}")
        with NamedTemporaryFile(dir=target.parent, prefix=f".{name}-", suffix=".part", delete=False) as pending:
            temporary = Path(pending.name)
        try:
            _download_checkpoint(url, temporary)
            # Check the safetensors header, tensor offsets and model family before publication.
            with safe_open(temporary, framework="pt", device="cpu") as weights:
                weights.get_slice("bb.patch_embed.proj.weight")
                weights.get_slice("decoder.conv_out1.0.weight")
            os.replace(temporary, target)
        except (URLError, TimeoutError) as error:
            raise OSError(f"Could not download BiRefNet {name} from {url}. Retry or place the checkpoint at {target}. {error}") from error
        finally:
            temporary.unlink(missing_ok=True)
    return target
