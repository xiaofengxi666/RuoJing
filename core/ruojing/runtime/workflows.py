"""Request classification, deterministic production plans, and their acceptance criteria."""
import re

from ..acceptance import fallback_contract, normalize_contract
from ..capabilities import CAPABILITY_LABELS, engineer_for
from .production_routes import blender_criterion, blender_model_task, route_prompt


_WEB_PLANNING_SIGNALS = re.compile(
    r"(?<!第)(?:多|若干|[两二三四五六七八九十百]+|[2-9]|\d{2,})\s*(?:个|道)?\s*(?:关卡|关(?!闭|注|系)|场景联动)"
    r"|\b(?:multi|two|three|four|[2-9]|\d{2,})[- ](?:levels?|stages?)\b"
    r"|跨系统|多系统联动|组合结算|卡牌连锁|复杂规则|资产联动|\bcross[- ]system\b", re.I)


def needs_web_planning(prompt: str) -> bool:
    """Detect explicitly requested scope, ignoring references to existing or excluded features."""
    for clause in re.split(r"[。！？；;，,\n]", prompt.casefold()):
        if re.match(r"\s*(?:只|仅)?(?:修复|修正|调整|微调|重命名|修一下|fix\b|rename\b|tweak\b)", clause):
            continue
        for signal in _WEB_PLANNING_SIGNALS.finditer(clause):
            prefix = clause[:signal.start()]
            if re.search(r"(?:不需要|无需|不要|不做|不改|已有|现有|仅调整|只改|只修|仅修改|"
                         r"\b(?:existing|without|skip|only fix|only change)\b)[^，。；]{0,16}$", prefix):
                continue
            return True
    return False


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


def engine_plan(project: dict, prompt: str) -> dict:
    if project["engine"] == "web":
        return direct_plan(project, prompt, presentation=is_presentation_request(prompt), production_route="engine")
    return dict(summary="项目引擎内制作与自测", tasks=[
        dict(id="build", role=engineer_for(project["engine"]), title="引擎内制作与自测", depends_on=[],
             instructions=prompt + "\n在当前项目引擎内完成必要的设计、场景、模型和代码；"
             "生成能力按用户开关使用，完成后自行校验和运行。"),
    ], acceptance=fallback_contract(prompt, project["engine"]))


