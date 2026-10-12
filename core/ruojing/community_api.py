"""Local community: publish projects on this machine, browse, like and comment, linked to the Vibe Pay store.

There is no online service behind this; posts live in RUOJING_HOME/community.json so a single
creator can present finished games and their storefront status in one place.
"""
import json
import threading
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .commerce_api import read_product, readiness
from .events import now
from .storage import _write_json, new_id

router = APIRouter(prefix="/api/community", tags=["community"])
AUTHOR = "本机创作者"
MAX_POSTS = 500
MAX_COMMENTS = 200
_lock = threading.Lock()


class PostIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    project_id: str = Field(min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value):
        tags = []
        for tag in (item.strip() for item in value):
            if not tag:
                continue
            if len(tag) > 20:
                raise ValueError("每个标签不超过 20 字")
            if tag not in tags:
                tags.append(tag)
        return tags


class CommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    content: str = Field(min_length=1, max_length=500)


def _path(request: Request) -> Path:
    return request.app.state.services.settings.path.parent / "community.json"


def _read(path: Path) -> dict:
    try:
        data = json.loads(path.read_text("utf-8")) if path.is_file() else {}
    except (OSError, json.JSONDecodeError):
        raise HTTPException(500, "社区数据文件损坏，请检查 community.json") from None
    return {"posts": data.get("posts", []), "comments": data.get("comments", [])}


def _post(data: dict, post_id: str) -> dict:
    post = next((item for item in data["posts"] if item["id"] == post_id), None)
    if not post:
        raise HTTPException(404, "作品不存在或已撤下")
    return post


def _view(request: Request, post: dict, data: dict) -> dict:
    """Store status is read live so price edits and new builds show up without republishing."""
    storage = request.app.state.services.storage
    store = {"project_available": False, "engine": None, "playable": False, "price_cents": None, "store_ready": False}
    try:
        project = storage.get_project(post["project_id"])
        issues, _ = readiness(storage, project)
        product = read_product(storage.project_dir(project["id"]) / "commerce.json")
        store = {"project_available": True, "engine": project["engine"], "playable": bool(project.get("preview_url")),
                 "price_cents": product["price_cents"] if product else None, "store_ready": bool(product) and not issues}
    except (KeyError, OSError, ValueError, HTTPException):
        pass  # The project was removed or its external folder is unavailable.
    comments = sum(1 for comment in data["comments"] if comment["post_id"] == post["id"])
    return {**post, **store, "author": AUTHOR, "preview_url": None, "comments": comments}


@router.get("/posts")
def list_posts(request: Request, tag: str | None = None, limit: int = 50, offset: int = 0):
    data = _read(_path(request))
    posts = sorted(data["posts"], key=lambda post: post["updated_at"], reverse=True)
    if tag:
        posts = [post for post in posts if tag in post["tags"]]
    limit, offset = max(1, min(limit, 100)), max(0, offset)
    return [_view(request, post, data) for post in posts[offset:offset + limit]]


@router.get("/posts/{post_id}")
def get_post(post_id: str, request: Request):
    path = _path(request)
    with _lock:
        data = _read(path)
        post = _post(data, post_id)
        post["views"] = post.get("views", 0) + 1
        _write_json(path, data)
    return _view(request, post, data)


@router.post("/posts")
def publish(body: PostIn, request: Request):
    storage = request.app.state.services.storage
    try:
        storage.get_project(body.project_id)
    except KeyError:
        raise HTTPException(404, "项目不存在") from None
    path = _path(request)
    with _lock:
        data = _read(path)
        # Publishing the same project again updates its post instead of duplicating it.
        post = next((item for item in data["posts"] if item["project_id"] == body.project_id), None)
        if post:
            post.update(body.model_dump(), updated_at=now())
        else:
            if len(data["posts"]) >= MAX_POSTS:
                raise HTTPException(400, f"本机社区最多保存 {MAX_POSTS} 个作品，请先撤下旧作品")
            post = dict(id=new_id("post"), **body.model_dump(), likes=0, liked=False, views=0,
                        created_at=now(), updated_at=now())
            data["posts"].append(post)
        _write_json(path, data)
    return _view(request, post, data)


@router.delete("/posts/{post_id}", status_code=204)
def unpublish(post_id: str, request: Request):
    path = _path(request)
    with _lock:
        data = _read(path)
        _post(data, post_id)
        data["posts"] = [post for post in data["posts"] if post["id"] != post_id]
        data["comments"] = [comment for comment in data["comments"] if comment["post_id"] != post_id]
        _write_json(path, data)


@router.post("/posts/{post_id}/like")
def like(post_id: str, request: Request):
    """Single local creator, so a like is a toggle rather than an ever-growing counter."""
    path = _path(request)
    with _lock:
        data = _read(path)
        post = _post(data, post_id)
        post["liked"] = not post.get("liked", False)
        post["likes"] = 1 if post["liked"] else 0
        _write_json(path, data)
    return {"likes": post["likes"], "liked": post["liked"]}


@router.get("/posts/{post_id}/comments")
def list_comments(post_id: str, request: Request):
    data = _read(_path(request))
    _post(data, post_id)
    return [{**comment, "author": AUTHOR} for comment in data["comments"] if comment["post_id"] == post_id]


@router.post("/posts/{post_id}/comments")
def add_comment(post_id: str, body: CommentIn, request: Request):
    path = _path(request)
    with _lock:
        data = _read(path)
        _post(data, post_id)
        if sum(1 for comment in data["comments"] if comment["post_id"] == post_id) >= MAX_COMMENTS:
            raise HTTPException(400, f"每个作品最多 {MAX_COMMENTS} 条评论")
        comment = dict(id=new_id("cmt"), post_id=post_id, content=body.content, created_at=now())
        data["comments"].append(comment)
        _write_json(path, data)
    return {**comment, "author": AUTHOR}
