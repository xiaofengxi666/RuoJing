"""Turn verified findings into maker tasks, specification handoffs and regression checks."""
from dataclasses import dataclass

from ..capabilities import SPECIALIST_SPECS, engineer_for
from ..project_baselines import baseline_problems
from .creation_policy import assignable_experts, role_enabled
from .evolution import format_fix_instructions, prioritize_owner_issues
from .failures import issue_identity, refresh as refresh_failures
from .peer_review import open_findings
from .plan_tasks import ensure_selected_checks, fit_role, new_task, selected_maker, unique_id

SPEC_FILES = {"designer": "GDD.md", "architect": "ARCHITECTURE.md", **SPECIALIST_SPECS}


@dataclass(frozen=True)
class RepairRequest:
    issues: list[dict]
    restored: dict | None
    escalation_reason: str


def repair_request(run: dict, storage, engine: str, round_no: int) -> RepairRequest | None:
    """Consume a restored checkpoint's verdict once. A failed experience outranks the QA report."""
    restored_ctx = (run.get("champion") or {}).pop("pending_restored_verdict", None)
    qa_id = (restored_ctx or {}).get("qa_id") or run.get("final_qa_id")
    playtest_id = (restored_ctx or {}).get("playtest_id") or run.get("final_playtest_id")
    final_qa = next((t for t in run["tasks"] if t["id"] == qa_id), None)
    final_playtest = next((t for t in run["tasks"] if t["id"] == playtest_id), None)
    verdict = final_qa.get("qa") if final_qa else (final_playtest or {}).get("experience")
    experience = (final_playtest or {}).get("experience")
    if experience and not experience.get("passed"):
        verdict = experience
    issues = list(open_findings(run, storage))
    if run.get("project_baselines"):
        revision = storage.game_revision(run["project_id"])
        issues.extend(dict(severity="major", owner=engineer_for(engine), detail="项目回归：" + problem)
                      for problem in baseline_problems(run, revision, failed_only=True))
    if verdict and not verdict.get("passed"):
        issues.extend(verdict["issues"])
    repairable = [issue for issue in issues if issue["owner"] != "human"]
    if not repairable:
        return None
    severe = [issue for issue in repairable if issue["severity"] in {"blocker", "major"}]
    reason = ""
    if severe:
        reason = "验收发现严重问题，进入专家团修复并重新验证"
    elif round_no > 1:
        reason = "上一轮修复后验收仍未通过，进入专家团修复并重新验证"
    return RepairRequest(severe or repairable, restored_ctx, reason)


def _group_by_owner(run, engine, roles, issues):
    profile = run.get("context", {}).get("team")
    members = {member["role"] for member in profile["members"]} if profile else None
    route = run.get("production_route", "auto")
    available = {role.id for role in assignable_experts(roles, engine, route,
                 expert_roles=run.get("expert_roles"), profile=profile)}
    by_owner: dict[str, list[dict]] = {}
    for issue in issues:
        owner = issue["owner"]
        if owner not in roles or owner in {"qa", "producer", "playtester"}:
            owner = engineer_for(engine)
        if issue["owner"] in SPECIALIST_SPECS and issue["owner"] not in available and "designer" in available:
            owner = "designer"
        if route == "html" and owner == "modeler":
            owner = "web_engineer"
        owner = fit_role(owner, engine, roles)
        if not role_enabled(run, owner):
            owner = fit_role(selected_maker(run, engine, roles), engine, roles)
        if members is not None and owner not in members:
            owner = engineer_for(engine)
        by_owner.setdefault(owner, []).append(issue)
    return by_owner


