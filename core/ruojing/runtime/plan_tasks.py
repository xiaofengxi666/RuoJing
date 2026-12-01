"""Task records, and the checks the runtime adds to a plan itself: a polish pass, a real playtest and a
final QA that follows every other task. Pure functions over the task list; nothing here saves or emits."""
from .scheduler import check_graph


def task_session_id(task):
    session_id = "task:" + task["id"]
    if attempt := task.get("verification_attempt"):
        session_id += f":verify:{attempt}"
    if history := task.get("review_history"):
        session_id += f":revision:{len(history)}"
    return session_id


def new_task(task_id, role, title, instructions, depends_on=(), required_artifacts=()) -> dict:
    return dict(id=task_id, role=role, title=title, instructions=instructions, depends_on=list(depends_on),
                required_artifacts=list(required_artifacts), termination_reason="", status="pending", result="",
                error="", artifacts=[], started_at=None, finished_at=None)


def unique_id(tasks: list[dict], base: str) -> str:
    known = {t["id"] for t in tasks}
    candidate, suffix = base, 1
    while candidate in known:
        candidate = f"{base}_{suffix}"
        suffix += 1
    return candidate


def ensure_web_polish(run: dict, tasks: list[dict], engineer: str) -> None:
    """Serialize a dedicated polish pass before final QA, including custom team plans."""
    if run.get("routing", {}).get("strategy") == "focused":
        return  # The single maker owns the requested polish; verification remains mandatory.
    production = run.get("production", {})
    if not production.get("polish") or not any(t["role"] == engineer for t in tasks):
        return
    scope = (run.get("acceptance") or {}).get("scope")
    full_game = scope == "game" and not (run.get("validation_brief") or run.get("iteration_feedback"))
    if scope in {"asset", "presentation"} or (engineer == "dsl_engineer" and not full_game):
        return
    final = next(t for t in tasks if t["id"] == run["final_qa_id"])
    play_and_revise = (
        "改动前用 play_game 走完一条可玩路线，给开场、玩家的关键动作反馈和结算截图加标签，记录影响阅读或操作的问题。"
        "视觉模型可用时用 review_playtest 对照制作基准。修复后用同一设备、操作路径和截图标签复测。"
        "如无须修复，交接实际检查结果。视觉评审不可用时保留截图与功能证据，记录尚未复看的部分。"
        if full_game else ""
    )
    polish = new_task(unique_id(tasks, "web_polish"), engineer, "高质量体验打磨",
                      "按本次固定验收清单的范围在已有游戏上进行独立打磨，先读 GDD 和实现。"
                      "增量任务聚焦所修改的体验及相关回归，不扩大为整款游戏改造。按范围检查玩法与数值节奏、统一视觉层级、操作/命中/结算反馈、音效开关、"
                      "手机触控与安全区、暂停恢复、重复重开及性能。修复缺项，避免只改标题或文字。"
                      + production.get("polish_focus", "") + play_and_revise +
                      "完成后实际调用 engine_validate、engine_run 并读取错误，向 QA 交接已检查与未实测事项。",
                      final["depends_on"])
    tasks.insert(tasks.index(final), polish)
    final["depends_on"] = [polish["id"]]
    check_graph(tasks)


def ensure_playtest(run: dict, tasks: list[dict], taken: list[dict] = ()) -> None:
    if not run.get("playtest_version"):
        return
    final = next(task for task in tasks if task["id"] == run["final_qa_id"])
    by_id = {task["id"]: task for task in tasks}
    if len(final["depends_on"]) == 1:
        existing = by_id.get(final["depends_on"][0])
        if existing and existing["role"] == "playtester":
            ancestors, pending = set(), list(existing["depends_on"])
            while pending:
                dependency = pending.pop()
                if dependency not in ancestors:
                    ancestors.add(dependency)
                    pending.extend(by_id[dependency]["depends_on"] if dependency in by_id else [])
            if set(by_id) - {final["id"], existing["id"]} <= ancestors:
                run["final_playtest_id"] = existing["id"]
                return
    title = "页面交互与显示检查" if run.get("acceptance", {}).get("scope") == "presentation" else "玩家体验与实际试玩"
    task = new_task(unique_id([*taken, *tasks], "playtest"), "playtester", title,
        "阅读用户需求、固定验收清单与相关源码，用 play_game 实际操作清单要求的设备和流程；"
        "没有清单的旧任务检查桌面/手机开始、控制、进展、结算与重开。每项 playtest 断言填写对应 criterion_id。"
        "用 review_playtest 检查实际截图，最后提交 report_experience。已有体验问题时按原复现步骤回归。"
        "未实际操作、没有状态证据或存在必需功能问题时不得通过；主观建议与未验证项分别记录。",
        final["depends_on"])
    tasks.insert(tasks.index(final), task)
    final["depends_on"] = [task["id"]]
    run["final_playtest_id"] = task["id"]


def ensure_final_qa(tasks: list[dict], taken: list[dict] = ()) -> str:
    """Reuse a QA task only when it transitively follows every other task. Dependencies outside `tasks`
    (completed work referenced by a recovery plan) are already satisfied."""
    by_id = {t["id"]: t for t in tasks}

    def ancestors(task_id: str) -> set[str]:
        found: set[str] = set()
        pending = list(by_id[task_id]["depends_on"])
        while pending:
            dependency = pending.pop()
            if dependency not in found:
                found.add(dependency)
                pending.extend(by_id[dependency]["depends_on"] if dependency in by_id else [])
        return found

    for task in reversed(tasks):
        if task["role"] == "qa" and set(by_id) - {task["id"]} <= ancestors(task["id"]):
            return task["id"]
    task_id = unique_id([*taken, *tasks], "final_qa")
    tasks.append(new_task(task_id, "qa", "最终交付验收",
                          "按固定验收清单逐项验收本次制作成果；游戏/增量实际调用 engine_validate 和 engine_run，"
                          "独立资产/演出执行清单所需检查。对照用户需求与相关设计文件，"
                          "最后调用 report_qa。未能运行、存在错误或需求未实现时不得标记通过。", list(by_id)))
    return task_id
