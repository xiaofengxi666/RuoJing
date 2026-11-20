"""Export a creator-selected collection of frozen Web games as one static site."""
import hashlib
import json
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.background import BackgroundTask

from .events import now
from .gallery_site import GALLERY_CSS, GALLERY_JS, gallery_page
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .promo import COVER_FILE, CoverChoice
from .publishing_api import DEPLOY_README, MAX_BYTES, landing_page, public_cover, publication_source, public_delivery, write_site
from .runtime.rollout import RecoveryRequired, RunLease

router = APIRouter(prefix='/api/publications/gallery', tags=['publication'])
MAX_GALLERY_BYTES = 256 * 1024 * 1024


class GalleryGame(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    project_id: str = Field(pattern=r'^prj_[A-Za-z0-9_]+$', max_length=100)
    expected_revision: str = Field(pattern=r'^[a-f0-9]{64}$')
    scope: Literal['trial', 'full']
    description: str = Field('', max_length=600)
    cover: CoverChoice | None = None


class GalleryIn(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)
    title: str = Field(min_length=1, max_length=80)
    description: str = Field('', max_length=600)
    games: list[GalleryGame] = Field(min_length=1, max_length=12)
    public_content_confirmed: Literal[True]

    @model_validator(mode='after')
    def unique_projects(self):
        if len({game.project_id for game in self.games}) != len(self.games):
            raise ValueError('同一项目只能选择一个公开版本')
        return self


GALLERY_README = '''# 独立作品画廊

这是创作者选定作品的静态画廊，不含账号、在线投稿、排行榜或上传服务。
首页支持搜索、公开范围筛选和浏览器分享；每个作品有独立地址与返回画廊入口。

将 site/ 全部内容部署到同一位置，支持域名根目录或子目录（如 /games/）。
不要只上传首页，games/ 下包含每个作品固定版本的入口和游戏资源。
画廊和作品介绍页使用相对路径；游戏内部如有绝对资源路径，需要单独适配。
release.json 记录全部公开文件的 SHA-256，以及每个作品的版本和公开范围。
作品简介来自导出时填写的公开简介，未直接使用项目内部需求描述。

更新或撤下作品时，重新选择作品、导出并整体替换部署目录。
不要只覆盖同名文件：必须删除旧部署中不再包含的 games/ 子目录，
或采用版本目录部署并在切换后停用旧目录，避免旧作品仍能通过旧链接访问。

'''


@router.post('/download')
def export_gallery(body: GalleryIn, request: Request):
    store = request.app.state.services.storage
    leases, archive_path = [], None
    try:
        # Resolve each project before creating lock directories; retain all leases until complete.
        for pid in sorted(game.project_id for game in body.games):
            storage(request, pid)
            leases.append(RunLease(store.project_dir(pid) / 'runtime' / 'project'))
        with store._lock:
            projects = {}
            source_revisions = {}
            deliveries = {}
            sources = {}
            covers = {}
            for game in body.games:
                pid = game.project_id
                project = store.get_project(pid)
                try:
                    ensure_idle(store, pid)
                except LibraryConflict:
                    raise HTTPException(409, f'「{project["name"]}」正在制作，请结束本轮运行后导出') from None
                root, allowed, issues, trial = publication_source(store, project, game.expected_revision)
                sources[pid] = root, allowed
                if issues:
                    raise HTTPException(400, f'「{project["name"]}」：' + '；'.join(issues))
                if game.scope == 'trial' and not trial:
                    raise HTTPException(400, f'「{project["name"]}」尚无独立试玩版，请重新选择公开范围')
                if store.game_revision(pid) != game.expected_revision:
                    raise HTTPException(409, f'「{project["name"]}」版本已改变，请重新检查所选作品')
                projects[pid] = project
                source_revisions[pid] = store.source_revision(pid)
                deliveries[pid] = public_delivery(store, pid, game.expected_revision)
                covers[pid] = public_cover(store, pid, game.expected_revision, game.cover)
            fd, name = tempfile.mkstemp(suffix='.zip')
            os.close(fd)
            archive_path = Path(name)
            with zipfile.ZipFile(archive_path, 'w', zipfile.ZIP_DEFLATED) as archive:
                games, files, size = [], [], 0

                def add_page(relative, content):
                    nonlocal size
                    data = content.encode('utf-8') if isinstance(content, str) else content
                    size += len(data)
                    if size > MAX_GALLERY_BYTES:
                        raise ValueError('画廊总资源超过 256 MiB，请减少作品或精简资源')
                    archive.writestr('site/' + relative, data)
                    files.append(dict(path=relative, size=len(data), sha256=hashlib.sha256(data).hexdigest()))

                for game in body.games:
                    pid = game.project_id
                    project = projects[pid]
                    prefix = f'games/{pid}/'
                    root, allowed = sources[pid]
                    assets = write_site(archive, root, game.scope, allowed=allowed,
                        prefix=prefix + 'play/', max_bytes=min(MAX_BYTES, MAX_GALLERY_BYTES - size))
                    files.extend(assets)
                    size += sum(item['size'] for item in assets)
                    if covers[pid]:
                        add_page(prefix + COVER_FILE, covers[pid])
                    add_page(prefix + 'index.html', landing_page(dict(name=project['name'], description=game.description),
                        game.expected_revision, game.scope, gallery=True, cover=bool(covers[pid])))
                    games.append(dict(project_id=pid, title=project['name'], description=game.description,
                        dimension=project['dimension'], scope=game.scope, revision=game.expected_revision,
                        source_revision=source_revisions[pid], delivery=deliveries[pid], entry=prefix,
                        **({'cover': prefix + COVER_FILE} if covers[pid] else {})))
                add_page('gallery.css', GALLERY_CSS)
                add_page('gallery.js', GALLERY_JS)
                add_page('index.html', gallery_page(body.title, body.description, games))
                archive.writestr('README.md', GALLERY_README + DEPLOY_README)
                archive.writestr('Dockerfile', 'FROM nginx:stable-alpine\nCOPY site/ /usr/share/nginx/html/\n')
                archive.writestr('.dockerignore', '*\n!site/\n!site/**\n!Dockerfile\n')
                archive.writestr('release.json', json.dumps(dict(schema_version=1, kind='gallery', title=body.title,
                    description=body.description, exported_at=now(), status='exported', games=games, files=files),
                    ensure_ascii=False, indent=2))
            # External editors do not use the project lock. A changed member invalidates the whole export.
            for game in body.games:
                if store.game_revision(game.project_id) != game.expected_revision:
                    raise HTTPException(409, f'「{projects[game.project_id]["name"]}」导出期间发生变化，请重新检查')
    except Exception as error:
        if archive_path:
            archive_path.unlink(missing_ok=True)
        if isinstance(error, (LibraryConflict, RecoveryRequired, ValueError, OSError)):
            raise HTTPException(409, str(error)) from error
        raise
    finally:
        for lease in reversed(leases):
            lease.close()
    return FileResponse(archive_path, media_type='application/zip', filename='ruojing-gallery.zip',
        background=BackgroundTask(archive_path.unlink, missing_ok=True))
