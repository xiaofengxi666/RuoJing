"""Preview and keep a director experiment without executing or copying the source game."""
import json
from contextlib import closing, contextmanager
from pathlib import Path

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field

from .creation_requests import ProjectRecord, RequestId
from .creative_director import CreativeDeck, Mechanic, directions
from .history_api import storage
from .iteration import ValidationBrief, ensure_idle
from .library import LibraryConflict
from .runtime.rollout import RecoveryRequired, RunLease
from .storage import FileConflictError, content_revision
from .world_model import world_snapshot

router = APIRouter(prefix="/api/projects/{pid}/creative-director", tags=["creative-director"])
ASSETS = Path(__file__).with_name("director_assets")


class CreativeChoice(BaseModel):
    model_config = ConfigDict(extra="forbid")
    expected_revision: str = Field(pattern=r"^[a-f0-9]{64}$")
    fingerprint: str = Field(pattern=r"^[a-f0-9]{64}$")
    idea_id: Mechanic


class CreativeCreate(CreativeChoice):
    request_id: RequestId


class PrototypeProject(ProjectRecord):
    validation_brief: ValidationBrief
    director_source: dict[str, str]


class CreativePreview(BaseModel):
    url: str


def _build(store, pid):
    model, reports = world_snapshot(store, pid, include_lab=True)
    ideas, courses = directions(model, reports)
    assets = {name: (ASSETS / name).read_bytes() for name in ("index.html", "game.js", "style.css")}
    manifest = dict(project=pid, revision=model.revision, canvas=model.canvas_revision,
                    routes=[item.id for item in model.routes], ideas=[idea.model_dump() for idea in ideas],
                    courses=courses, files={name: content_revision(data) for name, data in assets.items()})
    fingerprint = content_revision(json.dumps(manifest, sort_keys=True, ensure_ascii=False).encode())
    return CreativeDeck(revision=model.revision, fingerprint=fingerprint, ideas=ideas, warnings=model.warnings), courses, assets


@contextmanager
def _operation():
    try:
        yield
    except KeyError:
        raise HTTPException(404, "项目或所需记录不存在") from None
    except (FileConflictError, LibraryConflict, RecoveryRequired, OSError) as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(400, str(error)) from None


def _select(store, pid, choice):
    ensure_idle(store, pid)
    deck, courses, files = _build(store, pid)
    if choice.expected_revision != deck.revision or choice.fingerprint != deck.fingerprint:
        raise FileConflictError("工程、设计或试玩线索已变化，请刷新创意后重新试玩。")
    idea = next(item for item in deck.ideas if item.id == choice.idea_id)
    files["course.json"] = json.dumps(courses[idea.id], indent=2).encode()
    return idea, files


@router.get("")
def get_directions(request: Request, pid: str) -> CreativeDeck:
    with _operation():
        return _build(storage(request, pid), pid)[0]


@router.post("/preview")
def preview(request: Request, pid: str, body: CreativeChoice) -> CreativePreview:
    with _operation():
        store = storage(request, pid)
        idea, files = _select(store, pid, body)
        url = request.app.state.services.preview.grant_files(f"director:{body.fingerprint}:{idea.id}", files,
            "index.html", request.state.creator_origin, project_id=pid)
        return CreativePreview(url=url)


@router.post("/create", status_code=201)
def keep_prototype(request: Request, pid: str, body: CreativeCreate) -> PrototypeProject:
    with _operation():
        services = request.app.state.services
        store = storage(request, pid)
        origin = dict(project_id=pid, revision=body.expected_revision, idea_id=body.idea_id,
                      fingerprint=body.fingerprint, request_id=body.request_id)

        def build():
            idea, files = _select(store, pid, body)
            description = f"创意导演 · 独立机制原型。{idea.transfer}{idea.controls}\n{idea.brief.question}"
            return idea.title, description, idea.brief, files

        return keep_new(services, pid, origin, build)


def keep_new(services, pid, origin, build):
    """Keep a reproducible experiment as a separate Web project, once per creator request."""
    store = services.storage
    with closing(RunLease(store.project_dir(pid) / "runtime" / "project")), store._lock:
        for existing in store.list_projects():
            prior = existing.get("director_source") or {}
            if prior.get("project_id") == pid and prior.get("request_id") == origin["request_id"]:
                if prior != origin:
                    raise FileConflictError("该请求编号已用于另一个创意。")
                return existing
        title, description, brief, files = build()
        source = store.get_project(pid)
        parent = services.settings.get("creation.project_directory", "")
        project = store.create_project(f"{source['name'][:60]} · {title}", "web", "2d",
            description,
            source.get("quality", "high"), parent_directory=parent, creation_stage="prototype",
            validation_brief=brief.model_dump())
        child = project["id"]
        try:
            for name, data in files.items():
                store.write_game_bytes(child, name, data)
            store.history.capture(child, kind="template", label=f"创意原型 · {title}")
            if store.game_revision(pid) != origin["revision"]:
                raise FileConflictError("原工程已变化，请刷新创意后重试。")
            store.update_project(child, director_source=origin)
            return services.refresh_preview(child)
        except Exception:
            store.discard_project_copy(project, parent)
            raise
