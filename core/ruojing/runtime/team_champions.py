"""Checkpoint and restore verified team and single-agent candidates."""
import json
from typing import TYPE_CHECKING

from ..events import now
from ..acceptance import contract_hash
from ..storage import FileConflictError
from .evolution import (rank_tuple, record_agent_champion_checkpoint, record_champion_checkpoint,
                        restore_checkpoint_snapshot)
from .tools import ToolContext

if TYPE_CHECKING:
    from .team import Team


def checkpoint(team: "Team", run: dict, label: str, round_no: int) -> dict | None:
    if not run.get("id"):
        return None
    try:
        passed = team._delivery_state(run)[0] == "completed"
        entry = record_champion_checkpoint(
            run, team.services.storage, run["project_id"],
            label=label, round_no=round_no, delivery_passed=passed,
        )
        team._save(run)
        if entry["critical_regression"]:
            reasons = "；".join(entry["reasons"]) or "质量低于历史最佳检查点"
            team._emit(run, "log", {"level": "warning",
                "message": f"检查点 {entry['id']}（{label}）检测到严重退化：{reasons}；保留最佳检查点 {entry['champion_after']}。"})
        return entry
    except (OSError, ValueError):
        return None


def restore_if_regressed(team: "Team", run: dict, entry: dict | None, reason: str) -> bool:
    state = run.get("champion") or {}
    best_id = state.get("best_id")
    if not best_id or not entry or not entry.get("regressed"):
        return False
    if entry["id"] == best_id or entry.get("revision") == state.get("best_revision"):
        return False
    try:
        if entry["revision"] != team.services.storage.game_revision(run["project_id"]):
            return False
        restored = restore_checkpoint_snapshot(team.services.storage, run["project_id"], run["id"], best_id,
                                               expected_revision=entry["revision"], target_revision=state["best_revision"],
                                               task_ids=[t["id"] for t in run["tasks"]])
        state.setdefault("restores", []).append({
            "from_checkpoint": entry["id"], "to_checkpoint": best_id,
            "backup_id": restored["backup_id"],
            "reason": reason, "revision": restored["revision"], "at": now(),
        })
        state["pending_restored_verdict"] = {
            "qa_id": state.get("best_qa_id"),
            "playtest_id": state.get("best_playtest_id"),
            "checkpoint_id": best_id,
            "reason": reason,
        }
        team._emit(run, "log", {"level": "warning",
            "message": f"{reason}，已回退工程至最佳检查点 {best_id}（第 {state.get('best_round')} 轮）。"})
        team._save(run)
        return True
    except FileConflictError as error:
        team._emit(run, "log", {"level": "warning", "message": str(error)})
        return False
    except (OSError, ValueError):
        return False


def restore_agent_champion(team: "Team", run: dict, *, ctx: ToolContext | None = None,
                           task: dict | None = None, reason: str, failed_revision: str = "") -> dict | None:
    state = run.get("champion") or {}
    best_id = state.get("best_id")
    if not best_id:
        return None
    pid = run["project_id"]
    current = team.services.storage.game_revision(pid)
    if current == state.get("best_revision") or current != failed_revision:
        return None
    evidence = state.get("best_agent_evidence") or {}
    scoped = run.get("maker_plan") and (
        not run.get("agent_game_gate") or (run.get("game_production") or {}).get("autonomous"))
    if scoped:
        coverage = state["best_metrics"]["coverage"]
        if (coverage["contract_hash"] != contract_hash(run["acceptance"])
                or team.services.storage.baselines.list(pid) != run.get("project_baselines", [])):
            team._emit(run, "log", {"level": "warning", "message": "验收要求或项目回归基线已改变，取消自动回退。"})
            return None
    if run.get("game_production") or run.get("maker_plan"):
        from ..playtest_evidence import verified_attempts
        _, _, invalid = verified_attempts(team.services.storage, pid, evidence.get("playtests", ()))
        if evidence.get("revision") != state["best_revision"] or invalid:
            team._emit(run, "log", {"level": "warning", "message": "检查点的试玩证据无法复核，取消自动回退。"})
            return None
    try:
        restored = restore_checkpoint_snapshot(team.services.storage, pid, run["id"], best_id,
                                               expected_revision=failed_revision, target_revision=state["best_revision"],
                                               task_ids=[t["id"] for t in run["tasks"]])
    except FileConflictError as error:
        team._emit(run, "log", {"level": "warning", "message": str(error)})
        return None
    except (OSError, ValueError):
        return None
    record = {
        "checkpoint_id": best_id,
        "from_revision": failed_revision or current,
        "restored_revision": restored["revision"],
        "backup_id": restored["backup_id"],
        "reason": reason,
        "at": now(),
    }
    state.setdefault("restores", []).append(record)
    if scoped:
        # Recovery is an editing boundary, never an implicit submission.
        # Keep observations for the audit, require fresh positive evidence.
        retired = run.setdefault("retired_playtests", [])
        prior = ctx.state.get("playtests", {}).values() if ctx else (task or {}).get("playtests", ())
        for row in [*prior, *evidence.get("playtests", ())]:
            if row.get("revision") == restored["revision"] and row.get("ok") and row["id"] not in retired:
                retired.append(row["id"])
        record["requires_recheck"] = True
        for identity, result in list(run.get("baseline_results", {}).items()):
            if result.get("revision") == restored["revision"] and result.get("status") == "passed":
                del run["baseline_results"][identity]
        if ctx is not None:
            ctx.state.update(retired_playtests=retired, baseline_results=dict(run.get("baseline_results", {})))
            ctx.state["file_revisions"] = {}
    elif evidence.get("revision") == restored["revision"]:
        if ctx is not None:
            ctx.state.setdefault("engine_checks", {}).update(
                json.loads(json.dumps(evidence.get("engine_checks") or {}))
            )
            playtests = ctx.state.setdefault("playtests", {})
            for item in evidence.get("playtests") or []:
                if isinstance(item, dict) and item.get("id"):
                    playtests[item["id"]] = json.loads(json.dumps(item))
            existing_ids = {r.get("id") for r in ctx.state.get("visual_reviews") or [] if isinstance(r, dict)}
            reviews = ctx.state.setdefault("visual_reviews", [])
            for review in evidence.get("visual_reviews") or []:
                if isinstance(review, dict) and review.get("id") not in existing_ids:
                    reviews.append(json.loads(json.dumps(review)))
            # Clear stale file_revisions so subsequent edits re-read the restored files safely.
            ctx.state["file_revisions"] = {}
        if task is not None:
            task.setdefault("engine_checks", {}).update(
                json.loads(json.dumps(evidence.get("engine_checks") or {}))
            )
            known_pt = {p.get("id") for p in task.get("playtests") or [] if isinstance(p, dict)}
            task.setdefault("playtests", []).extend(
                json.loads(json.dumps(item)) for item in (evidence.get("playtests") or [])
                if isinstance(item, dict) and item.get("id") not in known_pt
            )
            known_vr = {r.get("id") for r in task.get("visual_reviews") or [] if isinstance(r, dict)}
            task.setdefault("visual_reviews", []).extend(
                json.loads(json.dumps(r)) for r in (evidence.get("visual_reviews") or [])
                if isinstance(r, dict) and r.get("id") not in known_vr
            )
    team._emit(run, "log", {
        "level": "warning",
        "message": f"{reason}；已自动回退工程至最佳检查点 {best_id}（第 {state.get('best_round')} 轮）。",
    })
    team._save(run)
    return restored


