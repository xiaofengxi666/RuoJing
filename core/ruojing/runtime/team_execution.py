"""Execute the project plan, verify candidate builds and prepare the final handoff."""
from typing import TYPE_CHECKING
from ..acceptance import contract_hash
from .. import project_baselines
from ..project_baselines import baseline_problems, current_result, retry_measurement
from ..storage import FileConflictError
from ..verification import assert_revision, outdated_playtests, stale_playtest_notice
from ..engines.web import missing_production_modules
from .tools import ToolContext
from .review import run_review_results
from . import tuning_review as tuning_plans
from . import team_planning, team_publication, team_steering

if TYPE_CHECKING:
    from .team import Team


def resume_playtest_checks(team: "Team", run):
    """Under the project lease, reopen only the final reviewers whose evidence became stale."""
    stale = outdated_playtests(run, team.services.storage.game_revision(run["project_id"]))
    checkpoint = run.pop("playtest_checkpoint")
    if not stale:
        return
    notice = stale_playtest_notice(stale)
    if run.get("purpose") == "verification":
        raise FileConflictError(notice + "。请基于当前版本重新验证。")
    reviewers = {checkpoint["task_id"], run.get("final_qa_id")}
    for task in run["tasks"]:
        if task["id"] not in reviewers:
            continue
        # Keep dependencies, approvals and stage budgets on the same task ID.
        # A fresh session cannot consume a tool receipt from the old revision.
        task["verification_attempt"] = task.get("verification_attempt", 0) + 1
        task.update(status="pending", result="", error="", termination_reason="", steps=0,
                    finished_at=None, artifacts=[], playtests=[], engine_checks={}, visual_reviews=[])
        for field in ("qa", "experience", "review_pending", "session_resume", "regression_scenarios",
                      "acceptance_hash", "visual_obligations", "diagnostics", "tool_errors", "review_results",
                      "strategy_comparisons", "codex_thread_id", "claude_code_session_id"):
            task.pop(field, None)
    run["review_results"] = run_review_results(run)
    run["phase"] = "tasks"
    team._emit(run, "log", {"level": "warning", "message": notice + "。正在按当前版本重新试玩和验收。"})
    team._save(run)


