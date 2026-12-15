"""Task definitions, retry plans and automatic checks. No persistence or event delivery."""
from copy import deepcopy

from ..capabilities import BROWSER_ENGINES, engineer_for
from .creation_policy import role_enabled
from .scheduler import check_graph, optional_skip


def active_tasks(run: dict) -> list[dict]:
    """Exclude superseded work and recorded optional capability skips from delivery gates."""
    return [t for t in run["tasks"] if not t.get("superseded") and not optional_skip(t)]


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


def fit_role(role: str, engine: str, roles: dict) -> str:
    """Resolve an engine-specific engineer with the run's role snapshot."""
    spec = roles.get(role)
    return spec.id_for_engine(engine) if spec else role


def selected_maker(run: dict, engine: str, roles: dict) -> str:
    engineer = engineer_for(engine)
    if role_enabled(run, engineer):
        return engineer
    return next((identity for identity in run["expert_roles"] if "write_file" in roles[identity].tools),
                run["expert_roles"][0])


def _task_options(task: dict) -> dict:
    """Copy only plan inputs. In particular, an explicit empty tools list denies all MCP tools."""
    options = dict(required_artifacts=list(task.get("required_artifacts", [])),
                   optional=task.get("optional", False), requires_capabilities=task.get("requires_capabilities", []),
                   fallback=task.get("fallback", ""))
    for key in ("canvas_node_ids", "skill_ids", "model", "tools", "retries", "approval", "review_after",
                "max_stage_tokens", "peer_review", "peer_review_budget_stage", "decision_ids", "owned_files"):
        if key in task:
            options[key] = task[key]
    return deepcopy(options)


def planned_task(task: dict, engine: str, roles: dict, run: dict | None = None) -> dict:
    role = fit_role(task["role"], engine, roles)
    if run and not role_enabled(run, role):
        raise ValueError("任务包含用户未选择的专家：" + task["role"])
    result = new_task(task["id"], role, task["title"], task["instructions"], task.get("depends_on", []))
    result.update(_task_options(task))
    return result


def retry_plan(run: dict, unfinished: list[dict], round_no: int) -> dict:
    """Retry unfinished work under fresh ids while keeping references to completed work intact."""
    taken = list(run["tasks"])
    renamed: dict[str, str] = {}
    for task in unfinished:
        renamed[task["id"]] = unique_id(taken, f"r{round_no}_{task['id']}")
        taken.append({"id": renamed[task["id"]]})
    tasks = []
    for task in unfinished:
        options = _task_options(task)
        if review := options.get("peer_review"):
            author = review["author_task_id"]
            review["author_task_id"] = renamed.get(author, author)
        tasks.append(dict(
            id=renamed[task["id"]], role=task["role"], title=f"重试：{task['title']}",
            instructions=task["instructions"] + f"\n\n上次执行未完成：{task['error'] or task['status']}。"
                                               "请先检查工程现状，在已有成果上继续，不要从头重写。",
            depends_on=[renamed.get(dep, dep) for dep in task["depends_on"]], **options,
        ))
    return {"summary": "按原任务重试未完成部分", "tasks": tasks}


def ensure_selected_checks(run: dict, tasks: list[dict], taken=(), *, polish_engine=None) -> None:
    """Stage final review ids until the complete graph, including automatic checks, is valid."""
    qa = role_enabled(run, "qa")
    staged = dict(run)
    if qa:
        staged["final_qa_id"] = ensure_final_qa(tasks, taken)
    elif run.get("playtest_version"):
        # A temporary sink lets the same playtest logic cover a team without a QA role.
        dependencies = {identity for task in tasks for identity in task["depends_on"]}
        placeholder = new_task(unique_id([*taken, *tasks], "review_end"), "qa", "", "",
                               [task["id"] for task in tasks if task["id"] not in dependencies])
        tasks.append(placeholder)
        staged["final_qa_id"] = placeholder["id"]
    else:
        check_graph([*taken, *tasks])
        return
    if polish_engine and role_enabled(run, engineer := engineer_for(polish_engine)):
        ensure_polish(staged, tasks, engineer, polish_engine)
    ensure_playtest(staged, tasks, taken)
    if not qa:
        tasks.remove(placeholder)
    check_graph([*taken, *tasks])
    if qa:
        run["final_qa_id"] = staged["final_qa_id"]
    else:
        run.pop("final_qa_id", None)
    if run.get("playtest_version"):
        run["final_playtest_id"] = staged["final_playtest_id"]


def polish_verification(engine: str, full_game: bool) -> str:
    """How the polish pass proves its own changes. Only browser engines can replay the game here;
    the others verify with the engine's own tools and hand the unobserved parts to QA."""
    if engine in BROWSER_ENGINES:
        return (("改动前用 play_game 走完一条可玩路线，给开场、玩家的关键动作反馈和结算截图加标签，记录影响阅读或操作的问题。"
                 "视觉模型可用时用 review_playtest 对照制作基准。修复后用同一设备、操作路径和截图标签复测。"
                 "如无须修复，交接实际检查结果。视觉评审不可用时保留截图与功能证据，记录尚未复看的部分。"
                 if full_game else "")
                + "完成后实际调用 engine_validate、engine_run 并读取错误，向 QA 交接已检查与未实测事项。")
    if engine == "godot":
        return (("改动前先用 engine_run 跑一遍当前主场景，记下报错与异常输出作为对照。" if full_game else "")
                + "完成后实际调用 engine_validate 与 engine_run 并读取错误。headless 运行只证明本次启动，"
                "不能当作手感、画面或音画同步已复看。逐项写出所改片段的场景路径、按键或触控操作与预期结果，"
                "交给 QA 复验，并说明哪些表现尚未实际观察。")
    return ("完成后用 engine_detect 核对本机工具链，实际调用 engine_validate，再按目标平台运行或导出并读取错误。"
            "交接目标平台、实际产物路径与工具证明的结果：打开编辑器不等于启动游戏，导出成功不等于已在设备上操作。"
            "逐项写出所改片段的入口、操作与预期结果，列出因缺少环境而未验证的部分，交给 QA 复验。")


def ensure_polish(run: dict, tasks: list[dict], engineer: str, engine: str) -> None:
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
    devices = ("手机触控与安全区" if engine in BROWSER_ENGINES or engine in {"wechat", "android"}
               else "目标设备的输入方式与界面边距")
    task_id = "web_polish" if engine in BROWSER_ENGINES else "polish"  # Web keeps its established task id.
    polish = new_task(unique_id(tasks, task_id), engineer, "高质量体验打磨",
                      "按本次固定验收清单的范围在已有游戏上进行独立打磨，先读 GDD 和实现。"
                      "从上游交接选出影响玩家判断的片段。本轮需比较两种部署或选择时，用相同开局复走两条路线，核对决定前的线索与决定后的实际结果。可从相关 Skill 读取试玩样例。"
                      "增量任务聚焦所修改的体验及相关回归，不扩大为整款游戏改造。按范围检查玩法与数值节奏、统一视觉层级、操作/命中/结算反馈、音效开关、"
                      + devices + "、暂停恢复、重复重开及性能。修复缺项，避免只改标题或文字。"
                      + production.get("polish_focus", "") + polish_verification(engine, full_game),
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
        "阅读用户需求、固定验收清单与相关源码，按自动回归预检复用已核实的操作和评审，用 play_game 补测其余设备和流程；"
        "没有清单的旧任务检查桌面/手机开始、控制、进展、结算与重开。每项 playtest 断言填写对应 criterion_id。"
        "用 review_playtest 检查待评的实际截图，最后提交 report_experience。已有体验问题时按原复现步骤回归。"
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
