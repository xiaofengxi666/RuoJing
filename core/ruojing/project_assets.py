"""Find and copy media from another project in the creator's local library."""
import hashlib
import re
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from .paths import filesystem_path
from .preview import ordinary_file
from .storage import FileConflictError, _atomic_write, content_revision

MediaKind = Literal["image", "model", "audio", "video"]
EXTENSIONS = {
    "image": {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp", ".avif"},
    "model": {".glb", ".vrm", ".obj", ".fbx", ".vrma"},
    "audio": {".wav", ".mp3", ".ogg", ".m4a", ".flac"},
    "video": {".mp4", ".webm"},
}
COPY_LIMIT = 64 * 1024 * 1024
SEARCH_LIMIT = 40
REUSABLE_META = ("kind", "model", "provider", "license", "width", "height", "seconds", "requested_seconds",
                 "sheet", "pixel_effect", "purpose")


class ReuseProjectAsset(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    source_project_id: str = Field(pattern=r"^prj_[A-Za-z0-9_]{1,64}$")
    asset_id: str = Field(pattern=r"^ast_[A-Za-z0-9_]{1,64}$")
    expected_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")


def _media_file(store, pid, asset):
    relative = asset["path"]
    if not relative.startswith(("assets/", "game/")) or Path(relative).suffix.lower() not in EXTENSIONS.get(asset["kind"], ()):
        raise ValueError("素材类型或文件格式不支持跨项目复用")
    return filesystem_path(ordinary_file(store.project_dir(pid), relative))


def _digest(path):
    if not 0 < path.stat().st_size <= COPY_LIMIT:
        raise ValueError("可复用的素材须非空且不超过 64 MiB")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def search_project_assets(store, pid, query="", kind=None):
    store.get_project(pid)
    terms = re.findall(r"[\w-]+", query.casefold())
    results = []
    for project in store.list_projects():
        source_id = project["id"]
        if source_id == pid:
            continue
        try:
            assets = store.list_assets(source_id)
        except (OSError, ValueError):
            continue
        for asset in assets:
            if kind is not None and asset["kind"] != kind:
                continue
            metadata = asset.get("meta") or {}
            fields = " ".join(str(field) for field in (project["name"], asset["name"], asset["kind"],
                                                       metadata.get("kind", ""), metadata.get("purpose", "")))
            if not all(term in fields.casefold() for term in terms):
                continue
            try:
                path = _media_file(store, source_id, asset)
                digest = _digest(path)
            except (KeyError, OSError, ValueError):
                continue
            results.append(dict(id=asset["id"], kind=asset["kind"], name=asset["name"], source=asset["source"],
                                project_id=source_id, project_name=project["name"], sha256=digest,
                                audio_kind=metadata.get("kind") if asset["kind"] == "audio" else None,
                                license=metadata.get("license")))
            if len(results) == SEARCH_LIMIT:
                return results
    return results


def copy_project_asset(store, pid, body: ReuseProjectAsset):
    with store._lock:
        store.get_project(pid)
        store.get_project(body.source_project_id)
        if body.source_project_id == pid:
            raise ValueError("此素材已在当前项目中")
        asset = store.get_asset(body.source_project_id, body.asset_id)
        path = _media_file(store, body.source_project_id, asset)
        with path.open("rb") as stream:
            data = stream.read(COPY_LIMIT + 1)
        if not 0 < len(data) <= COPY_LIMIT:
            raise ValueError("可复用的素材须非空且不超过 64 MiB")
        if content_revision(data) != body.expected_sha256:
            raise FileConflictError("源素材已改变，请重新搜索后再复制")
        origin = dict(project_id=body.source_project_id, asset_id=body.asset_id,
                      source=asset["source"], sha256=body.expected_sha256)
        for saved in store.list_assets(pid):
            if (saved.get("meta") or {}).get("reused_from") == origin:
                try:
                    if _digest(_media_file(store, pid, saved)) == body.expected_sha256:
                        return saved, False
                except (OSError, ValueError):
                    continue
        output = store.new_asset_path(pid, asset["kind"], path.suffix.lower(), asset["name"])
        metadata = {key: asset["meta"][key] for key in REUSABLE_META if key in (asset.get("meta") or {})}
        _atomic_write(output, data)
        return store.add_asset(pid, asset["kind"], output, name=asset["name"], source="project_asset",
                               meta={**metadata, "reused_from": origin}), True
