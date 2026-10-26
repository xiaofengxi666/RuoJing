"""Project-local failure observations and bounded, unverified improvement drafts.

Grouping and draft generation are deterministic. Runtime text is retained as
evidence, never interpolated into executable methods or treated as instructions.
"""
from .capabilities import ROLE_IDS
from .runtime.harness import digest

MAX_RUNS = 100
MAX_PATTERNS = 30
MAX_EVIDENCE = 12
TEMPLATE_VERSION = 1
REASONS = {
    "repeated_tool_errors": "tool_failure",
    "missing_artifacts": "artifacts", "missing_blender_evidence": "artifacts",
    "missing_stop_tool": "reporting", "missing_qa_report": "reporting", "missing_experience_report": "reporting",
    "max_steps": "budget", "task_time_budget": "budget", "task_output_budget": "budget", "run_token_budget": "budget",
    "context_limit": "context", "capability_unavailable": "environment",
    "quota_exceeded": "environment", "model_unavailable": "environment",
}
TEMPLATES = {
    "tool_failure": ("重复工具失败复核", "同一工具连续报错时",
        "读取当前工具错误，区分参数、文件版本、依赖与未确认副作用。确认实际状态后再决定下一步。"
        "文件版本不一致时重新读取并合并；参数错误时先核对工具 Schema。"
        "没有新增证据时停止原样重复调用，说明阻碍与已完成工作，遵守原有权限和预算。"),
    "artifacts": ("交付物逐项核对", "完成实现或资产制作前",
        "先读取任务要求与 required_artifacts，逐项核对真实文件、资产引用及对应证据。"
        "缺失时在当前任务授权和预算内补齐；无法生成时明确缺项。"
        "使用对应校验工具核对当前版本，不把文件名、模型描述或旧截图当作产物已交付。"),
    "reporting": ("结构化验收报告核对", "准备结束测试或验收任务时",
        "检查当前角色要求的结构化报告工具与本次验收清单。逐项关联当前工程版本的实际检查证据，"
        "如实区分 passed、failed 与 unverified。提交所需报告后再结束任务；自然语言总结不能替代结构化报告。"),
    "budget": ("有界任务与进展交接", "预计任务接近步数或 Token 上限时",
        "先把交付要求拆成最小可验收步骤，优先完成关键路径。复用已经确认的输出，避免重复全文阅读。"
        "额度不足时保存当前成果、未完成事项和下一步所需信息；不得重建任务或隐瞒失败来重置预算。"),
    "context": ("长任务上下文整理", "任务历史较长或遇到上下文上限时",
        "先定位相关文件片段与当前验收标准，按需读取技能和完整工具输出。"
        "保留接口约定、文件版本、已验证结论与未解决问题，避免重复注入整个日志。"
        "历史摘要只作参考；修改前重新读取当前文件，继续遵守原有任务预算。"),
    "acceptance": ("验收问题与复验闭环", "收到 QA 或体验官的问题后",
        "按问题的责任模块、严重性和当前工程版本整理修复清单，核对实际操作与截图证据。"
        "每次修改后复验原失败项及受影响的已通过行为，保留桌面和触屏要求。"
        "无法确认的项保持未验证；不得修改观测接口、删减验收或伪造状态来制造通过结果。"),
}
LABELS = {**{key: value[0] for key, value in TEMPLATES.items()},
          "environment": "能力或服务配置问题", "execution": "其他执行问题"}


def analyze(storage, pid):
    project = storage.get_project(pid)
    terminal = [run for run in storage.list_runs(pid, include_events=False)
                if run.get("project_id") == pid and run.get("status") in {"completed", "failed", "incomplete"}]
    # Filesystem enumeration may differ for runs with the same creation time.
    terminal.sort(key=lambda run: (run.get("created_at", ""), run["id"]), reverse=True)
    runs = terminal[:MAX_RUNS]
    groups, seen = {}, set()

    def observe(run, task, category, source, detail, role=None):
        if not isinstance(detail, str) or not detail.strip():
            return
        role = role if role in ROLE_IDS else task.get("role", "")
        role = role if role in ROLE_IDS else ""
        fact = dict(run_id=run["id"], task_id=task.get("id"), source=source,
                    run_status=run["status"], task_status=task.get("status"),
                    detail=detail.strip()[:1200], termination_reason=task.get("termination_reason") or "",
                    harness_sha=run.get("harness_sha"),
                    at=run.get("finished_at") or run.get("created_at", ""))
        identity = digest([run["id"], task.get("id"), category, role, source, detail.strip()])
        if identity in seen:
            return
        seen.add(identity)
        groups.setdefault((role, category), []).append((identity, fact))

    for run in runs:
        tasks = run.get("tasks") or []
        has_task_failure = False
        for task in tasks:
            reason = task.get("termination_reason") or ""
            if task.get("status") in {"failed", "incomplete", "superseded"} and (task.get("error") or reason):
                has_task_failure = True
                observe(run, task, REASONS.get(reason, "execution"), "task_error", task.get("error") or reason)
            for source in ("qa", "experience", "peer_review_report"):
                for issue in (task.get(source) or {}).get("issues", []):
                    if issue.get("severity") in {"blocker", "major"}:
                        observe(run, task, "acceptance", source, issue.get("detail"), issue.get("owner"))
        if run.get("status") in {"failed", "incomplete"} and not has_task_failure and run.get("error"):
            observe(run, {}, "execution", "run_error", run["error"])

    patterns = []
    for (role, category), entries in groups.items():
        facts = [fact for _, fact in entries]
        pattern = dict(id="fp_" + digest([pid, project["engine"], role, category])[:24],
            project_id=pid, engine=project["engine"], role=role, category=category, title=LABELS[category],
            template_version=TEMPLATE_VERSION, occurrences=len(facts), run_count=len({f["run_id"] for f in facts}),
            latest_at=max(f["at"] for f in facts), evidence=facts[:MAX_EVIDENCE],
            evidence_omitted=max(0, len(facts) - MAX_EVIDENCE), kind="failure_pattern", status="hypothesis")
        # Include all scanned observations, even those omitted from the display.
        pattern["digest"] = digest([pattern, sorted(identity for identity, _ in entries)])
        template = TEMPLATES.get(category)
        pattern["draft"] = (dict(name=template[0], description=f"{template[1]}，核对本项目历史同类问题。",
            instructions="这是依据历史失败提出的待验证方法，不表示原因已经确认或方法已经有效。\n" + template[2],
            roles=[role] if role else [], engines=[project["engine"]], enabled=True, activation="on_demand") if template else None)
        patterns.append(pattern)
    patterns.sort(key=lambda item: (item["run_count"], item["occurrences"], item["latest_at"], item["id"]), reverse=True)
    return dict(project_id=pid, scanned_runs=len(runs), omitted_runs=max(0, len(terminal) - MAX_RUNS),
                patterns=patterns[:MAX_PATTERNS], omitted_patterns=max(0, len(patterns) - MAX_PATTERNS))
