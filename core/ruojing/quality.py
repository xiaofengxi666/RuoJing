"""Versioned production targets, captured per run rather than read from mutable preferences."""
from typing import Literal

Quality = Literal["low", "medium", "high", "very_high", "maximum", "ultra"]

PROFILES = {
    "ultra": {
        "label": "Ultra · 全流程精修", "step_cap": 100, "fix_cap": 5, "polish": True,
        "target": "精修本次要求的整条可玩路线，统一关键场景、角色、动画、音画反馈与转场的质量。"
                  "用目标设备试玩发行构建，覆盖开场、关键交互、高负载场景与结算。"
                  "记录设备、画面设置、帧时间和加载耗时，交付实机截图与测试记录。",
        "polish_focus": "沿本次指定的可玩路线核对各关键场景和转场，检查运动中的细节、操作反馈与音画同步。"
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


def quality_snapshot(quality: str, settings, *, stage: str | None = None, dimension: str | None = None) -> dict:
    if quality not in PROFILES:
        raise ValueError("制作质量须为 medium、high、very_high、maximum、ultra 或旧版 low")
    profile = PROFILES[quality]
    snapshot = {"id": quality, "version": 1, "label": profile["label"], "target": profile["target"],
            "polish": profile["polish"],
            "max_steps": min(int(settings.get("agent.max_steps", 24)), profile["step_cap"]),
            "max_fix_rounds": min(int(settings.get("agent.max_fix_rounds", 2)), profile["fix_cap"])}
    if stage == "prototype":
        presentation = {"ultra": "Ultra 级表现", "maximum": "最高表现", "very_high": "极高表现",
                        "high": "精细表现", "medium": "标准表现", "low": "简洁表现"}[quality]
        snapshot.update(version=2, polish=False, label=presentation + " · 验证玩法",
                        target="按本轮验证卡或用户要求完成最小可玩范围。使用" + presentation +
                        "，仅制作验证问题需要的画面与反馈，不扩展关卡数量、系统或独立打磨。")
    elif focus := profile.get("polish_focus"):
        snapshot.update(version=2, polish_focus=focus)
        if quality in {"maximum", "ultra"} and dimension == "3d":
            snapshot["target"] += SALTLINE_3D_TARGET
            snapshot["polish_focus"] += SALTLINE_3D_TARGET
    return snapshot


def quality_prompt(profile: dict) -> str:
    return (f"# 本次网页游戏制作质量：{profile['label']}\n{profile['target']}\n"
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
