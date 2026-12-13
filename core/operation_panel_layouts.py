# Explicit layouts for the remaining fixed-input utility panels.
# Values, bounds and processing stay owned by each operation's schema/engine.


def bar(key, label, choice=None, toggles=(), **options):
    return {"key": key, "label": label, "choice": choice, "toggles": list(toggles), **options}


def section(key, label, rows, **options):
    return {"key": key, "label": label, "rows": rows, **options}


LAYOUTS = {
    "indices": {"rows": [["indices"]], "overrides": ["indices"]},
    "string_from_list": {"rows": [["index"]], "overrides": ["index"]},
    "add_folder": {"rows": [["folder_name"]], "overrides": ["folder_name"]},
    "filename": {"bars": [bar("date", "Date/time", "add_date_time")],
                 "rows": [["file_name_prefix"], ["date_time_format"]],
                 "when": {"date_time_format": ["add_date_time", ["prefix", "postfix"]]},
                 "overrides": ["file_name_prefix"]},
    "rife_multiplier": {"rows": [["source_fps", "target_fps"]], "overrides": ["source_fps", "target_fps"]},
    "batch_overlap": {"bars": [bar("side", "Search", "overlap_side")],
                      "rows": [["overlap"], ["overlap_mode"]], "overrides": ["overlap"]},
    "batch_rife": {"bars": [bar("side", "Search", "overlap_side"),
                            bar("options", "Options", toggles=["rife_fast_mode", "rife_ensemble"], when=["rife_model", {"not": "none"}])],
                   "rows": [["overlap"], ["rife_model"]],
                   "sections": [section("rife", "Interpolation", [["rife_transition_frames", "rife_scale_factor"]],
                                        when=["rife_model", {"not": "none"}])],
                   "overrides": ["overlap", "rife_transition_frames"]},
    "batch_slice": {"rows": [["start", "end"]], "overrides": ["start", "end"],
                    "note": "End is inclusive; 0 keeps the remaining frames. Negative indices count from the end."},
    "batch_strip": {"bars": [bar("position", "Position", "position")], "rows": [["strip_count"]],
                    "overrides": ["strip_count"]},
    "align_size": {"bars": [bar("mode", "Mode", "mode")], "rows": [["divisor"], ["pad_fill"], ["resize_method"]],
                   "when": {"pad_fill": ["mode", "grow"], "resize_method": ["mode", "resize"]},
                   "overrides": ["divisor", "mode", "pad_fill", "resize_method"]},
    "inset": {"rows": [["inset_top", "inset_bottom"], ["inset_left", "inset_right"]],
              "overrides": ["inset_top", "inset_bottom", "inset_left", "inset_right"]},
    "tile_assembly": {"rows": [["padding"]], "overrides": ["padding"]},
    "tile_decode": {"rows": [["tile_size", "overlap"], ["padding"]],
                    "overrides": ["tile_size", "overlap", "padding"],
                    "note": "Zero tile size or overlap uses the tile plan's values."},
    "tile_split": {"rows": [["width_factor", "height_factor"], ["overlap_rate", "align_override"]],
                   "overrides": ["width_factor", "height_factor", "overlap_rate", "align_override"],
                   "note": "Alignment 0 uses the connected VAE's spatial ratio."},
    "mask_segs": {"bars": [bar("options", "Options", toggles=["combined", "bbox_fill", "contour_fill"])],
                  "rows": [["crop_factor", "drop_size"]], "overrides": ["combined", "crop_factor"]},
    "controlnet_union": {"rows": [["type"]]},
    "replace": {"sections": [section("text", "Text", [["String"]]),
                             section("replacement", "Replacement", [["Regex"], ["ReplaceWith"]])],
                "multiline": ["String"], "overrides": ["String", "Regex", "ReplaceWith"]},
    "resolution_scale": {"rows": [["factor", "divisible_by"]], "overrides": ["factor", "divisible_by"]},
    "note": {"rows": [["text"]], "multiline": ["text"], "annotation": True},
    "segs_preview": {"preview": True},
}

LABELS = {
    "source_fps": "Source FPS", "target_fps": "Target FPS", "rife_model": "RIFE model",
    "rife_transition_frames": "Transition frames", "rife_fast_mode": "Fast mode",
    "rife_ensemble": "Ensemble", "rife_scale_factor": "RIFE scale", "bbox_fill": "Fill bounds",
    "contour_fill": "Fill contours", "file_name_prefix": "Filename prefix", "String": "Text",
    "Regex": "Regex", "ReplaceWith": "Replacement", "width_factor": "Columns", "height_factor": "Rows",
    "align_override": "Alignment",
}

CHOICE_LABELS = {
    "ghost_zoom": "Ghost zoom", "light_leak": "Flash / light leak", "block_glitch": "Block glitch",
    "zoom_blur": "Zoom blur", "dip_to_black": "Dip to black", "source": "Source", "new_images": "New",
    "both": "Both", "disable": "Off", "prefix": "Prefix", "postfix": "Suffix", "auto": "Auto",
    "shrink": "Crop", "grow": "Pad", "resize": "Resize", "start": "Start", "end": "End",
    "linear": "Linear", "pyramid": "Pyramid",
}
