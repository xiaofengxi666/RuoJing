"""Lifecycle and comparison evidence for configurable Agent strategies."""
from dataclasses import dataclass
from typing import Literal


@dataclass(frozen=True)
class AgentFeature:
    default: bool | int
    stage: Literal["开发中", "实验", "稳定", "弃用", "已移除"]
    evidence: str
    web_comparison: bool = True
    dsl_comparison: bool = False


AGENT_FEATURES = {
    "web_player_observer": AgentFeature(False, "实验", "Web 单智能体交付后，用一次隔离的视觉请求预测操作后果，与同版试玩核对。仅记录诊断，不参与验收"),
    "web_game_mind": AgentFeature(False, "实验", "高档原创二维 Web 首次制作时自动探索手机操作，按一份玩法路线生成交付材料并双端实测，保留全部成品检查"),
    "web_game_mind_draft": AgentFeature(False, "实验", "GameMind 自主起稿，模型先用读写、编辑和试玩四个工具创作，提交初稿后再接入完整工程检查和双端验收"),
    "web_game_mind_handoff": AgentFeature(True, "实验", "自主起稿交稿时标出仍可核对的文件与行数，对照交稿后只读请求数、用量和交付率"),
    "web_game_mind_motion": AgentFeature(True, "实验", "GameMind 非定时操作按转场进度分配四帧连拍，比较交接覆盖、误报和采样耗时"),
    "web_game_mind_art_guidance": AgentFeature(False, "实验", "GameMind 默认由模型自行决定画风、构图、界面和画法。开启后附加开工美术建议，实机看图和成品检查不变"),
    "web_game_mind_preview_guidance": AgentFeature(True, "稳定", "GameMind 首次试玩后给出美术建议。关闭后由模型自行判断画面，操作反馈、截图、节拍检查和交付要求保持不变"),
    "web_free_creation": AgentFeature(True, "稳定", "高档原创二维 Web 由 Agent 自主制作和试玩，后台按当前版本的工程、双端操作和截图验收，区分实测失败与缺少证据"),
    "web_creation_focus": AgentFeature(True, "稳定", "新建原创 2D Web 成品时精简指南和低频工具，聚焦局内画面、第一局和双端复验；比较首次试玩用量及成品质量"),
    "web_art_direction": AgentFeature(True, "稳定", "标准原创二维 Web 成品在开工前绘制两到三张构图小稿，独立选稿后只传入选主视觉，最多增加两次模型请求"),
    "web_playtest_polish": AgentFeature(True, "稳定", "单 Agent 复用 Web 试玩定位反馈、触控与 HUD 问题，跨版本对照同路线玩法轨迹；不增加浏览器页或评审调用"),
    "web_delivery_polish": AgentFeature(True, "稳定", "验收后有视觉弱项且预算足够时在副本精修 CSS、SVG 或场景绘制代码。双端复验无退化且目标提升时采用，GameMind 还须通过两次匿名换序比较"),
    "web_decision_probe": AgentFeature(True, "稳定", "单 Agent 对完整 Web 游戏试换关键操作、比较同回合通关收益，也可对照作者通关、随机乱序与挂机；不改变正式验收"),
    "web_decision_recheck": AgentFeature(True, "稳定", "玩法修改后按原输入复验首个反例一次；关闭仍保留首次反馈和最终双端验收"),
    "web_level_transfer": AgentFeature(True, "稳定", "多关 Web 游戏逐关照搬首关操作，区分首尾复用与连续通关，对照末关作者解和无输入；仅在 web_decision_probe 开启时生效"),
    "web_key_source_locations": AgentFeature(True, "稳定", "Web 按键断言失败时返回绑定位置和调用方；用 WASD 模块题对照修复读取和整轮用量"),
    "quality_report_preview": AgentFeature(True, "稳定", "成品检查归档时保留各状态数量、工程版本及待处理项。可比较归档回读次数和下一轮修复结果"),
    "tool_output_synopsis": AgentFeature(True, "稳定", "长工具输出归档时提取失败断言、日志位置和文件结构，对照回读页数、输入 Token 和交付率"),
    "task_continuity": AgentFeature(False, "实验", "当前专家可检索压缩前的任务历史并维护短便签，对照历史回读、输入 Token 与交付率"),
    "inspect_run_status": AgentFeature(False, "实验", "按需查询当前会话步数、上下文、Token 预算和未完成计划项，对照状态查询次数、步数与交付率"),
    "memory_hybrid": AgentFeature(False, "实验", "在项目记忆召回中综合来源、最近确认和实际引用频次，优先保护相关用户修正"),
    "memory_shadow": AgentFeature(False, "实验", "旁路比较项目记忆两种排序的入选差异，不改变当前采用的排序和模型输入"),
    "execution_plan": AgentFeature(False, "实验", "单智能体为跨模块需求维护步骤，比较独立试玩断言、耗时和返工"),
    "agent_goal_loop": AgentFeature(False, "实验", "原生单智能体完整 Web 游戏通过硬门禁后独立核对目标，比较目标评审、修复次数、Token 与交付率"),
    "on_demand_tools": AgentFeature(False, "实验", "可在相同任务、模型和预算下比较工具发现轮数、总输入与交付", dsl_comparison=True),
    "deferred_mcp_tools": AgentFeature(False, "实验", "按名称或用途加载 MCP 参数，对照首请求输入、目录输出、工具选择与交付；需在任务中配置 MCP"),
    "auto_direct_web": AgentFeature(False, "实验", "已有三轮真实配对，预算暂停和缺少规范使结论不完整"),
    "producer_handoff_review": AgentFeature(False, "实验", "对照跨岗位交接的问题发现时间、返工任务数和额外 Token"),
    "auto_permission_reviewer": AgentFeature(False, "实验", "Hard-wait拒绝；Clearable要求近期真实用户指令", web_comparison=False),
    "max_session_resumes": AgentFeature(0, "实验", "真实配对中两组均未触发续跑"),
    "session_resume_escalate_model": AgentFeature(False, "实验", "原会话续跑或容量失败升级时保留上下文原地切换更强模型，比较通过率、返工轮次与总 Token"),
    "directed_team_notes": AgentFeature(False, "实验", "团队笔记支持定向通知目标专家或任务，在步骤边界自动投递约定并唤醒等待中的专家"),
    "staged_run_workspace": AgentFeature(False, "实验", "非 Godot 工程在私有暂存副本中制作与试玩，全部验收通过后再原子发布到正式目录，避免失败运行污染现存可玩版本"),
    "max_replans": AgentFeature(1, "稳定", "待独立配对"),
    "max_continuations": AgentFeature(1, "稳定", "待独立配对"),
    "web_wrap_up_limits": AgentFeature(True, "稳定", "11-20 固定版本开启组 6/6 交付，6 次均未触发收尾提醒，节省量未知"),
    "reuse_regression_playtests": AgentFeature(True, "稳定", "复用同一运行中清单、工程版本、场景和产物一致的自动回归试玩，可配对比较浏览器执行次数"),
    "status_line": AgentFeature(False, "实验", "每步工具结果末尾附一行步数、上下文、用量、预算与耗时，只陈述事实。可配对比较预算暂停、请求数与交付，真实配对待完成"),
    "native_image_input": AgentFeature(True, "稳定", "自动识别当前制作模型的看图能力，手动声明优先。支持时直传最多 4 张图片，"
                                      "自由创作时无法直传的截图交给已配置的视觉模型复核。可比较视觉问题发现、返工轮次与输入 Token"),
    "window_scaled_limits": AgentFeature(False, "实验","按模型窗口放宽上下文字符预算和单条工具结果上限。可配对比较上下文裁剪次数、缓存命中、回读翻页与总用量，真实配对待完成"),
    "llm_compaction": AgentFeature(True, "稳定", "已有压缩与恢复回归，独立配对待完成", web_comparison=False),
    # 保留已移除的键以兼容旧设置和备份。
    "dsl_check_source_context": AgentFeature(False, "已移除", "受控修复省一次读取，真实复测中开关组仍先读文件，未证明节省", web_comparison=False),
    "dsl_check_full_source": AgentFeature(False, "已移除", "真实配对中全文与七行组均在首检同轮读一次文件，无差异", web_comparison=False),
    "dsl_deduplicate_source": AgentFeature(False, "已移除", "两次真实开启均未触发，仅历史回放减少数百字符", web_comparison=False),
    "dsl_headless_bots": AgentFeature(False, "已移除", "11-20 回放中 7 次历史试玩失败提前拦下 0 次；rjc bots 仍供画布与命令行使用", web_comparison=False),
}

