"""从已完成的运行提炼项目专属技能草稿。

由用户在界面上触发，一次模型调用；只返回草稿，用户编辑确认后才保存为专属技能。
草稿材料只取本项目运行记录，不读取其他项目或共享资料。
"""
import asyncio
import json
import time

from pydantic import ValidationError

from .capabilities import ROLE_IDS
from .library import SkillInput
from .llm import LLMError, cache_creation_tokens, cached_tokens, parse_json
from .pricing import price_snapshot

PROMPT = """你在为一个游戏项目沉淀「专属技能」：可以在本项目后续任务中反复使用的制作方法、规范或验收流程。
阅读下面这次已完成运行的记录，判断其中是否有值得复用的方法。只提炼本项目特有、经过本轮验证的做法；
一次性的需求、通用常识或已有技能覆盖的内容不要提炼。不要编造记录中没有的事实。

只输出 JSON，不要输出其他文字：
{{"skill": {{"name": "≤40 字", "description": "适用场景，≤150 字", "instructions": "可执行的步骤与检查点，≤3000 字",
  "roles": ["适用的专家 id，可为空表示全部"], "activation": "on_demand 或 always"}} 或 null,
 "reason": "为什么值得沉淀，或为什么不值得，≤100 字"}}

可用的专家 id：{roles}
本项目已有专属技能：{existing}

# 运行记录
{record}"""


def run_record(run, limit=12000):
    """把运行整理为有界的文本材料；字段都来自运行记录本身。"""
    parts = [f"需求：{run['prompt']}", f"计划：{run.get('plan_summary') or '—'}"]
    contract = run.get("acceptance") or {}
    if contract.get("criteria"):
        parts.append("验收标准：\n" + "\n".join(f"- {c.get('description')}（{c.get('method')}：{c.get('procedure', '')}）"
                                              for c in contract["criteria"]))
    for task in run.get("tasks", []):
        line = f"- [{task.get('role')}] {task.get('title')}：{task.get('status')}"
        if task.get("instructions"):
            line += f"\n  要求：{task['instructions'][:600]}"
        for verdict in (task.get("qa"), task.get("experience")):
            if verdict:
                line += f"\n  验收：{'通过' if verdict.get('passed') else '未通过'}，{verdict.get('summary', '')[:400]}"
        parts.append(line)
    notes = [f"- {n.get('kind')}：{n.get('text')}" for n in run.get("notes", [])]
    if notes:
        parts.append("团队记录：\n" + "\n".join(notes))
    steering = [f"- {s.get('text')}" for s in run.get("steering", [])]
    if steering:
        parts.append("用户运行中的修正：\n" + "\n".join(steering))
    parts.append(f"交付说明：{run.get('summary') or '—'}")
    text = "\n\n".join(parts)
    return text if len(text) <= limit else text[:limit] + "\n…（记录过长，已截断）"


def draft_from(reply):
    try:
        data = parse_json(reply)
    except LLMError as error:
        raise ValueError(str(error)) from None
    if not isinstance(data, dict):
        raise ValueError("模型没有返回有效的 JSON")
    reason = str(data.get("reason") or "")[:300]
    skill = data.get("skill")
    if not skill:
        return None, reason or "这次运行没有值得单独沉淀的方法"
    if not isinstance(skill, dict):
        raise ValueError("模型返回的技能格式无效")
    roles = [r for r in skill.get("roles") or [] if r in ROLE_IDS]
    activation = skill.get("activation") if skill.get("activation") in {"always", "on_demand"} else "on_demand"
    try:
        draft = SkillInput(name=str(skill.get("name", ""))[:80], description=str(skill.get("description", ""))[:300],
                           instructions=str(skill.get("instructions", ""))[:8000], roles=roles, activation=activation)
    except ValidationError:
        raise ValueError("模型返回的技能缺少名称、场景或方法") from None
    return draft.model_dump(exclude={"expected_version"}), reason


async def distill(services, ledger, pid, run_id):
    run = services.storage.find_run(run_id)
    if run["project_id"] != pid:
        raise KeyError(run_id)
    if run["status"] != "completed":
        raise ValueError("只能从已完成的运行提炼技能")
    existing = [s["name"] for s in services.workspaces.get(pid)["skills"]]
    prompt = PROMPT.format(roles="、".join(ROLE_IDS), existing="、".join(existing) or "无", record=run_record(run))
    model = services.model_name("producer", "summary") or services.settings.get("llm.model")
    call = dict(model=model, status="interrupted", prompt_tokens=None, completion_tokens=None,
                pricing=price_snapshot(services.settings.section("llm"), model))
    started = time.monotonic()
    try:
        async with services.lanes.use("llm"):
            call["pricing"] = price_snapshot(services.settings.section("llm"), model)
            reply = await asyncio.wait_for(services.model.chat([{"role": "user", "content": prompt}],
                                                               model=model), timeout=180)
        call["status"] = "completed"
        for key in ("prompt_tokens", "completion_tokens"):
            if type(reply.usage.get(key)) is int:
                call[key] = reply.usage[key]
        if (cached := cached_tokens(reply.usage)) is not None:
            call["cached_tokens"] = cached
        if (created := cache_creation_tokens(reply.usage)) is not None:
            call["cache_creation_tokens"] = created
    except (LLMError, TimeoutError) as error:
        call["status"] = "failed"
        raise ValueError(str(error) if isinstance(error, LLMError) else "模型响应超时，请稍后重试") from None
    finally:
        call["elapsed_ms"] = round((time.monotonic() - started) * 1000)
        ledger.record(pid, "skill_distill", call, run_id=run_id)
    draft, reason = draft_from(reply.content)
    return dict(draft=draft, reason=reason, source_run_id=run_id, usage=call)
