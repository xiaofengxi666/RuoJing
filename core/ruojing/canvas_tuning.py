"""Stable canvas bindings into the parameters of a Web game's tuning.json."""
import json
import re
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .game_tuning import FILE, parse_tuning


class TuningBindingQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    file: Literal["tuning.json"]
    parameter: str = Field(pattern=r"^[a-z][a-z0-9_]{0,39}$")


class TuningBinding(TuningBindingQuery):
    expected: float


class TuningChange(TuningBinding):
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")
    kind: Literal["number"]
    value: float


def parameter_items(text):
    try:
        document = parse_tuning(text.encode("utf-8"))
    except ValueError:
        return []
    return [{"id": p.id, "key": p.id, "label": p.name[:60], "kind": "number", "value": p.value,
             "unit": p.unit[:12], "min": p.min, "max": p.max, "step": p.step,
             "binding": {"file": FILE, "parameter": p.id, "expected": p.value}}
            for p in document.parameters]


# Match whole JSON string tokens so a quoted field name inside a label is skipped.
_STRING = re.compile(r'"(?:[^"\\]|\\.)*"')
_NUMBER_FIELD = re.compile(r'\s*:\s*(-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)')


def apply_parameter_changes(text, changes):
    document = parse_tuning(text.encode("utf-8"))
    parameters = {p.id: p for p in document.parameters}
    values = {}
    for change in changes:
        parameter = parameters.get(change.parameter)
        if not parameter or parameter.value != change.expected:
            raise ValueError(f"玩法参数 {change.parameter} 已改变，请重新读取当前值")
        if change.parameter in values and values[change.parameter] != change.value:
            raise ValueError(f"同一参数 {parameter.name} 收到了两个不同的目标值")
        values[change.parameter] = change.value
    target = document.with_values(values)

    # Keep whitespace and unrelated literals intact, including anchors saved by older canvases.
    spans = []
    for token in _STRING.finditer(text):
        if json.loads(token[0]) == "value" and (number := _NUMBER_FIELD.match(text, token.end())):
            spans.append(number.span(1))
    if len(spans) != len(document.parameters):
        raise ValueError("tuning.json 的参数值字段不唯一")
    for (start, end), before, after in reversed(list(zip(spans, document.parameters, target.parameters))):
        if before.value != after.value:
            value = int(after.value) if after.value.is_integer() else after.value
            text = text[:start] + json.dumps(value, allow_nan=False) + text[end:]
    return text
