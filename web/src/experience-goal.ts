import type { ExperienceProgress } from './types.ts'

export function goalSnapshot(progress: ExperienceProgress) {
  return { expected_revision: progress.revision, expected_snapshot: progress.snapshot }
}

export function selectedLocks(progress: ExperienceProgress) {
  return (progress.goal?.locks ?? []).filter(lock => progress.options.some(option =>
    option.id === lock.id && option.revision === lock.revision && option.fingerprint === lock.fingerprint)).map(lock => lock.id)
}

export type CopiedGoal = { id: string; before: string; after: string }

/** Only undo a known, untouched insertion when that goal is retired. */
export function retireGoalCopy(copy: CopiedGoal | undefined, progress: ExperienceProgress, draft: string) {
  if (copy && copy.after === draft && (progress.status === 'stopped' || progress.goal?.id !== copy.id)) return copy.before
  return draft
}

/** An explicit copy into an editable draft. Never truncate the creator's words. */
export function goalDraft(progress: ExperienceProgress, draft: string) {
  if (!progress.goal || progress.status === 'stopped') return null
  const question = '跨版本体验目标「' + progress.goal.question + '」'
  if (draft.includes(question)) return draft
  const note = progress.goal.locks.length
    ? '按当前版本核对已关联的体验锁。真人反馈和操作断言分开记录，未验证的部分保留待确认。'
    : '待真人试玩后确认，保留尚未验证的问题。'
  const merged = [draft, question, note].filter(Boolean).join('\n')
  return merged.length <= 1200 ? merged : null
}
