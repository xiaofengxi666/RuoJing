"""Versioned production targets, captured per run rather than read from mutable preferences."""
from typing import Literal

Quality = Literal["low", "medium", "high", "very_high", "maximum", "ultra"]

WEB_STEPS = {"low": 12, "medium": 20, "high": 40, "very_high": 48, "maximum": 56, "ultra": 64}
BASE_GATES = ("scaffold", "input", "tuning")
STANDARD_GATES = (*BASE_GATES, "mobile_hud", "touch_targets", "audio")
HIGH_GATES = (*STANDARD_GATES, "feedback", "visual", "design", "assets", "performance")
# The maker chooses how to draw, tune and package the game. The engine and
# both input routes are independently required by the gameplay contract.
FREE_GATES = ("scaffold", "input")

PROFILES = {
    "ultra": {
        "label": "Ultra · 全流程精修", "step_cap": 100, "fix_cap": 5, "polish": True,
        "target": "精修本次要求的整条可玩路线，统一关键场景、角色、动画、音画反馈与转场的质量。"
                  "成品完成度以《Small Magic》为参考，对标它的制作密度与收尾程度；题材、画风和玩法按本次需求，素材与设计须原创。"
                  "开场有主视觉、标题字和随真实加载推进的进度，就绪后由玩家点击进入。"
                  "标题、暂停、操作说明、设置与写明素材来源的制作名单共用一套字体、配色和动效，菜单打开时游戏画面退到背景。"
                  "HUD 图标与边框按题材专门制作，蓄力、冷却等状态直接显示在图标上，操作提示在上手后淡出。"
                  "同一动作的音效有多个变体并微调音高，环境声随地点分层，角色脚步随地面材质变化，"
                  "音乐与音效可分别开关，总输出加压缩限幅。"
                  "用目标设备试玩发行构建，覆盖开场、关键交互、高负载场景与结算。"
                  "记录设备、画面设置、帧时间和加载耗时，交付实机截图与测试记录。",
        "polish_focus": "沿本次指定的可玩路线核对各关键场景和转场，检查运动中的细节、操作反馈与音画同步。"
                        "对照《Small Magic》的完成度复看开场与加载、各级菜单的一致性、HUD 图标状态、"
                        "音效变体和环境声分层，补齐缺项。"
                        "在目标设备的发行构建中实测场景加载和高负载片段的帧时间，修复影响体验的问题后复测。",
    },
    "maximum": {
        "label": "最高 · 精修交付", "step_cap": 100, "fix_cap": 5, "polish": True,
        "target": "围绕用户指定的核心片段制作可发布的成品。确立美术基准，先做代表场景并在实际游戏镜头下复看，"
                  "精修关键资产、动画与音画节奏，再在目标设备的发行构建中测量帧时间、加载和高负载场景。"
                  "用同一代表路线记录主要光照、清晰度和运行开销，提供实机图和测试记录。",
        "polish_focus": "从开场、典型交互与高负载处各选一个镜头，核对美术基准和可读性。"
                        "在实际构建中走过对应片段，记录所用设备、视口与帧时间，修复影响阅读和操作的问题。",
    },
    "very_high": {
        "label": "极高 · 场景精修", "step_cap": 100, "fix_cap": 5, "polish": True,
        "target": "围绕核心场景精修专门制作的模型或插画、材质、角色动作、环境光、分层音效和关键特效。"
                  "用实机近景和运动镜头检查轮廓、接缝、接触阴影、动画过渡与命中反馈。"
                  "测实际场景的性能后再调整密度和渲染效果。",
        "polish_focus": "用近景、运动镜头和交互落点检查主要资产、动画过渡及音画同步，修复碰撞和轮廓遮挡。",
    },
    "high": {
        "label": "高 · 统一表现", "step_cap": 100, "fix_cap": 5, "polish": True,
        "target": "围绕一个核心玩法做精致成品。先确定统一的配色、字体层级、角色轮廓与场景风格；"
                  "制作有节奏变化的关卡或难度曲线、即时操作反馈、转场、粒子和可关闭音效。"
                  "加入独立体验打磨阶段，检查引导、碰撞公平性、可读性、触控手感和重玩价值；"
                  "功能与必需视觉验收通过后，可选样式微调最多一轮。"
                  "优先精修关键体验，禁止为了数量堆砌未完成系统。",
    },
    "medium": {
        "label": "标准 · 完整体验", "step_cap": 20, "fix_cap": 1, "polish": False,
        "target": "完成一个有统一视觉、清晰 HUD、基础音效与交互反馈的小游戏。"
                  "提供简单的难度递进或少量关卡，控制资源数量，优先玩法完成度。",
    },
    "low": {
        "label": "低 · 快速原型", "step_cap": 12, "fix_cap": 1, "polish": False,
        "target": "聚焦一个可验证的核心玩法，用少量程序化图形和单一场景快速实现。"
                  "减少内容与特效数量，但不能省略核心操作、目标、胜负判定与重开，也不能留下占位按钮。",
    },
}

