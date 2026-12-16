"""Delivery checks for an execution snapshot. Re-read project files on each evaluation."""
from ..acceptance import acceptance_error, contract_hash, evaluate_criteria, missing_engine_checks
from ..acceptance_checks import FILE_METHODS
from ..game_production import production_results
from ..project_baselines import baseline_problems
from ..storage import safe_join
from .agent_delivery import verify_agent_delivery
from .creation_policy import role_enabled
from .peer_review import open_findings
from .plan_tasks import active_tasks
from .tools import ToolContext, ToolFailure


def missing_artifacts(storage, run: dict, task: dict) -> list[str]:
    root = storage.game_dir(run["project_id"])
    return [path for path in task.get("required_artifacts", []) if not safe_join(root, path).is_file()]


def game_failure_summary(storage, run: dict, label: str) -> str:
    revision = storage.game_revision(run["project_id"])
    active = active_tasks(run)
    task = active[-1] if active else {}
    summary = [f"本次运行{label}：{run['error']}"]
    evidence = task.get("experience") or {}
    if evidence.get("revision") == revision and evidence.get("passed") and evidence.get("evidence_ids"):
        summary.append("当前版本的玩法检查已通过。")
    rows = [item for item in run.get("quality_results", []) if item.get("revision") == revision]
    if rows:
        summary.append(f"当前版本的成品检查通过 {sum(r['status'] == 'passed' for r in rows)}/{len(rows)} 项。")
    if (run.get("champion") or {}).get("best_revision") == revision:
        summary.append("已保留当前版本的检查点，可继续检查。")
    return "\n\n".join(summary)


def delivery_state(services, run: dict) -> tuple[str, str]:
    """Task failures take precedence over missing evidence. Refresh failed game rows for the UI."""
    storage = services.storage
    active = active_tasks(run)
    unfinished = [t for t in active if t["status"] != "completed"]
    increment = (run.get("maker_plan") and not run.get("agent_game_gate") and active
                 and any(t.get("changes") or t.get("playtests") or t.get("diagnostics", {}).get("candidates")
                         or t.get("termination_reason") == "verified_delivery" for t in active))
    if increment:
        from .candidate_review import verify_increment
        checked = verify_increment(storage, run, active[-1])
    if unfinished:
        reason = active[-1].get("termination_reason") or ""
        if run.get("agent_game_gate") and (reason in {"route_delivery", "candidate_limit"} or reason.startswith("goal_")):
            # Keep the failed route and production rows available in the delivery view.
            verify_agent_delivery(storage, run, active)
        status = "failed" if any(t["status"] == "failed" for t in unfinished) else "incomplete"
        return status, "任务未全部成功：" + "；".join(f"{t['title']}（{t['error'] or t['status']}）" for t in unfinished)
    for task in active:
        missing = missing_artifacts(storage, run, task)
        if missing:
            return "incomplete", "缺少必要产出：" + ", ".join(missing)
    if run.get("project_baselines"):
        problems = baseline_problems(run, storage.game_revision(run["project_id"]))
        if problems:
            return "incomplete", "项目回归基线未通过：" + "；".join(problems) + run.get("tuning_conflict", "")
    if run.get("tuning_review"):
        from .tuning_integration import validated
        try:
            validated(services, run)
        except (OSError, ValueError) as error:
            return "incomplete", str(error)
    if findings := open_findings(run, storage):
        return "incomplete", "交叉复核尚有未闭环问题：" + "；".join(item["detail"] for item in findings)
    if run.get("production_route") == "blender" and run.get("blender_required"):
        if not any(t["status"] == "completed" and t.get("blender_artifacts") for t in run["tasks"]):
            return "incomplete", "所选 Blender 路线缺少成功的实际建模或导出记录"
    if run.get("agent_game_gate"):
        return verify_agent_delivery(storage, run, active)
    if increment:
        return checked
    experiences = [t for t in active if t["role"] == "playtester"]
    if run.get("playtest_version"):
        experiences = [t for t in experiences if t["id"] == run.get("final_playtest_id")]
        if not experiences:
            return "incomplete", "缺少最终游戏体验验收"
    elif run["mode"] == "team":
        experiences = []
    for task in experiences:
        if error := _experience_error(services, run, task.get("experience")):
            return "incomplete", error
    qa_tasks = [t for t in active if t["role"] == "qa"]
    if run["mode"] == "team" and role_enabled(run, "qa"):
        qa_tasks = [t for t in qa_tasks if t["id"] == run.get("final_qa_id")]
        if not qa_tasks:
            return "incomplete", "缺少最终 QA 验收"
    if not qa_tasks and run.get("acceptance"):
        if (error := _required_criteria_error(services, run, experiences)) is not None:
            return "incomplete", error
    for task in qa_tasks:
        if error := _qa_error(storage, run, task.get("qa")):
            return "incomplete", error
    if run.get("game_production") and (run.get("acceptance") or {}).get("scope") == "game":
        if (error := _production_error(storage, run, active, qa_tasks)) is not None:
            return "incomplete", error
    return "completed", ""


