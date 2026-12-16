"""HTTP endpoints for the local context library."""
import asyncio
import copy
import time

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field

from .config import DEFAULTS, SECRET_KEYS
from .capabilities import ENGINE_IDS
from .library import KnowledgeInput, LibraryConflict, SkillInput
from .knowledge_sources import SourceInput, SourcePatch, SyncInput, ResolveInput
from .llm import OpenAICompatible, reasoning_notice, tracked_chat
from .model_policy import RESPONSES_MODES, ReasoningEffort, supports_responses_mode
from .model_protocols import ModelProtocol
from .skillhub import SkillHubExport, export_skill_package
from .skillpacks import preset_options

router = APIRouter(prefix="/api")


def library(request):
    return request.app.state.services.library


def mutate(action):
    try:
        return action()
    except KeyError:
        raise HTTPException(404, "内容不存在或为只读内置 Skill") from None
    except LibraryConflict as error:
        raise HTTPException(409, str(error)) from None
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except OSError:
        raise HTTPException(503, "无法读写本地资料存储，请检查磁盘空间和访问权限后重试") from None


@router.get("/skills")
async def skills(request: Request, project_id: str | None = None, team_id: str | None = None):
    if project_id is None and team_id is None:
        return library(request).skills()
    svc = request.app.state.services
    workspace = mutate(lambda: svc.workspaces.get(project_id)) if project_id is not None else None
    engine = svc.storage.get_project(project_id)["engine"] if project_id is not None else None
    if team_id is None:
        return svc.library.skills_for(workspace, engine=engine)
    team = mutate(lambda: svc.library.team_snapshot(team_id, engine))
    return svc.library.skills_for(workspace, engine=team["engine"], team_presets=team.get("skill_presets", ()))


@router.get("/skills/presets")
async def game_skill_presets(engine: str):
    if engine not in ENGINE_IDS:
        raise HTTPException(422, "请选择有效的游戏引擎")
    return preset_options(engine, [])


@router.post("/skills", status_code=201)
async def create_skill(request: Request, body: SkillInput):
    return mutate(lambda: library(request).save("skills", body))


@router.post("/skills/skillhub-export")
def export_skillhub(body: SkillHubExport):
    return Response(export_skill_package(body), media_type="application/zip", headers={
        "Content-Disposition": f'attachment; filename="{body.filename}"',
    })


@router.put("/skills/{item_id}")
async def update_skill(request: Request, item_id: str, body: SkillInput):
    return mutate(lambda: library(request).save("skills", body, item_id))


class SkillToggle(BaseModel):
    enabled: bool


class SkillRestore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    expected_version: int = Field(ge=1)


@router.get("/skills/{item_id}/versions")
def skill_versions(request: Request, item_id: str):
    return mutate(lambda: library(request).skill_versions(item_id))


@router.post("/skills/{item_id}/restore")
def restore_skill(request: Request, item_id: str, body: SkillRestore):
    return mutate(lambda: library(request).restore_skill(item_id, body.version, body.expected_version))


class PackSkillToggle(BaseModel):
    model_config = ConfigDict(extra="forbid")
    ids: list[str] = Field(min_length=1, max_length=200)
    enabled: bool


@router.patch("/skills")
async def toggle_pack_skills(request: Request, body: PackSkillToggle):
    return mutate(lambda: library(request).toggle_pack_skills(body.ids, body.enabled))


@router.patch("/skills/{item_id}")
async def toggle_skill(request: Request, item_id: str, body: SkillToggle):
    return mutate(lambda: library(request).toggle_skill(item_id, body.enabled))


@router.delete("/skills/{item_id}")
async def delete_skill(request: Request, item_id: str, version: int = Query(ge=1)):
    mutate(lambda: library(request).delete("skills", item_id, version))
    return {"ok": True}


@router.get("/knowledge")
async def knowledge(request: Request):
    return library(request).knowledge()


@router.get("/knowledge/godot-wiki/search")
def search_godot_wiki(q: str = Query(min_length=1, max_length=200)):
    return search_game_wiki("godot", q)


@router.get("/knowledge/game-wiki/search")
def search_game_wiki(platform: str, q: str = Query(min_length=1, max_length=200), version: str | None = None):
    from .game_wiki import search
    try:
        return search(q, platform, version)
    except ValueError as error:
        raise HTTPException(422, str(error)) from None
    except RuntimeError as error:
        raise HTTPException(503, str(error)) from None