SALTLINE_3D_TARGET = (
    "3D 画质以《Saltline》的几何细节、材质层次、光照和阴影为参考。为验收范围内的场景制作有层次的几何、接缝和构件，"
    "用原创资产及一致的 PBR 材质参数表现表面细节。实机检查方向光与接触阴影、法线或细节纹理、粗糙度变化，"
    "并控制高光与后期曝光。按场景需要使用反射和体积感，确保移动中看得清角色、目标与落脚点。"
)

SMALL_MAGIC_3D_TARGET = (
    "3D 画面以《Small Magic》的场景密度、光照和世界反馈为参考。地表用实例化植被或同等密度的细节铺满，"
    "近、中、远景分层，远处由大气雾和天空色收住。日光阴影跟随镜头覆盖可玩范围，角色与植被都投射并接收，"
    "色调映射后高光不溢出。植被随风摆动，角色经过、技能命中和爆炸会推开、点燃、击碎周围物体或留下痕迹，重开时复原。"
    "角色动作在待机、移动、跳跃、出招与受击之间平滑过渡，脚步与位移对得上。"
    "像素比封顶，目标设备上的高负载镜头保持稳定帧时间。"
)

REFERENCE_3D_TARGETS = {"maximum": SALTLINE_3D_TARGET, "ultra": SMALL_MAGIC_3D_TARGET}


def quality_snapshot(quality: str, settings, *, stage: str | None = None, dimension: str | None = None,
                     engine: str = "web") -> dict:
    if quality not in PROFILES:
        raise ValueError("制作质量须为 medium、high、very_high、maximum、ultra 或旧版 low")
    profile = PROFILES[quality]
    limit = int(settings.get("agent.max_steps", 0))
    auto = WEB_STEPS[quality] if engine == "web" and stage != "prototype" else 24
    snapshot = {"id": quality, "version": 1, "label": profile["label"], "target": profile["target"],
            "polish": profile["polish"],
            "max_steps": min(limit or auto, profile["step_cap"]),
            "max_fix_rounds": min(int(settings.get("agent.max_fix_rounds", 2)), profile["fix_cap"])}
    if stage == "prototype":
        presentation = {"ultra": "Ultra 级表现", "maximum": "最高表现", "very_high": "极高表现",
                        "high": "精细表现", "medium": "标准表现", "low": "简洁表现"}[quality]
        snapshot.update(version=2, polish=False, label=presentation + " · 验证玩法",
                        target="按本轮验证卡或用户要求完成最小可玩范围。使用" + presentation +
                        "，仅制作验证问题需要的画面与反馈，不扩展关卡数量、系统或独立打磨。")
    elif focus := profile.get("polish_focus"):
        snapshot.update(version=2, polish_focus=focus)
        if dimension == "3d" and (reference := REFERENCE_3D_TARGETS.get(quality)):
            snapshot["target"] += reference
            snapshot["polish_focus"] += reference
    if engine == "web":
        gates = (BASE_GATES if stage == "prototype" or quality == "low" else HIGH_GATES
                 if profile["polish"] else STANDARD_GATES)
        snapshot.update(version=3, step_source="explicit" if limit else "profile", gates=list(gates))
    return snapshot


