"""Creator community and the public directory of this Core instance's released games."""
import json
import os
import re
import shutil
import tempfile
import threading
from html.parser import HTMLParser
from ipaddress import ip_address
from pathlib import Path
from typing import Literal
from urllib.parse import urlsplit
from weakref import WeakValueDictionary

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse, HTMLResponse, RedirectResponse, Response
from starlette.background import BackgroundTask
from pydantic import BaseModel, ConfigDict, Field, field_validator

from .commerce_api import read_product, readiness
from .events import now
from .gallery_site import GALLERY_CSS, GALLERY_JS, gallery_page
from .preview import game_content_type, ordinary_file
from .promo import CoverChoice
from .storage import _write_json, new_id

router = APIRouter(prefix="/api/community", tags=["community"])
public_router = APIRouter(tags=["community-public"])
AUTHOR = "本机创作者"
MAX_POSTS = 500
MAX_COMMENTS = 200
MAX_RELEASES = 100
MAX_RELEASE_BYTES = 512 * 1024 * 1024
POST_ID = re.compile(r"^post_[a-f0-9]{12}$")
RELEASE_ID = re.compile(r"^rel_[a-f0-9]{12}$")
_lock = threading.Lock()
_player_data_locks = WeakValueDictionary()


def _clean_tags(value):
    tags = []
    for tag in (item.strip() for item in value):
        if not tag:
            continue
        if len(tag) > 20:
            raise ValueError("每个标签不超过 20 字")
        if tag not in tags:
            tags.append(tag)
    return tags


class PostIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=100)
    description: str = Field(min_length=1, max_length=500)
    project_id: str = Field(min_length=1, max_length=80)
    tags: list[str] = Field(default_factory=list, max_length=6)

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value):
        return _clean_tags(value)


class PostPatchIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    title: str | None = Field(default=None, min_length=1, max_length=100)
    description: str | None = Field(default=None, min_length=1, max_length=500)
    project_id: str | None = Field(default=None, min_length=1, max_length=80)
    tags: list[str] | None = Field(default=None, max_length=6)

    @field_validator("tags")
    @classmethod
    def clean_tags(cls, value):
        if value is None:
            return value
        return _clean_tags(value)


class CommentIn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    content: str = Field(min_length=1, max_length=500)


class ReleaseIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    scope: str = Field(pattern=r"^(full|trial)$")
    public_content_confirmed: bool = Field(strict=True)
    cover: CoverChoice | None = None

    @field_validator("public_content_confirmed")
    @classmethod
    def require_public_confirmation(cls, value):
        if not value:
            raise ValueError("请确认公开当前版本内容")
        return value


class PublicPlayIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_url: str = Field(min_length=1, max_length=512)
    public_play_confirmed: Literal[True]


def _path(request: Request) -> Path:
    return request.app.state.services.settings.path.parent / "community.json"


def _release_root(request: Request) -> Path:
    return request.app.state.services.settings.path.parent / "community_releases"


def player_data_lock(request: Request, post_id: str):
    key = _release_root(request) / post_id
    with _lock:
        return _player_data_locks.setdefault(key, threading.Lock())


def _public_base(request: Request) -> str:
    configured = os.environ.get("RUOJING_COMMUNITY_PUBLIC_URL", "").strip().rstrip("/")
    if not configured:
        return str(request.base_url).rstrip("/")
    try:
        parsed = urlsplit(configured)
        if (parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password
                or parsed.path not in {"", "/"} or parsed.query or parsed.fragment):
            raise ValueError
    except ValueError:
        raise HTTPException(500, "RUOJING_COMMUNITY_PUBLIC_URL 必须是无路径的 HTTP(S) 根地址") from None
    return configured


def _post_id(value: str) -> str:
    if not POST_ID.fullmatch(value):
        raise HTTPException(404, "作品不存在或已撤下")
    return value


def _release_record(post: dict, release_id: str) -> dict:
    if not RELEASE_ID.fullmatch(release_id):
        raise HTTPException(404, "作品版本不存在或已撤下")
    release = next((item for item in post.get("releases", []) if item.get("id") == release_id), None)
    if not release:
        raise HTTPException(404, "作品版本不存在或已撤下")
    return release


