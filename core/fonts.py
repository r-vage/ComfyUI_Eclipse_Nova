# Shared Eclipse font discovery; preserve the models/fonts convention.
import shutil
from pathlib import Path

import folder_paths

_BUNDLED_DIR = Path(__file__).resolve().parent.parent / "fonts"
_BUNDLED_FONTS = (
    "Allura-Regular.ttf",
    "Oswald-Bold.ttf",
    "Roboto-Regular.ttf",
    "ShareTechMono-Regular.ttf",
)


def ensure_font_dir():
    directory = Path(folder_paths.models_dir) / "fonts"
    directory.mkdir(parents=True, exist_ok=True)
    if not any(p.is_file() and p.suffix.lower() in (".ttf", ".otf") for p in directory.iterdir()):
        for name in _BUNDLED_FONTS:
            source = _BUNDLED_DIR / name
            target = directory / name
            if source.is_file() and not target.exists() and not target.is_symlink():
                shutil.copy2(source, target)
    return directory


def get_font_list():
    return sorted(
        p.name
        for p in ensure_font_dir().iterdir()
        if p.is_file() and p.suffix.lower() in (".ttf", ".otf")
    ) or ["(no fonts found)"]


def default_font():
    names = get_font_list()
    return next((n for n in names if n.lower() == "roboto-regular.ttf"), names[0])


def get_font_path(name):
    if Path(name).name != name:
        raise ValueError("Select a font filename from models/fonts.")
    return str(Path(folder_paths.models_dir) / "fonts" / name)
