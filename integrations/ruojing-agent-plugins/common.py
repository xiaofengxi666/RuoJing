"""Shared input checks for RuoJing's native openJiuwen tools."""
import json

from jsonschema import Draft202012Validator
from openjiuwen.core.foundation.tool import Tool, ToolCard


def validate(card, inputs):
    error = next(Draft202012Validator(card.input_params).iter_errors(inputs), None)
    if error:
        field = ".".join(map(str, error.path))
        if error.validator == "required":
            field = next((k for k in error.validator_value if k not in error.instance), field)
        raise ValueError(f"请检查参数 {field or 'inputs'}（{error.validator}）。")
    json.dumps(inputs, allow_nan=False)


def failure(error):
    return {"ok": False, "error": str(error)}
