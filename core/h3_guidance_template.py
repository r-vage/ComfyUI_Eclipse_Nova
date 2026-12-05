"""Editable wording shared by H3 source-guided timelines."""
import hashlib
import json
from functools import lru_cache
from pathlib import Path

from .json_store import read_json_object, update_json_object
from .smart_prompt import PromptFileConflict

_ROOT = Path(__file__).resolve().parents[1]
TEMPLATE_PATH = _ROOT / "prompts" / "h3_video_source.json"
_DEFAULT = _ROOT / ".defaults" / "prompts" / "h3_video_source.json.example"


@lru_cache(maxsize=1)
def _defaults():
    return json.loads(_DEFAULT.read_text(encoding="utf-8"))


def _path():
    if TEMPLATE_PATH.is_symlink() or TEMPLATE_PATH.parent.is_symlink():
        raise ValueError("The H3 prompt template must be a regular file in the prompts folder.")
    return TEMPLATE_PATH


def validate_template(template):
    defaults = _defaults()
    if not isinstance(template, dict) or template.keys() != defaults.keys():
        raise ValueError("The H3 prompt template must contain its five prompt sections.")
    for section, fields in defaults.items():
        values = template[section]
        if not isinstance(values, dict) or values.keys() != fields.keys():
            raise ValueError(f"Unexpected or missing fields in {section}.")
        if any(not isinstance(value, str) or "\0" in value for value in values.values()):
            raise ValueError(f"Use plain text in each {section} field.")
    return template


def load_template():
    return validate_template(read_json_object(_path(), default=_defaults()))


def template_revision(template):
    content = json.dumps(template, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(content).hexdigest()


def editor_document():
    template = load_template()
    return {"template": template, "defaults": _defaults(), "revision": template_revision(template)}


def save_template(template, revision):
    validate_template(template)

    def update(current):
        if template_revision(current) != revision:
            raise PromptFileConflict("The H3 prompt template changed. Reload the file to see the newer version.")
        current.update(template)

    saved = update_json_object(_path(), update, default=_defaults())
    return {"revision": template_revision(saved)}
