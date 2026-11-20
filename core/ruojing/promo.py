"""作品封面与宣传图：只使用与导出版本一致的真实游戏画面。

封面来源只有两种：试玩证据里的截图（runtime/playtests），以及创作者主动拍摄的首屏
（runtime/promo，与试玩证据分开存放，不会被当作验收证据）。两者都按 game_revision 绑定，
工程一改，旧截图就不再出现在候选里。

宣传图借鉴 Pixelle-Video（AIDC-AI，Apache-2.0）的做法：HTML 模板 + 无头浏览器截图合成画面，
模板用 {{参数:类型=默认值}} 声明可调参数。仅借鉴设计，未复制代码；与原项目不同，这里的取值
一律转义或按类型校验，模板只读取随包内置文件，渲染页面禁止访问外部网络。
"""
import asyncio
import base64
import html
import io
import json
import math
import os
import re
import shutil
import tempfile
import uuid
from contextlib import nullcontext
from dataclasses import dataclass
from pathlib import Path
from typing import Literal

from PIL import Image, ImageFilter
from pydantic import BaseModel, ConfigDict, Field

from .events import now
from .preview import ordinary_file
from .storage import _atomic_write, safe_join

PLAYTEST_ID = re.compile(r"pt_[a-f0-9]{32}")
CAPTURE_ID = re.compile(r"pc_[a-f0-9]{32}")
FRAME_NAME = re.compile(r"frame-\d{2}\.png")
FAILED_LABEL = "操作失败"
MAX_SCANNED = 80
MAX_CANDIDATES = 24
MAX_CAPTURES = 12
MAX_SOURCE_PIXELS = 4096 * 4096
COVER_SIZE = (1200, 630)
COVER_FILE = "cover.jpg"
TEMPLATES = Path(__file__).with_name("promo_templates")
PARAMETER = re.compile(r"\{\{([a-z][a-z0-9_]{0,31})(?::(text|color|number|bool))?(?:=([^{}]{0,120}))?\}\}")
PRESETS = {"title", "tagline", "image"}


class CoverChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    source_id: str = Field(pattern=r"^p[tc]_[a-f0-9]{32}$")
    file: str = Field(pattern=r"^frame-\d{2}\.png$")


def _location(source_id):
    return ("promo", "capture.json") if source_id.startswith("pc_") else ("playtests", "report.json")


def _usable(shot):
    return (isinstance(shot, dict) and isinstance(shot.get("file"), str) and FRAME_NAME.fullmatch(shot["file"])
            and not str(shot.get("label", "")).startswith(FAILED_LABEL))


def _shots(data):
    shots = data.get("screenshots")
    return [shot for shot in shots if _usable(shot)] if isinstance(shots, list) else []