def default_plan(project: dict, prompt: str, *, production=None) -> dict:
    engineer = engineer_for(project["engine"])
    if is_model_asset_request(prompt):
        return model_asset_plan(project, prompt)
    if project["engine"] in {"wechat", "android"}:
        wechat_preview = (" 微信小游戏校验源码后，需真机验收时导出 target=preview，交给创作者扫码。"
                          if project["engine"] == "wechat" else "")
        return {"summary": "平台应用：需求与交互 → 平台工程实现 → 构建与设备验收", "tasks": [
            {"id": "design", "role": "designer", "title": "需求与页面交互", "depends_on": [],
             "instructions": f"按用户目标在 GDD.md 记录应用页面、功能、导航、输入反馈与验收步骤；需要游戏时再规划玩法。需求：{prompt}",
             "required_artifacts": ["GDD.md"]},
            {"id": "build", "role": engineer, "title": "实现平台工程", "depends_on": ["design"],
             "instructions": "阅读 GDD 和平台指南，用 engine_detect 检测工具链，按需求修改平台源码并执行校验。"
                             "按需调用素材能力；环境缺失时写明具体缺失项，可先导出源码供用户打开。" + wechat_preview},
            {"id": "qa", "role": "qa", "title": "构建与设备验收", "depends_on": ["build"],
             "instructions": "对照需求执行平台校验与运行，检查日志和截图并提交 report_qa；区分源码检查、编译、打开工具和运行。"
                             "无设备或未登录时明确标记尚未验证，完整交互仍需逐项复核。"}]}
    if project["engine"] == "dsl":
        return {"summary": "DSL 游戏：dsl 工程师编写 .rj 源码 → 编译试玩 → QA 验收", "tasks": [
            {"id": "build", "role": "dsl_engineer", "title": "DSL 编写与编译自测", "depends_on": [],
             "instructions": f"按照系统提示中的 DSL 语言参考写 .rj 源文件（write_file），"
                             f"dsl_check 至无错误，engine_run 编译并浏览器冒烟通过后完成：{prompt}",
             "required_artifacts": ["main.rj"]},
            {"id": "qa", "role": "qa", "title": "试玩与验收", "depends_on": ["build"],
             "instructions": "engine_validate 编译与静态检查通过、engine_run 浏览器冒烟通过；play_game 实际试玩核心循环，"
                             "需要画面证据时 review_playtest；区分编译诊断与运行时错误，提交 report_qa。"}]}
    if project["engine"] == "web":
        plan = {"summary": "网页游戏：玩法与视觉设计 → 音效制作 → 完整实现 → 按所选质量打磨与验收", "tasks": [
            {"id": "design", "role": "designer", "title": "玩法与视觉设计", "depends_on": [],
             "instructions": f"根据需求与本次质量标准编写 GDD.md，包含核心循环、操作、胜负、视觉规范、难度与验收清单：{prompt}",
             "required_artifacts": ["GDD.md"]},
            {"id": "audio", "role": "sound_designer", "title": "音效设计与制作", "depends_on": ["design"],
             "instructions": "先读 GDD 和现有音频模块，在 src/audio.js 中制作与玩法匹配的 WebAudio 合成音效，"
                             "在 AUDIO.md 说明事件接口、音量/静音、用户交互解锁、失败降级与暂停/重开处理。"
                             "只负责音频模块，交由工程师接入玩法；用户要求静音时保留无声接口并说明。",
             "required_artifacts": ["src/audio.js", "AUDIO.md"]},
            {"id": "build", "role": engineer, "title": "实现完整网页游戏", "depends_on": ["design", "audio"],
             "instructions": "先读 GDD 和现有代码，实现需求中的玩法。先复用已导入资产并查项目与内置素材库，"
                             "仍缺少且无已配置的图像或建模服务时才用程序化美术，并在 README 写明哪些素材为程序化及原因。按 AUDIO.md 接入音效模块与静音控制。"
                             "完成键盘/触控、开始/结算/重开、暂停与适配，自测并修复。",
             "required_artifacts": ["index.html", "src/main.js", "style.css"]},
            {"id": "qa", "role": "qa", "title": "质量与可玩性验收", "depends_on": ["build"],
             "instructions": "对照本次质量标准、用户需求与 GDD 检查工程，执行校验和运行，读取错误并提交 report_qa。"}]}
        if production:
            design, audio, build, qa = plan["tasks"]
            design["instructions"] += "先确定可玩的代表片段、P0 素材槽；成品档位按说明提供 STYLE.md、设计契约与断言 ID。"
            audio["instructions"] = ("写 src/audio.js 和 AUDIO.md，导出可由玩法调用的 createAudio()。音乐和音效槽已配置时用 generate_game_audio 补齐，"
                "失败记录原因并用共享模块的 WebAudio。静音按用户要求执行。"
                "把两路音频挂到同一个静音控制，约定事件与初始化接口。")
            build["depends_on"] = ["design"]
            build["instructions"] = ("先用已有素材与共享模块完成可玩代表片段。遵循 GDD、STYLE、参数、资产和试玩契约，"
                "从 assets 读取真实素材，导入 src/audio.js 的 createAudio()，音乐与事件音共用静音。"
                "音频和美术并行产出时先按约定路径编写加载逻辑。")
            if production["capabilities"].get("image"):
                plan["summary"] = "网页游戏：设计 → 美术、音频与玩法并行 → 一次接入 → 成品验收"
                plan["tasks"].insert(-1, dict(id="art", role="artist", title="制作玩法主素材", depends_on=["design"],
                    instructions="先查项目与 CC0 库。按 STYLE.md 的统一画风并行生成仍缺的主角、背景、目标和 UI 并导入 GDD 约定的路径。"))
                qa["depends_on"].append("art")
            qa["depends_on"].append("audio")
        return plan
    art = "modeler" if project["dimension"] == "3d" else "artist"
    return {"summary": "默认流程：策划 → 美术与音效 → 程序接入 → 测试", "tasks": [
        {"id": "design", "role": "designer", "title": "游戏设计文档", "depends_on": [],
         "instructions": f"根据需求编写 GDD.md：{prompt}", "required_artifacts": ["GDD.md"]},
        {"id": "art", "role": art, "title": "美术资产", "depends_on": ["design"],
         "instructions": "按 GDD 资产清单制作资产并导入工程。"},
        {"id": "audio", "role": "sound_designer", "title": "音效设计与制作", "depends_on": ["design"],
         "instructions": "按 GDD 和当前引擎制作独立音频模块，复用真实本地音频资产或引擎支持的程序化合成。"
                         "在 AUDIO.md 记录实际产出、事件接口、音量/静音、暂停与重开处理，交给工程师接入；"
                         "用户要求静音时说明无声方案。", "required_artifacts": ["AUDIO.md"]},
        {"id": "build", "role": engineer, "title": "实现游戏", "depends_on": ["design", "art", "audio"],
         "instructions": "按 GDD 实现完整可玩的游戏，按 AUDIO.md 接入音效与静音控制，并通过引擎校验。"},
        {"id": "qa", "role": "qa", "title": "测试验收", "depends_on": ["build"],
         "instructions": "运行并对照 GDD 测试，提交测试结论。"}]}


