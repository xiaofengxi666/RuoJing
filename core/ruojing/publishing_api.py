"""Export a frozen Web build as an independently deployable public site."""
import hashlib
import html
import json
import os
import tempfile
import zipfile
from pathlib import Path
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import FileResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.background import BackgroundTask

from .engines.web_dependencies import publication_dependencies
from .events import now
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .preview import ordinary_file
from .promo import COVER_FILE, CoverChoice, compose_cover, cover_path
from .runtime.rollout import RecoveryRequired, RunLease
from .web_artifact import DSL_WEB, SKIP_DIRS, is_public_web_file, web_build_files

router = APIRouter(prefix="/api/projects/{pid}/publication", tags=["publication"])
MAX_BYTES = 128 * 1024 * 1024


class PublicationIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    scope: Literal["full", "trial"]
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    public_content_confirmed: Literal[True]
    cover: CoverChoice | None = None


def publication_source(store, project, revision):
    pid = project["id"]
    root = store.game_dir(pid)
    if project["engine"] == "dsl":
        return root / DSL_WEB, web_build_files(store, pid, revision), [], False
    if project["engine"] != "web":
        return root, None, ["当前支持发布 Web 项目和 DSL 的网页导出"], False
    try:
        ordinary_file(root, "trial/index.html")
        trial = True
    except (ValueError, OSError):
        trial = False
    return root, None, [], trial


@router.get("")
def publication_info(pid: str, request: Request):
    from .delivery import current_delivery
    store = storage(request, pid)
    project = store.get_project(pid)
    with store._lock:
        revision = store.game_revision(pid, verify_content=True)
        delivery = current_delivery(store, pid, revision=revision)
        scope_issues = {}
        if delivery.get("build_issue"):
            issues, trial = [delivery["build_issue"]], False
        else:
            root, allowed, issues, trial = publication_source(store, project, revision)
            if not issues:
                for scope in ("full", "trial") if trial else ("full",):
                    try:
                        source, files = site_files(root, scope, allowed)
                        scope_issues[scope] = publication_dependencies(source, files)
                    except (OSError, ValueError) as error:
                        scope_issues[scope] = [f"无法检查发布资源：{error}"]
        return dict(title=project["name"], current_revision=revision, current_source_revision=store.source_revision(pid),
                    trial=trial, issues=issues, scope_issues=scope_issues, accepted=delivery["accepted"], delivery=delivery)


def public_delivery(store, pid, revision):
    """Export the verdict and declared coverage without private goals, logs or observations."""
    from .delivery import current_delivery
    verdict = current_delivery(store, pid, revision=revision)
    contract = verdict.get("acceptance") or {}
    coverage = contract.get("web_coverage") or {}
    return dict(accepted=verdict["accepted"], state=verdict["state"],
                **({"target": verdict["target"]} if verdict.get("target") else {}),
                checked_revision=verdict.get("checked_revision"),
                scope=dict(methods=sorted({item["method"] for item in contract.get("criteria", [])}),
                           devices=coverage.get("devices", []), areas=coverage.get("areas", [])))


def public_cover(store, pid, revision, choice):
    """导出前合成封面；所选画面必须属于本次导出的版本。"""
    return compose_cover(cover_path(store, pid, revision, choice)) if choice else None


