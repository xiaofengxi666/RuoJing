"""GameMind mechanics catalog, private previews and explicit project creation."""
import json

from fastapi import APIRouter, Request
from pydantic import BaseModel, ConfigDict, Field, StrictFloat

from .creation_requests import RequestId
from .director_api import ASSETS, PrototypeProject, _operation, keep_new
from .example_tuning import TuningRevision
from .game_tuning import GameTuning
from .history_api import storage
from .iteration import ValidationBrief, ensure_idle
from .mechanics import GENES, Gene, MechanicRequest, MechanicResult, generate, validation
from .storage import FileConflictError, content_revision

router = APIRouter(prefix="/api/projects/{pid}/mechanics", tags=["mechanics"])


class KeepMechanic(BaseModel):
    model_config = ConfigDict(extra="forbid")
    recipe: MechanicRequest
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    request_id: RequestId


def _check(store, pid, body):
    ensure_idle(store, pid)
    if store.game_revision(pid) != body.expected_revision:
        raise FileConflictError("工程已变化，请刷新后重新生成玩法。")


class MotionExample(TuningRevision):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)
    values: dict[str, StrictFloat] = Field(default_factory=dict, max_length=7)


class ExamplePreview(BaseModel):
    url: str
    fingerprint: str
    tuning: GameTuning


class KeepMotionExample(MotionExample):
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    request_id: RequestId


def _motion_files(values):
    # The unassisted jump misses the ring. A timed boost, or a fitted 1.2 s
    # parabola, lands within the deck and passes through the centre.
    tuning = GameTuning(version=1, parameters=[
        dict(id=key, name=title, value=start, min=low, max=high, step=step, unit=unit)
        for key, title, start, low, high, step, unit in (
            ("jump_speed", "起跳初速度", 560, 250, 800, 10, "px/s"),
            ("gravity", "向下加速度", 1000, 400, 1800, 10, "px/s²"),
            ("speed", "水平速度", 425, 100, 720, 1, "px/s"),
            ("acceleration", "水平加速度", 0, -100, 800, 1, "px/s²"),
            ("boost", "补跳速度增量", 80, 0, 180, 5, "px/s"),
            ("tolerance", "穿环容差", 18, 8, 36, 1, "px"),
            ("follow_rate", "远景跟随速率", 2, .1, 12, .01, "1/s"),
        )
    ]).with_values(values)
    files = {name: (ASSETS / name).read_bytes() for name in ("postcard.js", "orbit.js", "orbit.css")}
    files["index.html"] = (ASSETS / "orbit.html").read_bytes()
    files["tuning.json"] = tuning.model_dump_json(indent=2).encode()
    fingerprint = content_revision(json.dumps({k: content_revision(data) for k, data in files.items()},
                                               sort_keys=True).encode())
    return tuning, files, fingerprint


@router.post("/motion-example/preview")
def motion_preview(request: Request, pid: str, body: MotionExample) -> ExamplePreview:
    with _operation():
        store = storage(request, pid)
        _check(store, pid, body)
        tuning, files, fingerprint = _motion_files(body.values)
        url = request.app.state.services.preview.grant_files(
            f"orbit:{pid}:{fingerprint}", files, "index.html", request.state.creator_origin, project_id=pid)
        return ExamplePreview(url=url, fingerprint=fingerprint, tuning=tuning)


@router.post("/motion-example/create", status_code=201)
def keep_motion(request: Request, pid: str, body: KeepMotionExample) -> PrototypeProject:
    with _operation():
        store = storage(request, pid)
        _, files, fingerprint = _motion_files(body.values)
        if fingerprint != body.fingerprint:
            raise FileConflictError("示例或参数已变化，请先重新预览。")
        origin = dict(project_id=pid, revision=body.expected_revision, idea_id="orbit",
                      fingerprint=fingerprint, request_id=body.request_id)

        def build():
            _check(store, pid, body)
            brief = ValidationBrief(question="玩家能否判断错过星环的原因，并在第二次投递时修正弧线？",
                features=["空格起跳", "空中补跳", "穿环后落地"],
                keep_if="玩家能解释起跳、补跳和落点的关系，并完成投递。",
                change_if="玩家分不清星环高度和落点距离，或只能反复试错。")
            return "星环邮差", "空格起跳，空中可补跳一次。穿过星环并落在灯塔旁。可用 GameMind 轨迹示范、时光机和局内导演继续试验。", brief, files

        return keep_new(request.app.state.services, pid, origin, build)


@router.get("")
def catalog(request: Request, pid: str) -> list[Gene]:
    storage(request, pid)
    return list(GENES.values())


@router.post("/solve")
def solve(request: Request, pid: str, body: MechanicRequest) -> MechanicResult:
    with _operation():
        store = storage(request, pid)
        _check(store, pid, body)
        experiments, warnings = generate(body)
        _check(store, pid, body)
        ideas = []
        for idea, files in experiments:
            idea.url = request.app.state.services.preview.grant_files(
                f"mechanic:{pid}:{idea.fingerprint}", files, "index.html", request.state.creator_origin, project_id=pid)
            # An isolated one-level build lets the creator watch a route
            # without bypassing earlier levels in the retained game.
            course = json.loads(files["course.json"])
            for i, lesson in enumerate(idea.lessons):
                if len(idea.lessons) == 1:
                    lesson.demo_url = idea.url
                    continue
                single = json.dumps({**course, "levels": [course["levels"][i]]}, ensure_ascii=False).encode()
                lesson.demo_url = request.app.state.services.preview.grant_files(
                    f"mechanic:{pid}:{idea.fingerprint}:{i}", {**files, "course.json": single},
                    "index.html", request.state.creator_origin, project_id=pid)
            ideas.append(idea)
        return MechanicResult(ideas=ideas, warnings=warnings)


@router.post("/create", status_code=201)
def create(request: Request, pid: str, body: KeepMechanic) -> PrototypeProject:
    with _operation():
        store = storage(request, pid)
        recipe = body.recipe
        origin = dict(project_id=pid, revision=recipe.expected_revision, idea_id=recipe.mode,
                      fingerprint=body.fingerprint, request_id=body.request_id)

        def build():
            _check(store, pid, recipe)
            experiments, _ = generate(recipe)
            for idea, files in experiments:
                if idea.fingerprint == body.fingerprint:
                    brief = validation(idea)
                    return idea.title, f"GameMind · {idea.title}\n{recipe.intent}\n{brief.question}", brief, files
            raise FileConflictError("玩法配方或验证结果已改变，请重新试玩。")

        return keep_new(request.app.state.services, pid, origin, build)