def is_model_asset_request(prompt: str) -> bool:
    """Detect an asset/viewer request before applying the full game template.

    This is deliberately conservative: only explicit model/character terms trigger it,
    and game/玩法 terms keep the normal production workflow.
    """
    text = prompt.casefold()
    asset_terms = ("3d模型", "3d 模型", "3d 建模", "3d建模", "角色模型", "人物模型", "角色建模",
                   "人物建模", "模型资产", "建模资产", "参考图", "glb", "gltf")
    game_terms = ("小游戏", "完整游戏", "玩法", "关卡", "战斗", "敌人", "通关", "得分")
    return any(term in text for term in asset_terms) and not any(_positive_term(text, term) for term in game_terms)


def _positive_term(text: str, term: str) -> bool:
    """Match a term unless it is explicitly negated in the nearby Chinese text."""
    negative = ("不需要", "无需", "不要", "不含", "没有", "无")
    start = 0
    while (index := text.find(term, start)) != -1:
        prefix = text[max(0, index - 6):index]
        if not any(marker in prefix for marker in negative):
            return True
        start = index + len(term)
    return False


def requires_reference_model(prompt: str) -> bool:
    text = prompt.casefold()
    return any(_positive_term(text, term) for term in
               ("高保真", "高精度", "真实glb", "真实 glb", "图生3d", "图生 3d", "image-to-3d", "生成式 3d", "生成式3d"))


def _is_html_viewer_request(prompt: str) -> bool:
    text = prompt.casefold()
    return any(term in text for term in ("html", "web", "网页", "three.js", "threejs", "浏览器"))


def is_presentation_request(prompt: str) -> bool:
    text = prompt.casefold()
    game_terms = ("小游戏", "完整游戏", "网页游戏", "html游戏", "html 游戏", "玩法", "关卡", "战斗", "敌人", "通关", "得分")
    return (any(term in text for term in ("展示", "展厅", "查看器", "viewer", "落地页", "网站", "官网", "页面", "网页", "html"))
            and not any(_positive_term(text, term) for term in game_terms))


