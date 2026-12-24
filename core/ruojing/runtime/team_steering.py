"""Queue, edit and apply additional requirements to an active team run."""
import json
from typing import TYPE_CHECKING

from ..events import now
from ..acceptance import contract_hash
from ..llm import LLMError
from ..run_status import EXECUTING
from .adapters import CLI_RUNTIMES
from .scheduler import check_graph
from .inbox import combine_steering_batch, steering_text
from ..steering_memory import SteeringMemoryScope
from .prompts import PROGRESS_LIMIT
from .maker_scope import revised_acceptance

if TYPE_CHECKING:
    from .team import Team

MAX_ATTACHMENTS = 10


def steer(team: "Team", rid: str, text: str, request_id: str, *, visual_decision=None, target_task_id=None,
          attachment_refs=None, memory_scope: SteeringMemoryScope = "auto") -> dict:
    run = team.get(rid)
    if run.get("purpose") == "verification":
        raise ValueError("验证的版本与清单已固定，请取消后重新验证，或另起修复任务。")
    if run.get("tuning_review"):
        raise ValueError("调参范围已绑定预查。请在计划卡退回修订，改目标值需重新预查。")
    items = run.setdefault("steering", [])
    if memory_scope not in {"auto", "run", "project"}:
        raise ValueError("补充要求的有效期无效。")
    refs = attachment_refs or []
    if len(refs) > MAX_ATTACHMENTS or any(ref["kind"] != "asset" for ref in refs):
        raise ValueError(f"每次最多可补充 {MAX_ATTACHMENTS} 张项目资产库中的图片。")
    asset_ids = list(dict.fromkeys(ref["ref"] for ref in refs))
    previous = next((item for item in items if item["id"] == request_id), None)
    if previous:
        if (previous["text"] != text or previous.get("visual_decision_input") != visual_decision
                or [image["ref"] for image in previous.get("attachments", [])] != asset_ids
                or previous.get("target_task_id") != target_task_id
                or previous.get("memory_scope", "auto") != memory_scope):
            raise ValueError("该发送标识已用于其他指令，请重新发送。")
        return previous
    task = team.active.get(rid)
    if run.get("status") == "awaiting_approval":
        raise ValueError("计划正在等待确认，请在计划卡片中填写修改意见。")
    if not task or task.done() or run["status"] not in EXECUTING:
        raise ValueError("本次运行已停止或等待恢复，请恢复运行或发起新任务。")
    if (not text.strip() and not asset_ids) or len(text) > 4000:
        raise ValueError("请填写不超过 4000 字的补充要求或选择图片。")
    if target_task_id is not None:
        target = next((entry for entry in run["tasks"] if entry["id"] == target_task_id and not entry.get("superseded")), None)
        if not target or target["status"] not in {"pending", "running"}:
            raise ValueError("只能向本次运行中尚未完成的任务补充要求。")
    active_items = [item for item in items if item.get("status") != "withdrawn"]
    if len(active_items) >= 20 or sum(len(item["text"]) for item in active_items) + len(text) > 32000:
        raise ValueError("本次运行的补充要求已达上限，请等待结束后发起新任务。")
    item = dict(id=request_id, seq=len(items) + 1, text=text, memory_scope=memory_scope,
                created_at=now(), status="queued", tasks=[])
    if asset_ids:
        item["attachments"] = _steering_images(team, run["project_id"], asset_ids)
    if target_task_id:
        item["target_task_id"] = target_task_id
    if visual_decision is not None:
        from ..visual import VisualDecision
        decision = VisualDecision.model_validate(visual_decision).model_dump()
        evidence = next((entry for task in run["tasks"] for entry in
            [*(task.get("experience") or {}).get("evidence", []), *task.get("playtests", [])]
            if entry["id"] == decision["evidence_id"]), None)
        issue = next((issue for issue in (evidence or {}).get("visual_review", {}).get("issues", [])
            if isinstance(issue, dict) and issue.get("id") == decision["issue_id"]), None)
        if issue is None:
            raise ValueError("视觉问题不属于本次运行的已保存证据")
        frame = next((frame for frame in evidence.get("screenshots", []) if frame["file"] == issue.get("frame")), {})
        item["visual_decision_input"] = decision
        item["visual_decision"] = {**decision, "revision": evidence["revision"], "frame": issue.get("frame", ""),
            "frame_sha256": frame.get("sha256", ""), "criterion_id": issue.get("criterion_id", ""),
            "contract_hash": evidence.get("visual_review", {}).get("contract_hash", ""),
            "current_contract_hash": contract_hash(run["acceptance"]) if run.get("acceptance") else "",
            "reference_hashes": {ref["criterion_id"]: ref["sha256"] for ref in evidence.get("visual_review", {}).get("references", [])},
            "actor": "user", "effect": "replan_and_recheck"}
    items.append(item)
    try:
        team._save(run)  # Acknowledge only after the input is durably saved.
    except BaseException:
        items.pop()
        raise
    team._emit(run, "run.steering", {"items": items})
    team._inbox(run).notify()
    return item


