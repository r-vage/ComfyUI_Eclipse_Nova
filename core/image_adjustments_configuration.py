# One bounded configuration for the combined image adjustment pipeline.
import copy
import json
from pathlib import Path

import folder_paths

from .image_color_match import COLOR_MATCH_METHODS
from .image_helpers import unwrap_value
from .resolution_sizing import number, require_choice, require_fields, require_number

WIDGET_TYPE = "ECLIPSE_NOVA_IMAGE_ADJUSTMENTS"
OPTIONAL = ("soften", "scale", "color_match", "sharpen")


def choice(label, default, values):
    return {"label": label, "default": default, "choices": values}


# Keep each method's values when switching or disabling the section.
SHARPEN_OPTIONS = {
    "method": choice("Method", "smart", {
        "smart": "Smart", "rcas": "RCAS", "adaptive_usm": "Adaptive USM",
        "high_pass": "High Pass", "deconvolution": "Deconvolution",
    }),
    "rcas_strength": number("RCAS strength", .5, 0, 1, .01),
    "adaptive_usm_strength": number("Strength", .5, 0, 3, .01),
    "adaptive_usm_radius": number("Radius", 1., .5, 5, .1),
    "adaptive_usm_threshold": number("Threshold", .05, 0, 1, .01),
    "high_pass_strength": number("Strength", .5, 0, 3, .01),
    "high_pass_radius": number("Radius", 1., .5, 5, .1),
    "deconvolution_strength": number("Strength", .5, 0, 1, .01),
    "deconvolution_radius": number("Radius", 1., .5, 5, .1),
    "deconvolution_iterations": number("Iterations", 10, 1, 100),
}
# Only these fields may be absent from older version 1 groups and editor drafts.
BACKFILL = {
    "sharpen": tuple(SHARPEN_OPTIONS),
    "finish": ("grain_mode", "film_power", "film_scale", "film_color", "film_shadows", "film_highlights"),
}

GROUPS = {
    "soften": {
        "method": choice("Method", "wavelet", {key: label for key, label in [
            ("gaussian", "Gaussian"), ("bilateral", "Bilateral"), ("wavelet", "Wavelet"),
            ("median", "Median"), ("anisotropic", "Anisotropic"), ("edge_blur", "Edge blur")]}),
        "strength": number("Strength", .5, -1, 1, .01),
        "radius": number("Radius", 1.5, .1, 10, .1),
        "iterations": number("Iterations", 8, 1, 50),
    },
    "scale": {
        "model": {"label": "Upscale model", "default": "", "files": "upscale_models"},
        "target": choice("Target", "factor", {"factor": "Factor", "fixed": "Fixed size", "native": "Native model size"}),
        "factor": number("Factor", 2, .01, 16, .01),
        "width": number("Width", 1024, 1, 48000),
        "height": number("Height", 1024, 1, 48000),
        "resampling": choice("Resampling", "lanczos", {key: key for key in ["nearest-exact", "bilinear", "area", "bicubic", "lanczos"]}),
        "divisor": number("Divisible by", 8, 1, 256),
        "supersample": {"label": "Supersample", "default": False},
        "supersample_factor": choice("Supersample factor", "8", {str(value): f"{value}×" for value in [2, 4, 6, 8]}),
    },
    "color_match": {
        "method": choice("Method", "mkl", {key: key for key in COLOR_MATCH_METHODS}),
        "strength": number("Strength", 1, 0, 10, .01),
        "pairing": choice("Reference pairing", "first", {"first": "First reference for all frames", "frames": "Match frames; repeat last reference"}),
    },
    "color": {
        "brightness": number("Brightness", 0, -1, 1, .01),
        "contrast": number("Contrast", 1, -1, 2, .01),
        "saturation": number("Saturation", 1, 0, 5, .01),
        "temperature": number("Temperature", 0, -1, 1, .01),
        "tint": number("Tint", 0, -1, 1, .01),
        "hue": number("Hue (°)", 0, -180, 180, .1),
    },
    "detail": {
        "sharpness": number("Sharpness", 1, -5, 5, .01),
        "blur": number("Blur passes", 0, 0, 16),
        "gaussian": number("Gaussian radius", 0, 0, 1024, .1),
        "edge": number("Edge enhance", 0, 0, 1, .01),
    },
    "grade": {
        "solarize": number("Solarize threshold", 0, 0, 1, .01),
        "lut": {"label": "LUT file", "default": "", "files": "luts"},
        "strength": number("LUT strength", 1, 0, 1, .01),
    },
    "sharpen": {
        **SHARPEN_OPTIONS,
        "amount": number("Amount", 5, 0, 25, .5),
        "blend": number("Blend", .5, 0, 1, .01),
        "noise_radius": number("Noise radius", 7, 1, 25),
        "preserve_edges": number("Preserve edges", .75, 0, 1, .01),
    },
    "finish": {
        "vignette": number("Vignette", 0, 0, 1, .01),
        "center_x": number("Center X", .5, 0, 1, .01),
        "center_y": number("Center Y", .5, 0, 1, .01),
        "aberration": number("Chromatic aberration", 0, 0, 1, .01),
        "grain_mode": choice("Grain mode", "classic", {"classic": "Classic", "film": "Film"}),
        "grain": number("Grain strength", 0, 0, 1, .001),
        "grain_size": number("Grain size", 1, 1, 10, .1),
        "grain_color": number("Grain color", 0, 0, 1, .01),
        "film_power": number("Grain power", .1, 0, 1, .01),
        "film_scale": number("Grain scale", .5, .1, 10, .1),
        "film_color": number("Grain saturation", .5, 0, 1, .01),
        "film_shadows": number("Grain shadows", .6, 0, 1, .01),
        "film_highlights": number("Grain highlights", .2, 0, 1, .01),
    },
}
BATCH_SIZE = number("Frames per batch", 4, 1, 32)
PROCESSING = {"detail_enhance": False, "per_frame": True, "cpu_threads": False,
              "batch_size": BATCH_SIZE["default"]}
