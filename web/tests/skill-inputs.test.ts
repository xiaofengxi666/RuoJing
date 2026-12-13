import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Engine, Role, Skill } from '../src/types.ts'
import { engineForSkill, expertForSkill, prepareSkillInputs, recipientLabel, selectSkill, skillFitsRoster, skillRoster, skillSupportsScope } from '../src/skill-inputs.ts'
import { isChatDraft } from '../src/drafts.ts'

const art: Skill = { id: 'art', name: '美术', version: 4, builtin: true, enabled: true, activation: 'on_demand',
  description: '', instructions: '', roles: [], engines: [],
  parameters: [{ key: 'style', label: '风格' }, { key: 'view', label: '视角', options: ['侧视', '俯视'] }] }

test('expert and engine filters select a common playable target', () => {
  const method = { ...art, roles: ['playtester', 'web_engineer'], engines: ['godot', 'web'] }
  const tester: Role = { id: 'playtester', name: '体验官', title: '', description: '', lane: '', tools: [], color: '', engines: ['web', 'dsl'] }
  const engines: Engine[] = [{ id: 'godot', name: 'Godot', available: true, detail: '', dimensions: ['2d'] },
    { id: 'web', name: 'HTML5', available: true, detail: '', dimensions: ['2d'] }]
  assert.equal(skillSupportsScope(method, tester), true)
  assert.equal(skillSupportsScope(method, tester, 'godot'), false)
  assert.equal(skillSupportsScope({ ...method, engines: ['godot'] }, tester), false)
  assert.equal(skillSupportsScope(method, { ...tester, id: 'qa' }), false)
  assert.equal(expertForSkill(method, [tester], 'dsl'), undefined)
  assert.equal(engineForSkill(method, 'godot', engines, tester), 'web')
  assert.equal(engineForSkill(art, 'unity', engines, tester), 'web')
  assert.equal(engineForSkill(method, 'godot', engines), 'godot')
})

test('skill choices respect selected experts, project routes, team presets and the independent agent', () => {
  const roles = ['producer', 'artist', 'modeler', 'godot_engineer', 'web_engineer', 'playtester', 'qa'].map(id => ({
    id, name: id, title: '', description: '', lane: '', tools: [], color: '', engines: id === 'godot_engineer' ? ['godot'] : [],
  }))
  const options = { mode: 'team' as const, role: '', route: 'auto' as const, selected: ['web_engineer', 'qa'] }
  const subset = skillRoster(roles, 'web', options)
  assert.equal(skillFitsRoster({ roles: ['artist'] }, subset), false)
  assert.equal(skillFitsRoster({ roles: ['producer'] }, subset), true)
  assert.equal(skillFitsRoster({ roles: [] }, subset), true)
  const team = { members: ['producer', 'artist', 'modeler', 'web_engineer', 'qa'].map(role => ({ role, instructions: '' })) }
  const custom = skillRoster(roles, 'web', { ...options, route: 'html', team })
  assert.equal(recipientLabel({ roles: ['artist', 'modeler'] }, custom), '适用：artist')
  assert.equal(skillFitsRoster({ roles: ['modeler'] }, custom), false)
  const agent = skillRoster(roles, 'web', { ...options, mode: 'agent' })
  assert.equal(skillFitsRoster({ roles: ['artist'] }, agent), true)
  const reassigned = skillRoster(roles, 'web', { ...options, mode: 'expert', role: 'godot_engineer' })
  assert.deepEqual(reassigned?.map(item => item.id), ['web_engineer'])
  const automatic = skillRoster(roles, 'godot', { ...options, mode: 'auto', selected: undefined })
  assert.equal(skillFitsRoster({ roles: ['web_engineer', 'playtester'] }, automatic), false)
})

test('an automatic or parameterless selection submits no skill inputs', () => {
  assert.deepEqual(prepareSkillInputs(undefined, undefined), {})
  const legacy = { ...art, parameters: undefined }
  assert.equal(prepareSkillInputs(legacy, selectSkill(legacy)).skill_inputs, undefined)
  assert.deepEqual(prepareSkillInputs(art, selectSkill(art)).skill_ids, ['art'])
})

test('submission binds the selected version and sends only nonblank declared values', () => {
  const draft = { ...selectSkill(art), values: { style: '  ', view: '侧视' } }
  assert.deepEqual(prepareSkillInputs(art, draft).skill_inputs, [{ skill_id: 'art', version: 4, values: { view: '侧视' } }])
  assert.ok(isChatDraft({ prompt: '制作角色', attachments: [], skill: draft }))
  assert.ok(prepareSkillInputs({ ...art, version: 5 }, draft).error)
  assert.ok(prepareSkillInputs({ ...art, enabled: false }, draft).error)
  assert.ok(prepareSkillInputs(art, { ...draft, values: { view: '远景' } }).error)
  assert.ok(prepareSkillInputs(art, { ...draft, values: { other: 'test' } }).error)
})

test('text uses the same Unicode limit as the backend', () => {
  const value = '🌙'.repeat(500)
  assert.equal(prepareSkillInputs(art, { ...selectSkill(art), values: { style: value } }).error, undefined)
  assert.ok(prepareSkillInputs(art, { ...selectSkill(art), values: { style: value + '月' } }).error)
})