@router.get("/knowledge-space")
async def knowledge_space(request: Request):
    return await asyncio.to_thread(library(request).knowledge_space)


class CitationCheckIn(BaseModel):
    expected_version: int = Field(ge=1)


@router.post("/knowledge/{item_id}/check-citations")
async def check_citations(request: Request, item_id: str, body: CitationCheckIn):
    from .knowledge_space import check_external_citations
    return await asyncio.to_thread(mutate, lambda: check_external_citations(library(request), item_id, body.expected_version))


@router.get("/knowledge-sources")
async def knowledge_sources(request: Request):
    return library(request).sources.list()


@router.post("/knowledge-sources", status_code=201)
async def create_knowledge_source(request: Request, body: SourceInput):
    check_project(request, body)
    return mutate(lambda: library(request).sources.create(body))


@router.patch("/knowledge-sources/{source_id}")
async def patch_knowledge_source(request: Request, source_id: str, body: SourcePatch):
    return mutate(lambda: library(request).sources.patch(source_id, body))


@router.delete("/knowledge-sources/{source_id}")
async def delete_knowledge_source(request: Request, source_id: str, version: int = Query(ge=1)):
    mutate(lambda: library(request).sources.delete(source_id, version))
    return {"ok": True}


@router.post("/knowledge-sources/{source_id}/sync")
async def sync_knowledge_source(request: Request, source_id: str, body: SyncInput):
    return await asyncio.to_thread(mutate, lambda: library(request).sources.sync(source_id, body.expected_version))


@router.post("/knowledge-sources/{source_id}/resolve")
async def resolve_knowledge_source(request: Request, source_id: str, body: ResolveInput):
    return await asyncio.to_thread(mutate, lambda: library(request).sources.sync(source_id, body.expected_version, body))


@router.post("/knowledge-sources/{source_id}/stop")
async def stop_knowledge_source(request: Request, source_id: str):
    return mutate(lambda: library(request).sources.cancel(source_id))


def check_project(request, body):
    if body.project_id:
        try:
            request.app.state.services.storage.get_project(body.project_id)
        except KeyError:
            raise HTTPException(422, "所选项目不存在，请重新选择适用范围") from None


@router.post("/knowledge", status_code=201)
async def create_knowledge(request: Request, body: KnowledgeInput):
    check_project(request, body)
    return mutate(lambda: library(request).save("knowledge", body))


@router.put("/knowledge/{item_id}")
async def update_knowledge(request: Request, item_id: str, body: KnowledgeInput):
    check_project(request, body)
    return mutate(lambda: library(request).save("knowledge", body, item_id))


@router.delete("/knowledge/{item_id}")
async def delete_knowledge(request: Request, item_id: str, version: int = Query(ge=1)):
    mutate(lambda: library(request).delete("knowledge", item_id, version))
    return {"ok": True}


class KnowledgeRestore(BaseModel):
    model_config = ConfigDict(extra="forbid")
    version: int = Field(ge=1)
    expected_version: int = Field(ge=1)


@router.post("/knowledge/{item_id}/restore")
async def restore_knowledge(request: Request, item_id: str, body: KnowledgeRestore):
    historical = mutate(lambda: library(request).knowledge_version(item_id, body.version))
    check_project(request, KnowledgeInput(**{key: historical[key] for key in KnowledgeInput.model_fields
                                            if key in historical}))
    return mutate(lambda: library(request).restore_knowledge(item_id, body.version, body.expected_version))