def quality_prompt(profile: dict, *, full_game: bool = False) -> str:
    reference = profile.get("reference")
    example = ""
    if reference and reference.get("kind") == "example":
        example = (f"本轮提供可玩的 2D 游戏「{reference['name']}」作为参考。可用 "
                   'read_file(source="quality", path="README.md") 查看玩法与实机检查，路径 "." 可列出源码。'
                   "做完整游戏时，先把核心操作、玩家的取舍和即时反馈做到同一条可玩路线里，再增加关卡内容。"
                   "覆盖首次上手、难度变化和结算，查看这几个时刻的实机画面。"
                   "按用户题材选择合适的玩法和美术。原型与局部修改按本次范围使用相关部分。\n")
    elif reference:
        example = (f"本轮附有可运行的原创 Ultra 示例「{reference['name']}」。先用 "
                   'read_file(source="quality", path="README.md") 查看制作与验收方法，路径 "." 可列出源码。'
                   "按需求采用相关部分：开阔 3D 场景可复用草地和施法模块，其他题材可沿用镜头、音效和界面方法。"
                   "新建时已选择 Ultra 的 Web 3D 工程提供本地模块。原型与局部工作使用当前范围需要的部分。\n")
    production_brief = ""
    if full_game and profile["polish"]:
        production_brief = (
            "# 完整游戏的制作基准\n"
            "在本次需求是完整游戏时，在设计或制作任务中用几句话定下主视觉、主体与目标的轮廓、"
            "危险与安全的配色、HUD 的信息优先级，"
            "并说明玩家要反复做的动作如何用画面和声音回应。实现沿用这套约定。"
            "先把可复用或专门制作的关键资产放进实际镜头，看清主体、目标和危险后再扩展内容。"
            "资产可用本地绘制、程序化素材或引擎原生能力制作，按本轮选择使用已配置的生成服务。\n"
            "先做一条从首次上手到结算、可重开的完整路线，把难度变化和关键选择放进这条路线。"
            "打磨时用 play_game 真实操作并捕捉开场、关键动作反馈和结算，优先修复影响理解与操作的问题，再复走同一路线。"
            "可用时用 review_playtest 复看带标签的截图。视觉评审不可用时保留实机截图和功能证据，并记录未实测项。\n"
        )
    return (f"# 本次网页游戏制作质量：{profile['label']}\n{profile['target']}\n"
            + example + production_brief +
            "以下为新建完整小游戏的默认要求；有固定验收清单时，以清单的 scope、设备与流程为本次范围，"
            "局部修改、独立资产或演出按需求裁剪，不扩展为重做整款游戏；主观品质需人工评审。\n"
            "所有档位的交付底线：开始/操作说明 → 实际游玩 → 胜利或失败 → 可重复重开；"
            "键盘与触控可用，窗口缩放后不裁切关键界面，失焦自动暂停，恢复时不跳帧。"
            "高分存储失败和音频不可用时应能继续玩；资源不可用应有明确反馈或程序化替代。\n"
            "先阅读现有工程、GDD 和资产。复用已有内容，生成代码分模块、分次写入，避免单次输出截断。"
            "不得把脚手架演示当作用户要求的游戏交付。\n"
            "策划将当前档位落实为 GDD 中可核验的清单；程序实现后自测；QA 对照清单逐项检查，"
            "实际运行 engine_validate、engine_run 并读取运行错误。游戏体验官在最终 QA 前实际操作桌面和手机版本，"
            "验证开始、控制、进展、结算与重开并查看截图；修复后重新试玩。"
            "目标设备功能试玩与必需视觉项通过、仅剩 minor/suggestion 时优先直接交付；"
            "可选样式修改合并为最多一轮，复验后把剩余建议记入总结，不为其继续改版或申请整轮续跑。"
            "功能失败、blocker/major 或未通过的必需验收项仍须修复与复验。"
            "趣味性建议与未实测项目单独记录，不得编造验收结果。")
