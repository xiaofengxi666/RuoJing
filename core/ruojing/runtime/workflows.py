"""Small deterministic web workflows and explicit capability requirements."""
from ..acceptance import normalize_contract
from .production_routes import blender_criterion, blender_model_task, route_prompt

CAPABILITY_LABELS = {"image": "图像生成", "model3d": "生成式 3D", "blender": "Blender"}


def direct_plan(project: dict, prompt: str, *, presentation: bool, production_route: str = "auto",
                modifying: bool = False) -> dict:
    """Skip documentation handoffs, while retaining implementation and evidence gates.

    modifying 表示工程已有文件（导入的目录或之前运行的成果）：只做局部修改，不重写整站。
    """
    scope = "presentation" if presentation else "increment" if project.get("source") == "existing" else "game"
    instructions = (
        "直接完成用户要求的网页。先 read_project、查看现有文件和资产，再实现并自测。"
        "由你负责设计取舍、程序化美术、交互和适配；不要求新建 GDD.md 或 ARCHITECTURE.md 才能开工，已有文档仍须遵循。"
        "3D 优先复用 vendor/three 的本地 importmap、GLTFLoader 与 OrbitControls，禁止 CDN。"
        "缺少可选外部素材时使用代码绘制或现有资产，并记录替代方式。"
        "完成后依次 engine_validate、engine_run、read_runtime_errors，使用 play_game 实际操作并检查截图，修复问题后重测。"
        "提供 window.__ruojingInspect() 只读状态，保留相关已有行为；不能把脚手架或占位按钮当成交付。"
    )
    if production_route == "auto":
        instructions += ("优先导入现有图片/GLB；允许用 Three.js 网格、曲线和材质制作风格化角色，须如实标注程序化建模。"
                         "若用户明确要求真实 GLB、图生 3D 或高保真还原，不能用程序化角色或图片假装达成；说明缺项并保留可运行页面。")
    instructions += ("本次仅展示页面，不添加玩法、敌人、结算或音效。落实用户要求的旋转、缩放、灯光和手机触控。"
                     if presentation else
                     # 与制作人规划的「局部修改不要规划为重做整个游戏」一致：已有工程只改需求涉及的部分。
                     "这是已有工程：只修改需求涉及的代码，用 edit_file 局部修改，不重写整个文件或整站，"
                     "不新增需求以外的玩法、音效、美术重做或文件；保留其余行为并做回归。"
                     if scope == "increment" or modifying else "先做玩家第一次能主动做决定的片段，让输入、反馈和下一次选择接得上；"
                     "再扩成需求中的核心循环与适用的开始/结算/重开，支持桌面和手机。")
    criteria = [
        dict(id="requirements", description="页面实现原始需求并说明资产来源与未完成边界", method="source_review",
             procedure="读取入口及相关实现，对照用户需求逐项检查；脚手架、占位按钮或缺失的必需模型不得通过。"),
        dict(id="validate", description="当前工程校验通过", method="engine_validate", procedure="运行 engine_validate，确认无语法和本地资源错误。"),
        dict(id="run", description="当前页面可以运行", method="engine_run", procedure="运行 engine_run，读取运行错误并确认无错误。"),
        dict(id="interaction", description="需求中的交互和适配在桌面与手机上实际可用", method="playtest",
             procedure=("操作页面的主要控件，3D 展示测试旋转、缩放和灯光；用真实只读状态断言并查看桌面/手机截图。"
                        if presentation else "实际完成需求中的开始、控制、进展、结算和重开；用真实状态断言，查看桌面/手机截图。")),
    ]
    if scope == "increment":
        criteria.append(dict(id="regression", description="相关已有行为保持可用", method="playtest", regression=True,
                             procedure="修改前先识别关联的正常行为，修改后在桌面与手机按原操作回归并记录真实状态。"))
    contract = dict(goal=prompt[:2000], scope=scope, criteria=criteria)
    if production_route != "auto":
        instructions += "\n" + route_prompt(production_route)
    if production_route == "blender":
        instructions += "加载建模专家导入的 assets/models/scene.glb，不用程序化占位模型代替。"
        criteria.append(blender_criterion())
    elif production_route == "html":
        criteria.append(dict(id="html_source", description="网页与新增美术由 HTML/CSS/JS 程序化实现",
                             method="source_review", procedure="读取入口与程序化美术代码；有 3D 需求时核验几何、曲面、材质的真实构造及页面接入，不能仅有缺失提示或参考图贴片。"))
    if presentation:
        contract["web_coverage"] = {"devices": ["desktop", "mobile"], "areas": ["controls", "layout"]}
    return dict(summary=("Blender 建模 → 网页展示 → 实际交互与最终验收" if production_route == "blender"
                         else "快速直出：网页工程师直接实现、自测，再进行实际交互与最终验收"), tasks=[
        *([blender_model_task()] if production_route == "blender" else []),
        dict(id="build", role="web_engineer", title="直接制作网页", instructions=instructions,
             depends_on=["model"] if production_route == "blender" else [],
             required_artifacts=["index.html", "style.css", "src/main.js"]),
    ], acceptance=normalize_contract(contract, project["engine"]))
