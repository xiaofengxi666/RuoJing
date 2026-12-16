"""Creator-only template authoring, local discovery, preview and independent copies."""
from typing import Literal

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from .game_templates import TemplateCreate, TemplateRemix, TemplateSelection
from .library import LibraryConflict
from .skeletons import recommendations
from .template_draft import draft_template
from .template_tuning import apply_theme, public_guide, template_guide

router = APIRouter(prefix="/api", tags=["templates"])


def operation(action):
    try:
        return action()
    except KeyError:
        raise HTTPException(404, "项目、模板或来源版本不存在") from None
    except LibraryConflict as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except OSError:
        raise HTTPException(409, "无法读写模板文件，请检查磁盘空间与文件权限") from None


@router.get("/projects/{pid}/template-sources")
def template_sources(pid: str, request: Request):
    return operation(lambda: request.app.state.services.templates.sources(pid))


@router.post("/projects/{pid}/templates", status_code=201)
def create_template(pid: str, body: TemplateCreate, request: Request):
    return operation(lambda: request.app.state.services.templates.create(pid, body))


@router.post("/projects/{pid}/templates/draft")
async def template_draft(pid: str, body: TemplateSelection, request: Request):
    services = request.app.state.services
    operation(lambda: services.templates.source(pid, body))
    try:
        return await draft_template(services, pid, body)
    except KeyError:
        raise HTTPException(404, "来源项目或版本已移除") from None
    except LibraryConflict as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except OSError:
        raise HTTPException(409, "无法读取来源快照或保存用量，请检查文件权限") from None


@router.get("/templates")
def templates(request: Request):
    return operation(request.app.state.services.templates.list)


class TemplateQuery(BaseModel):
    model_config = ConfigDict(extra="forbid")
    prompt: str = Field(max_length=8000)
    dimension: Literal["2d", "3d"]


@router.post("/templates/recommend")
def recommend_templates(body: TemplateQuery):
    return recommendations(body.prompt, body.dimension)


@router.post("/templates/creation-plan")
def creation_plan(body: TemplateQuery):
    """Preview the same local matches used at project creation without installing files."""
    from .creation_kits import component_matches
    from .quality_routes import requested_routes
    from .runtime.web_creation import original_2d_request
    templates = recommendations(body.prompt, body.dimension)
    matched = next((row["id"] for row in templates if row["matched"]), None)
    try:
        eligible = not matched and original_2d_request(body.dimension, body.prompt, requested_routes(body.prompt))
    except ValueError:
        # An acceptance declaration may still be incomplete while the creator is typing.
        eligible = False
    return dict(templates=templates, components=component_matches(body.prompt, body.dimension, matched),
                free_creation_eligible=eligible)


@router.get("/templates/{identity}")
def template(identity: str, request: Request):
    library = request.app.state.services.templates
    return operation(lambda: library.public(library.get(identity)))


@router.post("/templates/{identity}/remix", status_code=201)
def remix_template(identity: str, body: TemplateRemix, request: Request):
    return operation(lambda: request.app.state.services.templates.remix(identity, body))


@router.get("/templates/{identity}/preview")
def preview_template(identity: str, request: Request, theme: str | None = None):
    services = request.app.state.services

    def preview():
        with services.storage._lock:
            record = services.templates.get(identity)
            if record.engine != "web" or "index.html" not in record.files:
                raise ValueError("此模板需复制为项目后，使用对应引擎运行")
            files = services.templates.files(record)
            guide = template_guide(record, files)
            if theme is not None:
                apply_theme(guide, files, theme)
            url = services.preview.grant_files(f"template:{identity}", files, "index.html", request.state.creator_origin)
            result = dict(url=url)
            if guide:
                result["tuning"] = dict(parameters=guide["parameters"], guide=public_guide(guide),
                                        source_revision=guide["revision"])
            return result
    return operation(preview)


@router.get("/templates/{identity}/cover", response_class=Response, responses={
    200: {"content": {"image/webp": {"schema": {"type": "string", "format": "binary"}}}}
})
def template_cover(identity: str, request: Request):
    data = operation(lambda: request.app.state.services.templates.cover(identity))
    return Response(data, media_type="image/webp")


@router.delete("/templates/{identity}", status_code=204)
def remove_template(identity: str, request: Request):
    operation(lambda: request.app.state.services.templates.remove(identity))
