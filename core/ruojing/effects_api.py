"""Select library effects and prepare editable variants for a creation request."""
import json
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field, ValidationError, model_validator

from .creator_model import ask_creator_model
from .effect_composition import EffectComposition, effect_creation_prompt
from .llm import LLMError


router = APIRouter(prefix="/api/effects", tags=["effects"])


class EffectModel(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class EffectPreset(EffectModel):
    id: str = Field(pattern=r"^[a-z-]+/[a-z-]+$", max_length=80)
    name: str = Field(min_length=1, max_length=80)
    kind: Literal["pixel", "2d", "3d"]
    description: str = Field(min_length=1, max_length=600)
    loop: bool


class EffectContext(EffectModel):
    project_id: str | None = Field(None, min_length=1, max_length=80)
    dimension: Literal["2d", "3d"]
    context: str = Field(default="", max_length=8000)


class RecommendEffectsIn(EffectContext):
    context: str = Field(min_length=2, max_length=8000)
    presets: list[EffectPreset] = Field(min_length=1, max_length=64)

    @model_validator(mode="after")
    def distinct_effects(self):
        if len({preset.id for preset in self.presets}) != len(self.presets):
            raise ValueError("待筛选的特效重复")
        return self


class EffectMatch(EffectModel):
    id: str = Field(pattern=r"^[a-z-]+/[a-z-]+$", max_length=80)
    usage: str = Field(min_length=1, max_length=240)


class RemixEffectIn(EffectContext):
    preset: EffectPreset
    prompt: str = Field(min_length=2, max_length=2000)


def _services(request: Request, pid: str | None):
    svc = request.app.state.services
    if pid is not None:
        try:
            svc.storage.get_project(pid)
        except KeyError:
            raise HTTPException(404, "项目不存在") from None
    return svc


@router.post("/recommend")
async def recommend_effects(request: Request, body: RecommendEffectsIn):
    svc = _services(request, body.project_id)
    context = body.model_dump(exclude={"project_id"})
    prompt = ("你是游戏特效选型助手。从候选预设中选出至多 3 款适合此次游戏需求的特效，按适合程度排列。"
              "考虑项目维度、画风、游戏事件和单次或循环。没有合适选项时返回空数组。"
              "只输出 JSON 对象，格式为 {\"matches\":[{\"id\":\"候选 ID\",\"usage\":\"可验证的触发时机或用途\"}]}。\n"
              + json.dumps(context, ensure_ascii=False))
    try:
        result, _usage = await ask_creator_model(svc, body.project_id, prompt, purpose="effect_recommend", model_policy="fast")
        matches = result["matches"]
        if not isinstance(matches, list):
            raise ValueError("未返回推荐列表")
    except LLMError as error:
        raise HTTPException(502, f"AI 筛选失败：{error}") from None
    except TimeoutError:
        raise HTTPException(504, "AI 筛选超时，请稍后重试") from None
    except (KeyError, ValueError, TypeError):
        raise HTTPException(422, "AI 未返回有效的特效推荐，请重试") from None
    remaining = {preset.id for preset in body.presets}
    selected = []
    for value in matches:
        try:
            match = EffectMatch.model_validate(value)
        except ValidationError:
            continue
        if match.id in remaining:
            selected.append(match.model_dump())
            remaining.remove(match.id)
        if len(selected) == 3:
            break
    if matches and not selected:
        raise HTTPException(422, "AI 推荐的特效不在候选库中，请重试")
    return {"matches": selected}


async def compose_effect_draft(svc, pid: str | None, prompt: str, composition: EffectComposition | None = None,
                               *, purpose: str, model_policy: str | None = None):
    try:
        result, usage = await ask_creator_model(svc, pid, effect_creation_prompt(prompt, composition),
                                                purpose=purpose, model_policy=model_policy)
    except LLMError as error:
        raise HTTPException(502, f"AI 特效制作失败：{error}") from None
    except TimeoutError:
        raise HTTPException(504, "AI 特效制作超时，请稍后重试") from None
    except (ValueError, TypeError):
        raise HTTPException(422, "AI 没有返回有效的特效工程，请调整描述后重试") from None
    try:
        draft = EffectComposition.model_validate(result["composition"])
        if not any(layer.enabled for layer in draft.layers):
            raise ValueError("没有启用的图层")
        summary = str(result.get("summary") or "已制作新的可编辑特效")[:600]
    except (KeyError, TypeError, ValueError):
        raise HTTPException(422, "AI 返回的特效工程无效或超出制作范围，请调整描述后重试") from None
    return {"composition": draft.model_dump(), "summary": summary, "usage": usage}


@router.post("/remix")
async def remix_effect(request: Request, body: RemixEffectIn):
    svc = _services(request, body.project_id)
    context = body.model_dump(exclude={"project_id"})
    instruction = ("把选中的库内预设作为视觉和动作参考，用可编辑图层重新制作一个变体。"
                   "按用户的改作要求调整配色、形态、时序或其他指定特征，其余尽量保留预设的辨识特征。"
                   "没有指定新画风时沿用预设类型和单次／循环行为。项目需求只用于决定特效如何适配游戏。\n"
                   + json.dumps(context, ensure_ascii=False))
    return await compose_effect_draft(svc, body.project_id, instruction, purpose="effect_remix")