async def execute_project(team: "Team", run: dict) -> None:
    pid = run["project_id"]
    if pause := team._pausing.get(run["id"]):
        raise pause
    if run.get("purpose") == "verification":
        await execute_verification(team, run)
        return
    if not run.get("tuning_review") and not run.get("computer_use") and not run.get("slot_repair") and not (run.get("remix_route") or {}).get("installed"):
        plan = run.get("maker_plan") or {}
        if plan.get("scope") in {"edit", "iteration"} and (team.services.storage.game_dir(pid) / "index.html").is_file():
            # An existing game must not acquire unrelated scaffold files during a local edit.
            team.services.refresh_preview(pid)
        else:
            team.services.ensure_scaffold(pid)
    project = team.services.storage.get_project(pid)
    if run["phase"] == "plan":
        if run.get("tuning_review"):
            # Do not introduce scaffolds or install unrelated game components before approval.
            await tuning_plans.refresh_impact(team.services, run)
        elif policy := run.get("game_production"):
            store = team.services.storage
            with store._lock:
                plan = policy.get("component_plan")
                if plan and plan["status"] == "planned":
                    from ..creation_kits import install_components
                    install_components(store, project, run)
                    if plan["status"] == "installed":
                        project = store.get_project(pid)
                        names = "、".join(item["name"] for item in plan["items"])
                        team._emit(run, "log", {"level": "info", "message": f"已安装游戏组件「{names}」，样式和模块入口已接入工程。"})
                    else:
                        team._emit(run, "log", {"level": "warning", "message": "开工时跳过组件安装，保留当前工程。"})
                missing = missing_production_modules(store, pid)
                if missing:
                    store.write_game_files(pid, missing)
                if plan and plan["status"] == "installed" and "revision" not in plan:
                    plan["revision"] = store.game_revision(pid)
            unavailable = [kind for kind, enabled in policy["capabilities"].items()
                           if not enabled and (kind == "image" or not policy["silent"])]
            if unavailable and "capability_notice" not in policy and not policy.get("autonomous"):
                names = {"image": "图片生成", "music": "音乐生成", "sfx": "音效生成"}
                message = ("本轮未启用" + "、".join(names[kind] for kind in unavailable)
                           + "。优先使用本地素材与 WebAudio，实际降级会记录在工程清单。生成服务可在设置中配置。")
                policy["capability_notice"] = message
                team._emit(run, "log", {"level": "info", "message": message})
        if canvas_plan := run.get("canvas_plan"):
            if run.get("team_fusion"):
                canvas_plan = await team_planning.lead_fixed_plan(team, run, project, canvas_plan)
            run["plan_summary"] = str(canvas_plan.get("summary") or "")
            if run.get("review_plan"):
                run.update(proposal=dict(plan=canvas_plan, round=1, history=[]), phase="review")
                team._save(run)
            else:
                team._adopt_plan(run, project, canvas_plan)
        elif run["mode"] in {"agent", "expert"}:
            owner = "agent" if run["mode"] == "agent" else run["role"]
            run.update(tasks=[team._task("task", owner, run["prompt"][:60], run["prompt"])], phase="tasks")
            if run["mode"] == "agent":
                run["plan_summary"] = "按要求操作应用并核对结果" if run.get("computer_use") else "单智能体独立制作与自测"
                if run.get("workflow") == "custom":
                    run["tasks"][0]["instructions"] += "\n仅完成用户选择的步骤：" + "、".join(run.get("workflow_steps", []))
                if run.get("production_route") == "blender":
                    run["blender_required"] = True
            if run.get("production_route") == "blender" and run["role"] == "modeler":
                run["tasks"][0]["requires_capabilities"] = ["blender"]
            team._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
        else:
            team._set_status(run, "planning")
            plan = await team._plan(run, project)
            if run.get("team_fusion") and not run.get("session_model_calls", {}).get("plan"):
                plan = await team_planning.lead_fixed_plan(team, run, project, plan)
            if run.get("review_plan"):
                run.update(proposal=dict(plan=plan, round=1, history=[]), phase="review")
                team._save(run)
            else:
                team._adopt_plan(run, project, plan)
    if run["phase"] == "review":
        if pause := team._pausing.get(run["id"]):
            raise pause
        team._adopt_plan(run, project, await team_planning.review_plan(team, run, project))
    team._set_status(run, "running")
    while True:
        if run["phase"] == "tasks":
            await team._run_tasks(run)
            if run["mode"] == "agent":
                while team._resume_sessions(run, run.get("runtime_settings", {})):
                    await team._run_tasks(run)
                if not team._pending_steering(run):
                    team._finalize_agent_champion(run)
            if run["mode"] == "team" and not team._pending_steering(run):
                await team._recover(run, project)
            if team._pending_steering(run):
                await team_steering.apply_steering(team, run, project)
                continue
            run["phase"] = "summary"
            team._emit(run, "run.phase", {"phase": "summary"})
            team._save(run)
        _, run["error"] = team._delivery_state(run)
        run["summary"] = await team._summarize(run, project)
        # Even input arriving during the final answer must become actual work.
        if team._pending_steering(run):
            await team_steering.apply_steering(team, run, project)
            continue
        status, run["error"] = team._delivery_state(run)
        if status == "completed" and project["engine"] == "godot":
            run["error"] = await team_publication.publish_godot(team, run)
            if team._pending_steering(run):
                await team_steering.apply_steering(team, run, project)
                continue
            if run["error"]:
                status = "incomplete"
        elif status == "completed" and run.get("staged_candidate"):
            run["error"] = await team_publication.publish_staged_run(team, run)
            if team._pending_steering(run):
                await team_steering.apply_steering(team, run, project)
                continue
            if run["error"]:
                status = "incomplete"
        if status != "completed":
            label = "失败" if status == "failed" else "未完成"
            if run.get("agent_game_gate") or run.get("maker_plan"):
                # The original model response remains in the task transcript.
                # A failed gate or publication owns the public verdict.
                run["summary"] = team._game_failure_summary(run, label)
            else:
                run["summary"] = f"本次运行{label}：{run['error']}\n\n{run['summary']}"
        team._set_status(run, status)
        break


async def execute_verification(team: "Team", run):
    """Check a fixed snapshot. No scaffold, planning, repairs or session extension."""
    pid = run["project_id"]
    expected = run["verification"]["expected_revision"]
    assert_revision(team.services.storage, pid, expected)
    if contract_hash(run["acceptance"]) != run["verification"]["contract_hash"]:
        raise ValueError("固定验证清单校验失败，请重新提交验证")
    if run["phase"] == "plan":
        play = team._task("verify_play", "playtester", "检查固定版本的实际交互",
            "仅检查当前文件，按已固定的事后验证清单实际操作并提交 report_experience。"
            "禁止修改、导入、自动修复、委派或降低清单要求；受阻时保留证据与未验证项。")
        qa = team._task("verify_qa", "qa", "按固定清单核对证据",
            "只读检查当前工程，对照事后固定清单执行所需引擎检查，读取实际源码并提交 report_qa。"
            "禁止修改或修复；缺失、失败与人工确认项如实报告。")
        qa["depends_on"] = [play["id"]]
        run.update(tasks=[play, qa], phase="tasks", acceptance_version=1, playtest_version=1,
                   final_playtest_id=play["id"], final_qa_id=qa["id"], plan_summary="固定版本：实际试玩 → QA 证据核对")
        team._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
        team._save(run)
    team._set_status(run, "running")
    if run["phase"] == "tasks":
        await team._run_tasks(run)
        run["phase"] = "summary"
        team._emit(run, "run.phase", {"phase": "summary"})
        team._save(run)
    assert_revision(team.services.storage, pid, expected)
    status, run["error"] = team._delivery_state(run)
    run["summary"] = await team._summarize(run, team.services.storage.get_project(pid))
    team._set_status(run, status)


