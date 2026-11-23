"""Check only the local dependencies and model configuration relevant to a project task."""
import asyncio
from typing import Literal

from .capability_status import model_capability
from .capabilities import engineer_for
from .model_policy import CANVAS_MODEL_TIERS, connection_config, select_model
from .modeling.blender_rt import BlenderRT, BlenderRTError

DoctorTask = Literal["auto", "playtest", "blender", "engine"]
DoctorScope = Literal["expert", "team", "canvas", "agent"]


def _fit_role(services, project, role):
    """Mirror Team._fit_role: engine-specific engineers follow the project's engine."""
    spec = services.roles.get(role)
    if spec is None or role in {"producer", "agent"}:
        raise ValueError(f"未知的专家：{role}")
    if spec.engines and project["engine"] not in spec.engines:
        if role not in {"godot_engineer", "web_engineer", "engine_engineer"}:
            raise ValueError(f"{spec.name} 暂不支持当前项目引擎")
        return engineer_for(project["engine"])
    return role


def _team_roles(services, project, route, team_id):
    """The members a team run would actually staff (Team.start: profile/expert_roles + assignable_experts)."""
    from .capabilities import BROWSER_ENGINES
    from .runtime.creation_policy import assignable_experts
    profile, expert_roles = None, None
    if team_id:
        profile = services.library.team_snapshot(team_id, project["engine"])
        if project["engine"] in BROWSER_ENGINES and not any(m["role"] == "playtester" for m in profile["members"]):
            profile = {**profile, "members": [*profile["members"], {"role": "playtester", "instructions": ""}]}
        if missing := {member["role"] for member in profile["members"]} - services.roles.keys():
            raise ValueError("当前 harness 未包含专家团成员：" + ", ".join(sorted(missing)))
    else:
        expert_roles = project.get("expert_roles")
    experts = assignable_experts(services.roles, project["engine"], route, expert_roles=expert_roles, profile=profile)
    return ["producer", *(expert.id for expert in experts)], profile