def _manifest(root, relative, name):
    try:
        data = json.loads(ordinary_file(root, f"{relative}/{name}").read_text("utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _folders(root, folder, pattern):
    try:
        entries = [entry for entry in os.scandir(root / "runtime" / folder)
                   if pattern.fullmatch(entry.name) and entry.is_dir(follow_symlinks=False)]
    except OSError:
        return []
    return sorted(entries, key=lambda entry: entry.stat().st_mtime, reverse=True)


def cover_candidates(store, pid, revision):
    """当前版本可用作封面的画面：新拍的首屏优先，其次是通过的试玩，最后是未通过的试玩。"""
    root = store.project_dir(pid)
    found = []
    for folder, pattern, name in (("promo", CAPTURE_ID, "capture.json"), ("playtests", PLAYTEST_ID, "report.json")):
        for entry in _folders(root, folder, pattern)[:MAX_SCANNED]:
            relative = f"runtime/{folder}/{entry.name}"
            data = _manifest(root, relative, name)
            if not data or data.get("revision") != revision:
                continue
            capture = folder == "promo"
            note = ("" if data.get("ok") else "拍摄时页面有报错" if capture else "来自未通过的试玩")
            rank = 0 if capture else 1 if data.get("ok") else 2
            shots = _shots(data)
            # 首屏拍摄的后一帧更稳定（淡入、加载动画已结束），排在前面作为默认封面。
            for shot in reversed(shots) if capture else shots:
                try:
                    ordinary_file(root, f"{relative}/{shot['file']}")
                except (OSError, ValueError):
                    continue
                found.append((rank, -entry.stat().st_mtime, dict(
                    source_id=entry.name, file=shot["file"], source="capture" if capture else "playtest",
                    label=str(shot.get("label", ""))[:80], device=data.get("device", "desktop"),
                    width=shot.get("width"), height=shot.get("height"), note=note,
                    url=f"/files/{pid}/{relative}/{shot['file']}")))
    found.sort(key=lambda item: item[:2])
    return [item for _, _, item in found[:MAX_CANDIDATES]]


def cover_path(store, pid, revision, choice: CoverChoice) -> Path:
    folder, name = _location(choice.source_id)
    root = store.project_dir(pid)
    relative = f"runtime/{folder}/{choice.source_id}"
    data = _manifest(root, relative, name)
    if data and data.get("revision") == revision and any(shot["file"] == choice.file for shot in _shots(data)):
        try:
            return ordinary_file(root, f"{relative}/{choice.file}")
        except (OSError, ValueError):
            pass
    raise ValueError("所选封面不是当前版本的游戏画面，请重新选择封面")


def _open_rgb(path):
    with Image.open(path) as source:
        if source.width * source.height > MAX_SOURCE_PIXELS:
            raise ValueError("封面原图尺寸过大")
        return source.convert("RGB")


def compose_cover(path) -> bytes:
    """完整保留原画面，两侧用同一画面的模糊放大版填满 1200×630，兼容横屏与竖屏截图。"""
    image = _open_rgb(path)
    width, height = COVER_SIZE
    scale = max(width / image.width, height / image.height)
    background = image.resize((math.ceil(image.width * scale), math.ceil(image.height * scale)), Image.Resampling.LANCZOS)
    left, top = (background.width - width) // 2, (background.height - height) // 2
    background = background.crop((left, top, left + width, top + height)).filter(ImageFilter.GaussianBlur(24))
    background = Image.blend(background, Image.new("RGB", COVER_SIZE, (12, 10, 24)), 0.45)
    fit = min(width / image.width, height / image.height)
    foreground = image.resize((max(1, round(image.width * fit)), max(1, round(image.height * fit))), Image.Resampling.LANCZOS)
    background.paste(foreground, ((width - foreground.width) // 2, (height - foreground.height) // 2))
    output = io.BytesIO()
    background.save(output, "JPEG", quality=86, optimize=True, progressive=True)
    return output.getvalue()


async def capture_first_screen(services, pid, device: Literal["desktop", "mobile"], revision: str) -> dict:
    """在隔离浏览器打开当前版本，拍下开场与 1.5 秒后的画面，供挑选封面。"""
    from .playtesting import PlayScenario, PlayStep, run_scenario
    from .web_artifact import DSL_WEB, staged_web_files, web_build_files
    store = services.storage
    project = store.get_project(pid)
    if project["engine"] not in {"web", "dsl"}:
        raise ValueError("封面拍摄仅支持 Web 与 DSL 游戏")
    if store.game_revision(pid) != revision:
        raise ValueError("工程版本已改变，请重新检查后拍摄")
    browser = services.engines["web"].browser()
    if not browser:
        raise ValueError("未找到 Edge/Chrome，请在设置中配置浏览器路径后再拍摄封面")
    game_dir, allowed = store.game_dir(pid), None
    if project["engine"] == "dsl":
        allowed = web_build_files(store, pid, revision)
        game_dir = game_dir / DSL_WEB
    else:
        try:
            ordinary_file(game_dir, "index.html")
        except (OSError, ValueError):
            raise ValueError("缺少 game/index.html，请先完成游戏制作") from None
    identity = "pc_" + uuid.uuid4().hex
    relative = f"runtime/promo/{identity}"
    output = safe_join(store.project_dir(pid), relative)
    scenario = PlayScenario(name="封面首屏", device=device,
                            steps=[PlayStep(action="wait", label="开场 1.5 秒后", duration_ms=1500)])
    try:
        async with services.lanes.use("engine"):
            with staged_web_files(game_dir, allowed) if allowed is not None else nullcontext(game_dir) as playable:
                result = await run_scenario(browser, playable, output, scenario,
                                            **({"allowed_files": allowed} if allowed is not None else {}))
        if store.game_revision(pid) != revision:
            raise ValueError("拍摄期间工程发生变化，请停止编辑后重新拍摄")
        if not result["screenshots"]:
            raise ValueError("未能拍到游戏画面：" + "；".join(result["errors"][:3] or ["浏览器没有返回截图"]))
    except BaseException:
        # Windows 上移交后的浏览器子进程可能仍占用 browser.log，清理只尽力而为。
        shutil.rmtree(output, ignore_errors=True)
        raise
    record = dict(id=identity, revision=revision, device=device, ok=result["ok"], created_at=now(),
                  errors=[str(error)[:300] for error in result["errors"][:5]],
                  screenshots=[{key: shot[key] for key in ("file", "label", "width", "height")}
                               for shot in result["screenshots"]])
    _atomic_write(output / "capture.json", json.dumps(record, ensure_ascii=False, indent=2).encode("utf-8"))
    for stale in _folders(store.project_dir(pid), "promo", CAPTURE_ID)[MAX_CAPTURES:]:
        shutil.rmtree(stale.path, ignore_errors=True)
    return record


@dataclass(frozen=True)
class PromoTemplate:
    id: str
    label: str
    width: int
    height: int
    source: str
    params: dict

    def public(self):
        return dict(id=self.id, label=self.label, width=self.width, height=self.height,
                    params=[dict(key=key, **spec) for key, spec in self.params.items()])

    def fill(self, title, tagline, values: dict) -> str:
        unknown = set(values) - set(self.params)
        if unknown:
            raise ValueError("模板不支持参数：" + "、".join(sorted(unknown)))
        resolved = {"title": html.escape(title), "tagline": html.escape(tagline), "image": "shot.png"}
        for key, spec in self.params.items():
            resolved[key] = _format(spec["type"], values.get(key, spec["default"]), key)
        return PARAMETER.sub(lambda match: resolved[match.group(1)], self.source)


def _default(kind, raw):
    if kind == "bool":
        return (raw or "").lower() in {"true", "1", "yes", "on"}
    if kind == "number":
        return float(raw or 0)
    return raw or ("#000000" if kind == "color" else "")


def _format(kind, value, key):
    if kind == "bool":
        if not isinstance(value, bool):
            raise ValueError(f"参数 {key} 应为开关")
        return "true" if value else "false"
    if kind == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)) or not -10000 <= value <= 10000:
            raise ValueError(f"参数 {key} 应为 -10000 到 10000 的数字")
        return format(value, "g")
    if not isinstance(value, str):
        raise ValueError(f"参数 {key} 应为文字")
    if kind == "color":
        if not re.fullmatch(r"#[0-9a-fA-F]{6}", value):
            raise ValueError(f"参数 {key} 应为 #RRGGBB 颜色")
        return value
    if len(value) > 60:
        raise ValueError(f"参数 {key} 最多 60 个字符")
    return html.escape(value)


def _load(path: Path) -> PromoTemplate:
    source = path.read_text("utf-8")
    meta = dict(re.findall(r'<meta name="ruojing:(label|size)" content="([^"]+)">', source))
    labels = dict(re.findall(r'<meta name="ruojing:param:([a-z][a-z0-9_]*)" content="([^"]+)">', source))
    width, height = (int(value) for value in meta["size"].split("x"))
    params = {}
    for match in PARAMETER.finditer(source):
        key, kind, raw = match.group(1), match.group(2) or "text", match.group(3)
        if key in PRESETS:
            continue
        spec = dict(type=kind, default=_default(kind, raw), label=labels.get(key, key))
        if params.setdefault(key, spec)["type"] != kind:
            raise ValueError(f"模板 {path.name} 的参数 {key} 类型不一致")
    return PromoTemplate(path.stem, meta["label"], width, height, source, params)


def templates() -> dict[str, PromoTemplate]:
    return {path.stem: _load(path) for path in sorted(TEMPLATES.glob("*.html"))}


READY = ("document.readyState === 'complete' && location.href !== 'about:blank' && document.fonts.status === 'loaded'"
         " && [...document.images].every(image => image.complete && image.naturalWidth > 0)")


def _poster_source(path, template):
    """模板只限制最大宽高、不拉伸；先按模板长边放大，手机竖屏截图也能填满版面而不留黑边。"""
    image = _open_rgb(path)
    scale = max(template.width, template.height) / max(image.size)
    if scale > 1:
        image = image.resize((round(image.width * scale), round(image.height * scale)), Image.Resampling.LANCZOS)
    return image


async def render_poster(browser, template: PromoTemplate, image: Path, *, title: str, tagline: str, values: dict) -> bytes:
    page = template.fill(title, tagline, values)
    source = await asyncio.to_thread(_poster_source, image, template)
    from .playtesting import game_server, probe_page
    with tempfile.TemporaryDirectory(prefix="rj-promo-") as folder:
        root = Path(folder)
        (root / "index.html").write_text(page, "utf-8")
        await asyncio.to_thread(source.save, root / "shot.png", "PNG")
        with game_server(root) as origin:
            async with asyncio.timeout(60), probe_page(browser, origin + "/", local_only=True) as cdp:
                await cdp.send("Emulation.setDeviceMetricsOverride", {"width": template.width, "height": template.height,
                                                                     "deviceScaleFactor": 1, "mobile": False})
                for _ in range(100):
                    if await cdp.evaluate(READY):
                        break
                    await asyncio.sleep(0.1)
                else:
                    raise ValueError("宣传图模板未能完成加载")
                shot = await cdp.send("Page.captureScreenshot", {"format": "png", "clip": {
                    "x": 0, "y": 0, "width": template.width, "height": template.height, "scale": 1}})
                if cdp.errors or cdp.blocked:
                    raise ValueError("宣传图渲染失败：" + "；".join(cdp.errors + cdp.blocked)[:600])
    data = base64.b64decode(shot["data"])
    with Image.open(io.BytesIO(data)) as rendered:
        if rendered.format != "PNG" or rendered.size != (template.width, template.height):
            raise ValueError("浏览器返回的宣传图尺寸不正确")
    return data
