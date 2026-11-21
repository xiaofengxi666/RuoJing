"""Check only the local dependencies and model configuration relevant to a project task."""
import asyncio
from typing import Literal

from .capability_status import model_capability
from .capabilities import engineer_for
from .model_policy import CANVAS_MODEL_TIERS, select_model
from .modeling.blender_rt import BlenderRT, BlenderRTError

DoctorTask = Literal["auto", "playtest", "blender", "engine"]
DoctorScope = Literal["expert", "team", "canvas"]


async def project_doctor(services, project, task: DoctorTask, scope: DoctorScope = "expert"):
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
    fusion = cfg["team_fusion"] if scope != "expert" and cfg["team_fusion"]["enabled"] else None
    role = "modeler" if task == "blender" else engineer_for(project["engine"])
    tasks = [dict(role=role)]
    if scope == "team":
        tasks = [dict(role=r) for r in ("producer", role, "qa")]
    elif scope == "canvas":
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
        capability = model_capability(services, name)
        suffix = f"-{index}" if index else ""
        where = {"llm.model": "默认模型", "canvas.node.model": "画布节点指定",
                 "llm.team_fusion.lead_model": "团队领导模型", "llm.team_fusion.executor_model": "团队执行模型"}.get(source)
        where = where or ("角色配置" if source.startswith("llm.role_models.") else "任务档位")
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
    return dict(project_id=project["id"], task=task, scope=scope, models=selections, checks=checks,
                status="fail" if "fail" in statuses else "warn" if "warn" in statuses else "ok")
