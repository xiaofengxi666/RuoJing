import type { Skill, SkillInputValues } from './types.ts'

export function selectSkill(skill: Skill): SkillInputValues {
  return { skill_id: skill.id, version: skill.version, values: {} }
}

export function prepareSkillInputs(skill: Skill | undefined, draft: SkillInputValues | undefined) {
  if (!draft) return {}
  if (!skill?.enabled || skill.id !== draft.skill_id) return { error: '所选技能已停用或删除，请重新选择。' }
  if (skill.version !== draft.version) return { error: '所选技能已更新，请重新选择技能并核对参数。' }
  const values: Record<string, string> = {}
  for (const [key, raw] of Object.entries(draft.values)) {
    const value = raw.trim()
    if (!value) continue
    const field = skill.parameters?.find(parameter => parameter.key === key)
    if (!field) return { error: '技能参数定义已更新，请重新选择技能。' }
    if (Array.from(value).length > 500) return { error: `「${field.label}」最多可填 500 个字符。` }
    if (field.options?.length && !field.options.includes(value)) return { error: `请重新选择「${field.label}」。` }
    values[key] = value
  }
  return {
    skill_ids: [skill.id],
    skill_inputs: Object.keys(values).length ? [{ skill_id: skill.id, version: draft.version, values }] : undefined,
  }
}