REMOVED_AGENT_KEYS = frozenset(key for key, feature in AGENT_FEATURES.items() if feature.stage == "已移除")


def parse_agent_overrides(items, keys, *, baseline=None, require_change=True) -> dict:
    """解析 --compare-agent-setting 的 KEY=VALUE，按正式设置的类型与范围校验，避免实验开始后才发现参数无效。"""
    import copy
    from .config import DEFAULTS, validate_settings
    result = {}
    for item in items:
        key, sep, raw = item.partition("=")
        key, raw = key.strip(), raw.strip()
        if not sep or key not in keys:
            raise ValueError("--compare-agent-setting 须为 KEY=VALUE，KEY 可选 " + "、".join(keys))
        if key in result:
            raise ValueError(f"运行开关 {key} 重复")
        if isinstance(DEFAULTS["agent"][key], bool):
            if raw not in {"true", "false"}:
                raise ValueError(f"{key} 须为 true 或 false")
            result[key] = raw == "true"
        else:
            try:
                result[key] = int(raw)
            except ValueError:
                raise ValueError(f"{key} 须为整数") from None
    if result:
        data = copy.deepcopy(DEFAULTS)
        data["agent"].update(baseline or {})
        unchanged = all(data["agent"][key] == value for key, value in result.items())
        data["agent"].update(result)
        validate_settings(data)
        if require_change and unchanged:
            raise ValueError("运行开关与基线设置相同，没有可比较的差异")
    return result
