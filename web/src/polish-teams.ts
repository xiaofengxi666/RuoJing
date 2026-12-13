import { blankTeam, changeExpertEngine } from './team-roster.ts'
import type { EngineId, SkillPreset, TeamFields } from './types'

export const polishTemplates = {
  'game-polish': { ...blankTeam(), skill_presets: ['player-research', 'game-polish'], tag: '创意与取舍', name: '游戏创意总监', description: '找出一处值得保留的玩法和一处值得改的重复，做最小对照后决定是否保留改动。', members: [
    { role: 'producer', instructions: '以创意总监身份写一句核心体验承诺、一个不做项和撤回改动的条件。先收基线，再决定改哪一个变量。' },
    { role: 'designer', instructions: '选出玩家最早能改变结果的时刻，写出两条合法路线各自放弃什么，找一处反例。' },
    { role: 'systems_designer', instructions: '从同一初始状态算到下一次选择，比较资源、时间与风险。先给固定规则方案，不默认启用动态辅助。' },
    { role: 'web_engineer', instructions: '只落地获准的最小变体，保留原入口、存档与可复现的初始条件；诊断任务不改工程。' },
    { role: 'playtester', instructions: '复走两条路线，分开记录可见反馈、实际状态和真人评价，不替玩家断言好玩。' },
    { role: 'qa', instructions: '反查旧路线是否仍可完成，按版本列出通过、退化和未验证项，说明是否触发撤回条件。' },
  ], instructions: '围绕一处核心选择做对照。不以堆功能代替诊断。最后给出保留、撤回或证据不足，并写明最有力的反例。' },
  'art-direction': { ...blankTeam(), skill_presets: ['art-direction', 'effects-audio'], tag: '实机美术', name: '美术总监', description: '从实机镜头找出风格偏差，先校正一组素材，再验证转场、跳过和低动态演出。', members: [
    { role: 'producer', instructions: '确认目标设备、创作者认可的画面与可偏离的状态，先审一组样张再扩大改动。' },
    { role: 'artist', instructions: '以美术总监身份标出同机位基准和偏差区域，区分原图、导入和渲染问题，交一条可复用的视觉约束。' },
    { role: 'ux_designer', instructions: '在最小屏幕和拥挤画面复核目标、字幕与焦点，保留不用颜色也能识别的操作提示。' },
    { role: 'motion_designer', instructions: '按真实事件画出建立、变化、交还三个节拍，为低动态和跳过标明相同的最终构图。' },
    { role: 'vfx_engineer', instructions: '限定每拍的视线中心和遮挡区域，检查重复触发时旧效果能退出。' },
    { role: 'sound_designer', instructions: '把关键声音对应到实际状态，检查跳过后残响及静音替代，未试听不判听感。' },
    { role: 'web_engineer', instructions: '从问题实例开始修复，统一自然结束和跳过的收尾，旧回调不得影响新场景。' },
    { role: 'playtester', instructions: '在相同镜头时刻复拍基准与变体，分别走正常、打断与减少动态效果路径。' },
    { role: 'qa', instructions: '核对画面来源、版本和分辨率，检查下一次输入与奖励次数，审美取舍留给创作者。' },
  ], instructions: '按同镜头前后对照交付：差异位置、原因、最小修改、保留例外和复拍结果。缺少参考或实景时先列取样计划。' },
  'player-research': { ...blankTeam(), skill_presets: ['player-research', 'interface'], tag: '首局观察', name: '玩家研究专家', description: '用首分钟事件记录和非诱导提问，区分没看懂、操作未生效与缺少取舍。', members: [
    { role: 'producer', instructions: '限定一个研究问题、目标设备和反例，分开汇报首次玩家、回访者与自动化样本，不收集个人身份。' },
    { role: 'ux_designer', instructions: '主持首分钟无提示观察，事后再问预期与实际结果。没有真人时只交可执行的观察单。' },
    { role: 'designer', instructions: '为同一停顿保留两种竞争解释，列出分别会推翻它们的行为。' },
    { role: 'web_engineer', instructions: '先核对可观测字段和命中区域，不用自动过关模拟新手；未获准不添加埋点或外发数据。' },
    { role: 'playtester', instructions: '用实际输入复现正确路线及一次误触恢复。将脚本复现、匿名原话和推测分栏记录。' },
    { role: 'qa', instructions: '核对版本、样本分母、首次提示和窗口内未见项。只对可复现缺陷出结论，列明下轮需要的人工样本。' },
  ], instructions: '先产出按时间排序的观察记录，再提出一处最小改动与复验问题。没有真人反馈时不虚构原话，不把完成率等同于留存。' },
} satisfies Record<string, TeamFields & { tag: string }>

export function polishTeamFor(presetId: string, engine: EngineId, options: SkillPreset[]): TeamFields | undefined {
  if (!Object.hasOwn(polishTemplates, presetId)) return
  const { tag: _tag, ...template } = polishTemplates[presetId as keyof typeof polishTemplates]
  const team = changeExpertEngine(template, engine)
  const roles = new Set(team.members.map(member => member.role))
  const compatible = template.skill_presets.every(id => options.some(option => option.id === id && option.available
    && option.skills.some(skill => skill.roles.some(role => roles.has(role)))))
  if (compatible) return team
}