def update_steering(team: "Team", rid: str, sid: str, text: str, *, memory_scope: SteeringMemoryScope | None = None) -> dict:
    run = team.get(rid)
    task = team.active.get(rid)
    if not task or task.done() or run["status"] not in EXECUTING:
        raise ValueError("本次运行已停止或等待恢复，无法修改补充要求。")
    items = run.get("steering", [])
    item = next((entry for entry in items if entry["id"] == sid), None)
    if item is None:
        raise KeyError(sid)
    if item.get("status") != "queued" or item.get("received"):
        raise ValueError("该补充要求已被专家读取或安排，无法直接修改，请追加一条新要求。")
    if item.get("visual_decision"):
        raise ValueError("视觉决定保留原始问题与理由；请撤回后重新提交或追加新决定。")
    if not text.strip() or len(text) > 4000:
        raise ValueError("补充要求须为 1–4000 字。")
    if memory_scope is not None and memory_scope not in {"auto", "run", "project"}:
        raise ValueError("补充要求的有效期无效。")
    before = dict(item)
    item["text"] = text
    if memory_scope is not None:
        item["memory_scope"] = memory_scope
    item["updated_at"] = now()
    try:
        team._save(run)
    except BaseException:
        item.clear()
        item.update(before)
        raise
    team._emit(run, "run.steering", {"items": items})
    return item


def withdraw_steering(team: "Team", rid: str, sid: str) -> dict:
    run = team.get(rid)
    task = team.active.get(rid)
    if not task or task.done() or run["status"] not in EXECUTING:
        raise ValueError("本次运行已停止或等待恢复，无法撤回补充要求。")
    items = run.get("steering", [])
    item = next((entry for entry in items if entry["id"] == sid), None)
    if item is None:
        raise KeyError(sid)
    if item.get("status") != "queued" or item.get("received"):
        raise ValueError("该补充要求已被专家读取或安排，无法撤回。")
    old_status = item["status"]
    item["status"] = "withdrawn"
    item["updated_at"] = now()
    try:
        team._save(run)
    except BaseException:
        item["status"] = old_status
        item.pop("updated_at", None)
        raise
    team._emit(run, "run.steering", {"items": items})
    return item


def _steering_images(team: "Team", pid: str, asset_ids: list[str]) -> list[dict]:
    from ..visual import image_source, read_image
    storage = team.services.storage
    images = []
    for asset_id in asset_ids:
        path = image_source(storage, pid, asset_id=asset_id)
        try:
            _, metadata = read_image(path)
        except FileNotFoundError:
            raise ValueError("补充图片文件已不存在，请重新选择。") from None
        asset = storage.get_asset(pid, asset_id)
        images.append(dict(kind="asset", asset_kind="image", ref=asset_id, name=asset["name"],
                           url=asset["url"], **metadata))
    return images