def _owner_tasks(run, plans, round_no, restored_ctx):
    fixes = []
    restore_notice = (
        f"注意：上一轮修复导致退化（{restored_ctx['reason']}），系统已自动回退工程至最佳检查点 "
        f"{restored_ctx['checkpoint_id']}。请基于当前回退后的工程更换思路修复，不要重复上轮破坏性改法。\n\n"
        if restored_ctx else ""
    )
    for owner, plan in plans.items():
        selected = plan["selected"]
        fix = new_task(
            unique_id(run["tasks"] + fixes, f"fix{round_no}_{owner}"),
            owner,
            f"第 {round_no} 轮修复（{len(selected)} 个问题）",
            restore_notice + format_fix_instructions(plan),
        )
        fix["failure_ids"] = sorted({issue_identity(issue) for issue in selected})
        if vis_ids := sorted({issue["visual_issue_id"] for issue in selected if issue.get("visual_issue_id")}):
            fix["visual_issue_ids"] = vis_ids
        if plan["deferred"]:
            fix["deferred_issues"] = [issue["detail"] for issue in plan["deferred"]]
        fixes.append(fix)
    return fixes


def _link_specifications(run, fixes, plans, engine, round_no):
    """Specialists follow the GDD. Makers implement all revised specifications before regression."""
    spec = [fix["id"] for fix in fixes if fix["role"] in SPEC_FILES]
    engineer = engineer_for(engine)
    if spec and role_enabled(run, engineer):
        paths = "、".join(SPEC_FILES[owner] for owner in plans if owner in SPEC_FILES)
        spec_issues = [issue for owner, plan in plans.items() if owner in SPEC_FILES for issue in plan["selected"]]
        handoff = f"按上游交接读取修订后的规格（通常为 {paths}，已有工程以实际路径为准），在工程中落实并自测：\n" + "\n".join(
            f"- [{issue['severity']}] {issue['detail']}" for issue in spec_issues)
        implementation = next((fix for fix in fixes if fix["role"] == engineer), None)
        if implementation:
            implementation["instructions"] += "\n" + handoff
        else:
            fixes.append(new_task(unique_id(run["tasks"] + fixes, f"fix{round_no}_{engineer}"), engineer,
                                  f"第 {round_no} 轮修复（落实修订后的规格）", handoff))
    for fix in fixes:
        fix["budget_phase"] = "repair"  # Charged to the repair share; build overruns cannot starve it.
        if run.get("production_route") == "blender" and fix["role"] == "modeler":
            fix["requires_capabilities"] = ["blender"]
        if fix["role"] not in SPEC_FILES:
            fix["depends_on"] = list(spec)
        elif fix["role"] in SPECIALIST_SPECS:
            fix["depends_on"] = [task["id"] for task in fixes if task["role"] == "designer"]


def _add_regression_checks(run, tasks, issues, round_no):
    reviewer = next((role for role in ("qa", "playtester") if role_enabled(run, role)), None)
    if reviewer:
        tasks.append(new_task(
            unique_id(run["tasks"] + tasks, f"qa{round_no}"), reviewer, f"第 {round_no} 轮回归测试",
            "回归测试：确认上一轮问题已修复，并检查是否引入新问题。上一轮问题：\n"
            + "\n".join(f"- {i['detail']}" for i in issues), [task["id"] for task in tasks],
        ))
    ensure_selected_checks(run, tasks, run["tasks"])


def plan_repairs(run: dict, engine: str, roles: dict, request: RepairRequest, round_no: int,
                 max_fixes: int) -> tuple[list[dict], list[dict]]:
    """Return the complete follow-up and the subset directly responsible for findings."""
    evidence = refresh_failures(run)
    by_owner = _group_by_owner(run, engine, roles, request.issues)
    plans = {
        owner: prioritize_owner_issues(found, evidence, round_no=round_no, max_fixes=max_fixes)
        for owner, found in by_owner.items()
    }
    owners = _owner_tasks(run, plans, round_no, request.restored)
    followup = list(owners)
    _link_specifications(run, followup, plans, engine, round_no)
    _add_regression_checks(run, followup, request.issues, round_no)
    failure_ids = sorted({issue_identity(issue) for issue in request.issues})
    for task in followup:
        task.setdefault("failure_ids", list(failure_ids))
        task["recovery_round"] = f"fix:{round_no}"
    return followup, owners