async def project_doctor(services, project, task: DoctorTask, scope: DoctorScope = "expert", *,
                         role: str | None = None, team_id: str | None = None):
    if role and scope != "expert":
        raise ValueError("指定专家仅用于项目专家检查")
    if team_id and scope != "team":
        raise ValueError("自定义专家团仅用于专家团检查")
    requested = dict(role=role, team_id=team_id)
    engine = services.engine_for(project)
    browser_project = project["engine"] in {"web", "dsl"}
    if task == "auto":
        if project.get("production_route") == "blender":
            task = "blender"
        else:
            task = "playtest" if browser_project else "engine"
    checks = []

    def add(identity, name, status, detail, settings):
        checks.append(dict(id=identity, name=name, status=status, detail=detail, settings=settings))

    cfg = services.settings.section("llm")
    fusion = cfg["team_fusion"] if scope in {"team", "canvas"} and cfg["team_fusion"]["enabled"] else None
    if scope == "agent":
        tasks = [dict(role="agent", title="创作智能体")]
    elif scope == "expert":
        chosen = _fit_role(services, project, role) if role else ("modeler" if task == "blender" else engineer_for(project["engine"]))
        tasks = [dict(role=chosen)]
        route = project.get("production_route", "auto")
        if role and ((route == "html" and chosen == "modeler") or (route == "blender" and chosen != "modeler")):
            add("route", "制作方式", "fail", f"{services.roles[chosen].name}与项目制作方式不兼容：HTML 请选网页工程师，"
                "Blender 请选 3D 建模师或自动安排。", "engines")
    elif scope == "team":
        route = "blender" if task == "blender" else project.get("production_route", "auto")
        roles, profile = _team_roles(services, project, route, team_id)
        tasks = [dict(role=r) for r in roles]
        add("team", "专家团成员", "ok", f"{profile['name'] if profile else '默认专家团'}："
            + "、".join(services.roles[r].name for r in roles), "llm")
        if fusion and "qa" not in roles:
            add("fusion", "专家团混合模式", "fail", "混合模式需要 QA 负责领导模型验收，请在专家团中加入 QA 或关闭混合模式。", "llm")
    else:
        from .canvas_api import _compile_canvas
        tasks = _compile_canvas(services, services.storage, project)["tasks"]
        if not tasks:
            add("canvas", "画布节点", "warn", "当前画布没有可执行节点。", "llm")
    selections = []
    for index, item in enumerate(tasks):
        role = item["role"]
        node_model = item.get("model")
        tier = CANVAS_MODEL_TIERS.get(node_model)
        name, source = select_model(cfg, role, tier=tier, override=node_model if not tier else None, fusion=fusion)
        label = item.get("title") or services.roles[role].name
        selections.append(dict(role=role, model=name, source=source, node_ids=item.get("canvas_node_ids", [])))
        resolved = connection_config(cfg, source)
        capability = model_capability(services, name, cfg=resolved)
        suffix = f"-{index}" if index else ""
        where = {"llm.model": "默认模型", "canvas.node.model": "画布节点指定",
                 "llm.team_fusion.lead_model": "团队领导模型", "llm.team_fusion.executor_model": "团队执行模型"}.get(source)
        where = where or ("角色配置" if source.startswith("llm.role_models.") else "任务档位")
        if resolved is not cfg:
            where = f"专家连接 {resolved['base_url']}"
            selections[-1]["connection"] = resolved["base_url"]
        detail = f"{name} · {where}（{source}）"
        if not capability["configured"]:
            status, note = "fail", "请填写模型名称、服务地址和所需密钥。"
        elif capability["connection"] == "reachable":
            status, note = "ok", "近期观察到此模型可达。"
        else:
            status, note = "warn", "最近连接失败。" if capability["connection"] == "unreachable" else "连接待验证。"
        add("model" + suffix, f"{label} · 执行模型", status, f"{detail} · {note}", "llm")
        tools = capability["operations"]["tools"]
        add("tools" + suffix, f"{label} · 模型工具调用", {True: "ok", False: "fail", None: "warn"}[tools],
            f"{name} · " + {True: "能力表声明支持", False: "能力表声明不支持工具调用",
                          None: "能力尚未声明，可在模型能力表中核对。"}[tools], "llm")

    if task == "playtest":
        if browser_project:
            browser = services.engines["web"].browser()
            add("browser", "试玩浏览器", "ok" if browser else "fail",
                browser or "请选择已安装的 Edge、Chrome 或 Chromium。", "engines")
            if project["engine"] == "dsl":
                compiler = engine.compiler_cmd()
                add("compiler", "DSL 编译器", "ok" if compiler else "fail",
                    " ".join(compiler) if compiler else "需要 Node.js 和若境 DSL 编译器。", "engines")
        else:
            add("playtest", "浏览器试玩", "fail", "该项目使用原生引擎，请选择项目引擎检查。", "engines")
    elif task == "blender":
        executable = services.blender.executable()
        add("blender", "Blender 可执行文件", "ok" if executable else "fail",
            executable or "请在引擎设置中选择 Blender。", "engines")
        if not services.library.blender_rt()["enabled"]:
            add("bridge", "实时建模通道", "warn", "本机建模可使用后台模式。实时编辑需在扩展中心开启通道。", "extensions")
        else:
            try:
                addon = await asyncio.wait_for(BlenderRT().doctor(), timeout=4)
                add("bridge", "实时建模通道", "ok", str(addon.get("protocol_label") or "已连接"), "extensions")
            except (BlenderRTError, TimeoutError):
                add("bridge", "实时建模通道", "warn", "实时连接待恢复，可在扩展中心测试或连接 Blender。", "extensions")
    else:
        available, detail = await asyncio.to_thread(engine.availability)
        add("engine", engine.name, "ok" if available else "fail", detail, "engines")
    statuses = {item["status"] for item in checks}
    return dict(project_id=project["id"], task=task, scope=scope, **requested, models=selections, checks=checks,
                status="fail" if "fail" in statuses else "warn" if "warn" in statuses else "ok")
