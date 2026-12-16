"""Versioned Agentic Hub app and SwarmSkill exports with an explicit publish step."""
import hashlib
import io
import re
import zipfile
import zlib
from contextlib import closing
from html.parser import HTMLParser
from typing import Literal

import yaml
from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import Field, field_validator
from starlette.concurrency import run_in_threadpool

from .engines.web_markers import unfinished_parts
from .history_api import storage
from .iteration import ensure_idle
from .library import LibraryConflict
from .preview import ordinary_file
from .runtime.jiuwenswarm_team import ROLES
from .runtime.rollout import RecoveryRequired, RunLease
from .skill_market_api import call, market, same_market
from .skillhub import HubPackage
from .storage import FileConflictError, PathError
from .verification import assert_revision
from .web_artifact import public_web_files

router = APIRouter(prefix="/api/projects/{pid}/agentic-hub", tags=["skill-market"])
DEVICE = re.compile(r"^(?:con|prn|aux|nul|com[1-9]|lpt[1-9])(?:\.|$)")
MAX_PACKAGE = 512 * 1024**2


class ProjectHubExport(HubPackage):
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    kind: Literal["app", "swarmskill"]
    display_name: str = Field(min_length=1, max_length=128)
    description: str = Field(min_length=1, max_length=600)

    @field_validator("slug")
    @classmethod
    def letter_first(cls, value):
        if not value[0].isalpha():
            raise ValueError("包名请用小写英文字母开头。")
        return value


class ProjectHubPublish(ProjectHubExport):
    market_url: str = Field(max_length=2000)
    sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    visibility: Literal["private", "public"]
    confirm: Literal[True]


class _Entry(HTMLParser):
    version = ""
    complete = False

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.complete = True
        if not self.complete and tag == "meta":
            data = dict(attrs)
            if (data.get("name") or "").lower() == "application-version":
                self.version = (data.get("content") or "").strip()

    def handle_endtag(self, tag):
        if tag == "head":
            self.complete = True


def _swarm_skill(spec):
    header = dict(name=spec.slug, description=spec.description, kind="swarm-skill",
                  roles=[dict(id=role) for role in ROLES])
    return ("---\n" + yaml.safe_dump(header, allow_unicode=True, sort_keys=False) + "---\n\n"
            "# 若境玩法探索\n\n"
            "适用于有可复现路线的 Web 游戏。向创作者确认本次唯一可调的数值参数、范围、步长与目标。"
            "若已通关且目标是通关，保留原版。提分目标须提供同一条路线的原版得分。\n\n"
            "## 并行提案\n\n"
            "两位成员独立读取相同的参数约束和原版结果。minimal 优先改变最少的刻度，"
            'contrast 考察反向变化或更大的幅度。每位仅返回一个 JSON 对象，例如 `{"value":3}`。'
            "不得改文件、执行指令或发布资产。\n\n"
            "## 复核与交接\n\n"
            "协调者检查范围和步长，合并相同的数值并保留来源。将候选交给创作者在若境中验证。"
            "必须比较同一设备、种子和输入下的逐步状态，独立复跑原版和所选候选，并检查所有回归基线。"
            "缺少用量、超出预算或无法复验时标为未判定。只有创作者可决定是否采用。\n").encode()