def _release_url(base: str, post_id: str, release_id: str) -> str:
    return f"{base}/community/play/{post_id}/releases/{release_id}/"


def _configured_https(base):
    if not os.environ.get("RUOJING_COMMUNITY_PUBLIC_URL", "").strip():
        return False
    parsed = urlsplit(base)
    host = (parsed.hostname or "").rstrip(".").lower()
    if parsed.scheme != "https":
        return False
    try:
        return ip_address(host).is_global
    except ValueError:
        return "." in host and not host.endswith((".localhost", ".local", ".internal"))


def _release_view(base: str, post_id: str, release: dict) -> dict:
    result = {key: release[key] for key in
              ("id", "version", "revision", "source_revision", "scope", "created_at") if key in release}
    result["url"] = _release_url(base, post_id, release["id"])
    checked = release.get("public_play") or {}
    if _configured_https(base):
        result["share_access"] = "verified" if checked.get("url") == result["url"] else "pending"
        if result["share_access"] == "verified":
            result["public_verified_at"] = checked["at"]
    else:
        result["share_access"] = "local"
    if release.get("cover"):
        result["cover_url"] = result["url"] + "cover.jpg"
    return result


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
    base = _public_base(request)
    releases = [_release_view(base, post["id"], release) for release in post.get("releases", [])]
    latest = releases[-1] if releases else None
    return {**post, **store, "author": AUTHOR, "preview_url": None, "comments": comments,
            "releases": releases, "latest_release": latest,
            "share_url": f"{base}/community/play/{post['id']}/" if latest else None,
            "cover_url": latest.get("cover_url") if latest else None}


@router.get("/posts")
def list_posts(request: Request, tag: str | None = None, project_id: str | None = None,
               limit: int = 50, offset: int = 0):
    data = _read(_path(request))
    posts = sorted(data["posts"], key=lambda post: post["updated_at"], reverse=True)
    if tag:
        posts = [post for post in posts if tag in post["tags"]]
    if project_id:
        posts = [post for post in posts if post["project_id"] == project_id]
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


@router.patch("/posts/{post_id}")
def update_post(post_id: str, body: PostPatchIn, request: Request):
    storage = request.app.state.services.storage
    with _lock:
        data = _read(_path(request))
        post = _post(data, post_id)
        if body.project_id is not None and body.project_id != post["project_id"]:
            raise HTTPException(409, "作品所属项目不能更改")
        try:
            storage.get_project(post["project_id"])
        except KeyError:
            raise HTTPException(404, "项目不存在") from None
        changes = body.model_dump(exclude_unset=True)
        if not changes or any(value is None for value in changes.values()):
            raise HTTPException(422, "请至少更新一项作品资料")
        post.update(changes, updated_at=now())
        _write_json(_path(request), data)
    return _view(request, post, data)


@router.post("/posts/{post_id}/releases")
def publish_release(post_id: str, body: ReleaseIn, request: Request):
    post_id = _post_id(post_id)
    path = _path(request)
    with _lock:
        data = _read(path)
        post = _post(data, post_id)
        if len(post.get("releases", [])) >= MAX_RELEASES:
            raise HTTPException(400, f"每个作品最多保留 {MAX_RELEASES} 个发布版本")
        project_id = post["project_id"]
        title, description = post["title"], post["description"]

    release_id = new_id("rel")
    destination = _release_root(request) / post_id / release_id
    from .community_release_artifacts import create_release_snapshot
    metadata = create_release_snapshot(request.app.state.services.storage, project_id, body.expected_revision,
        body.scope, destination, body.cover, title=title, description=description)
    release = {"id": release_id, "revision": metadata["revision"], "title": title, "description": description,
               "source_revision": metadata["source_revision"], "scope": metadata["scope"],
               "created_at": now(), "files": metadata["files"], **({"cover": metadata["cover"]} if metadata.get("cover") else {})}
    release_size = sum(item.get("size", 0) for item in metadata["files"])
    try:
        with _lock:
            data = _read(path)
            post = _post(data, post_id)
            releases = post.setdefault("releases", [])
            if post["project_id"] != project_id:
                raise HTTPException(409, "作品所属项目已更改")
            if len(releases) >= MAX_RELEASES:
                raise HTTPException(400, f"每个作品最多保留 {MAX_RELEASES} 个发布版本")
            used = sum(sum(item.get("size", 0) for item in release_item.get("files", [])) for release_item in releases)
            if used + release_size > MAX_RELEASE_BYTES:
                raise HTTPException(400, "作品发布版本总资源不能超过 512 MiB")
            release["version"] = f"v{len(releases) + 1}"
            releases.append(release)
            post["updated_at"] = now()
            _write_json(path, data)
    except Exception:
        shutil.rmtree(destination, ignore_errors=True)
        raise
    return _view(request, post, data)


