# Multiline editor with optional filtering and a switchable STRING output.

import nodes
from comfy_api.latest import io

from ..core import CATEGORY
from ..core.multiline_configuration import (
    DEFAULT_CONFIGURATION,
    MAX_TEXT_LENGTH,
    WIDGET_TYPE,
    text_outputs,
    validate_configuration,
)


class RvText_Multiline(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        return io.Schema(
            node_id="String Multiline [Eclipse Nova]",
            display_name="String Multiline",
            category=CATEGORY.MAIN.value + CATEGORY.TEXT.value,
            description="Choose String for the complete text or String List for one item per nonblank line. Filter removes editor patterns from input_string. Preview shows the complete result. Stop pauses after a changed execution. Queue again unchanged to continue.",
            is_output_node=True,
            inputs=[
                io.String.Input("configuration", socketless=True, default=DEFAULT_CONFIGURATION,
                                extra_dict={"widgetType": WIDGET_TYPE, "editorSpec": {"maxTextLength": MAX_TEXT_LENGTH}}),
                io.String.Input("input_string", optional=True, force_input=True,
                                tooltip="Filter off: optional prefix, prepended verbatim to string and trimmed before each list item. Filter on: source prompt to filter using the patterns in the editor."),
                io.AnyType.Input("run_after", optional=True,
                                 tooltip="Wait for this upstream branch before running. A blocked branch skips the editor. Its value is ignored."),
            ],
            outputs=[io.String.Output("string", is_output_list=True,
                                      tooltip="String preserves line breaks. String List trims nonblank lines and applies the optional prefix to each item.")],
        )

    @classmethod
    def validate_inputs(cls, configuration):
        try:
            validate_configuration(configuration)
        except (TypeError, ValueError) as error:
            return str(error)
        return True

    @classmethod
    def execute(cls, configuration, input_string=None, run_after=None):
        config = validate_configuration(configuration)
        text, items = text_outputs(config, input_string)
        ui = {"eclipse_multiline": [{"text": text}]} if config.get("preview", False) else {}
        if config.get("stop", False):
            # Normal ComfyUI caching lets an unchanged re-queue continue.
            nodes.interrupt_processing()
        return io.NodeOutput(items, ui=ui)
