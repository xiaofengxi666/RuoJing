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
    "execution_plan": AgentFeature(False, "实验", "单智能体为跨模块需求维护步骤，比较独立试玩断言、耗时和返工"),
    "on_demand_tools": AgentFeature(False, "实验", "可在相同任务、模型和预算下比较工具发现轮数、总输入与交付", dsl_comparison=True),
    "auto_direct_web": AgentFeature(False, "实验", "已有三轮真实配对，预算暂停和缺少规范使结论不完整"),
    "producer_handoff_review": AgentFeature(False, "实验", "对照跨岗位交接的问题发现时间、返工任务数和额外 Token"),
    "max_session_resumes": AgentFeature(0, "实验", "真实配对中两组均未触发续跑"),
    "session_resume_escalate_model": AgentFeature(False, "实验", "原会话续跑或容量失败升级时保留上下文原地切换更强模型，比较通过率、返工轮次与总 Token"),
    "directed_team_notes": AgentFeature(False, "实验", "团队笔记支持定向通知目标专家或任务，在步骤边界自动投递约定并唤醒等待中的专家"),
    "staged_run_workspace": AgentFeature(False, "实验", "非 Godot 工程在私有暂存副本中制作与试玩，全部验收通过后再原子发布到正式目录，避免失败运行污染现存可玩版本"),
    "max_replans": AgentFeature(1, "稳定", "待独立配对"),
    "max_continuations": AgentFeature(1, "稳定", "待独立配对"),
    "web_wrap_up_limits": AgentFeature(True, "实验", "11-20 固定版本开启组 6/6 交付，6 次均未触发收尾提醒，节省量未知"),
    "reuse_regression_playtests": AgentFeature(True, "实验", "复用同一运行中清单、工程版本、场景和产物一致的自动回归试玩，可配对比较浏览器执行次数"),
    "status_line": AgentFeature(False, "实验", "每步工具结果末尾附一行步数、上下文、用量、预算与耗时，只陈述事实。可配对比较预算暂停、请求数与交付，真实配对待完成"),
    "native_image_input": AgentFeature(False, "实验", "主模型在能力表中声明支持图片时，view_image、blender_rt_see 把原图直接附给主专家，不经视觉模型代看。"
                                       "每次请求最多附最新 4 张；可配对比较视觉问题发现、返工轮次与输入 Token，真实配对待完成"),
    "window_scaled_limits": AgentFeature(False, "实验","按模型窗口放宽上下文字符预算和单条工具结果上限。可配对比较上下文裁剪次数、缓存命中、回读翻页与总用量，真实配对待完成"),
    "llm_compaction": AgentFeature(True, "稳定", "已有压缩与恢复回归，独立配对待完成", web_comparison=False),
    "dsl_check_source_context": AgentFeature(False, "实验", "受控修复省一次读取。统一编辑提示后，真实单步复测中开关组唯一有效响应仍读文件。整次用量待验证",
                                             web_comparison=False, dsl_comparison=True),
    "dsl_check_full_source": AgentFeature(False, "实验", "真实配对中仅一题双方修完，全文与七行组均在首检同轮读一次文件",
                                          web_comparison=False, dsl_comparison=True),
    "dsl_deduplicate_source": AgentFeature(False, "实验", "历史轨迹回放中七行和全文回执分别减少 453、1039 字符。本轮两次真实开启均未触发",
                                           web_comparison=False, dsl_comparison=True),
    "dsl_headless_bots": AgentFeature(False, "实验", "覆盖运行异常、非有限数值、结算与重开。11-20 回放中，7 次历史试玩失败提前拦下 0 次",
                                      web_comparison=False, dsl_comparison=True),
}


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