@router.post("/posts/{post_id}/releases/{release_id}/confirm-public-play")
def confirm_public_play(post_id: str, release_id: str, body: PublicPlayIn, request: Request):
    post_id = _post_id(post_id)
    base = _public_base(request)
    if not _configured_https(base):
        raise HTTPException(409, "请先配置玩家可访问的 HTTPS 地址")
    path = _path(request)
    with _lock:
        data = _read(path)
        post = _post(data, post_id)
        release = _release_record(post, release_id)
        url = _release_url(base, post_id, release_id)
        if body.expected_url != url:
            raise HTTPException(409, "固定版本链接已变更，请重新试玩后确认")
        if (release.get("public_play") or {}).get("url") != url:
            release["public_play"] = {"url": url, "at": now()}
            _write_json(path, data)
    return _view(request, post, data)


@router.get("/posts/{post_id}/releases/{release_id}/download")
def download_player_release(post_id: str, release_id: str, request: Request):
    from .community_release_artifacts import write_player_zip
    post = _post(_read(_path(request)), _post_id(post_id))
    release = _release_record(post, release_id)
    root = _release_root(request) / post_id / release_id
    with tempfile.NamedTemporaryFile(suffix=".zip", delete=False) as output:
        archive = Path(output.name)
    try:
        write_player_zip(archive, root, release)
        return FileResponse(archive, media_type="application/zip",
            filename=f"{post_id}-{release['version']}-player.zip",
            background=BackgroundTask(archive.unlink, missing_ok=True))
    except (OSError, ValueError) as error:
        archive.unlink(missing_ok=True)
        raise HTTPException(409, "无法读取完整的已发布版本，请检查发布快照") from error
    except BaseException:
        archive.unlink(missing_ok=True)
        raise


@router.delete("/posts/{post_id}", status_code=204)
def unpublish(post_id: str, request: Request):
    post_id = _post_id(post_id)
    path = _path(request)
    with player_data_lock(request, post_id):
        with _lock:
            data = _read(path)
            _post(data, post_id)
            if request.app.state.services.community_payments.orders.blocks_withdrawal(post_id):
                raise HTTPException(409, "请先停售，并处理已付款和待付款订单。停售后玩家仍可下载已购版本。")
            data["posts"] = [post for post in data["posts"] if post["id"] != post_id]
            data["comments"] = [comment for comment in data["comments"] if comment["post_id"] != post_id]
            _write_json(path, data)
        shutil.rmtree(_release_root(request) / post_id, ignore_errors=True)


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


