import type { CharacterPhase, CharacterRepairPlan, CharacterStageSpec, CharacterVersion } from './types.ts'
import type { Vec3 } from './model-viewer-state.ts'

export function assemblySettings(value: unknown): { fraction: number; offset: Vec3 } {
  const defaults = { fraction: .18, offset: [0, 0, 0] as Vec3 }
  if (!value || typeof value !== 'object') return defaults
  const { head_fraction, offset } = value as Record<string, unknown>
  if (typeof head_fraction !== 'number' || !Number.isFinite(head_fraction) || head_fraction < .08 || head_fraction > .55 ||
    !Array.isArray(offset) || offset.length !== 3 || !offset.every(axis => typeof axis === 'number' && Number.isFinite(axis) && Math.abs(axis) <= 2)) return defaults
  return { fraction: head_fraction, offset: [offset[0], offset[1], offset[2]] }
}

export function phaseStatus(version: CharacterVersion, phase: CharacterPhase) {
  if (phase.approval) return 'approved'
  if (version.stages.find(s => !s.approval)?.id !== phase.id) return 'locked'
  return phase.attempts.at(-1)?.status ?? 'ready'
}

export const phaseLabels = { approved: '已确认', locked: '待解锁', ready: '待制作', prepared: '待提交', running: '制作中', paused: '待处理', blocked: '需重做', review: '待验收' }

export const repairStages = ['proportions', 'rigging', 'animation']

/** 缺少的标准动作各对应哪一段：用户的选择优先，其次是后端给出的唯一同名候选；选不全或重复时不能提交。 */
export function repairSelection(plan: CharacterRepairPlan, chosen: Partial<Record<string, number>> = {}) {
  const options = plan.clips.filter(clip => clip.duration > 0 && clip.channels > 0 && clip.name !== 'idle' && clip.name !== 'walk')
  const clips: Partial<Record<'idle' | 'walk', number>> = {}
  for (const name of plan.needs) {
    const index = chosen[name] ?? plan.suggested[name]
    if (index !== undefined && options.some(option => option.index === index)) clips[name] = index
  }
  const used = Object.values(clips)
  return { options, clips, ready: plan.fixes.length > 0 && plan.needs.every(name => name in clips) && new Set(used).size === used.length }
}

export function canApprove(spec: CharacterStageSpec, phase: CharacterPhase, checks: string[], selections: Record<string, string>, final = ['animation', 'avatar'].includes(phase.id)) {
  const attempt = phase.attempts.at(-1)
  return !phase.approval && attempt?.status === 'review' && spec.checks.every(c => checks.includes(c))
    && (!final || attempt.validation?.status === 'passed')
    && (!final || !attempt.validation?.layers || ['structure', 'measurement', ...(attempt.result?.tool === 'blender' || attempt.result?.project_file?.tool === 'blender' ? ['tool'] : [])]
      .every(key => attempt.validation!.layers![key]?.status === 'passed'))
    && spec.slots.filter(s => s.select).every(s => attempt.result?.outputs.some(o => o.slot === s.id && o.asset_id === selections[s.id]))
}