EXTERNAL_FACTOR = number("Connected upscale_by", 0, 0, 16, .01)

# Editor help is metadata only; saved version 1 configurations keep their values.
TOOLTIPS = {
    "soften": {
        "method": "Smoothing method before scaling. Gaussian blurs broadly; bilateral and anisotropic protect edges; wavelet adjusts fine detail; median removes isolated noise; edge blur targets detected edges.",
        "strength": "0 leaves the image unchanged. Positive values soften; negative values sharpen. Larger absolute values increase the effect before scaling.",
        "radius": "Neighborhood size for the selected spatial method. Larger values affect broader detail; edge blur also changes edge detection. Unused by wavelet and anisotropic methods.",
        "iterations": "Number of anisotropic diffusion passes. More passes smooth further and take longer. Used only by the Anisotropic method.",
    },
    "scale": {
        "model": "Optional model from models/upscale_models. None uses resampling only. A model runs at its native scale before resizing to the selected target.",
        "target": "Factor uses the original image dimensions; Fixed size sets both dimensions and can stretch the image; Native model size skips the final resize. Connected upscale_by overrides this setting when non-None.",
        "factor": "Output size relative to the original input: 1 keeps its size, 2 doubles each dimension, 0.5 halves them. Applies only to Factor target; connected upscale_by takes priority.",
        "width": "Target width in pixels for Fixed size. Width and height are independent, so the image may stretch. Rounded to Divisible by; connected upscale_by takes priority.",
        "height": "Target height in pixels for Fixed size. Width and height are independent, so the image may stretch. Rounded to Divisible by; connected upscale_by takes priority.",
        "resampling": "Final resize filter. Nearest-exact keeps hard pixel steps; bilinear is smoother; area averages when reducing; bicubic and lanczos retain more detail but may add edge ringing. Also used for alpha.",
        "divisor": "Round each target dimension to the nearest multiple; ties round up. 1 allows any whole-pixel size. Native model size, including connected upscale_by = 0, skips rounding.",
        "supersample": "Resample above the target size before the final resize. Requires Scale with an explicit target; native size or connected upscale_by = 0 skips this. Higher factors cost more time and do not create new detail.",
        "supersample_factor": "Intermediate size multiplier, followed by reduction to the same final dimensions. Larger values cost more processing time; they do not increase the final resolution or guarantee sharper detail.",
    },
    "color_match": {
        "method": "Algorithm for matching tones after scaling. The first source frame supplies the reference colors unless image_ref is connected.",
        "strength": "0 skips color matching. 1 applies the full match. Intermediate values blend with the target, and values above 1 exaggerate the transfer.",
        "pairing": "With image_ref connected, use its first image for all targets or pair by index and repeat the last reference. An unconnected input uses the first source frame for the whole clip.",
    },
    "color": {
        "brightness": "Add a brightness offset: 0 is neutral, positive values lighten, negative values darken. Applied before contrast; values outside the image range are clipped.",
        "contrast": "Multiply RGB values: 1 is neutral, values below 1 darken, and values above 1 brighten and may clip highlights. This is a gain adjustment, not contrast around mid-gray; 0 or negative values produce black.",
        "saturation": "Color intensity: 1 is neutral, 0 is grayscale, and values above 1 increase saturation. Applied after brightness and contrast.",
        "temperature": "0 is neutral. Positive values warm the image by boosting red and some green; negative values cool it by boosting blue. Strong values can clip channels.",
        "tint": "0 is neutral. Positive values boost red and blue toward magenta; negative values boost green. Applied after temperature.",
        "hue": "Rotate hue in degrees without intentionally changing saturation or brightness. 0 is neutral; -180 and 180 reach the same opposite hues.",
    },
    "detail": {
        "sharpness": "Simple PIL sharpening at the final resolution. 1 is neutral, 0 softens, values above 1 sharpen, and negative values soften further. Independent of Smart sharpen; later blur controls can reduce its effect.",
        "blur": "Number of PIL blur passes after simple Sharpness. 0 disables this blur; additional passes smooth more and can undo fine sharpening.",
        "gaussian": "Gaussian blur radius in output pixels, applied after Blur passes. 0 disables it. Larger values blur broader features and can remove detail added by sharpening.",
        "edge": "Blend with PIL's stronger edge enhancement after blurring. 0 is off; 1 applies the full filter. High values can emphasize noise and halos.",
    },
    "grade": {
        "solarize": "Invert values at or above this threshold, before the LUT. 0 disables solarize; lower nonzero values affect more of the image.",
        "lut": "Optional 3D .cube color lookup table from models/luts, applied after solarize. None skips LUT grading; 1D LUTs are not supported.",
        "strength": "Blend with the LUT result: 0 skips it, 1 applies it fully. Unused when LUT file is None. Does not control solarize.",
    },
    "sharpen": {
        "method": "Choose a sharpening method. Only the visible controls apply. Switching methods keeps your other settings.",
        "rcas_strength": "Sharpen fine detail according to nearby contrast. 0 bypasses sharpening, 0.50 is a moderate starting point and 1 is full strength.",
        "adaptive_usm_strength": "Control the strength of the adaptive unsharp mask. 0 bypasses sharpening. Above 1 can emphasize noise and halos.",
        "adaptive_usm_radius": "Gaussian blur sigma in pixels. Start at 1 for fine detail. Larger values enhance broader edges.",
        "adaptive_usm_threshold": "Reduce sharpening where local contrast is low. Raise this to protect smooth areas. At 0, the result matches High Pass at the same strength and radius.",
        "high_pass_strength": "Control how much fine detail is added back across the whole image. 0 bypasses sharpening. High values can amplify texture and noise.",
        "high_pass_radius": "Gaussian blur sigma in pixels. Smaller values emphasize fine textures. Larger values increase contrast around broader edges.",
        "deconvolution_strength": "Blend the original with the Richardson–Lucy result. 0 bypasses processing and 1 applies the full result.",
        "deconvolution_radius": "Estimate the Gaussian blur sigma in pixels. Start at 1. Too large a value can create rings around edges.",
        "deconvolution_iterations": "Number of Richardson–Lucy updates. Start at 10. More iterations take longer and may amplify noise or halos.",
        "amount": "Fixed 3×3 sharpening at the final resolution: 1 is neutral, above 1 sharpens, between 0 and 1 softens; 0 skips this branch. Requires Blend above 0. Inspect at 100% zoom; increasing Amount does not widen the sharpening radius.",
        "blend": "Mix the noise-reduced image (0) with the sharpened original (1). At 0, Amount has no effect; at 1, Noise radius and Preserve edges have no effect. This is not an overall effect opacity; disable Smart sharpen to bypass both branches.",
        "noise_radius": "Neighborhood size for bilateral noise reduction, not the sharpening radius. 1 disables noise reduction; larger values smooth broader neighborhoods. Only contributes when Blend is below 1.",
        "preserve_edges": "Protect color boundaries during noise reduction. Higher values smooth less across edges; they do not add sharpening. Only contributes with Noise radius above 1 and Blend below 1. The strongest protection is reached at 0.95.",
    },
    "finish": {
        "grain_mode": "Classic keeps the original midtone grain. Film uses separate power, scale, saturation, shadow and highlight settings. Switching modes retains both sets of values.",
        "vignette": "Darken toward the edges around Center X/Y. 0 is off; larger values darken more. Applied after Smart sharpen.",
        "center_x": "Horizontal vignette center: 0 = left, 0.5 = middle, 1 = right. Unused when Vignette is 0.",
        "center_y": "Vertical vignette center: 0 = top, 0.5 = middle, 1 = bottom. Unused when Vignette is 0.",
        "aberration": "Separate red and blue channels radially toward the edges. 0 is off; larger values increase color fringing. Applied after sharpening, so it can reduce perceived crispness.",
        "grain": "Classic grain is strongest in midtones. Enter the noise amplitude directly from 0 to 1. A strength of 0.20 is twice as strong as 0.10. Set it to 0 to turn grain off.",
        "grain_size": "Grain texture size in output pixels. 1 uses fine pixel noise; larger values produce broader, smoother grain. Unused when Grain strength is 0.",
        "grain_color": "0 uses monochrome grain; 1 uses fully colored grain, with a blend between them. Unused when Grain strength is 0.",
        "film_power": "Film grain intensity from 0 to 1. Start at 0.10 for a fine texture. Set power to 0 to turn grain off.",
        "film_scale": "Smaller values give finer grain. Start at 0.50 for a subtle texture or raise the scale for coarser grain.",
        "film_color": "Blend monochrome noise at 0 with independent red, green and blue noise at 1. A value of 0.50 mixes both.",
        "film_shadows": "Control the grain in dark tones. Raise this value for more texture in the shadows without changing highlights.",
        "film_highlights": "Control the grain in bright tones. Lower this value to keep highlights cleaner without changing shadows.",
    },
}
MODE_TOOLTIPS = {
    "soften": "Enable smoothing or signed sharpening before scaling. Disabling retains the section's settings.",
    "scale": "Enable model upscaling and/or resampling. When disabled, upscale_by is ignored and the input dimensions stay unchanged. Settings are retained.",
    "supersample": TOOLTIPS["scale"]["supersample"],
    "color_match": "Match colors to the first source frame across the clip before manual adjustments. Connect image_ref to use external reference colors.",
    "sharpen": "Sharpen after scaling and grading. Select Smart, RCAS, Adaptive USM, High Pass or Deconvolution. Disabling retains all method settings.",
    "detail": "Enable the Detail & blur section. Disabling bypasses its sharpness, blur, edge enhancement and Detail filter, hides the section and retains its settings for re-enabling.",
    "detail_enhance": "Apply the PIL DETAIL filter after the controls in Detail & blur. It adds fine contrast independently of Sharpness and Smart sharpen.",
    "per_frame": "Finish one frame at a time. Turn off to process a bounded number of frames together using Frames per batch.",
    "batch_size": "Maximum frames processed together. Model upscaling and supersampled resizing always use one frame at a time. Other effects use this batch size.",
    "cpu_threads": "Parallelize eligible CPU work across up to four frames when Per frame is off. Model/GPU stages remain serial. No benefit for a single frame.",
}