class _ReleasedPageMetadata(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.title = ""
        self.description = ""
        self._in_title = False

    def handle_starttag(self, tag, attrs):
        values = dict(attrs)
        if tag == "title":
            self._in_title = True
        elif tag == "meta" and values.get("name", "").lower() == "description":
            self.description = values.get("content", "")

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False

    def handle_data(self, data):
        if self._in_title:
            self.title += data


def _gallery_game(root: Path, post_id: str, release: dict):
    entry = f"{post_id}/releases/{release['id']}/"
    title, description = release.get("title"), release.get("description")
    if title is None or description is None:
        # Older releases stored the approved copy only in the generated landing page.
        try:
            page = ordinary_file(root / post_id / release["id"], "index.html").read_text("utf-8")
        except (OSError, ValueError):
            return None
        metadata = _ReleasedPageMetadata()
        metadata.feed(page)
        if not metadata.title:
            return None
        title = metadata.title
        description = metadata.description
    return {"title": title, "description": description, "scope": release["scope"], "revision": release["revision"],
            "entry": entry, "cover": entry + "cover.jpg" if release.get("cover") else None}


@public_router.get("/community/play", include_in_schema=False)
def gallery_redirect(request: Request):
    address = f"{_public_base(request)}/community/play/"
    if request.url.query:
        address += "?" + request.url.query
    return RedirectResponse(address, status_code=302)


@public_router.get("/community/play/", response_class=HTMLResponse)
def public_gallery(request: Request):
    posts = [post for post in _read(_path(request))["posts"] if post.get("releases")]
    posts.sort(key=lambda post: post["releases"][-1]["created_at"], reverse=True)
    root = _release_root(request)
    games = []
    for post in posts:
        game = _gallery_game(root, post["id"], post["releases"][-1])
        if game:
            games.append(game)
    return gallery_page("社区作品", "选择一个已发布的游戏，直接在浏览器中试玩。", games)


@public_router.get("/community/play/gallery.css", include_in_schema=False)
def public_gallery_styles():
    return Response(GALLERY_CSS, media_type="text/css")


@public_router.get("/community/play/gallery.js", include_in_schema=False)
def public_gallery_script():
    return Response(GALLERY_JS, media_type="text/javascript")


@public_router.get("/community/play/{post_id}")
@public_router.get("/community/play/{post_id}/")
def share_current(post_id: str, request: Request):
    post_id = _post_id(post_id)
    post = _post(_read(_path(request)), post_id)
    releases = post.get("releases", [])
    if not releases:
        raise HTTPException(404, "作品尚无公开版本")
    return RedirectResponse(_release_url(_public_base(request), post_id, releases[-1]["id"]), status_code=302)


@public_router.get("/community/play/{post_id}/releases/{release_id}")
@public_router.get("/community/play/{post_id}/releases/{release_id}/")
def share_release(post_id: str, release_id: str, request: Request):
    post_id = _post_id(post_id)
    post = _post(_read(_path(request)), post_id)
    _release_record(post, release_id)
    return RedirectResponse(_release_url(_public_base(request), post_id, release_id) + "index.html", status_code=302)


@public_router.get("/community/play/{post_id}/releases/{release_id}/{asset:path}")
def read_release_asset(post_id: str, release_id: str, asset: str, request: Request):
    post_id = _post_id(post_id)
    post = _post(_read(_path(request)), post_id)
    release = _release_record(post, release_id)
    allowed = {item.get("path") for item in release.get("files", [])}
    if asset != "index.html" and asset not in allowed:
        raise HTTPException(404, "作品资源不存在")
    try:
        source = ordinary_file(_release_root(request) / post_id / release_id, asset)
    except (ValueError, OSError):
        raise HTTPException(404, "作品资源不存在") from None
    if asset == "index.html":
        # Only the trusted landing page is enhanced. Downloads keep the static snapshot.
        document = source.read_text("utf-8").replace("</head>",
            '<link rel="stylesheet" href="/community/play/sdk/player.css">'
            '<script src="/community/play/sdk/host.js"></script></head>', 1)
        document = document.replace('sandbox="allow-scripts allow-same-origin allow-pointer-lock"',
                                    'sandbox="allow-scripts allow-pointer-lock"', 1)
        document = document.replace('<a href="./play/index.html">全屏玩</a>',
                                    '<button type="button" id="player-fullscreen">全屏玩</button>', 1)
        document = document.replace("<body><main>", '<body><main><a href="/community/play/">← 社区作品</a>', 1)
        return HTMLResponse(document)
    return FileResponse(source, media_type=game_content_type(source), content_disposition_type="inline")
