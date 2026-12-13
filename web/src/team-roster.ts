import type { EngineId, Role, Skill, TeamFields } from './types'

const engineeringRoles = ['web_engineer', 'godot_engineer', 'dsl_engineer', 'engine_engineer']
export const engineerFor = (engine: string) => engine === 'web' ? 'web_engineer' : engine === 'godot' ? 'godot_engineer' : engine === 'dsl' ? 'dsl_engineer' : 'engine_engineer'
export const isBrowserEngine = (engine: string) => engine === 'web' || engine === 'dsl'
export const requiredRoles = (engine: string) => ['producer', engineerFor(engine), ...(isBrowserEngine(engine) ? ['playtester'] : []), 'qa']
export const blankTeam = (engine: EngineId = 'web'): TeamFields => ({ name: '', description: '', engine, instructions: '', members: ['producer', 'sound_designer', ...requiredRoles(engine).filter(role => role !== 'producer')].map(role => ({ role, instructions: '' })), skill_ids: [], skill_presets: [], capabilities: [], enabled: true })

export function roleFitsTeam(role: Pick<Role, 'id' | 'engines'>, engine: string) {
  return (!role.engines?.length || role.engines.includes(engine))
    && (!engineeringRoles.includes(role.id) || role.id === engineerFor(engine))
    && (role.id !== 'playtester' || isBrowserEngine(engine))
}

type TeamSkill = Pick<Skill, 'id' | 'roles' | 'engines'>

export function skillFitsTeam(skill: TeamSkill, engine: EngineId, members: TeamFields['members']) {
  return (!skill.engines.length || skill.engines.includes(engine))
    && (!skill.roles.length || members.some(member => skill.roles.includes(member.role)))
}

export function changeTeamMembers(team: TeamFields, members: TeamFields['members'], skills: readonly TeamSkill[] | null): TeamFields {
  // A team can be edited while its skill catalog is loading. Keep its bindings until the catalog is available.
  const skill_ids = skills ? team.skill_ids.filter(id => skills.some(skill => skill.id === id && skillFitsTeam(skill, team.engine, members))) : team.skill_ids
  return { ...team, members, skill_ids }
}

export function changeExpertEngine(team: TeamFields, engine: EngineId, skills: readonly TeamSkill[] | null = []): TeamFields {
  const engineer = engineerFor(engine)
  const previous = team.members.find(member => engineeringRoles.includes(member.role))
  const members = team.members.filter(member => (!engineeringRoles.includes(member.role) || member === previous)
      && (member.role !== 'playtester' || isBrowserEngine(engine)))
    .map(member => member === previous ? { ...member, role: engineer } : member)
  if (!previous) members.push({ role: engineer, instructions: '' })
  if (isBrowserEngine(engine) && !members.some(member => member.role === 'playtester')) {
    members.push({ role: 'playtester', instructions: '' })
  }
  return changeTeamMembers({ ...team, engine }, members, skills)
}
