"""Validate and publish staged projects and synchronize their history and memory."""
import asyncio
from typing import TYPE_CHECKING

from .. import godot_staging, run_staging
from ..acceptance import contract_hash
from ..storage import FileConflictError, new_id
from .rollout import RecoveryRequired, SessionJournal, rollout_dir
from .task_approval import TaskApprovalDenied
from . import tuning_integration

if TYPE_CHECKING:
    from .team import Team


async def publish_godot(team: "Team", run):
    if run.get("slot_repair"):
        from ..godot_slots import publish_repair
        return await publish_repair(team.services, run, team._pending_steering)
    store, pid, rid = team.services.storage, run["project_id"], run["id"]
    if not await asyncio.to_thread(godot_staging.changed, store, pid, rid):
        return ""
    revision = await asyncio.to_thread(godot_staging.revision, store, pid, rid)
    current = store.game_revision(pid)
    checks = [task.get("engine_checks", {}).get("validate", {}) for task in team._active_tasks(run)]
    check = next((item for item in reversed(checks) if item.get("ok") and item.get("revision") == current
                  and item.get("details", {}).get("godot_playable")), None)
    if check is None:
        check = await _validate_godot_publication(team, run)
        if not check["ok"]:
            return "Godot 候选工程未通过试玩，保留上一版：" + check["log"][-5000:]
        # The first import can create tracked UID sidecars. Only publish a revision
        # that remained stable through a complete second check.
        if revision != await asyncio.to_thread(godot_staging.revision, store, pid, rid):
            revision = await asyncio.to_thread(godot_staging.revision, store, pid, rid)
            check = await _validate_godot_publication(team, run)
            if not check["ok"]:
                return "Godot 候选工程未通过试玩，保留上一版：" + check["log"][-5000:]
    if team._pending_steering(run):
        return "试玩期间收到新的制作要求"
    files = godot_staging.publish(store, pid, rid, expected_revision=revision)
    run["godot_publication"] = dict(revision=revision, files=files, verification=check.get("details", {}))
    team._emit(run, "log", {"level": "info", "message": f"Godot 试玩通过，已同步 {len(files)} 个文件。"})
    return ""


async def publish_staged_run(team: "Team", run):
    store, pid, rid = team.services.storage, run["project_id"], run["id"]
    if run.get("tuning_review"):
        row = await asyncio.to_thread(tuning_integration.validated, team.services, run)
        run.setdefault("version_id", new_id("ver"))
        # Persist the identity before the first rename. Resume at summary, without rerunning makers.
        team._save(run)
        with store._lock:
            files = run_staging.publish(store, pid, rid, expected_revision=row["manifest"])
            with store.use_game_dir(pid, store.published_game_dir(pid)):
                if (store.game_revision(pid) != row["revision"]
                        or run_staging.published_revision(store, pid) != row["manifest"]):
                    raise FileConflictError("正式目录与已验候选不符，已停止回写。")
                run["staged_publication"] = dict(revision=row["manifest"], files=files)
                run["tuning_publication"] = dict(revision=row["revision"], manifest=row["manifest"],
                    contract_hash=row["contract_hash"], acceptance_hash=contract_hash(run["acceptance"]),
                    run_id=rid, version_id=run["version_id"], sync="pending")
                team._save(run)
                try:
                    _sync_tuning_publication(team, run)
                except (OSError, ValueError, KeyError) as error:
                    raise RecoveryRequired(f"调参已发布，版本或记忆待同步，请恢复运行：{error}") from error
        team._emit(run, "log", {"level": "info", "message": f"调参验收通过，已同步 {len(files)} 个文件并核对正式版本。"})
        return ""
    if not await asyncio.to_thread(run_staging.changed, store, pid, rid):
        return ""
    revision = await asyncio.to_thread(run_staging.revision, store, pid, rid)
    if team._pending_steering(run):
        return "发布前收到新的制作要求"
    files = run_staging.publish(store, pid, rid, expected_revision=revision)
    run["staged_publication"] = dict(revision=revision, files=files)
    team._emit(run, "log", {"level": "info", "message": f"验收通过，已原子同步 {len(files)} 个文件到正式工程目录。"})
    return ""


def _sync_tuning_publication(team: "Team", run):
    store, pid = team.services.storage, run["project_id"]
    receipt = run["tuning_publication"]
    completed = dict(run, status="completed", delivery_revision=receipt["revision"])
    version = store.history.capture(pid, kind="run_end", label=run["prompt"], run=completed,
        parent_id=run.get("base_version_id"), identity=receipt["version_id"])
    if version["evidence_revision"] != receipt["revision"] or version["run_id"] != run["id"]:
        raise FileConflictError("历史快照不对应已验调参版本。")
    if team.services.settings.get("memory.enabled", True):
        # Do not promote speculative expert notes or failures of superseded candidates.
        contract = run["tuning_contract"]
        p = contract["parameter"]
        note = dict(kind="interface", task_id=run["tuning_gate_id"],
                    text=f"调参已验收 tuning:{p['id']} 从 {p['value']} 调至 {contract['target']} {p['unit']}，"
                         f"通过 {contract['baseline_count']} 条回归。版本 {receipt['version_id']}。")
        store.memory.collect(dict(completed, notes=[note], tasks=[]))
        team.services.bus.publish("project.memory", pid, {})
    team.services.bus.publish("project.version", pid, store.history.public(version))
    receipt["sync"] = "completed"
    team._save(run)


async def _validate_godot_publication(team: "Team", run):
    from .permissions import audit, evaluate
    store, pid, rid = team.services.storage, run["project_id"], run["id"]
    ctx = team._ctx(run, None, "godot_engineer", session_id="godot:publication")
    key = "validate"
    name = "engine_validate"
    journal = SessionJournal(rollout_dir(store, pid, rid), dict(project_id=pid, run_id=rid,
        session_id=ctx.session_id, role=ctx.role), redact=team.services.redact)
    if not journal.latest("checkpoint"):
        journal.append("checkpoint", dict(kind="godot_publication", messages=[]))
    ctx.active_call_key = key
    ctx.record_permission = lambda record: journal.append("permission.decided", record)
    record = journal.tool_record(key)
    if record and record["type"] == "tool.resolved":
        if record["data"]["decision"] == "skip":
            raise TaskApprovalDenied("用户跳过了 Godot 候选工程试玩，上一版继续可用。")
        ctx.approval_target = record["data"].get("approval_target")

    def before_execute():
        decision = evaluate(ctx, name, {})
        permission = audit(ctx, name, {}, decision)
        if decision.action == "allow":
            return
        if decision.action == "deny":
            raise TaskApprovalDenied(decision.reason)
        call = dict(id=key, name=name, arguments="{}")
        journal.append("tool.approval_required", dict(key=key, call=call, approval_target=decision.target,
            message=decision.reason, permission=permission))
        raise RecoveryRequired(decision.reason)

    result = await team.services.build(pid, "validate", before_execute=before_execute)
    team._emit(run, "build.completed", {"action": "validate", "ok": result["ok"]})
    return result