def group_defaults(group):
    return {key: field["default"] for key, field in GROUPS[group].items()}


def default_configuration():
    return {"version": 1, "processing": dict(PROCESSING),
            **{group: None if group in OPTIONAL else group_defaults(group) for group in GROUPS}}


def register_luts():
    if "luts" not in folder_paths.folder_names_and_paths:
        folder_paths.folder_names_and_paths["luts"] = ([str(Path(folder_paths.models_dir) / "luts")], {".cube"})


def editor_spec():
    register_luts()
    groups = copy.deepcopy(GROUPS)
    for group, fields in groups.items():
        for key, field in fields.items():
            field["tooltip"] = TOOLTIPS[group][key]
    return {"groups": groups, "optional": OPTIONAL, "processing": dict(PROCESSING), "backfill": BACKFILL,
            "batch_size": {**BATCH_SIZE, "tooltip": MODE_TOOLTIPS["batch_size"]},
            "mode_tooltips": dict(MODE_TOOLTIPS),
            "files": {key: folder_paths.get_filename_list(key) for key in ["luts", "upscale_models"]}}


def selected_path(category, name):
    if category == "luts":
        register_luts()
    path = folder_paths.get_full_path(category, name)
    if not path:
        raise ValueError(f"Selected {category} file is missing: {name}")
    return path


