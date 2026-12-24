"""Validate producer plans and exchange notes between team members."""
from typing import Literal

from pydantic import BaseModel, Field, model_validator

from ..acceptance import AcceptanceContract, contract_hash, normalize_contract
from ..capabilities import BROWSER_ENGINES, ENGINEER_ROLES, CapabilityId, MAX_CAPABILITY_BINDINGS
from ..decision_trace import DECISION_KINDS, decision_revisions, note_decision_id, note_evidence
from ..runtime.tools import ToolContext, ToolFailure, registry
from ..storage import safe_join
from .common import NoArgs


class PlannedTask(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    role: str = Field(description="专家 id")
    title: str = Field(max_length=80)
    instructions: str = Field(max_length=4000, description="给该专家的具体要求：目标、约束、产出物、验收标准")
    depends_on: list[str] = Field(default_factory=list)
    skill_ids: list[str] = Field(default_factory=list, max_length=20,
        description="按需指定本任务使用的技能 ID，从本轮已启用且适合接手专家的技能中选取。省略时沿用该专家的目录。")
    decision_ids: list[str] = Field(default_factory=list, max_length=8,
        description="本任务因哪些已有决定而需要参与或复核，引用项目记忆中的决定编号，在 instructions 说明原因")
    required_artifacts: list[str] = Field(default_factory=list, max_length=40,
                                         description="任务必须产出的工程相对文件路径；系统会检查文件确实存在。只读 QA 通过 report_qa 提交报告，此列表应为空")
    owned_files: list[str] = Field(default_factory=list, max_length=40,
        description="可选。此任务负责修改或删除的具体工程文件，例如 src/input.js。并行任务可读，写入交接须声明依赖。")
    optional: bool = Field(False, description="仅非必需的资产生成可选；能力未配置时跳过，并交接 fallback，不能放宽验收")
    requires_capabilities: list[CapabilityId] = Field(default_factory=list, max_length=MAX_CAPABILITY_BINDINGS,
        description="本任务确实依赖的外部能力（内置能力或 mcp:服务ID）；程序化绘图/WebAudio/Three.js 不依赖这些服务")
    fallback: str = Field("", max_length=1000, description="可选任务缺少能力时，下游采用的具体替代方案")

    @model_validator(mode="after")
    def check_optional(self):
        if self.optional and (self.role not in {"artist", "modeler", "sound_designer", "motion_designer"}
                              or not self.requires_capabilities or not self.fallback.strip()):
            raise ValueError("仅资产任务可标为 optional，且须声明 requires_capabilities 和具体 fallback；实现与验收不能跳过")
        return self


class PlanQuestion(BaseModel):
    id: str = Field(pattern=r"^[a-z][a-z0-9_]{0,31}$")
    question: str = Field(min_length=2, max_length=200, description="需要用户决定的关键取舍")
    options: list[str] = Field(min_length=2, max_length=4, description="2–4 个互斥选项，每项不超过 60 字")
    recommended: int = Field(ge=0, le=3, description="推荐选项的下标；计划须按推荐项制定")
    reason: str = Field("", max_length=200, description="推荐理由")

    @model_validator(mode="after")
    def check_options(self):
        if self.recommended >= len(self.options):
            raise ValueError("recommended 超出选项范围")
        if any(not 1 <= len(option.strip()) <= 60 for option in self.options) or len(set(self.options)) != len(self.options):
            raise ValueError("选项须为 1–60 字且互不重复")
        return self


class PlanArgs(BaseModel):
    summary: str = Field(max_length=2000, description="制作方案概述：玩法、美术风格、技术路线")
    tasks: list[PlannedTask] = Field(min_length=1, max_length=24)
    acceptance: AcceptanceContract | None = Field(None, description="初始计划必须提供本次目标与逐项验收；修复沿用原清单，用户补充要求时可修订")
    questions: list[PlanQuestion] = Field(default_factory=list, max_length=3,
                                          description="仅在计划需用户确认时使用：最多 3 个关键取舍选择题，没有真正的取舍就留空")


def _artifact_clash(ctx: ToolContext, tasks: list[PlannedTask]) -> tuple[str, str, str] | None:
    """Find two tasks declaring the same output with no dependency path between them; the graph is acyclic here."""
    from ..runtime.scheduler import task_ancestors
    upstream = task_ancestors([task.model_dump(include={"id", "depends_on"}) for task in tasks])

    claims: dict[str, list[str]] = {}
    for task in tasks:
        for path in (*task.required_artifacts, *task.owned_files):
            owners = claims.setdefault(ctx.services.storage.game_file_key(ctx.project_id, path), [])
            for other in owners:
                if other != task.id and other not in upstream[task.id] and task.id not in upstream[other]:
                    return other, task.id, path
            owners.append(task.id)
    return None


@registry.register("submit_plan", "提交制作计划（任务依赖图）。无依赖的任务会被并发执行。", PlanArgs, replay_safe=True)
async def submit_plan(ctx: ToolContext, args: PlanArgs):
    from ..runtime.production_routes import route_task_error
    # 检查参数总长度，避免超出 LLM 工具调用限制（经验值：12000 字符）
    total_length = len(args.summary) + sum(len(t.instructions) for t in args.tasks)
    if args.acceptance:
        total_length += sum(len(c.description) + len(c.procedure) for c in args.acceptance.criteria)
        total_length += sum(len(item.model_dump_json(include={"path", "keys", "field", "expect"}, exclude_none=True))
                            for item in args.acceptance.criteria if item.path or item.expect)
        total_length += sum(len(target.model_dump_json()) for target in args.acceptance.visual_targets)
    if total_length > 12000:
        longest_tasks = sorted(((t.id, len(t.instructions)) for t in args.tasks), key=lambda x: x[1], reverse=True)[:3]
        hint = "；最长的任务：" + "、".join(f"{tid}({length}字)" for tid, length in longest_tasks)
        raise ToolFailure(f"计划参数总长度 {total_length} 字符超出限制（12000），会导致 JSON 截断。"
                          f"请压缩每个任务的 instructions（目标 400–800 字符），用「必读：文件 §章节」代替长篇引用{hint}")

    acceptance = normalize_contract(args.acceptance.model_dump(), ctx.project["engine"]) if args.acceptance else None
    if acceptance:
        from ..visual import bind_visual_targets
        acceptance = bind_visual_targets(ctx.services.storage, ctx.project_id, acceptance)
    frozen = ctx.state.get("acceptance")
    if frozen and not ctx.state.get("can_revise_acceptance") and acceptance is not None and contract_hash(acceptance) != contract_hash(frozen):
        raise ToolFailure("修复和重规划不能修改已固定的验收标准；请省略 acceptance 或原样保留")
    if ctx.state.get("acceptance_required") and acceptance is None:
        raise ToolFailure("初始计划必须提供 acceptance：明确本次修改目标、必须保留的行为与每项验证方法")
    roles = ctx.roles
    unknown = sorted({t.role for t in args.tasks} - set(roles))
    if unknown:
        raise ToolFailure(f"未知的专家：{', '.join(unknown)}；可用：{', '.join(r for r in roles if r != 'producer')}")
    if any(t.role == "producer" for t in args.tasks):
        raise ToolFailure("制作人不能给自己分配任务")
    engine = ctx.project["engine"]
    if engine not in BROWSER_ENGINES and any(t.role == "playtester" for t in args.tasks):
        raise ToolFailure("游戏体验官当前仅支持 Web 和 DSL 项目")
    recipients = {task.role: roles[task.role].id_for_engine(engine) for task in args.tasks}
    if missing_roles := set(recipients.values()) - roles.keys():
        raise ToolFailure("当前 harness 缺少所需的引擎工程师：" + ", ".join(sorted(missing_roles)))
    if allowed := ctx.state.get("allowed_roles"):
        if any(role not in allowed for role in recipients.values()):
            raise ToolFailure("计划包含未加入本专家团的成员；可分配：" + ", ".join(role for role in allowed if role != "producer"))
    reviewers = {"qa"}
    if (acceptance or frozen or {}).get("web_coverage"):
        reviewers.add("playtester")
    automatic_reviewers = reviewers - set(recipients.values())
    for skill in ctx.state.get("skills", []):
        if skill["id"] not in ctx.state.get("requested_skill_ids", ()) or not skill["roles"] or "producer" in skill["roles"]:
            continue
        candidates = [identity for identity in skill["roles"] if identity in roles and (not allowed or identity in allowed)
                      and (not roles[identity].engines or engine in roles[identity].engines)]
        if automatic_reviewers.isdisjoint(candidates) and not any(
                recipients[task.role] in candidates and (not task.skill_ids or skill["id"] in task.skill_ids)
                for task in args.tasks):
            raise ToolFailure(f"用户指定的技能 {skill['id']} 没有接手任务，请安排适用专家：" + "、".join(candidates))
    if (ctx.state.get("production_route") == "blender" and not ctx.state.get("has_blender_artifacts")
            and any(role in ENGINEER_ROLES for role in recipients.values())
            and "modeler" not in recipients):
        raise ToolFailure("Blender 路线尚无已完成的模型产出，必须先安排 Blender 建模专家再接入项目")
    known_decisions = decision_revisions(ctx)
    for task in args.tasks:
        recipient = recipients[task.role]
        if task.skill_ids:
            available = {item["id"] for key in ("skills", "skill_catalog") for item in ctx.state.get(key, [])
                         if not item["roles"] or recipient in item["roles"]}
            missing = set(task.skill_ids) - available
            if missing:
                raise ToolFailure(f"任务 {task.id} 的 {recipient} 无法使用这些技能：" + ", ".join(sorted(missing)))
            task.skill_ids = list(dict.fromkeys(task.skill_ids))
        if any(key not in known_decisions for key in task.decision_ids):
            raise ToolFailure(f"任务 {task.id} 引用了本轮上下文中不存在的决定编号")
        if route_error := route_task_error(ctx.state.get("production_route", "auto"), task.model_dump()):
            raise ToolFailure(f"任务 {task.id}：{route_error}")
        options = ctx.state.get("generation_options") or {}
        if not task.optional and any(options.get(name) is False for name in task.requires_capabilities):
            raise ToolFailure(f"任务 {task.id} 依赖用户已关闭的生成能力，请按用户选择调整制作方案")
        if task.role == "playtester" and task.required_artifacts:
            raise ToolFailure("体验官没有写文件权限，请通过 report_experience 提交报告；required_artifacts 应为空")
        if task.role == "qa" and task.required_artifacts and "write_file" not in roles[task.role].tools:
            raise ToolFailure(f"任务 {task.id} 的 QA 没有写文件权限，不能要求其生成 {', '.join(task.required_artifacts)}。"
                              "QA 使用 report_qa 提交结构化验收报告，required_artifacts 应为空；"
                              "确需额外文档时，另交给有写文件权限的专家。")
        if task.owned_files and not {"write_file", "edit_file", "delete_file", "patch_files"}.intersection(roles[recipient].tools):
            raise ToolFailure(f"任务 {task.id} 的专家没有写文件权限，不能声明 owned_files")
        for path in task.owned_files:
            target = safe_join(ctx.services.storage.game_dir(ctx.project_id), path)
            if not path.strip() or path.endswith(("/", "\\")) or any(char in path for char in "*?") or target.is_dir():
                raise ToolFailure(f"任务 {task.id} 的 owned_files 需要具体文件路径：{path}")
        for path in task.required_artifacts:
            safe_join(ctx.services.storage.game_dir(ctx.project_id), path)
    # 补救计划：只能新增任务，并且只能依赖已经成功的旧任务。
    done: list[str] = []
    if recovery := ctx.state.get("recovery"):
        done = recovery["done"]
        clash = sorted({t.id for t in args.tasks} & set(recovery["taken"]))
        if clash:
            raise ToolFailure("任务 id 与本次运行已有任务重复：" + ", ".join(clash) + "；补救任务请使用新的 id")
        stale = sorted({d for t in args.tasks for d in t.depends_on} & (set(recovery["taken"]) - set(done)))
        if stale:
            raise ToolFailure("不能依赖未成功的旧任务：" + ", ".join(stale)
                              + "；需要时新建替代任务，可依赖的已完成任务：" + (", ".join(done) or "无"))
    from ..runtime.scheduler import PlanError, check_graph
    try:
        check_graph([t.model_dump() for t in args.tasks] + [{"id": task_id, "depends_on": []} for task_id in done])
    except PlanError as error:
        raise ToolFailure(str(error)) from None
    # 声明相同产出的任务必须有先后依赖：执行顺序确定，后做的任务也能拿到前者的完整交接。
    clash = _artifact_clash(ctx, args.tasks)
    if clash:
        first, second, path = clash
        raise ToolFailure(f"任务 {first} 与 {second} 都声明写入 {path}，但两者之间没有依赖关系，并发执行会互相覆盖。"
                          "请让后做的任务 depends_on 先做的任务，或重新划分文件归属")
    ctx.state["plan"] = args.model_dump()
    for task in ctx.state["plan"]["tasks"]:
        if not task["skill_ids"]:
            task.pop("skill_ids")
        if not task["decision_ids"]:
            task.pop("decision_ids")
        if not task["owned_files"]:
            task.pop("owned_files")
    ctx.state["plan"]["acceptance"] = acceptance
    if not ctx.state.get("plan_review"):
        ctx.state["plan"]["questions"] = []  # Nobody is waiting to answer them outside plan review.
    elif len({q.id for q in args.questions}) != len(args.questions):
        raise ToolFailure("questions 的 id 不能重复")
    return f"计划已提交：{len(args.tasks)} 个任务"


# 团队笔记：同一次运行的专家共享一份笔记，并行任务之间也能及时看到彼此的约定。
NOTE_LIMIT = 60


class NoteArgs(BaseModel):
    kind: Literal["decision", "interface", "issue", "handoff", "rejected"] = Field(
        description="decision 设计/风格决定；interface 文件归属、函数/事件/数据约定；issue 踩过的坑或阻碍；handoff 给下游的交接；rejected 被否定的方案及原因")
    text: str = Field(min_length=1, max_length=600, description="简洁、可执行的一条笔记，写清涉及的文件或数值")
    decision_ids: list[str] = Field(default_factory=list, max_length=8,
        description="仅 handoff 使用。列出本任务已实际采用的决定编号，text 说明用在何处")
    files: list[str] = Field(default_factory=list, max_length=8,
        description="与该决定或采用记录直接相关、本任务已读取或写入的当前工程文件")
    criterion_ids: list[str] = Field(default_factory=list, max_length=8,
        description="当前验收清单中直接验证该决定的验收项编号")
    mention_task_ids: list[str] = Field(default_factory=list, max_length=8,
        description="可选。指定需要立即收到此笔记的同伴任务 ID（例如 art_hero）；仅在开启定向团队笔记投递时生效")
    mention_roles: list[str] = Field(default_factory=list, max_length=8,
        description="可选。指定需要立即收到此笔记的专家角色 ID（例如 web_engineer、artist）；仅在开启定向团队笔记投递时生效")


def _directed_notes_enabled(ctx: ToolContext) -> bool:
    settings = ctx.state.get("runtime_settings") or ctx.services.settings.section("agent")
    return settings.get("directed_team_notes") is True


def _normalize_mentions(ctx: ToolContext, args: NoteArgs) -> dict | None:
    if not _directed_notes_enabled(ctx):
        return None
    raw_tasks = [item.strip().lstrip("@") for item in args.mention_task_ids if item.strip().lstrip("@")]
    raw_roles = [item.strip().lstrip("@") for item in args.mention_roles if item.strip().lstrip("@")]
    if not raw_tasks and not raw_roles:
        return None
    peers = ctx.peer_tasks() if ctx.peer_tasks else []
    if raw_tasks and peers:
        known = {item["id"] for item in peers}
        if ctx.task_id:
            known.add(ctx.task_id)
        unknown = [tid for tid in raw_tasks if tid not in known]
        if unknown:
            available = ", ".join(item["id"] for item in peers if item["id"] != ctx.task_id) or "无"
            raise ToolFailure(f"mention_task_ids 包含不存在的任务：{', '.join(unknown)}；可选同伴任务：{available}")
    task_ids = list(dict.fromkeys(tid for tid in raw_tasks if tid != ctx.task_id))
    valid_roles = {role_id for role_id in ctx.roles if role_id != "producer"}
    unknown_roles = [role for role in raw_roles if role not in valid_roles]
    if unknown_roles:
        raise ToolFailure(f"mention_roles 包含无效专家角色：{', '.join(unknown_roles)}")
    role_ids = list(dict.fromkeys(raw_roles))
    if not task_ids and not role_ids:
        return None
    mentions = {}
    if task_ids:
        mentions["task_ids"] = task_ids
    if role_ids:
        mentions["roles"] = role_ids
    return mentions


def format_mentions(mentions: dict | None) -> str:
    if not isinstance(mentions, dict):
        return ""
    targets = [*(f"@{tid}" for tid in mentions.get("task_ids", ())),
               *(f"@{role}" for role in mentions.get("roles", ()))]
    return " → " + "、".join(targets) if targets else ""


@registry.register("post_note", "向团队笔记写一条其他专家需要知道的约定、决定、阻碍或交接事项。", NoteArgs, replay_safe=True)
async def post_note(ctx: ToolContext, args: NoteArgs):
    notes = ctx.state.get("team_notes")
    if notes is None:
        raise ToolFailure("当前不是专家团协作运行，没有团队笔记")
    text = ctx.services.redact(args.text.strip())
    if not text:
        raise ToolFailure("请填写具体的团队笔记")
    directed = _directed_notes_enabled(ctx)
    mentions = _normalize_mentions(ctx, args)
    note = {"task_id": ctx.task_id, "role": ctx.role, "kind": args.kind, "text": text, **note_evidence(ctx, args)}
    if mentions:
        note["mentions"] = mentions
    suffix = ""
    if args.kind in DECISION_KINDS:
        note["decision_id"] = note_decision_id(ctx.run_id, note)
        suffix = "，决定编号 " + note["decision_id"]
    if mentions:
        suffix += f"（已定向通知：{format_mentions(mentions).removeprefix(' → ')}）"
    # 崩溃恢复会重放这次调用（replay_safe）：同一任务的同一条笔记只记一次。
    for index, existing in enumerate(notes, 1):
        keys = ("task_id", "role", "kind", "text", "files", "criteria", "contract_hash", "decisions", "mentions")
        if all(existing.get(key) == note.get(key) for key in keys):
            return f"第 {index} 条团队笔记已记录相同内容" + suffix
    if len(notes) >= NOTE_LIMIT:
        raise ToolFailure(f"团队笔记已达 {NOTE_LIMIT} 条上限，请把剩余内容写进任务总结")
    from ..events import now
    if directed:
        note["seq"] = max((int(item.get("seq", 0) or 0) for item in notes), default=0) + 1
    note["ts"] = now()
    notes.append(note)
    ctx.emit("team.note", note)
    if mentions and ctx.notify_note:
        ctx.notify_note()
    return f"已记录第 {len(notes)} 条团队笔记" + suffix


@registry.register("read_notes", "读取团队笔记：其他专家（包括正在并行工作的专家）记录的约定、决定、阻碍和交接。", NoArgs,
                   parallel_safe=True)
async def read_notes(ctx: ToolContext, _: NoArgs):
    notes = ctx.state.get("team_notes")
    if not notes:
        return "暂无团队笔记"
    return format_notes(notes, ctx.roles, ctx.run_id)


def format_notes(notes: list[dict], roles: dict, run_id=None) -> str:
    labels = {"decision": "决定", "interface": "约定", "issue": "问题", "handoff": "交接", "rejected": "否定方案"}
    def citations(note):
        ids = ([note_decision_id(run_id, note)] if run_id and note["kind"] in DECISION_KINDS else
               [ref["id"] for ref in note.get("decisions", [])])
        return " [" + ", ".join(ids) + "]" if ids else ""

    return "\n".join(f"- [{labels.get(n['kind'], n['kind'])}] {roles[n['role']].name if n['role'] in roles else n['role']}"
                     f"（{n['task_id']}）{format_mentions(n.get('mentions'))}：{n['text']}{citations(n)}" for n in notes)
