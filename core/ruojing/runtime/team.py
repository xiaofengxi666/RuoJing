"""The expert team: the producer plans a task graph, the scheduler runs ready tasks concurrently, QA
findings flow back as fix tasks for a bounded number of rounds, and the producer writes the hand-off."""
import asyncio
import json
import traceback

from ..events import now
from ..llm import LLMError
from ..library import context_prompt
from ..capabilities import engineer_for
from ..storage import new_id, safe_join
from .agent import Agent
from .roles import shared_prompt
from .scheduler import check_graph, execute
from .tools import ToolContext, registry

ENGINE_ROLES = {"godot_engineer", "web_engineer", "engine_engineer", "qa"}
RESULT_LIMIT = 3000


def default_plan(project: dict, prompt: str) -> dict:
    engineer = engineer_for(project["engine"])
    art = "modeler" if project["dimension"] == "3d" else "artist"
    return {"summary": "默认流程：策划 → 美术与程序 → 测试", "tasks": [
        {"id": "design", "role": "designer", "title": "游戏设计文档", "depends_on": [],
         "instructions": f"根据需求编写 GDD.md：{prompt}", "required_artifacts": ["GDD.md"]},
        {"id": "art", "role": art, "title": "美术资产", "depends_on": ["design"],
         "instructions": "按 GDD 资产清单制作资产并导入工程。"},
        {"id": "build", "role": engineer, "title": "实现游戏", "depends_on": ["design", "art"],
         "instructions": "按 GDD 实现完整可玩的游戏，并通过引擎校验。"},
        {"id": "qa", "role": "qa", "title": "测试验收", "depends_on": ["build"],
         "instructions": "运行并对照 GDD 测试，提交测试结论。"}]}


