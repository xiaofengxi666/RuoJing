import assert from 'node:assert/strict'
import { test } from 'node:test'
import type { Skill } from '../src/types.ts'
import { prepareSkillInputs, selectSkill } from '../src/skill-inputs.ts'
import { isChatDraft } from '../src/drafts.ts'

const art: Skill = { id: 'art', name: '美术', version: 4, builtin: true, enabled: true, activation: 'on_demand',
  description: '', instructions: '', roles: [], engines: [],
  parameters: [{ key: 'style', label: '风格' }, { key: 'view', label: '视角', options: ['侧视', '俯视'] }] }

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