def model_asset_plan(project: dict, prompt: str) -> dict:
    """Small, explicit plan for a model and an optional HTML viewer."""
    html_requested = project["engine"] == "web" and _is_html_viewer_request(prompt)
    tasks = [{
        "id": "model",
        "role": "modeler",
        "title": "参考图角色模型",
        "depends_on": [],
        "requires_capabilities": ["model3d"],
        "instructions": (
            "只制作用户要求的角色 3D 资产，不创建游戏、音效或 Blender 参数化低模。先 list_assets 找到用户参考图，"
            "优先调用 generate_3d_model 的 image_asset_id 生成带贴图的人形 GLB，完成后 review_model 并 import_asset。"
            "若 Tripo/Meshy/混元 3D 均未配置，必须明确报告阻塞并停止，不得用 box/cylinder 等基础体冒充参考图角色。"
        ),
    }]
    if html_requested:
        tasks.append({
            "id": "viewer",
            "role": "web_engineer",
            "title": "HTML 3D 展示",
            "depends_on": ["model"],
            "instructions": (
                "只实现 HTML/Three.js 的角色展示页：加载上游导入的 GLB，提供旋转、缩放、响应式相机与灯光。"
                "不得安排音频、完整游戏玩法或 Blender；若上游模型未交付，保留清晰错误状态并报告，不用方块占位物冒充成品。"
            ),
            "required_artifacts": ["index.html"],
        })
    return {
        "summary": "角色 3D 资产与网页展示（不含音效和完整游戏流程）",
        "tasks": tasks,
        "acceptance": {
            "goal": prompt[:2000],
            "scope": "presentation" if html_requested else "asset",
            "criteria": [
                {"id": "asset_source", "description": "模型使用参考图生成或导入真实角色 GLB",
                 "method": "source_review", "procedure": "检查模型任务实际读取参考图并调用生成式 3D 或导入真实 GLB；不得用基础体拼块代替。"},
                *([{"id": "html_viewer", "description": "HTML 页面加载真实角色模型并可交互查看",
                    "method": "source_review", "procedure": "检查 index.html 与 Three.js 入口加载上游 GLB，并提供旋转和缩放交互。"}]
                  if html_requested else []),
                {"id": "visual_quality", "description": "角色外观与用户参考图的相似度由人工确认",
                 "method": "human_review", "procedure": "人工对照参考图检查猫耳、发型、服装、斗篷、配色和面部细节。"},
            ],
        },
    }


