"""Edit a local, source-labelled development film and a diagnostic report."""
from contextlib import closing
import re
from typing import Literal

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from .design_capture import capture, picture, samples, usable_route
from .design_experiments import INVALID, entries, saved_pair
from .director_api import _operation
from .example_tuning import TuningRevision
from .game_tuning import parse_tuning
from .history import evidence_revision
from .history_api import storage
from .iteration import ensure_idle, feedback_items
from .play_lab_search import LOSSES, WINS, reported_phase
from .runtime.rollout import RunLease
from .storage import FileConflictError, content_revision, safe_join
from .world.evidence import state_fields, world_reports

router = APIRouter(prefix="/api/projects/{pid}/documentary", tags=["documentary"])
SOURCES = {"recorded": "录制路线复跑", "delivery": "交付试玩", "preview": "分支预演", "regression": "基线回归"}
VERDICTS = {"helped": "有效", "neutral": "未见效果", "hurt": "适得其反", "unclear": "待验证"}
KINDS = {"game_tuning": "调参", "game_tuning_undo": "撤销调参", "restore": "恢复历史版本",
         "adaptive_director": "调整局内导演", "template": "创建原型", "run_end": "制作轮次结束"}


class FilmRequest(TuningRevision):
    include_feedback: bool = Field(False, strict=True)
    include_experiments: bool = Field(True, strict=True)
    include_prompt: bool = Field(False, strict=True)
    capture_game: bool = Field(True, strict=True)


class FilmChapter(BaseModel):
    kind: Literal["idea", "prototype", "issue", "play", "failure", "feedback", "evolution", "experiment", "showcase"]
    title: str
    caption: str
    source: str
    seconds: int
    images: list[str] = Field(default_factory=list, max_length=25)
    comparison: bool = False


class FilmFinding(BaseModel):
    title: str
    detail: str
    next_step: str


class DevelopmentFilm(BaseModel):
    project: str
    revision: str
    versions: int
    chapters: list[FilmChapter]
    diagnostics: list[FilmFinding]
    warnings: list[str]


def _text(value, limit=130):
    text = " ".join(str(value or "").split())
    text = re.sub(r"(?i)(?:https?://|file:|[a-z]:[\\/]|\\\\)\S+", "〔地址已省略〕", text)
    return text if len(text) <= limit else text[:limit - 1] + "…"


def _chapter(kind, title, caption, source, images=(), pair=False):
    caption = _text(caption)
    return FilmChapter(kind=kind, title=_text(title, 46), caption=caption, source=_text(source, 98),
                       seconds=max(4, min(12, 2 + round(len(caption) / 8))), images=list(images), comparison=pair)


def _finding(film, title, detail, suggestion):
    film.diagnostics.append(FilmFinding(title=title, detail=_text(detail, 240), next_step=suggestion))


def _origin(store, pid, project, body, film):
    if body.include_prompt:
        for run in reversed(store.list_runs(pid, include_events=False)):
            if run.get("project_id") == pid and run.get("prompt") and run.get("kind", "creation") not in {"discussion", "chat"}:
                return _chapter("idea", project["name"], run["prompt"], "最早保存的制作请求")
        film.warnings.append("没有可用的制作请求，采用项目资料。")
    card = (project.get("validation_brief") or {}).get("question")
    description = project.get("description") or card
    if not description:
        film.warnings.append("尚无项目描述或验证目标，片头只显示项目名称。")
    return _chapter("idea", project["name"], description or "开发记录", "项目描述" if project.get("description") else
                    "当前验证目标" if card else "项目名称")


def _issues(store, pid, versions, film):
    for entry in versions[:24]:
        version = store.history.get(pid, entry["id"])
        for task in version.get("evidence", {}).get("tasks", []):
            for key in ("experience", "qa"):
                for issue in (task.get(key) or {}).get("issues", []):
                    detail = issue.get("detail") if isinstance(issue, dict) else issue
                    if isinstance(detail, str) and detail.strip():
                        ref = evidence_revision(entry)[:8]
                        film.chapters.append(_chapter("issue", "一次检查留下的问题", detail, "历史 AI 检查 · " + ref))
                        _finding(film, "历史问题需复查", f"{ref} · {detail}",
                                 "在当前版本重现相同操作，确认是否已解决。")
                        return


def _tuning(store, pid, entry):
    if not entry:
        return {}
    version = store.history.get(pid, entry["id"])
    item = version["files"].get("tuning.json")
    if not item or item["size"] > 32768:
        return {}
    try:
        tuning = parse_tuning(store.history.blob(pid, item))
        return {p.id: p for p in tuning.parameters}
    except INVALID:
        return {}


def _changes(store, pid, versions, film):
    if len(versions) < 2:
        return
    labels = []
    for v in reversed(versions[:5]):
        title = KINDS.get(v["kind"]) or _text(v["label"], 20)
        if title and (not labels or labels[-1] != title):
            labels.append(title)
    earliest = _tuning(store, pid, versions[-1])
    latest = _tuning(store, pid, versions[0])
    changes = [f"{param.name}从 {earliest[key].value:g} 变为 {param.value:g}{param.unit}"
               for key, param in latest.items() if key in earliest and param.value != earliest[key].value]
    caption = f"共保存 {len(versions)} 个版本。" + " → ".join(labels)
    if changes:
        caption += "。首末快照之间，" + "，".join(changes[:3]) + "。"
    source = "版本历史 · " + evidence_revision(versions[-1])[:8] + " → " + evidence_revision(versions[0])[:8]
    film.chapters.append(_chapter("evolution", "玩法怎样走到这一版", caption, source))


