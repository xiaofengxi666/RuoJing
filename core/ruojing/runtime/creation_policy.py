"""Run-scoped choices for makers, generation services and engine-native production."""
from pydantic import BaseModel, ConfigDict

from ..capabilities import engineer_for
from .roles import Role


class GenerationOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    image: bool = True
    model3d: bool = True


def generation_allows_tool(options: dict | None, name: str) -> bool:
    options = options or {}
    if name == "generate_image":
        return options.get("image", True)
    if name in {"generate_3d_model", "rig_and_animate"}:
        return options.get("model3d", True)
    return True


def generation_prompt(options: dict | None) -> str:
    if options is None:
        return ""
    return ("# 用户选择的生成能力\n"
            f"AI 图片生成：{'允许按需使用' if options['image'] else '关闭，不调用图片生成服务'}。\n"
            f"AI 3D 生成与云端绑骨：{'允许按需使用' if options['model3d'] else '关闭，不调用生成式 3D 或云端绑骨'}。\n"
            "允许不代表服务已配置，使用前核对可用能力；关闭时使用已有资产或所选引擎的原生制作能力。")


AGENT_PROMPT = """你是若境的创作智能体。你独立完成用户需要的设计、资产、代码、调试与自测。
先读取工程现状和相关源码，沿用已有成果，按需求的最小充分范围推进。
游戏工程、场景和交互使用当前项目引擎；资产的制作方式由本次制作设置决定。
按用户的制作方式和生成开关选择工具；启用生成服务时可自行生成并导入资产，无需交给其他角色。
直接执行制作，不创建专家任务，不委派子智能体，不等待其他角色交接，也不为协作额外编写文档。
完成修改后自行校验和运行；网页交互用 play_game 检查，需要时 review_playtest 检查截图，发现问题继续修复。
读取文件后使用当前版本编辑，避免覆盖用户改动。缺少影响方向的决定时使用 ask_user。
最终说明实际完成的内容、文件、验证结果和未验证项；服务缺失或运行失败时如实报告，不以文字代替交付。
"""


def creator_role(roles: dict[str, Role], engine: str) -> Role:
    """Assemble one maker's tools without loading any expert's persona or task graph."""
    sources = [engineer_for(engine), "artist", "modeler"]
    excluded = {"submit_plan", "delegate_task", "report_qa", "report_experience", "report_peer_review", "read_notes", "post_note"}
    tools = list(dict.fromkeys(tool for identity in sources for tool in roles[identity].tools if tool not in excluded))
    return Role(id="agent", name="创作智能体", title="单智能体创作", description="独立制作与自测",
                tools=tools, prompt=AGENT_PROMPT, color="#8b9bb4")


def selected_roles(run: dict) -> set[str] | None:
    value = run.get("expert_roles")
    return set(value) if value is not None else None


def role_enabled(run: dict, role: str) -> bool:
    selected = selected_roles(run)
    return selected is None or role in selected


def constrain_plan(plan: dict, run: dict, roles: dict[str, Role], engine: str) -> dict:
    """Assign built-in fallback work only to selected makers, omitting unselected reviewers."""
    selected = selected_roles(run)
    if selected is None:
        return plan
    makers = [identity for identity in run["expert_roles"] if "write_file" in roles[identity].tools]
    owner = engineer_for(engine) if engineer_for(engine) in selected else next(iter(makers), None)
    tasks = []
    removed = {}
    for source in plan["tasks"]:
        task = dict(source)
        if task["role"] not in selected:
            if task["role"] in {"qa", "playtester"}:
                removed[task["id"]] = task.get("depends_on", [])
                continue
            if owner is None:
                raise ValueError("所选专家无法制作工程，请选择一位有制作能力的专家")
            task["role"] = owner
        tasks.append(task)

    def dependencies(ids):
        return list(dict.fromkeys(item for identity in ids
                                  for item in (dependencies(removed[identity]) if identity in removed else [identity])))

    for task in tasks:
        task["depends_on"] = dependencies(task.get("depends_on", []))
    return {**plan, "tasks": tasks}