def _experience_error(services, run, verdict):
    if not verdict or not verdict.get("passed"):
        return "游戏体验未通过：" + (verdict.get("summary", "") if verdict else "未提交体验报告")
    if verdict.get("revision") != services.storage.game_revision(run["project_id"]):
        return "游戏体验证据不对应当前工程版本，请重新试玩"
    if run.get("acceptance") and verdict.get("contract_hash") != contract_hash(run["acceptance"]):
        return "游戏体验证据不对应当前验收清单"
    from ..tools.playtest import get_evidence
    try:
        context = ToolContext(services, run["project_id"], role="playtester")
        context.state["playtests"] = {entry["id"]: entry for entry in verdict.get("evidence", [])}
        for identity in context.state["playtests"]:
            get_evidence(context, identity)
    except (ValueError, OSError, ToolFailure) as error:
        return "视觉交付证据失效：" + str(error)
    return None


def _required_criteria_error(services, run, experiences):
    """Without a QA role, still evaluate mandatory file checks and explicit expectations."""
    contract = run["acceptance"]
    required = {item["id"] for item in contract["criteria"] if item["required"]
                and (item["method"] in FILE_METHODS or item.get("expect"))}
    if not required:
        return None
    context = ToolContext(services, run["project_id"], role="qa", run_id=run["id"])
    context.state.update(acceptance=contract, acceptance_playtests=[entry for task in experiences
                         for entry in task["experience"].get("evidence", [])])
    try:
        rows = evaluate_criteria(context, [])
    except ToolFailure as error:
        return str(error)
    if missing := [row["detail"] for row in rows if row["id"] in required and row["status"] != "passed"]:
        return "必需验收项未通过：" + "；".join(missing)
    return None


def _qa_error(storage, run, verdict):
    if not verdict or not verdict.get("passed"):
        return "QA 验收未通过：" + (verdict.get("summary", "") if verdict else "未提交测试报告")
    revision = storage.game_revision(run["project_id"])
    checks = verdict.get("checks", {})
    if missing_engine_checks(storage, run["project_id"], run.get("acceptance"), checks, revision):
        return "QA 缺少当前工程版本的校验或运行通过记录，请重新验收"
    return acceptance_error(run.get("acceptance"), verdict, revision)


def _production_error(store, run, active, qa_tasks):
    """Revalidate current evidence and replace the derived production rows on every pass."""
    from ..tools.playtest import verify_playtest_files
    revision = store.game_revision(run["project_id"])
    checksum = contract_hash(run["acceptance"])
    evidence = {e["id"]: e for task in active for e in task.get("playtests", []) if e.get("revision") == revision
                and e.get("run_id") == run["id"] and e.get("contract_hash") == checksum}
    try:
        reports = [verify_playtest_files(store, run["project_id"], entry) for entry in evidence.values()]
    except (KeyError, OSError, TypeError, ValueError) as error:
        return "成品验收证据失效：" + str(error)
    quality = production_results(store.game_dir(run["project_id"]), run["game_production"], reports, revision)
    run["quality_results"] = quality
    if qa_tasks:
        verdict = qa_tasks[-1]["qa"]
        verdict["acceptance_results"] = [r for r in verdict.get("acceptance_results", [])
                                         if not r["id"].startswith("production_")] + quality
    if missing := [row["detail"] for row in quality if row["status"] != "passed"]:
        return "；".join(missing)
    return None