def _experiments(store, pid, film, retained):
    try:
        notes = entries(store, pid)
    except INVALID:
        film.warnings.append("本项目的设计经验索引无法核验。")
        return
    pairs = []
    for note in notes[-3:]:
        try:
            pair = saved_pair(store, pid, note)
        except INVALID:
            pair = None
            film.warnings.append("一份对照原件缺失或已改变，保留作者记录，排除截图与运行结论。")
        pairs.append((note, pair))
    if "failure" not in retained:
        for note, pair in reversed(pairs):
            if pair and pair.before.phase.lower() in LOSSES:
                source = f"历史版复跑 · {pair.before.revision[:8]} · 种子 {pair.seed}"
                caption = f"「{pair.route}」在修改前的版本中以 {pair.before.phase} 结束。{_text(note.problem, 60)}"
                film.chapters.append(_chapter("failure", "修改前的失败现场", caption, source, [pair.before.picture]))
                break
    for note, pair in pairs:
        description = f"{_text(note.change, 30)}。作者判断为{VERDICTS[note.verdict]}。{_text(note.finding, 36)}"
        title = _text(note.problem, 40)
        if pair:
            before, after = pair.before, pair.after
            description += (f" · 同一输入 {before.phase or '未知'} → {after.phase or '未知'}，"
                            f"断言 {before.passed}/{before.total} → {after.passed}/{after.total}。")
            source = f"版本对照 · {before.revision[:8]} → {after.revision[:8]} · {pair.route} · 种子 {pair.seed}"
            film.chapters.append(_chapter("experiment", title, description, source, [before.picture, after.picture], True))
        else:
            film.chapters.append(_chapter("experiment", title, description, "作者笔记 · " + note.expected_revision[:8]))
        if note.verdict == "helped":
            scope = "对照只覆盖这条路线。" if pair else "这条判断没有可核验的版本对照。"
            _finding(film, "复验范围 · " + _text(note.problem, 40), scope + _text(note.boundary, 100),
                     "换一条操作路线复验，再请第一次接触游戏的玩家独立尝试。")
        else:
            _finding(film, "设计实验 · " + VERDICTS[note.verdict], description,
                     "检查适用边界，重新验证。" + _text(note.boundary, 90))


def _image(store, pid, report, frame, small=False):
    root = safe_join(store.project_dir(pid), "runtime/playtests/" + report["id"])
    data = safe_join(root, frame["file"]).read_bytes()
    if content_revision(data) != frame["sha256"]:
        raise ValueError("原始画面校验失败")
    return picture(data, (640, 360) if small else (960, 540))


def _recorded(store, pid, baselines, film):
    reports = world_reports(store, pid, film.revision, baselines, film.warnings)
    retained = set()
    for origin, report in reports:
        try:
            states = [state_fields(row["observation"]) for row in report["steps"]]
            photos = [shot for shot in report["screenshots"] if not shot.get("sequence") and 0 <= shot["step_index"] < len(states)]
            for shot in photos:
                step = shot["step_index"]
                phase = reported_phase(states[step])
                failure = phase in LOSSES
                kind = "failure" if failure else "play"
                if kind in retained or not failure and shot is not photos[-1]:
                    continue
                frames = [f for f in (report.get("recording") or {}).get("frames", [])
                          if 0 <= f["step_index"] <= step and f["elapsed_ms"] <= shot["elapsed_ms"]]
                reel = [_image(store, pid, report, f, small=True) for f in samples(frames, 18)]
                reel.append(_image(store, pid, report, shot))
                name = report["scenario"]["name"]
                title = "失败发生的那一刻" if failure else "一次真实操作回放"
                label = _text(report["scenario"]["steps"][step].get("label"), 40)
                source = f"{SOURCES[origin]} · {film.revision[:8]} · {report['id'][-8:]}"
                caption = f"「{name}」第 {step + 1} 步，{label}。" + (f"观测到 {phase}。" if phase else "")
                film.chapters.append(_chapter(kind, title, caption, source, reel))
                if failure:
                    _finding(film, "有路线抵达失败结局", caption, "检查失败是否符合设计，并验证重新开始与替代操作。")
                retained.add(kind)
        except INVALID:
            film.warnings.append("部分试玩画面校验失败，已略过。")
        if len(retained) >= 2:
            break
    return retained


def _short_route(baselines, revision):
    # A current-version route makes a better showcase than a historical loss
    # assertion that may intentionally have changed.
    for item in sorted(reversed(baselines), key=lambda b: b.get("source_revision") != revision):
        try:
            route = usable_route(item)
            if route.step_budget_ms() <= 15000:
                return route
        except INVALID:
            continue
    return None


