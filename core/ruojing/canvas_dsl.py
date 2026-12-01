"""Canvas bindings for numeric literals identified by the DSL compiler."""
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .dsl_properties import TARGET
from .storage import content_revision


class DslBindingQuery(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True, allow_inf_nan=False)
    file: str = Field(min_length=1, max_length=300)
    target: str = Field(pattern=TARGET, max_length=200)
    expected: float | None = None


class DslBinding(DslBindingQuery):
    expected: float


class DslChangeIn(DslBinding):
    id: str = Field(pattern=r"^[A-Za-z0-9_.-]{1,100}$")
    kind: Literal["number"]
    value: float


def property_item(prop):
    target = prop["target"]
    return {"id": "i_" + content_revision(target.encode())[:20], "kind": "number",
            "key": prop["name"][:60], "label": prop["name"][:60], "value": prop["value"], "unit": "",
            "binding": {"file": prop["path"], "target": target, "expected": prop["value"]}}


def property_nodes(properties):
    groups = {}
    for prop in properties:
        if len(prop["target"]) <= 200:
            groups.setdefault(prop["owner"], []).append(property_item(prop))
    nodes = []
    for owner, items in groups.items():
        for offset in range(0, len(items), 60):
            page = offset // 60 + 1
            name = owner or "全局状态"
            data = {"items": items[offset:offset + 60]}
            if owner:
                data["description"] = ""
            nodes.append({"type": "entity" if owner else "params",
                          "name": name[:32] + (f"（{page}）" if page > 1 else ""),
                          "source_key": f"dsl:{'owner:' + owner if owner else 'states'}:{page}", "data": data})
    return nodes
