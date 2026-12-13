"""Run-scoped choices for makers, generation services and engine-native production."""
from pydantic import BaseModel, ConfigDict, model_serializer

from ..capabilities import BROWSER_ENGINES, engineer_for
from .adapters import get_runtime
from .roles import Role


def validate_runtime_mode(runtime: str, mode: str):
    contract = get_runtime(runtime).contract
    if mode not in contract.modes:
        raise ValueError(f"{contract.label} 运行时仅支持单智能体模式")


def validate_runtime_limits(runtime, permission_mode, max_tokens, *, stage_limited=False):
    adapter = get_runtime(runtime)
    contract = adapter.contract
    if permission_mode not in contract.permissions:
        raise ValueError(adapter.permission_error or
                         f"{contract.label} 暂不支持若境逐工具审批，请切换为自动或完全访问权限")
    if max_tokens and not contract.run_budget:
        reason = "" if adapter.reports_usage else "未提供可核算的 Token 用量，"
        raise ValueError(f"{contract.label} {reason}无法强制执行若境的 Token 总上限，请调整运行预算")
    if stage_limited and not contract.run_budget:
        raise ValueError(f"{contract.label} 无法强制执行阶段 Token 上限")


class GenerationOptions(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    image: bool = True
    model3d: bool = True
    sfx: bool | None = None
    music: bool | None = None
    tts: bool | None = None
    video: bool | None = None

    @model_serializer(mode="wrap")
    def _compact(self, handler):
        return {key: value for key, value in handler(self).items() if value is not None}


def expert_generation_tools(role: Role, options: dict | None) -> tuple[str, ...]:
    if role.id.endswith("_engineer") and options is not None:
        return ("generate_image", "prepare_sprite", "generate_3d_model", "rig_and_animate")
    return ()


def generation_allows_tool(options: dict | None, name: str) -> bool:
    options = options or {}
    if name == "generate_image":
        return options.get("image", True)
    if name in {"generate_3d_model", "rig_and_animate"}:
        return options.get("model3d", True)
    if name == "generate_game_audio":
        return not (options.get("sfx") is False and options.get("music") is False)
    if name == "generate_speech":
        return options.get("tts") is not False
    if name == "generate_video":
        return options.get("video") is not False
    return True


def generation_prompt(options: dict | None) -> str:
    if options is None:
        return ""
    lines = [
        "# 用户选择的生成能力",
        f"AI 图片生成：{'允许按需使用' if options.get('image', True) else '关闭，不调用图片生成服务'}。",
        f"AI 3D 生成与云端绑骨：{'允许按需使用' if options.get('model3d', True) else '关闭，不调用生成式 3D 或云端绑骨'}。",
    ]
    extra = (
        ("sfx", "AI 音效生成", "关闭，改用本地素材或程序化合成"),
        ("music", "AI 音乐生成", "关闭，改用本地素材或程序化配乐"),
        ("tts", "AI 语音合成", "关闭，不调用语音合成服务"),
        ("video", "AI 视频生成", "关闭，不调用视频生成服务"),
    )
    for key, label, disabled_text in extra:
        if key in options and options[key] is not None:
            lines.append(f"{label}：{'允许按需使用' if options[key] else disabled_text}。")
    lines.append("允许不代表服务已配置，使用前核对可用能力；关闭时使用已有资产或所选引擎的原生制作能力。")
    return "\n".join(lines)


AGENT_PROMPT = """你是若境的创作智能体。你独立完成用户需要的设计、资产、代码、调试与自测。
先读取工程现状和相关源码，沿用已有成果，按需求的最小充分范围推进。
新游戏先让一个值得重复的玩家动作成立：看见什么、做何选择、听见或看见什么结果；先做能玩的片段再扩内容。解谜看线索能否推出规则，叙事看决定在后续哪一幕得到回应。局部修改只调整指定体验；单项资产和展示不附加玩法。
游戏工程、场景和交互使用当前项目引擎；资产的制作方式由本次制作设置决定。
按用户的制作方式和生成开关选择工具；启用生成服务时可自行生成并导入资产，无需交给其他角色。
直接执行制作，不创建专家任务，不委派子智能体，不等待其他角色交接，也不为协作额外编写文档。
完成修改后自行校验和运行；网页交互用 play_game 检查，需要时 review_playtest 检查截图，修复功能错误与 blocker/major 视觉缺陷。双端试玩已通过且视觉评审无 blocker/major 问题时，至多做一轮局部打磨并复验，随后直接提交交付总结，把 minor/suggestion 留给创作者。
网页需求包含手机操作时，分别用 desktop 和 mobile 实际输入；手机按住方向控件后断言玩家位置变化，不能把时间下降当作移动成功。按钮有尺寸不代表可见，先检查 controls 的祖先透明度、pointer_events 和点击命中，再核查事件监听。
读取文件后使用当前版本编辑，避免覆盖用户改动。缺少影响方向的决定时使用 ask_user。
最终说明实际完成的内容、文件、验证结果和未验证项；服务缺失或运行失败时如实报告，不以文字代替交付。
"""


def creator_role(roles: dict[str, Role], engine: str) -> Role:
    """Assemble one maker's tools without loading any expert's persona or task graph."""
    sources = [engineer_for(engine), "artist", "modeler"]
    excluded = {"submit_plan", "delegate_task", "report_qa", "report_experience", "report_peer_review", "read_notes", "post_note"}
    tools = list(dict.fromkeys(tool for identity in sources for tool in roles[identity].tools if tool not in excluded))
    if "sound_designer" in roles:
        for tool in ("generate_speech", "generate_game_audio"):
            if tool in roles["sound_designer"].tools and tool not in tools:
                tools.append(tool)
    tools.extend(tool for tool in ("search_game_assets", "reuse_project_asset") if tool not in tools)
    if engine == "web":
        tools.extend(tool for tool in ("import_game_asset", "generate_game_audio", "save_production_contract",
                                       "check_production_quality") if tool not in tools)
    return Role(id="agent", name="创作智能体", title="单智能体创作", description="独立制作与自测",
                tools=tools, prompt=AGENT_PROMPT, color="#8b9bb4")


def selected_roles(run: dict) -> set[str] | None:
    value = run.get("expert_roles")
    return set(value) if value is not None else None


def assignable_experts(roles: dict[str, Role], engine: str, route: str = "auto", *,
                       expert_roles: list[str] | None = None, profile: dict | None = None) -> list[Role]:
    members = expert_roles
    if members is None and profile:
        members = [member["role"] for member in profile["members"]]
    return [role for role in roles.values() if role.id not in {"producer", "agent"}
            and (not role.engines or engine in role.engines)
            and (role.id != "playtester" or engine in BROWSER_ENGINES)
            and (role.id != "modeler" or route != "html")
            and (members is None or role.id in members)]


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