async def apply_steering(team: "Team", run, project):
    team._escalate_route(run, "用户追加了要求，重新评估范围并安排后续任务")
    pending = team._pending_steering(run)
    revision = pending[-1]["seq"]
    active = team._active_tasks(run)
    done = [t["id"] for t in active if t["status"] == "completed"]
    merged_pending = combine_steering_batch(pending)
    instructions = ("请在已有成果上落实用户补充要求，先检查当前文件和完成记录；"
                    "已经满足的部分只需核对，不要重复制作。保留原始目标，冲突以最新要求为准。\n" +
                    "\n".join((f"[{item['combined_seqs'][0]}..{item['combined_seqs'][-1]}] "
                               if item.get("combined_seqs") and len(item["combined_seqs"]) > 1
                               else f"[{item['seq']}] ") +
                              (f"[仅针对任务 {item['target_task_id']}] " if item.get("target_task_id") else "") +
                              steering_text(item) for item in merged_pending))
    plan = None
    if run["mode"] == "team":
        team._set_status(run, "planning")
        role = team._roles(run)["producer"]
        ctx = team._ctx(run, None, role.id, session_id=f"steer:{revision}")
        ctx.state["recovery"] = {"done": done, "taken": [t["id"] for t in run["tasks"]]}
        focus = "\n".join(steering_text(item) for item in pending)
        agent = team._producer_agent(run, project, role, ctx, focus=focus)
        brief = (f"原始需求：{run['prompt']}\n{instructions}\n"
                 "请调用 submit_plan，为补充要求和仍未完成的工作新增任务，使用新的 id。"
                 "已经完成的任务保持记录，只有需要修改时才安排增量工作；完成后必须重新验收。\n"
                 f"可依赖的已完成任务：{', '.join(done) or '无'}\n任务现状：\n" +
                 "\n".join(f"- {t['id']} ({t['role']}) [{t['status']}] {t['title']}: "
                           f"{(t['result'] or t['error'])[:PROGRESS_LIMIT]}" for t in active))
        result = await agent.run(brief)
        team._add_usage(run, result.usage, ctx.session_id, result.model_calls)
        plan = ctx.state.get("plan")
        if not plan and run.get("runtime") in CLI_RUNTIMES:
            raise LLMError(result.text or "制作人未提交补充计划", code=result.termination_reason)
    if plan:
        if run.get("acceptance_version") and plan.get("acceptance"):
            team._set_acceptance(run, plan["acceptance"], steering_revision=revision)
        tasks = [team._planned_task(t, project, run) for t in plan["tasks"]]
    else:
        if run.get("maker_plan") and not run.get("agent_game_gate"):
            team._set_acceptance(run, revised_acceptance(run, revision), steering_revision=revision)
        elif run.get("agent_game_gate"):
            contract = dict(run["acceptance"])
            contract["goal"] = f"{run['prompt'][:950]}\n补充要求（{revision}）：{instructions[:1000]}"
            team._set_acceptance(run, contract, steering_revision=revision)
        elif run.get("acceptance_version"):
            # No revised plan means the new request has not been given verifiable
            # acceptance. Preserve it explicitly rather than pass the old contract.
            contract = json.loads(json.dumps(run["acceptance"]))
            contract["criteria"].append(dict(id=f"steering_{revision}", description="补充要求尚未形成验收清单",
                method="human_review", procedure=instructions[:1000], required=True, regression=False))
            team._set_acceptance(run, contract, steering_revision=revision)
        owner = ("agent" if run["mode"] == "agent" else run["role"] if run["mode"] == "expert"
                 else team._selected_maker(run, project))
        tasks = [team._task(team._unique_id(run["tasks"], f"steer{revision}"), owner, "落实补充要求",
                            instructions + "\n同时检查并完成原任务尚未完成的部分。")]
        if run.get("production_route") == "blender" and owner == "modeler":
            tasks[0]["requires_capabilities"] = ["blender"]
    if run["mode"] == "team":
        team._ensure_selected_checks(run, tasks, run["tasks"])
    else:
        check_graph([*run["tasks"], *tasks])
    for task in active:
        if task["status"] != "completed":
            task["superseded"] = True
    run["tasks"].extend(tasks)
    for item in pending:
        item.update(status="scheduled", tasks=[t["id"] for t in tasks])
    run.update(phase="tasks", summary="", error="")
    team._set_status(run, "running")  # Tasks and queue cursor are one durable snapshot.
    team._emit(run, "run.steering", {"items": run["steering"]})
    team._emit(run, "plan.created", {"summary": "已安排用户补充要求", "tasks": run["tasks"]})