class Team:
    def __init__(self, services):
        self.services = services
        self.active: dict[str, asyncio.Task] = {}
        self.runs: dict[str, dict] = {}
        self._project_locks: dict[str, asyncio.Lock] = {}

    # ---- lifecycle ------------------------------------------------------------------------------
    def start(self, pid: str, prompt: str, mode: str = "team", role: str | None = None,
              skill_ids: list[str] | None = None, team_id: str | None = None) -> dict:
        project = self.services.storage.get_project(pid)
        if team_id and mode != "team":
            raise ValueError("自定义专家团只能用于专家团协作模式")
        profile = self.services.library.team_snapshot(team_id, project["engine"]) if team_id else None
        if profile and profile["skill_ids"]:
            skill_ids = list(dict.fromkeys([*profile["skill_ids"], *(skill_ids or [])]))
        if mode == "expert":
            if role not in self.services.roles:
                raise ValueError(f"未知的专家：{role}")
            role = self._fit_role(role, project)
        context = self.services.library.snapshot(project, prompt, self.services.settings, skill_ids,
                                                 role=role if mode == "expert" else None)
        if profile:
            context["team"] = profile
        run = dict(id=new_id("run"), project_id=pid, prompt=prompt, mode=mode, role=role, status="queued",
                   skill_ids=list(dict.fromkeys(skill_ids)) if skill_ids is not None else None,
                   team_id=team_id,
                   plan_summary="", tasks=[], summary="", error="", created_at=now(), finished_at=None,
                   usage={"prompt_tokens": 0, "completion_tokens": 0})
        run["context"] = context
        self.runs[run["id"]] = run
        self._save(run)
        self.active[run["id"]] = asyncio.create_task(self._execute(run), name=run["id"])
        return run

    def get(self, rid: str) -> dict:
        return self.runs.get(rid) or self.services.storage.find_run(rid)

    async def cancel(self, rid: str) -> bool:
        task = self.active.get(rid)
        if task is None or task.done():
            return False
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        # Cancelling before the coroutine's first turn bypasses _execute's try/finally.
        run = self.runs.get(rid)
        if task.cancelled() and run is not None and run.get("finished_at") is None:
            run["error"] = "已取消"
            run["finished_at"] = now()
            self._set_status(run, "cancelled")
        self.active.pop(rid, None)
        return True

    async def shutdown(self) -> None:
        for rid in list(self.active):
            await self.cancel(rid)

    # ---- execution ------------------------------------------------------------------------------
    async def _execute(self, run: dict) -> None:
        pid = run["project_id"]
        try:
            # Runs share one game directory; only tasks within the same run may overlap.
            async with self._project_locks.setdefault(pid, asyncio.Lock()):
                await self._execute_project(run)
        except asyncio.CancelledError:
            run["error"] = "已取消"
            self._set_status(run, "cancelled")
        except Exception as error:  # noqa: BLE001 — a crashed run must still be recorded as failed
            run["error"] = f"{type(error).__name__}: {error}"
            self._emit(run, "log", {"level": "error", "message": traceback.format_exc(limit=6)})
            self._set_status(run, "failed")
        finally:
            run["finished_at"] = now()
            self._save(run)
            self.active.pop(run["id"], None)
            self.services.refresh_preview(pid)

    async def _execute_project(self, run: dict) -> None:
        pid = run["project_id"]
        self.services.ensure_scaffold(pid)
        project = self.services.storage.get_project(pid)
        if run["mode"] == "expert":
            tasks = [self._task("task", run["role"], run["prompt"][:60], run["prompt"])]
        else:
            self._set_status(run, "planning")
            plan = await self._plan(run, project)
            run["plan_summary"] = plan["summary"]
            tasks = [self._task(t["id"], self._fit_role(t["role"], project), t["title"], t["instructions"],
                                t.get("depends_on", []), t.get("required_artifacts", [])) for t in plan["tasks"]]
            run["final_qa_id"] = self._ensure_final_qa(tasks)
        run["tasks"] = tasks
        self._set_status(run, "running")
        self._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": tasks})
        await self._run_tasks(run, tasks)
        if run["mode"] == "team":
            await self._fix_rounds(run, project)
        _, run["error"] = self._delivery_state(run)
        run["summary"] = await self._summarize(run, project)
        # A user may edit files while the summary is being generated: recheck the evidence.
        status, run["error"] = self._delivery_state(run)
        if status != "completed":
            label = "失败" if status == "failed" else "未完成"
            run["summary"] = f"本次运行{label}：{run['error']}\n\n{run['summary']}"
        self._set_status(run, status)

    def _ensure_final_qa(self, tasks: list[dict]) -> str:
        """Reuse a QA task only when it transitively follows every other task."""
        check_graph(tasks)
        by_id = {t["id"]: t for t in tasks}

        def ancestors(task_id: str) -> set[str]:
            found: set[str] = set()
            pending = list(by_id[task_id]["depends_on"])
            while pending:
                dependency = pending.pop()
                if dependency not in found:
                    found.add(dependency)
                    pending.extend(by_id[dependency]["depends_on"])
            return found

        for task in reversed(tasks):
            if task["role"] == "qa" and set(by_id) - {task["id"]} <= ancestors(task["id"]):
                return task["id"]
        task_id = self._unique_id(tasks, "final_qa")
        tasks.append(self._task(task_id, "qa", "最终交付验收",
                                "验收全部制作成果：实际调用 engine_validate 和 engine_run，对照用户需求与 GDD 检查，"
                                "最后调用 report_qa。未能运行、存在错误或需求未实现时不得标记通过。", list(by_id)))
        return task_id

    @staticmethod
    def _unique_id(tasks: list[dict], base: str) -> str:
        known = {t["id"] for t in tasks}
        candidate, suffix = base, 1
        while candidate in known:
            candidate = f"{base}_{suffix}"
            suffix += 1
        return candidate

    def _missing_artifacts(self, run: dict, task: dict) -> list[str]:
        root = self.services.storage.game_dir(run["project_id"])
        return [path for path in task.get("required_artifacts", []) if not safe_join(root, path).is_file()]

    def _delivery_state(self, run: dict) -> tuple[str, str]:
        unfinished = [t for t in run["tasks"] if t["status"] != "completed"]
        if unfinished:
            status = "failed" if any(t["status"] == "failed" for t in unfinished) else "incomplete"
            return status, "任务未全部成功：" + "；".join(f"{t['title']}（{t['error'] or t['status']}）" for t in unfinished)
        for task in run["tasks"]:
            missing = self._missing_artifacts(run, task)
            if missing:
                return "incomplete", "缺少必要产出：" + ", ".join(missing)
        qa_tasks = [t for t in run["tasks"] if t["role"] == "qa"]
        if run["mode"] == "team":
            qa_tasks = [t for t in qa_tasks if t["id"] == run.get("final_qa_id")]
            if not qa_tasks:
                return "incomplete", "缺少最终 QA 验收"
        for task in qa_tasks:
            verdict = task.get("qa")
            if not verdict or not verdict.get("passed"):
                return "incomplete", "QA 验收未通过：" + (verdict.get("summary", "") if verdict else "未提交测试报告")
            revision = self.services.storage.game_revision(run["project_id"])
            checks = verdict.get("checks", {})
            if any(not checks.get(action, {}).get("ok") or checks[action].get("revision") != revision
                   for action in ("validate", "run")):
                return "incomplete", "QA 缺少当前工程版本的校验或运行通过记录，请重新验收"
        return "completed", ""

    async def _plan(self, run: dict, project: dict) -> dict:
        role = self.services.roles["producer"]
        ctx = self._ctx(run, None, role.id)
        agent = Agent(role, self.services.model, registry, ctx, system=self._system(role, project, run),
                      max_steps=8, stop_tools=frozenset({"submit_plan"}))
        brief = (f"用户需求：{run['prompt']}\n\n项目：{project['name']}（引擎 {project['engine']}，{project['dimension'].upper()}）\n"
                 f"项目描述：{project.get('description') or '无'}\n请制定制作计划并调用 submit_plan。")
        result = await agent.run(brief)
        self._add_usage(run, result.usage)
        plan = ctx.state.get("plan")
        if not plan:
            self._emit(run, "log", {"level": "warning", "message": "制作人未提交计划，使用默认流程"})
            plan = default_plan(project, run["prompt"])
            if profile := run.get("context", {}).get("team"):
                allowed = {member["role"] for member in profile["members"]}
                engineer = engineer_for(project["engine"])
                # Optional roles may be absent. Their work is explicitly assigned to the engineer.
                for task in plan["tasks"]:
                    if task["role"] not in allowed:
                        task["role"] = engineer
                plan["summary"] = "按自定义团队分工执行默认流程：策划 → 制作 → 验收"
        return plan

    async def _run_tasks(self, run: dict, tasks: list[dict]) -> None:
        limit = int(self.services.settings.get("concurrency.tasks", 4))
        await execute(tasks, lambda task: self._work(run, task), limit=limit,
                      on_change=lambda task: self._task_changed(run, task))

    async def _work(self, run: dict, task: dict) -> None:
        project = self.services.storage.get_project(run["project_id"])
        role = self.services.roles[task["role"]]
        task["started_at"] = now()
        ctx = self._ctx(run, task["id"], role.id)
        agent = Agent(role, self.services.model, registry, ctx, system=self._system(role, project, run),
                      max_steps=int(self.services.settings.get("agent.max_steps", 24)),
                      stop_tools=frozenset({"report_qa"}))
        try:
            result = await agent.run(self._brief(run, task))
        except LLMError as error:
            task.update(status="failed", error=str(error), finished_at=now())
            self._task_changed(run, task)
            return
        self._add_usage(run, result.usage)
        task.update(status=result.status, termination_reason=result.termination_reason, result=result.text,
                    artifacts=result.artifacts, steps=result.steps, tool_errors=result.tool_errors, finished_at=now())
        if result.status != "completed":
            task["error"] = {"max_steps": "达到步数上限，任务未完成", "empty_response": "模型未返回任务成果",
                             "missing_stop_tool": "未提交必要的结构化报告"}.get(result.termination_reason,
                                                                                result.text or result.termination_reason)
        task["engine_checks"] = ctx.state.get("engine_checks", {})
        if "qa" in ctx.state:
            task["qa"] = ctx.state["qa"]
        if task["status"] == "completed":
            missing = self._missing_artifacts(run, task)
            if missing:
                task.update(status="incomplete", error="缺少必要产出：" + ", ".join(missing),
                            termination_reason="missing_artifacts")
            elif role.id == "qa" and "qa" not in task:
                task.update(status="incomplete", error="QA 未提交测试报告", termination_reason="missing_qa_report")
        self._task_changed(run, task)

    async def _fix_rounds(self, run: dict, project: dict) -> None:
        rounds = int(self.services.settings.get("agent.max_fix_rounds", 2))
        for round_no in range(1, rounds + 1):
            if any(t["status"] != "completed" for t in run["tasks"]):
                return
            final_qa = next((t for t in run["tasks"] if t["id"] == run.get("final_qa_id")), None)
            verdict = final_qa.get("qa") if final_qa else None
            if not verdict or verdict["passed"]:
                return
            issues = [i for i in verdict["issues"] if i["severity"] in {"blocker", "major"}] or verdict["issues"]
            if not issues:
                return
            by_owner: dict[str, list[dict]] = {}
            for issue in issues:
                owner = issue["owner"] if issue["owner"] in self.services.roles and issue["owner"] not in {"qa", "producer"} \
                    else engineer_for(project["engine"])
                if profile := run.get("context", {}).get("team"):
                    if self._fit_role(owner, project) not in {member["role"] for member in profile["members"]}:
                        owner = engineer_for(project["engine"])
                by_owner.setdefault(self._fit_role(owner, project), []).append(issue)
            fixes = [self._task(self._unique_id(run["tasks"], f"fix{round_no}_{owner}"), owner, f"第 {round_no} 轮修复（{len(found)} 个问题）",
                                "测试发现以下问题，请逐一修复并自测：\n" + "\n".join(
                                    f"- [{i['severity']}] {i['detail']}" for i in found))
                     for owner, found in by_owner.items()]
            recheck = self._task(self._unique_id(run["tasks"] + fixes, f"qa{round_no}"), "qa", f"第 {round_no} 轮回归测试",
                                 "回归测试：确认上一轮问题已修复，并检查是否引入新问题。上一轮问题：\n"
                                 + "\n".join(f"- {i['detail']}" for i in issues), [f["id"] for f in fixes])
            new = fixes + [recheck]
            run["final_qa_id"] = recheck["id"]
            run["tasks"].extend(new)
            self._emit(run, "plan.created", {"summary": run["plan_summary"], "tasks": run["tasks"]})
            await self._run_tasks(run, new)

    async def _summarize(self, run: dict, project: dict) -> str:
        lines = [f"- [{t['status']}] {self.services.roles[t['role']].name}·{t['title']}：{(t['result'] or t['error'])[:400]}"
                 for t in run["tasks"]]
        lines.extend(f"- QA {t['title']}：{'通过' if t['qa']['passed'] else '未通过'}；{t['qa']['summary']}"
                     for t in run["tasks"] if t.get("qa"))
        digest = "\n".join(lines)
        if run["mode"] == "expert":
            return run["tasks"][0]["result"] or run["tasks"][0]["error"]
        try:
            async with self.services.lanes.use("llm"):
                reply = await self.services.model.chat([
                    {"role": "system", "content": "你是游戏制作人，请向用户写一份简洁的交付说明（中文 Markdown）：完成了什么、怎么玩、"
                                                  "主要文件与资产、已知问题与下一步建议。不要编造未在任务成果中出现的内容。"
                                                  "程序给出未完成原因时，明确说明未完成，不能宣称已通过验收或可交付。"},
                    {"role": "user", "content": f"用户需求：{run['prompt']}\n引擎：{project['engine']}\n方案：{run['plan_summary']}\n"
                                                f"未完成原因：{run.get('error') or '无'}\n任务成果：\n{digest}"}])
            self._add_usage(run, reply.usage)
            return reply.content.strip() or digest
        except LLMError:
            return digest

    # ---- prompts --------------------------------------------------------------------------------
    def _system(self, role, project: dict, run: dict | None = None) -> str:
        parts = [shared_prompt(), f"# 你的角色：{role.title}\n{role.prompt}",
                 f"# 当前项目\n名称：{project['name']}\n引擎：{project['engine']}\n维度：{project['dimension'].upper()}\n"
                 f"描述：{project.get('description') or '无'}"]
        if role.id in ENGINE_ROLES:
            parts.append(self.services.engine_for(project).guide(project["dimension"]))
        if run:
            parts.append(context_prompt(run.get("context", {}), role.id))
            if profile := run.get("context", {}).get("team"):
                parts.append(f"# 自定义专家团：{profile['name']}\n{profile['description']}\n"
                             f"协作要求：{profile['instructions']}\n"
                             "只向以下成员分配任务：" + ", ".join(member["role"] for member in profile["members"]))
                member = next((member for member in profile["members"] if member["role"] == role.id), None)
                if member and member["instructions"]:
                    parts.append("# 本团队对你的补充要求\n" + member["instructions"])
        return "\n\n".join(p for p in parts if p)

    def _brief(self, run: dict, task: dict) -> str:
        by_id = {t["id"]: t for t in run["tasks"]}
        upstream = [by_id[d] for d in task["depends_on"] if d in by_id]
        text = [f"# 任务：{task['title']}\n{task['instructions']}", f"# 用户原始需求\n{run['prompt']}"]
        if task.get("required_artifacts"):
            text.append("# 必须存在的产出文件\n" + "\n".join(task["required_artifacts"]))
        if run["plan_summary"]:
            text.append(f"# 制作方案\n{run['plan_summary']}")
        if upstream:
            text.append("# 上游任务成果\n" + "\n\n".join(
                f"## {self.services.roles[t['role']].name}·{t['title']}\n{t['result'][:RESULT_LIMIT]}"
                + (f"\n产出：{', '.join(t['artifacts'][:20])}" if t["artifacts"] else "")
                + ("\n测试报告：" + json.dumps(t["qa"], ensure_ascii=False)[:RESULT_LIMIT] if t.get("qa") else "")
                for t in upstream))
        return "\n\n".join(text)

    # ---- helpers --------------------------------------------------------------------------------
    def _fit_role(self, role: str, project: dict) -> str:
        """Engine-specific engineers are swapped for the one matching the project's engine."""
        spec = self.services.roles.get(role)
        if spec and spec.engines and project["engine"] not in spec.engines:
            return engineer_for(project["engine"])
        return role

    @staticmethod
    def _task(task_id, role, title, instructions, depends_on=(), required_artifacts=()) -> dict:
        return dict(id=task_id, role=role, title=title, instructions=instructions, depends_on=list(depends_on),
                    required_artifacts=list(required_artifacts), termination_reason="", status="pending", result="",
                    error="", artifacts=[], started_at=None, finished_at=None)

    def _ctx(self, run, task_id, role) -> ToolContext:
        ctx = ToolContext(self.services, run["project_id"], run_id=run["id"], task_id=task_id, role=role)
        if profile := run.get("context", {}).get("team"):
            ctx.state["allowed_roles"] = [member["role"] for member in profile["members"]]
        return ctx

    def _emit(self, run, type, data, task_id=None, agent=None):
        self.services.bus.publish(type, run["project_id"], data, run_id=run["id"], task_id=task_id, agent=agent)

    def _set_status(self, run, status):
        run["status"] = status
        if status in {"completed", "incomplete", "failed", "cancelled"}:
            run["finished_at"] = now()
        self._emit(run, "run.status", {"status": status, "error": run.get("error", "")})
        self._save(run)

    def _task_changed(self, run, task):
        if task["status"] in {"completed", "incomplete", "failed", "cancelled", "skipped"} and not task["finished_at"]:
            task["finished_at"] = now()
        self._emit(run, "task.status", {k: task[k] for k in ("status", "result", "error", "artifacts", "termination_reason",
                                                          "engine_checks", "qa") if k in task},
                   task_id=task["id"], agent=task["role"])
        self._save(run)

    def _add_usage(self, run, usage):
        for key in ("prompt_tokens", "completion_tokens"):
            run["usage"][key] += int(usage.get(key, 0) or 0)

    def _save(self, run):
        try:
            self.services.storage.save_run(json.loads(json.dumps(run, ensure_ascii=False)))
        except KeyError:
            pass  # project deleted while running
