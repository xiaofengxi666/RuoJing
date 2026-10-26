import type { CreationStage, ValidationBrief } from './types'

export const STAGE_LABELS: Record<CreationStage, string> = { prototype: '验证玩法', refine: '完善体验', deliver: '准备交付' }
export const DECISION_LABELS = { keep: '保留玩法', adjust: '调整后再测', stop: '停止这个方向' }
export const emptyBrief = (): ValidationBrief => ({ question: '', features: [''], excluded: '', keep_if: '', change_if: '', max_tokens: null })

export function briefError(brief: ValidationBrief | null): string {
  if (!brief) return ''
  if (brief.question.trim().length < 2 || brief.question.trim().length > 600) return '请用 2–600 字说明本轮要验证的问题'
  const features = brief.features.map(value => value.trim()).filter(Boolean)
  if (!features.length || features.length > 3 || features.some(value => value.length < 2 || value.length > 200)) return '请列出 1–3 个必要功能，每项 2–200 字'
  if (new Set(features).size !== features.length) return '必要功能不能重复'
  if (brief.keep_if.trim().length < 2 || brief.change_if.trim().length < 2) return '请填写支持继续和需要调整的观察信号'
  if ([brief.excluded, brief.keep_if, brief.change_if].some(value => value.length > 600)) return '验证卡每项说明最多 600 字'
  if (brief.max_tokens != null && (!Number.isSafeInteger(brief.max_tokens) || brief.max_tokens < 1 || brief.max_tokens > 100_000_000)) return 'Token 预算须为 1–100000000 的整数；留空沿用项目设置'
  return ''
}

export function normalizeBrief(brief: ValidationBrief | null): ValidationBrief | null {
  if (!brief) return null
  const error = briefError(brief)
  if (error) throw new Error(error)
  return { ...brief, question: brief.question.trim(), features: brief.features.map(v => v.trim()).filter(Boolean),
    excluded: brief.excluded.trim(), keep_if: brief.keep_if.trim(), change_if: brief.change_if.trim() }
}