def workflow_plan(project: dict, prompt: str, steps: list[str], production_route: str = "auto") -> dict:
    """Build a small deterministic plan from explicit user-selected steps."""
    selected = set(steps)
    if production_route == "blender" and "viewer" in selected:
        selected.add("model")
    tasks = []
    if "design" in selected:
        tasks.append({"id": "design", "role": "designer", "title": "设计规格",
                      "depends_on": [], "instructions": f"根据需求写清展示或游戏规格、资产路径和验收项：{prompt}",
                      "required_artifacts": ["GDD.md"]})
    if "model" in selected:
        if production_route == "engine":
            tasks.append(dict(id="model", role=engineer_for(project["engine"]), title="引擎内建模",
                              depends_on=["design"] if "design" in selected else [],
                              instructions="使用当前项目引擎的原生几何、场景、材质和代码制作用户要求的模型。"
                              "不使用 Blender；生成服务按用户开关选择，结果实际接入当前项目。"))
        elif production_route == "html":
            tasks.append(dict(id="model", role="web_engineer", title="HTML 程序化建模",
                              depends_on=["design"] if "design" in selected else [],
                              instructions="对照参考图用本地 Three.js 编写 src/model.js，导出 createModel() 返回可渲染的 Object3D。"
                                           "细化几何、曲面和材质，交接接口、尺寸与朝向；不调用外部建模服务。",
                              required_artifacts=["src/model.js"]))
        elif production_route == "blender":
            tasks.append(blender_model_task(depends_on=["design"] if "design" in selected else []))
        else:
            tasks.append({"id": "model", "role": "modeler", "title": "3D 模型资产",
                          "depends_on": ["design"] if "design" in selected else [],
                          "requires_capabilities": ["model3d"],
                          "instructions": "读取用户参考图并调用生成式 3D 服务生成真实 GLB；服务未配置时报告阻塞，不得用基础体冒充角色。"})
    if "viewer" in selected:
        viewer_deps = ["model"] if "model" in selected else (["design"] if "design" in selected else [])
        native = production_route == "engine" and project["engine"] != "web"
        tasks.append({"id": "viewer", "role": engineer_for(project["engine"]) if native else "web_engineer",
                      "title": "引擎内展示与交互" if native else "HTML 3D 展示",
                      "depends_on": viewer_deps,
                      "instructions": ("在当前项目引擎内实现展示、相机、光照和用户要求的交互，不创建其他引擎的工程。" if native else
                                       "交付 HTML/Three.js 展示页，按需求提供旋转、缩放、光照与触控。"
                                       + ("复用 src/model.js 的 createModel()；若未安排建模步骤则自行编写程序化模型，不依赖 GLB。"
                                          if production_route == "html" else
                                          "加载 Blender 专家导入的 assets/models/scene.glb。" if production_route == "blender" else
                                          "复用已有 GLB；没有资产时用程序化模型并如实说明质量差距，不能仅交付缺失提示。")),
                      "required_artifacts": [] if native else ["index.html"]})
    if "audio" in selected:
        tasks.append({"id": "audio", "role": "sound_designer", "title": "音频模块",
                      "depends_on": ["design"] if "design" in selected else [],
                      "instructions": "按需求制作可选音频模块；用户未要求声音时不应选择此项。",
                      "required_artifacts": ["AUDIO.md"]})
    scope = "presentation" if "viewer" in selected else "asset"
    criteria = []
    for task in tasks:
        if task["id"] == "design":
            criteria.append({"id": "design_artifact", "description": "设计规格已写入工程", "method": "source_review",
                             "procedure": "读取 GDD.md，确认包含本次需求的范围、资产和验收说明。"})
        elif task["id"] == "model":
            criteria.append(blender_criterion() if production_route == "blender" else
                            {"id": "model_artifact", "description": "模型已按所选方式实际交付", "method": "source_review",
                             "procedure": ("读取 src/model.js，核验真实几何与材质构造、createModel() 接口及参考图细节。"
                                           if production_route == "html" else
                                           "检查当前引擎的场景、几何与材质实现，核验模型实际接入工程。" if production_route == "engine" else
                                           "检查真实参考图与生成的 GLB；仅报告服务缺失不算交付。")})
        elif task["id"] == "viewer":
            criteria.append({"id": "viewer_artifact", "description": "当前引擎的展示已交付", "method": "source_review",
                             "procedure": "检查当前引擎的展示实现，核验模型、相机、光照和交互。" if production_route == "engine" and project["engine"] != "web" else
                             "读取 index.html 及其入口文件，确认页面包含模型加载、旋转、缩放和灯光控制。"})
        elif task["id"] == "audio":
            criteria.append({"id": "audio_artifact", "description": "音频模块已交付", "method": "source_review",
                             "procedure": "读取 AUDIO.md 和音频入口，确认事件接口与静音降级说明。"})
    acceptance = {"goal": prompt[:2000], "scope": scope, "criteria": criteria}
    if "viewer" in selected and project["engine"] == "web":
        checks = direct_plan(project, prompt, presentation=True, production_route=production_route)["acceptance"]
        known = {c["id"] for c in criteria}
        criteria.extend(c for c in checks["criteria"] if c["id"] not in known)
        acceptance["web_coverage"] = checks["web_coverage"]
    return {"summary": "按用户选择的制作流程执行：" + "、".join(t["title"] for t in tasks),
            "tasks": tasks, "acceptance": acceptance}
