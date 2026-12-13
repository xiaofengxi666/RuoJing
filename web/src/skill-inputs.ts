import type { Engine, ProductionRoute, Role, RunMode, Skill, SkillInputValues, TeamProfile } from './types.ts'
import { engineerFor, roleFitsTeam } from './team-roster.ts'

export function skillRoster(roles: Role[], engine: string, options: {
  mode: RunMode; role: string; route: ProductionRoute; selected?: string[]; team?: Pick<TeamProfile, 'members'>
}) {
  if (options.mode === 'agent') return undefined
  if (options.mode === 'expert') {
    const expert = roles.find(item => item.id === options.role)
    const fitted = expert?.engines?.length && !expert.engines.includes(engine) ? engineerFor(engine) : options.role
    return roles.filter(item => item.id === fitted)
  }
  const members = options.team?.members.map(member => member.role) ?? options.selected
  return roles.filter(item => roleFitsTeam(item, engine) && (item.id !== 'modeler' || options.route !== 'html')
    && (item.id === 'producer' || !members || members.includes(item.id)))
}

export function skillFitsRoster(skill: Pick<Skill, 'roles'>, roster: Role[] | undefined) {
  return !roster || !skill.roles.length || roster.some(item => skill.roles.includes(item.id))
}

export function recipientLabel(skill: Pick<Skill, 'roles'>, roster: Role[] | undefined) {
  if (!roster || !skill.roles.length) return ''
  const matches = roster.filter(item => skill.roles.includes(item.id))
  if (!matches.length) return ''
  return '适用：' + matches.slice(0, 3).map(item => item.name).join('、') + (matches.length > 3 ? `等 ${matches.length} 个岗位` : '')
}

export function skillSupportsScope(skill: Skill, role?: Role, engine?: string) {
  if (role && skill.roles.length && !skill.roles.includes(role.id)) return false
  const roleEngines = role?.engines ?? []
  if (engine) return (!skill.engines.length || skill.engines.includes(engine))
    && (!roleEngines.length || roleEngines.includes(engine))
  return !skill.engines.length || !roleEngines.length || skill.engines.some(id => roleEngines.includes(id))
}

export function engineForSkill(skill: Skill, preferred: string, engines: Engine[], role?: Role) {
  if (preferred && skillSupportsScope(skill, role, preferred)) return preferred
  const candidates = skill.engines.length ? skill.engines : role?.engines ?? []
  const compatible = candidates.filter(id => skillSupportsScope(skill, role, id))
  return compatible.find(id => engines.some(engine => engine.id === id && engine.available)) ?? compatible[0] ?? preferred
}

export function expertForSkill(skill: Skill, experts: Role[], engine: string) {
  return skill.roles.find(id => experts.some(expert => expert.id === id && skillSupportsScope(skill, expert, engine)))
}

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
