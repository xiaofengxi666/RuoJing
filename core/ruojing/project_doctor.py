"""Check only the local dependencies and model configuration relevant to a project task."""
import asyncio
from typing import Literal

from .capability_status import model_capability
from .modeling.blender_rt import BlenderRT, BlenderRTError

DoctorTask = Literal["auto", "playtest", "blender", "engine"]


async def project_doctor(services, project, task: DoctorTask):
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

    model = model_capability(services)
    name = services.settings.get("llm.model", "")
    if not model["configured"]:
        add("model", "默认模型", "fail", "请填写模型名称、服务地址和所需密钥。", "llm")
    elif model["connection"] == "unreachable":
        add("model", "默认模型", "warn", f"{name} 的最近连接失败，可在模型设置重新测试。", "llm")
    else:
        seen = model["connection"] == "reachable"
        add("model", "默认模型", "ok" if seen else "warn",
            f"{name} · " + ("近期观察到服务可达" if seen else "配置已就绪，连接待验证"), "llm")
    tools = model["operations"]["tools"]
    add("tools", "模型工具调用", {True: "ok", False: "fail", None: "warn"}[tools],
        {True: "能力表声明支持", False: "当前模型声明不支持工具调用，请选择支持的模型。",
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
    return dict(project_id=project["id"], task=task, checks=checks,
                status="fail" if "fail" in statuses else "warn" if "warn" in statuses else "ok")
