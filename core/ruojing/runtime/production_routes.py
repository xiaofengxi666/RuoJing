"""User-selected production methods, independent of task/workflow selection."""
from typing import Literal

ProductionRoute = Literal["auto", "engine", "html", "blender"]

ROUTE_PROMPTS = {
    "engine": (
        "# 用户锁定的制作方式：项目引擎内制作\n"
        "直接使用当前项目引擎的场景、几何、材质、代码和原生工具完成制作与建模。"
        "例如 Unreal 项目使用 Unreal，不另建 Web、Godot、Unity 工程，不使用 Blender。"
        "AI 图片与 AI 3D 生成独立遵循用户开关，允许时可生成资产并导入当前引擎。"
        "能力不足或工具链缺失时明确报告，不自行切换引擎或建模工具。"
    ),
    "html": (
        "# 用户锁定的制作方式：HTML 程序化\n"
        "全程使用 HTML/CSS/JavaScript；有 3D 需求时，在浏览器中用本地 Three.js 网格、曲线、曲面、材质和着色器建模。"
        "建模由网页工程师完成，不安排 Blender 建模师，不调用 Blender、图像生成、生成式 3D、云端绑骨或外部 MCP 代做。"
        "参考图用于观察造型、配色和细节，不能把参考图贴片当作可 360° 查看的人物。"
        "新增 3D 模型通过代码构造并接入网页，不以外部 GLB 或生成服务代替，也不能只交付模型缺失提示。"
        "高精度是质量目标，不代表用户授权切换工具。尽力程序化细化并如实报告差距，不能宣称未验证的高保真还原。"
        "本约束适用于规划、制作、补救、修复与验收，优先于角色的默认建模建议。"
    ),
    "blender": (
        "# 用户锁定的制作方式：Blender 建模\n"
        "3D 资产必须由 modeler 建模专家实际使用 Blender 制作、检查、导出 GLB 并导入工程，网页工程师负责展示与交互。"
        "使用 build_parametric_model 或已启用的 blender_rt_* 通道；精细角色优先实时建模、曲面与修改器。"
        "不调用 generate_3d_model 或云端绑骨替代 Blender，不用 Three.js 基础体代替应交付的 Blender 模型。"
        "Blender 未配置或实时通道不足以完成造型时明确说明缺少什么，保留已有成果，不静默切换路线或跳过必需模型。"
        "高精度目标仍须对照参考图检验，不能以基础体拼接冒充已完成的高保真角色。"
        "本约束适用于规划、制作、补救、修复与验收，优先于角色的默认生成式建模建议。"
    ),
}

HTML_EXTERNAL_TOOLS = frozenset({
    "generate_image", "generate_3d_model", "generate_video", "build_parametric_model", "rig_and_animate",
    "render_sprites", "review_model", "review_animation", "check_model_delivery", "mcp_list_tools", "mcp_call_tool",
})


def route_prompt(route: str) -> str:
    return ROUTE_PROMPTS.get(route, "")


def route_allows_tool(route: str, name: str) -> bool:
    if route == "engine":
        return name not in {"build_parametric_model", "render_sprites", "review_model", "review_animation"} and not name.startswith("blender_")
    if route == "html":
        return name not in HTML_EXTERNAL_TOOLS and not name.startswith("blender_")
    if route == "blender":
        return name not in {"generate_3d_model", "rig_and_animate", "mcp_list_tools", "mcp_call_tool"}
    return True


def route_task_error(route: str, task: dict) -> str:
    capabilities = set(task.get("requires_capabilities", []))
    has_mcp = any(cid.startswith("mcp:") for cid in capabilities)
    if route == "html" and (task["role"] == "modeler" or capabilities & {"image", "model3d", "blender", "video"} or has_mcp):
        return "HTML 程序化路线须由网页工程师通过代码建模，不可安排外部生成、MCP 或 Blender 任务"
    if route == "blender":
        if "model3d" in capabilities or has_mcp:
            return "Blender 路线不能依赖生成式 3D 或外部 MCP 服务，请安排 Blender 建模专家"
        if task["role"] == "modeler" and ("blender" not in capabilities or task.get("optional")):
            return "Blender 建模任务必须声明 requires_capabilities=['blender'] 且不可跳过"
    return ""


def blender_model_task(*, depends_on: list[str] | None = None) -> dict:
    return dict(id="model", role="modeler", title="Blender 建模与导出", depends_on=depends_on or [],
                requires_capabilities=["blender"], required_artifacts=["assets/models/scene.glb"],
                instructions=("先读取需求、现有文件与参考图；实际使用 Blender 建模，检查造型与网格后导出 GLB。"
                              "使用 build_parametric_model 或已启用的 blender_rt_*；高精度角色使用实时通道精修，"
                              "能力不足时如实报告，不切换到生成式 3D。用 import_asset 导入 assets/models/scene.glb，"
                              "记录资产 id、实际路径、尺度与原点，供工程师接入。"))


def blender_criterion() -> dict:
    return dict(id="blender_source", description="3D 模型经 Blender 实际制作并接入工程", method="source_review",
                procedure="检查成功的 Blender 建模或导出记录、assets/models/scene.glb 和模型引用；仅有计划、脚本或缺失提示不能通过。")