def checkpoint_agent(team: "Team", run: dict, task: dict, ctx: ToolContext,
                     trigger: str, info: dict) -> dict | None:
    if not run.get("id"):
        return None
    round_no = int(info.get("step", 0) or 0)
    label = f"单智能体自测（{trigger}）"
    try:
        entry = record_agent_champion_checkpoint(
            run, team.services.storage, run["project_id"],
            label=label, round_no=round_no, state=ctx.state, delivery_passed=False,
        )
    except (OSError, ValueError, FileConflictError):
        return None
    team._save(run)
    if entry.get("promoted"):
        team._emit(run, "log", {
            "level": "info",
            "message": f"检查点 {entry['id']}（{label}）刷新单智能体最佳版本。",
        })
        return {"action": "promoted", "checkpoint_id": entry["id"], "revision": entry["revision"]}
    if entry.get("critical_regression"):
        reasons = "；".join(entry.get("reasons") or []) or "关键验证项退化"
        state = run.get("champion") or {}
        priors = state.setdefault("negative_priors", [])
        priors.append({
            "checkpoint_id": entry["id"],
            "trigger": trigger,
            "failed_revision": entry["revision"],
            "reasons": list(entry.get("reasons") or []),
            "at": now(),
        })
        del priors[:-12]
        restored = team._restore_agent_champion(
            run, ctx=ctx, task=task, reason=f"单智能体改版触发严重退化：{reasons}",
            failed_revision=entry["revision"],
        )
        if restored:
            return {
                "action": "restored",
                "checkpoint_id": state.get("best_id"),
                "best_revision": restored["revision"],
                "failed_revision": entry["revision"],
                "reasons": list(entry.get("reasons") or []),
                "trigger": trigger,
            }
    return {"action": "recorded", "checkpoint_id": entry["id"]}


def finalize_agent_champion(team: "Team", run: dict) -> None:
    if not run.get("id") or run.get("mode") != "agent" or run.get("purpose") == "verification":
        return
    active = team._active_tasks(run)
    task = active[-1] if active else None
    if not task:
        return
    status, _ = team._delivery_state(run)
    delivered = status == "completed" and (not run.get("maker_plan") or bool((task.get("qa") or {}).get("passed")))
    round_no = len(((run.get("champion") or {}).get("checkpoints") or []))
    try:
        entry = record_agent_champion_checkpoint(
            run, team.services.storage, run["project_id"],
            label="单智能体结束验收", round_no=round_no, task=task, delivery_passed=delivered,
        )
    except (OSError, ValueError, FileConflictError):
        return
    team._save(run)
    if delivered:
        return
    state = run.get("champion") or {}
    best_id = state.get("best_id")
    best_metrics = state.get("best_metrics")
    if not best_id or not best_metrics or entry["revision"] == state.get("best_revision"):
        return
    if entry["metrics"].get("pending_measurement") and not entry.get("critical_regression"):
        return
    rounds = task.get("diagnostics", {}).get("candidates", ())
    if rounds and rounds[-1]["revision"] == entry["revision"] and not entry.get("critical_regression"):
        levels = {item["level"] for item in rounds[-1].get("findings", ())}
        if "unverified" in levels and not levels.intersection({"P0", "P1"}):
            return
    iteration = (run.get("maker_plan") or {}).get("scope") == "iteration"
    if (entry.get("regressed") or rank_tuple(best_metrics, iteration=iteration)
            > rank_tuple(entry["metrics"], iteration=iteration)):
        team._restore_agent_champion(
            run, task=task, reason="单智能体结束时末版弱于已验证最佳检查点",
            failed_revision=entry["revision"],
        )