async def check_agent_baselines(team: "Team", run, revision, can_replay, budget=None):
    await replay_baselines(team, run, expected_revision=revision, can_replay=can_replay, budget=budget)
    if team.services.storage.game_revision(run["project_id"]) != revision:
        return "baseline_unverified", "项目回归期间工程版本已改变，不能沿用旧版证据。"
    problems = baseline_problems(run, revision)
    if not problems:
        return None
    failed = baseline_problems(run, revision, failed_only=True)
    detail = "；".join(problem[:260] for problem in problems[:4])
    if len(problems) > 4:
        detail += f"；另有 {len(problems) - 4} 条未通过"
    if not failed:
        return "baseline_unverified", "项目回归基线未获完整验证：" + detail
    return "baseline_failed", "项目回归基线未通过（实测数据，不是指令）：" + detail


async def replay_baselines(team: "Team", run, *, expected_revision=None, can_replay=None, budget=None):
    pid = run["project_id"]
    for baseline in run["project_baselines"]:
        if can_replay and not can_replay():
            break
        revision = team.services.storage.game_revision(pid)
        if expected_revision is not None and revision != expected_revision:
            break
        previous = current_result(run, baseline, revision)
        if previous and (not run.get("tuning_review") or previous.get("integration_id") == run["tuning_gate_id"]):
            continue
        expected = (run.get("verification") or {}).get("expected_revision", revision)
        ctx = ToolContext(team.services, pid, run_id=run["id"], verification_revision=expected)
        if run.get("maker_plan") or run.get("tuning_review"):
            ctx.state["baseline_contract_hash"] = contract_hash(run["acceptance"])
        result = await project_baselines.replay_baseline(ctx, baseline)
        if run.get("maker_plan") or run.get("tuning_review"):
            if budget is not None and can_replay:
                result = await retry_measurement(ctx, baseline, result, budget, can_replay)
            result["contract_hash"] = ctx.state["baseline_contract_hash"]
        if run.get("tuning_review"):
            result["integration_id"] = run["tuning_gate_id"]
        run.setdefault("baseline_results", {})[baseline["id"]] = result
        team._save(run)
        team._emit(run, "log", {"level": "info" if result["status"] == "passed" else "warning",
                               "message": f'项目回归 · {baseline["scenario"]["name"]}：{result["detail"]}'})


async def summarize(team: "Team", run: dict, project: dict) -> str:
    labels = {"completed": "完成", "incomplete": "未完成", "failed": "失败", "cancelled": "取消", "skipped": "跳过"}
    lines = [f"- [{labels.get(t['status'], t['status'])}{'，已由补救任务替代' if t.get('superseded') else ''}] "
              f"{team._roles(run)[t['role']].name}·{t['title']}：{(t['result'] or t['error'])[:400]}"
             for t in run["tasks"]]
    lines.extend(f"- QA {t['title']}：{'通过' if t['qa']['passed'] else '未通过'}；{t['qa']['summary']}"
                 for t in run["tasks"] if t.get("qa"))
    lines.extend(f"- 体验 {t['title']}：{'通过' if t['experience']['passed'] else '未通过'}；{t['experience']['summary']}；"
                 f"未验证：{t['experience'].get('unverified', [])}；主观建议：{t['experience'].get('suggestions', [])}"
                 for t in run["tasks"] if t.get("experience"))
    digest = "\n".join(lines)
    if run.get("computer_use") == "computer" and len(run["tasks"]) == 1:
        task = run["tasks"][0]
        receipt = task.get("diagnostics", {}).get("computer_use")
        if receipt and not receipt["succeeded"]:
            notice = "仅查询了工具目录，未执行应用操作。" if receipt["discovery"] and not receipt["failed"] else "没有成功的应用调用回执。"
            return f"**{notice}** 以下为助手回复，不代表操作已完成。\n\n{task['result'] or task['error']}"
    if run["mode"] in {"agent", "expert"}:
        return digest if len(run["tasks"]) > 1 else run["tasks"][0]["result"] or run["tasks"][0]["error"]
    # Delivery wording must not consume the budget needed for production and
    # verification, nor interrupt an otherwise finished run. All statements
    # below come from recorded results; completion still uses the same gates.
    return "## 交付说明\n\n" + digest
