import type { CharacterPhase, CharacterStageSpec, CharacterVersion } from './types.ts'

export function phaseStatus(version: CharacterVersion, phase: CharacterPhase) {
  if (phase.approval) return 'approved'
  if (version.stages.find(s => !s.approval)?.id !== phase.id) return 'locked'
  return phase.attempts.at(-1)?.status ?? 'ready'
}

export const phaseLabels = { approved: '已确认', locked: '待解锁', ready: '待制作', prepared: '待提交', running: '制作中', paused: '待处理', blocked: '需重做', review: '待验收' }

export function canApprove(spec: CharacterStageSpec, phase: CharacterPhase, checks: string[], selections: Record<string, string>, final = ['animation', 'avatar'].includes(phase.id)) {
  const attempt = phase.attempts.at(-1)
  return !phase.approval && attempt?.status === 'review' && spec.checks.every(c => checks.includes(c))
    && (!final || attempt.validation?.status === 'passed')
    && spec.slots.filter(s => s.select).every(s => attempt.result?.outputs.some(o => o.slot === s.id && o.asset_id === selections[s.id]))
}