async def _current(services, pid, baselines, film, retained):
    route = _short_route(baselines, film.revision)
    if route is None and not retained:
        _finding(film, "缺少操作样本", "未找到可核对的当前版本试玩，也没有可在 15 秒内复跑的体验锁。",
                 "在试玩时光机录制一条带结局断言的操作路线，再生成影片。")
    for scene in ([route, None] if route else [None]):
        try:
            clip = []
            frame, _ = await capture(services, pid, film.revision, route=scene, clip=clip)
        except FileConflictError:
            raise
        except INVALID:
            film.warnings.append("本次路线未能完整复跑，尝试拍摄入口。" if scene else "当前入口无法重建，片尾使用版本信息。")
            continue
        source = f"本次浏览器录制 · {frame.revision[:8]}"
        if scene:
            result = frame.phase or "未提供结局"
            caption = f"「{scene.name}」共 {len(scene.steps)} 步，观测到 {result}，原路线断言通过 {frame.passed}/{frame.total}。"
            if frame.passed < frame.total:
                _finding(film, "复跑与原目标不符", caption, "检查首次变化的步骤，再决定修复游戏或更新体验锁。")
            if frame.phase.lower() in LOSSES and "failure" not in retained:
                _finding(film, "本次复跑抵达失败结局", caption, "区分有意设计的失败与异常，验证重试路径。")
            if frame.phase.lower() in WINS:
                caption += "这条路线抵达了胜利结局。"
            source += f" · 种子 {scene.seed if scene.seed is not None else 123}"
        else:
            caption = "从当前工程入口重新运行，展示载入后的画面。"
        title = "现在的玩法" if scene else "当前版本的入口"
        film.chapters.append(_chapter("showcase", title, caption, source, [*clip, frame.picture]))
        return


async def compose_film(services, pid, body):
    store = services.storage
    project = store.get_project(pid)
    browser = project["engine"] in ("web", "dsl")
    versions = store.history.list(pid)
    baselines = store.baselines.regression_items(pid) if browser else []
    film = DevelopmentFilm(project=_text(project["name"], 60), revision=body.expected_revision, versions=len(versions),
                           chapters=[], diagnostics=[], warnings=[])
    film.chapters.append(_origin(store, pid, project, body, film))
    if versions:
        earliest = next((v for v in reversed(versions) if "index.html" in store.history.get(pid, v["id"])["files"]),
                        versions[-1]) if project["engine"] == "web" else versions[-1]
        frames = []
        if project["engine"] == "web" and body.capture_game:
            try:
                prototype, _ = await capture(services, pid, film.revision, version_id=earliest["id"])
                frames.append(prototype.picture)
            except FileConflictError:
                raise
            except INVALID:
                film.warnings.append("最早快照无法重建，保留版本文字。")
        caption = ("最早可重建的网页快照。" if frames else
                   "历史中最早包含网页入口的快照。" if earliest != versions[-1] else "最早保存的版本记录。")
        film.chapters.append(_chapter("prototype", "原型留下的第一份记录", caption + earliest["label"],
                                       "历史快照 · " + evidence_revision(earliest)[:8], frames))
        _issues(store, pid, versions, film)
    else:
        film.warnings.append("没有历史快照，无法还原最初的原型。")
    retained = _recorded(store, pid, baselines, film) if browser else set()
    if body.include_feedback:
        confirmed = [item for item in feedback_items(store, pid) if item.get("confirmed") is True and item["project_id"] == pid]
        if confirmed:
            row = confirmed[-1]
            film.chapters.append(_chapter("feedback", "试玩者的观察", row["observations"],
                                           "已确认的真人反馈 · " + row["revision"][:8]))
        else:
            film.warnings.append("没有可用的已确认真人反馈。")
    if body.include_experiments:
        _experiments(store, pid, film, retained)
    _changes(store, pid, versions, film)
    if browser and body.capture_game:
        await _current(services, pid, baselines, film, retained)
    if film.chapters[-1].kind != "showcase":
        if not browser:
            film.warnings.append("当前引擎仅支持文字与已有实验记录。")
        film.chapters.append(_chapter("showcase", "当前版本", f"共 {len(versions)} 份历史快照，本片未重新拍摄成品。",
                                      "工程版本 · " + film.revision[:8]))
    if not film.diagnostics:
        _finding(film, "仍需验证体验", "现有材料中没有提取到明确的问题。", "请让目标玩家独立试玩，记录第一次犹豫和重试。")
    if (store.game_revision(pid) != film.revision or store.history.list(pid) != versions
            or browser and store.baselines.regression_items(pid) != baselines):
        raise FileConflictError("生成期间工程、历史或体验锁已变化，请重新生成。")
    return film


@router.post("")
async def generate(request: Request, pid: str, body: FilmRequest) -> DevelopmentFilm:
    with _operation():
        store = storage(request, pid)
        with closing(RunLease(store.project_dir(pid) / "runtime" / "project")):
            ensure_idle(store, pid)
            if store.game_revision(pid) != body.expected_revision:
                raise FileConflictError("工程已变化，请刷新后重新生成影片。")
            return await compose_film(request.app.state.services, pid, body)