class ContextPreview(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    project_id: str | None = Field(default=None, min_length=1, max_length=100)
    prompt: str = Field(min_length=1, max_length=12000)
    knowledge_enabled: bool = True


@router.post("/context/preview")
async def preview_context(request: Request, body: ContextPreview):
    services = request.app.state.services
    if body.project_id:
        try:
            project = services.storage.get_project(body.project_id)
        except KeyError:
            raise HTTPException(404, "项目不存在") from None
    else:
        # Empty id cannot match a saved project scope. Skills use the creation default.
        project = {"id": "", "engine": services.settings.get("creation.engine", "web")}
    snapshot = services.context_snapshot(project, body.prompt, knowledge_enabled=body.knowledge_enabled)
    mem = services.storage.memory
    if body.project_id and services.settings.get("memory.enabled", True):
        snapshot["project_memories"], comparison = mem.recall(project["id"], body.prompt, services.settings.section("agent"))
        if comparison is not None:
            snapshot["memory_evaluation"] = comparison
    else:
        snapshot["project_memories"] = []
    return snapshot


@router.get("/settings/defaults")
async def default_settings():
    return copy.deepcopy(DEFAULTS)


@router.get("/settings/export")
async def export_settings(request: Request):
    def omit_secrets(value):
        if isinstance(value, dict):
            return {key: omit_secrets(item) for key, item in value.items() if key not in SECRET_KEYS}
        if isinstance(value, list):
            return [omit_secrets(item) for item in value]
        return value
    # Omitted keys also ensure that importing this patch preserves saved credentials.
    return omit_secrets(request.app.state.services.settings.masked())


class ModelTest(BaseModel):
    base_url: str = Field(max_length=1000)
    api_key: str = Field(max_length=2000)
    model: str = Field(min_length=1, max_length=200)
    protocol: ModelProtocol = "openai"
    reasoning_effort: ReasoningEffort = "auto"
    role: str | None = Field(None, pattern=r"^[a-z][a-z0-9_]{0,79}$")


@router.post("/settings/model/test")
async def test_model(request: Request, body: ModelTest):
    from urllib.parse import urlparse
    parsed = urlparse(body.base_url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        raise HTTPException(422, "请填写完整的 HTTP 服务地址")
    cfg = body.model_dump(exclude={"role"})
    if body.reasoning_effort in RESPONSES_MODES and not supports_responses_mode(cfg, body.model, body.reasoning_effort):
        raise HTTPException(422, "当前连接或模型不支持所选推理模式，请检查 OpenAI Responses 协议和模型名称。")
    svc = request.app.state.services
    saved = svc.settings.section("llm", custom=True)
    if cfg["api_key"] == "***":
        if body.role:
            expert = next((item for item in saved["expert_connections"]
                          if item["role"] == body.role), None)
            if not expert or body.base_url.strip().rstrip("/") != expert["base_url"].strip().rstrip("/"):
                raise HTTPException(422, "专家服务地址已变化，请重新填写该专家的 API Key 后再测试")
            cfg["api_key"] = expert.get("api_key", "")
        else:
            if body.base_url.rstrip("/") != saved["base_url"].rstrip("/"):
                raise HTTPException(422, "服务地址已变化，请重新填写该服务的 API Key 后再测试")
            cfg["api_key"] = saved["api_key"]
    cfg.update(temperature=0, max_tokens=256 if body.protocol in {"google", "openai_responses"} else 32)
    started = time.perf_counter()
    cfg["use_environment_proxy"] = saved.get("use_environment_proxy", True)
    # Unsaved form tests must never validate the currently saved endpoint/model.
    observed_config = saved if all(cfg[key] == saved[key] for key in (
        "protocol", "base_url", "api_key", "model", "reasoning_effort")) else cfg
    model = OpenAICompatible(lambda: cfg, retries=0, stream_retries=0, rate_retries=0, timeout=20)
    record = {}
    try:
        with svc.operations.track("llm", "connection_test", observed_config, remote=True, target=body.model) as observation:
            observation["invoked"] = True
            response = await asyncio.wait_for(tracked_chat(
                record, model, [{"role": "user", "content": "Reply with OK."}]), timeout=25)
            observation["connected"] = True
            observation["usage"] = {key: value for key, value in response.usage.items()
                                    if key in {"prompt_tokens", "completion_tokens", "total_tokens"}
                                    and type(value) is int and value >= 0}
            if not response.content.strip():
                raise HTTPException(400, "连接成功，但模型未返回文本，请检查模型和所选协议是否支持流式输出")
    except HTTPException:
        raise
    except Exception:
        # Provider errors may echo credentials or request bodies: do not send them to the UI.
        raise HTTPException(400, "连接测试失败，请检查服务地址、API Key、模型名称和网络（超时上限 25 秒）") from None
    finally:
        await model.aclose()
    result = {"ok": True, "latency_ms": round((time.perf_counter() - started) * 1000), "model": body.model}
    if notice := reasoning_notice(record):
        result["notice"] = notice
    return result