def landing_page(project, revision, scope, *, gallery=False, cover=False):
    title = html.escape(project["name"])
    description = html.escape(project.get("description", ""))
    label = "免费试玩版" if scope == "trial" else "公开完整版"
    back = '<a href="../../">← 返回作品画廊</a>' if gallery else ''
    # 有封面时先展示真实画面，玩家点击后才加载游戏，声音与输入都从这次点击开始。
    attributes = (f'title="{title}" sandbox="allow-scripts allow-same-origin allow-pointer-lock" '
                  'allow="autoplay; fullscreen; gamepad" allowfullscreen referrerpolicy="no-referrer"')
    frame = (f'<iframe data-src="./play/index.html" {attributes}></iframe>'
             f'<button id="start" class="poster" type="button"><img src="./{COVER_FILE}" alt=""><span>▶ 开始游戏</span></button>'
             if cover else f'<iframe src="./play/index.html" {attributes}></iframe>')
    start = ("const start=document.getElementById('start');start.addEventListener('click',()=>{const game=document.querySelector('.game iframe');"
             "game.src=game.dataset.src;start.remove();game.focus()});" if cover else "")
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{title}</title><meta name="description" content="{description}">
<style>*{{box-sizing:border-box}}body{{margin:0;background:#111020;color:#f5f3ff;font-family:system-ui,sans-serif}}main{{max-width:1100px;margin:auto;padding:24px}}header{{display:flex;align-items:center;justify-content:space-between;gap:16px;flex-wrap:wrap}}h1{{font-size:clamp(24px,5vw,40px);margin:12px 0}}p{{color:#c3bedc;line-height:1.6;white-space:pre-wrap}}small{{color:#aaa1cc}}a,button{{display:inline-flex;align-items:center;justify-content:center;min-height:44px;border:1px solid #4e456e;border-radius:12px;padding:10px 18px;background:#7661dc;color:white;font:inherit;text-decoration:none;cursor:pointer}}.game{{position:relative;height:70vh;min-height:380px;border:1px solid #3e3658;border-radius:16px;margin-top:24px;overflow:hidden;background:#080713}}iframe{{width:100%;height:100%;border:0}}footer{{display:flex;gap:12px;flex-wrap:wrap;margin-top:16px;align-items:center}}.poster{{position:absolute;inset:0;width:100%;height:100%;padding:0;border:0;border-radius:0;background:#080713}}.poster img{{width:100%;height:100%;object-fit:cover;display:block;filter:brightness(.5) blur(2px);transform:scale(1.03)}}.poster span{{position:absolute;left:50%;top:50%;transform:translate(-50%,-50%);min-height:56px;padding:14px 32px;border-radius:999px;background:#7661dc;font-size:20px;font-weight:600;box-shadow:0 12px 32px #0008}}.poster:hover span,.poster:focus-visible span{{background:#8b78ef}}.poster:focus-visible{{outline:3px solid #b3a6ff;outline-offset:-3px}}@media(max-width:600px){{main{{padding:12px}}.game{{height:70svh}}}}</style></head>
<body><main>{back}<header><div><small>{label}</small><h1>{title}</h1></div><a href="./play/index.html">全屏玩</a></header><p>{description}</p>
<div class="game">{frame}</div>
<footer><button id="share" type="button">分享游戏</button><span id="message" role="status"></span><small>版本 {revision[:12]} · 使用若境创作</small></footer></main>
<script>{start}document.getElementById('share').addEventListener('click',async()=>{{const message=document.getElementById('message');try{{if(navigator.share){{await navigator.share({{title:document.title,url:location.href}})}}else if(navigator.clipboard&&window.isSecureContext){{await navigator.clipboard.writeText(location.href);message.textContent='链接已复制'}}else{{message.textContent='复制浏览器地址栏中的链接即可分享'}}}}catch(error){{if(error.name!=='AbortError')message.textContent='请复制浏览器地址栏中的链接'}}}});</script></body></html>'''


DEPLOY_README = '''# 若境独立作品站点

这是一个固定版本的静态网站。导出完成不代表已经发布到互联网。

## 本机检查

安装 Python 3 后在解压目录执行：

    python -m http.server 8080 --bind 127.0.0.1 --directory site

打开 http://127.0.0.1:8080，实际检查开始、操作、暂停、结束、重开和手机布局。
本机地址只能在这台电脑使用，不能作为朋友的访问地址。检查完成后 Ctrl+C 停止。

## 部署

将 site/ 目录的全部内容上传到自己的 HTTPS 静态网站托管服务；网站根目录为 site/。
也可在有 Docker 的服务器上使用包内 Dockerfile：

    docker build -t ruojing-game .
    docker run -d --name ruojing-game -p 127.0.0.1:8080:80 ruojing-game

再由服务器 HTTPS 反向代理将你的域名指向 127.0.0.1:8080。
首次构建需要下载 nginx 镜像。此包不包含域名、服务器或自动上传凭证。
部署后，在另一台设备通过公网地址实际试玩，再分享地址或用浏览器生成二维码。
只部署 site/，无需运行若境创作后台，也无需模型 API Key。

## 版本与更新

release.json 保存此次导出的工程版本、内容范围、文件清单和校验值；只代表导出事实。
其中 source_revision 标识工程文件，revision 标识包含模型来源状态的验收版本。
delivery 记录导出时的验证状态与 checked_revision；scope 是验收清单声明的检查方法、设备和流程，
不代表范围内所有项目均已通过，也不包含内部需求、日志或玩家观察。未验证的作品仍可导出，
导出成功不会把它变为验收通过。
将不同版本分别部署到 releases/<版本号>/，检查后再通过托管平台切换正式入口。
更新游戏需要重新导出；旧包保持原样。撤下作品请在托管平台删除或停用对应部署。

## 公开内容与付费商店

site/ 内的所有文件均可被访客下载。trial 只导出独立试玩目录，full 导出完整游戏。
此包没有支付、购买权益或订单服务；付费游戏使用若境「商业化」导出的独立商店。
包内资源使用相对路径。外部接口、CDN 和服务端逻辑按原游戏的部署要求配置。
公开前确认素材授权、公开范围及游戏内容，并在实际部署地址复测。
'''


def _static_paths(source_root, scope):
    for directory, dirs, names in os.walk(source_root, followlinks=False):
        folder = Path(directory)
        dirs[:] = sorted(name for name in dirs if not name.startswith(".") and name not in SKIP_DIRS
                         and not (folder == source_root and scope == "full" and name == "trial")
                         and not (folder / name).is_symlink()
                         and not getattr(folder / name, "is_junction", lambda: False)())
        for name in sorted(names):
            source = folder / name
            relative = source.relative_to(source_root).as_posix()
            if is_public_web_file(relative):
                yield relative


def site_files(root, scope, allowed):
    source_root = root / "trial" if scope == "trial" else root
    return source_root, frozenset(_static_paths(source_root, scope)) if allowed is None else allowed


def write_site(archive, root, scope, *, prefix="play/", max_bytes=MAX_BYTES, allowed=None):
    source_root, paths = site_files(root, scope, allowed)
    issues = publication_dependencies(source_root, paths)
    if issues:
        raise HTTPException(400, "；".join(issues))
    files, size = [], 0
    for relative in sorted(paths):
        source = ordinary_file(source_root, relative)
        if size + source.stat().st_size > max_bytes:
            raise ValueError("公开作品包超过资源大小限制，请精简资源后重试")
        data = source.read_bytes()
        size += len(data)
        if size > max_bytes:
            raise ValueError("公开作品包超过资源大小限制，请精简资源后重试")
        archive.writestr("site/" + prefix + relative, data)
        files.append(dict(path=prefix + relative, size=len(data), sha256=hashlib.sha256(data).hexdigest()))
    return files


@router.post("/download")
def export_publication(pid: str, body: PublicationIn, request: Request):
    store = storage(request, pid)
    lease, archive_path = None, None
    try:
        lease = RunLease(store.project_dir(pid) / "runtime" / "project")
        with store._lock:
            ensure_idle(store, pid)
            project = store.get_project(pid)
            root, allowed, issues, trial = publication_source(store, project, body.expected_revision)
            if issues:
                raise HTTPException(400, "；".join(issues))
            if body.scope == "trial" and not trial:
                raise HTTPException(400, "尚无独立试玩目录，请先制作试玩版")
            if store.game_revision(pid, verify_content=True) != body.expected_revision:
                raise HTTPException(409, "工程版本已改变，请重新检查后导出")
            source_revision = store.source_revision(pid)
            delivery = public_delivery(store, pid, body.expected_revision)
            cover = public_cover(store, pid, body.expected_revision, body.cover)
            fd, name = tempfile.mkstemp(suffix=".zip")
            os.close(fd)
            archive_path = Path(name)
            with zipfile.ZipFile(archive_path, "w", zipfile.ZIP_DEFLATED) as archive:
                files = write_site(archive, root, body.scope, allowed=allowed)
                if cover:
                    archive.writestr("site/" + COVER_FILE, cover)
                    files.append(dict(path=COVER_FILE, size=len(cover), sha256=hashlib.sha256(cover).hexdigest()))
                archive.writestr("site/index.html", landing_page(project, body.expected_revision, body.scope, cover=bool(cover)))
                archive.writestr("README.md", DEPLOY_README)
                archive.writestr("Dockerfile", "FROM nginx:stable-alpine\nCOPY site/ /usr/share/nginx/html/\n")
                archive.writestr(".dockerignore", "*\n!site/\n!site/**\n!Dockerfile\n")
                archive.writestr("release.json", json.dumps(dict(schema_version=1, title=project["name"],
                    revision=body.expected_revision, source_revision=source_revision,
                    scope=body.scope, exported_at=now(), status="exported",
                    dependency_check={"status": "passed", "method": "static", "entry": "play/index.html"},
                    delivery=delivery, **({"cover": COVER_FILE} if cover else {}), files=files), ensure_ascii=False, indent=2))
            if store.game_revision(pid, verify_content=True) != body.expected_revision:
                raise HTTPException(409, "导出期间工程发生变化，请停止外部编辑后重试")
        with archive_path.open("rb") as stream:
            archive_digest = hashlib.file_digest(stream, "sha256").hexdigest()
    except Exception as error:
        if archive_path:
            archive_path.unlink(missing_ok=True)
        if isinstance(error, (LibraryConflict, RecoveryRequired, ValueError, OSError)):
            raise HTTPException(409, str(error)) from error
        raise
    finally:
        if lease:
            lease.close()
    return FileResponse(archive_path, media_type="application/zip",
        filename=f"{pid}-{body.scope}-{body.expected_revision[:12]}-site.zip",
        headers={"X-RuoJing-Archive-SHA256": archive_digest},
        background=BackgroundTask(archive_path.unlink, missing_ok=True))