def _app_files(store, pid, spec, manifest_size):
    root = store.game_dir(pid)
    names = public_web_files(store.list_game_files(pid))
    if len(names) + 1 > 1000:
        raise ValueError("Agentic Hub 应用最多可包含 999 个静态文件。")
    if problems := unfinished_parts(root):
        raise ValueError("Web 游戏仍有未补全的代码。\n" + "\n".join(problems))
    seen = set()
    total = manifest_size
    for name in names:
        parts = name.casefold().split("/")
        if (parts[0] == "data" or len(parts) > 30 or name.casefold() in seen
                or parts[0] == "scripts" and not name.startswith("scripts/")
                or any(p.rstrip(" .") != p or any(c in '<>:"|?*' or ord(c) < 32 for c in p)
                       or DEVICE.match(p) for p in parts)):
            raise ValueError(f"Agentic Hub 不支持此路径或存在大小写冲突。{name}")
        seen.add(name.casefold())
        path = ordinary_file(root, name)
        size = path.stat().st_size
        total += size
        if size > 64 * 1024**2 or total > MAX_PACKAGE:
            raise ValueError("Agentic Hub 应用单文件最多 64 MiB，展开后最多 512 MiB。")
        raw = path.read_bytes()
        if name == "index.html":
            parser = _Entry()
            parser.feed(raw[:65536].decode("utf-8", errors="replace"))
            if len(raw) > 65536 and not parser.complete:
                raise ValueError("入口 HTML 的 head 超过 64 KiB。")
            if parser.version and parser.version != spec.version:
                raise ValueError(f"请将包版本与 index.html 中的 application-version {parser.version} 对齐。")
        yield name, raw


def project_package(store, pid, spec):
    if store.get_project(pid)["engine"] != "web":
        raise ValueError("仅 Web 游戏可以从此处导出。")
    is_app = spec.kind == "app"
    metadata = dict(author=spec.author, tags=["ruojing", "game-development"])
    if is_app:
        metadata["app"] = dict(requires_project=False, permissions=[])
    # Official upload normalization uses 'skill'. The server derives
    # 'swarmskill' from kind and roles in the inner SKILL.md.
    manifest = dict(name=spec.slug, version=spec.version, description=spec.description,
                    display_name=spec.display_name, runtime=dict(type="app" if is_app else "skill"), metadata=metadata)
    output = io.BytesIO()
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
        ensure_idle(store, pid)
        assert_revision(store, pid, spec.expected_revision)
        with zipfile.ZipFile(output, "w") as archive:
            def add(name, raw):
                entry = zipfile.ZipInfo(f"{spec.slug}/{name}", date_time=(2026, 1, 1, 0, 0, 0))
                entry.external_attr = 0o100644 << 16
                # Hub rejects individual ZIP entries over 50:1, including repetitive game data.
                encoding = zipfile.ZIP_STORED if len(raw) > 45 * len(zlib.compress(raw)) else zipfile.ZIP_DEFLATED
                archive.writestr(entry, raw, compress_type=encoding)

            header = yaml.safe_dump(manifest, allow_unicode=True, sort_keys=False).encode()
            add("plugin.yaml", header)
            if is_app:
                for name, raw in _app_files(store, pid, spec, len(header)):
                    add(spec.slug + "/" + name, raw)
            else:
                add(spec.slug + "/SKILL.md", _swarm_skill(spec))
        assert_revision(store, pid, spec.expected_revision)
        if output.tell() > MAX_PACKAGE:
            raise ValueError("Agentic Hub 上传包最多 512 MiB。")
    return output.getvalue()


def _build(store, pid, spec):
    try:
        return project_package(store, pid, spec)
    except (FileConflictError, LibraryConflict, RecoveryRequired, PathError, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None


@router.post("/export", response_class=Response)
def export_project_asset(request: Request, pid: str, body: ProjectHubExport):
    raw = _build(storage(request, pid), pid, body)
    return Response(raw, media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{body.filename}"',
        "X-Checksum-SHA256": hashlib.sha256(raw).hexdigest(),
    })


@router.post("/publish")
async def publish_project_asset(request: Request, pid: str, body: ProjectHubPublish):
    raw = await run_in_threadpool(_build, storage(request, pid), pid, body)
    if hashlib.sha256(raw).hexdigest() != body.sha256:
        raise HTTPException(409, "发布内容与下载包不一致，请重新导出并核对。")
    client = market(request)
    same_market(client, body.market_url)
    return await call(client.publish_package(body.filename, body.version, raw, visibility=body.visibility))
