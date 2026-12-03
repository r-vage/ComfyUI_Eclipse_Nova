# Read-only text preview with an optional pause in the current run.

from comfy_api.latest import io

from ..core import CATEGORY
from ..core.prompt_review import review_fingerprint, wait_for_review
from ..core.review_preview import (
    DEFAULT_CONFIGURATION,
    WIDGET_TYPE,
    format_value,
    validate_configuration,
)


class RvTools_ShowAnyStop(io.ComfyNode):
    @classmethod
    def define_schema(cls):
        template = io.MatchType.Template("any_type")
        return io.Schema(
            node_id="Show Any Stop [Eclipse Nova]",
            display_name="Show Any Stop",
            category=CATEGORY.MAIN.value + CATEGORY.TOOLS.value,
            description="Display any input as text. Enable Pause before queueing to inspect the value, then Continue the same run or Cancel run. Play runs this node and its required inputs.",
            is_input_list=True,
            is_output_node=True,
            inputs=[
                io.MatchType.Input("anything", template=template, optional=True),
                io.String.Input("configuration", socketless=True, default=DEFAULT_CONFIGURATION,
                                extra_dict={"widgetType": WIDGET_TYPE, "editorSpec": {"kind": "text"}}),
            ],
            outputs=[io.MatchType.Output(template, id="output", is_output_list=True)],
            hidden=[io.Hidden.unique_id, io.Hidden.extra_pnginfo, io.Hidden.dynprompt],
        )

    @classmethod
    def validate_inputs(cls, configuration):
        try:
            validate_configuration(configuration)
        except (TypeError, ValueError) as error:
            return str(error)
        return True

    @classmethod
    def fingerprint_inputs(cls, configuration, **kwargs):
        # Identical preview nodes each need their own approval, just like Prompt Review.
        return review_fingerprint(validate_configuration(configuration)["stop"], cls.hidden)

    @classmethod
    def execute(cls, configuration, anything=None):
        config = validate_configuration(configuration)
        values = list(anything) if anything is not None else []
        ui = {"text": [format_value(value) for value in values]}
        if config["stop"]:
            wait_for_review({"kind": "preview", **ui}, cls.hidden)
        return io.NodeOutput(values, ui=ui)
