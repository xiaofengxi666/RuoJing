import type { GameMind, MindPlan, MindSection, Project } from './types'

export const mindSections: Record<MindSection['kind'], string> = {
  design: '玩法节点', files: '工程文件', assets: '项目资产', memory: '有效记忆', history: '历史版本',
  notes: '画布便签', knowledge: '已发布知识', drafts: '知识草稿',
}

/** Only this editable excerpt may be added to the user's question. Never serialize a whole overview. */
export function mindDiscussion(project: Pick<Project, 'name' | 'description'>, mind: GameMind) {
  const labels = (kind: 'design' | 'knowledge') => mind.sections.find(section => section.kind === kind)
    ?.items.map(item => item.label).join('、')
  const design = labels('design')
  const knowledge = labels('knowledge')
  const first = mind.plans[0]
  const details = Array.from(project.description?.trim() ?? '')
  return [
    `【GameMind · ${project.name}】`,
    `项目阶段：${mind.stage}`,
    details.length && `项目简介：${details.slice(0, 800).join('')}${details.length > 800 ? '…' : ''}`,
    mind.question && `验证问题：${mind.question}`,
    design && `画布设计举例：${design}`,
    knowledge && `已发布知识标题：${knowledge}`,
    first && (first.id === 'iteration' || first.id === 'rethink') && `本版决策：${first.basis}`,
  ].filter(Boolean).join('\n')
}

const keywords: [MindPlan['id'], RegExp][] = [
  ['release', /交付|上线|发布|打包|提审|验收/],
  ['art', /美术|素材|画面|资产|贴图|界面|配色|立绘|图标|\bui\b/i],
  ['systems', /系统|数值|经济|宠物|成长|资源|平衡|技能|难度|装备|存档/],
  ['prototype', /原型|工程|代码|入口|实现|修复|报错|架构/],
  ['direction', /立项|创意|方向|核心玩法|玩法循环/],
]

export function selectMindPlan(plans: MindPlan[], selected: MindPlan['id'] | undefined, goal: string) {
  const recommended = plans[0]
  const explicit = plans.find(plan => plan.id === selected)
  if (explicit) return explicit
  if (recommended?.feedback_id || recommended?.id === 'rethink') return recommended
  const match = keywords.find(([, pattern]) => pattern.test(goal))
  return plans.find(plan => plan.id === match?.[0]) ?? recommended
}

export function mindDraft(mind: GameMind, plan: MindPlan, goal: string, feedbackText = '') {
  const proposal = plan.id === 'rethink'
  return [
    `本轮任务：${plan.title}。${proposal ? '原方向已停止，只提交新提案，不改工程、不启动制作。' : ''}`,
    feedbackText.trim(), goal.trim() && `我的目标与约束：${goal.trim()}`,
    `项目阶段：${mind.stage}。工程版本：${mind.revision}。${mind.canvas_revision ? `画布版本：${mind.canvas_revision}。` : ''}`,
    `项目概览：${mind.sections.filter(section => section.kind !== 'notes' && section.kind !== 'drafts')
      .map(section => `${mindSections[section.kind]} ${section.count}`).join(' · ')}。`,
    '先用 read_project(game_mind=true) 核对范围，涉及玩法关系时用 read_project(world_focus="*")。版本变化后重新检查，不把设计当作已有实现。',
    '建议分工：', ...plan.steps.map((step, index) => `${index + 1}. ${step.role}：${step.task}`),
    `验收条件：${plan.check}`,
    proposal ? '等我确认新方向后再实施。' : '区分已验证结果和待验证假设，不自动发布。',
  ].filter(Boolean).join('\n')
}