def validate_configuration(raw, *, check_files=True):
    raw = unwrap_value(raw)
    if not isinstance(raw, str) or len(raw) > 16384:
        raise ValueError("Image adjustments configuration must be a JSON string of at most 16 KB.")
    try:
        config = json.loads(raw)
    except (ValueError, RecursionError) as error:
        raise ValueError("Invalid image adjustments configuration JSON.") from error
    require_fields(config, ("version", "processing", *GROUPS))
    if type(config["version"]) is not int or config["version"] != 1:
        raise ValueError("Expected version 1 image adjustments configuration.")
    processing = config["processing"]
    if isinstance(processing, dict):
        processing.setdefault("batch_size", BATCH_SIZE["default"])  # Existing version 1 workflows.
    require_fields(processing, PROCESSING, name="Processing options")
    if any(type(processing[key]) is not bool for key in ("detail_enhance", "per_frame", "cpu_threads")):
        raise ValueError("Processing options must be enabled or disabled.")
    processing["batch_size"] = int(require_number(processing["batch_size"], BATCH_SIZE))
    for group, fields in GROUPS.items():
        values = config[group]
        if group in OPTIONAL and values is None:
            continue
        if isinstance(values, dict):
            for key in BACKFILL.get(group, ()):
                values.setdefault(key, fields[key]["default"])
        require_fields(values, fields, name=group.replace("_", " ").title())
        for key, field in fields.items():
            value = values[key]
            if "min" in field:
                require_number(value, field)
            elif "choices" in field:
                require_choice(value, field["choices"], field["label"])
            elif "files" in field:
                if not isinstance(value, str) or len(value) > 1024 or "\x00" in value:
                    raise ValueError(f"{field['label']} must be a local filename.")
                if check_files and value and (group != "grade" or values["strength"] != 0):
                    selected_path(field["files"], value)
            elif type(value) is not bool:
                raise ValueError(f"{field['label']} must be enabled or disabled.")
    return config


def grain_strength(finish):
    return finish["film_power"] if finish["grain_mode"] == "film" else finish["grain"]


def configuration_fingerprint(raw):
    config = validate_configuration(raw, check_files=False)
    if grain_strength(config["finish"]) > 0:
        return float("nan")
    files = []
    for category, name in [("upscale_models", (config["scale"] or {}).get("model")),
                           ("luts", config["grade"]["lut"] if config["grade"]["strength"] else "")]:
        if name:
            path = selected_path(category, name)
            stat = Path(path).stat()
            files.append((path, stat.st_mtime_ns, stat.st_size))
    return files
