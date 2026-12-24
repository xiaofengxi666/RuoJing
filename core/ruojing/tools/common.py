"""Argument and result helpers shared by built-in project tools."""
from pydantic import BaseModel

from ..runtime.tools import ToolContext


class NoArgs(BaseModel):
    pass


def _file_versions(ctx: ToolContext) -> dict[str, str]:
    return ctx.state.setdefault("file_revisions", {})


def _asset_brief(asset: dict) -> dict:
    brief = {k: asset[k] for k in ("id", "kind", "name", "source")}
    meta = asset.get("meta", {})
    for key in ("purpose", "size", "stats", "pixel_effect", "derived_from", "sprite"):
        if key in meta:
            brief[key] = meta[key]
    brief["file"] = asset["path"].rsplit("/", 1)[-1]
    return brief
