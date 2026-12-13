import assert from 'node:assert/strict'
import { test } from 'node:test'
import { changeExpertEngine, copyDevelopmentArtifact, developmentHasChanges, draftSummary, exportDevelopment, filterDevelopmentDrafts, importDevelopment, parseDevelopmentJson, refreshDevelopmentDraft, renamePluginSkill, trialEngines } from '../src/development.ts'
import type { DevelopmentDraft, DevelopmentFilters, DevelopmentPlugin, DevelopmentSummary } from '../src/development.ts'
import type { SkillFields, TeamFields } from '../src/types.ts'

const skill: SkillFields = { name: '合成检查技能', description: '独立测试夹具', instructions: '检查重开', roles: ['qa'], engines: ['web'], enabled: true, activation: 'on_demand' }
const plugin: DevelopmentPlugin = { name: '合成插件包', description: '独立测试夹具', version: '1.0.0', skills: [skill], canvas: [{ name: '检查节点', description: '', kind: 'rule', role: 'qa', skill_names: [skill.name], skill_ids: [], tools: [], model: null, group: null, data: {} }] }
const team: TeamFields = { name: '合成专家预设', description: '独立测试夹具', instructions: '检查重开', engine: 'web', enabled: true, skill_ids: ['fixture-old-skill'], members: [{ role: 'producer', instructions: '' }, { role: 'qa', instructions: '' }, { role: 'web_engineer', instructions: '工程分工' }, { role: 'playtester', instructions: '' }] }
const draft = (kind: DevelopmentDraft['kind'], artifact: DevelopmentDraft['artifact']): DevelopmentDraft => ({ id: 'dev_123456abcdef', kind, artifact, name: artifact.name, version: 4, revision: 2, digest: 'current-synthetic-digest', created_at: '2026-11-09T00:00:00Z', updated_at: '2026-11-09T00:00:00Z', calls: [], history: [], messages: [], trials: [], installations: [], trial_prompt: '合成试运行' })

test('all resource kinds export and import without conversation, calls or local receipts', () => {
  for (const item of [draft('skill', skill), draft('expert', team), draft('plugin', plugin)]) {
    item.messages.push({ role: 'user', content: '仅保留在本机的合成对话', at: '' })
    const exported = exportDevelopment(item)
    const imported = importDevelopment(exported.content)
    assert.equal(imported.kind, item.kind)
    assert.deepEqual(imported.artifact, item.artifact)
    assert.ok(!exported.content.includes('仅保留在本机'))
    assert.ok(exported.filename.endsWith('-r2.json'))
  }
  const raw = JSON.parse(exportDevelopment(draft('plugin', plugin)).content)
  assert.equal(raw.name, plugin.name)
  assert.ok(Array.isArray(raw.skills), 'plugin remains compatible with the Extensions importer')
})

test('unrecognized imports fail before a create request', () => {
  for (const value of ['not json', '[]', 'null', '{"name":"incomplete"}', '{"format":"ruojing-development-v1","kind":"unknown","artifact":{}}']) {
    assert.throws(() => importDevelopment(value))
  }
})

test('changing expert engines retains engineering instructions and adjusts required roles', () => {
  const godot = changeExpertEngine(team, 'godot')
  assert.deepEqual(godot.skill_ids, [])
  assert.ok(!godot.members.some(member => ['web_engineer', 'playtester'].includes(member.role)))
  assert.equal(godot.members.find(member => member.role === 'godot_engineer')?.instructions, '工程分工')
  const web = changeExpertEngine(godot, 'web')
  assert.equal(web.members.filter(member => member.role === 'playtester').length, 1)
  assert.ok(web.members.some(member => member.role === 'qa'))
})

test('switching Web and DSL teams retains playtest duties and compatible skill bindings', () => {
  const roster = { ...team, members: team.members.map(member => member.role === 'playtester' ? { ...member, instructions: '记录重开结果' } : member),
    skill_ids: ['qa-method', 'browser-trial', 'web-engineering', 'web-only'] }
  const catalog = [
    { id: 'qa-method', roles: ['qa'], engines: [] }, { id: 'browser-trial', roles: ['playtester'], engines: ['web', 'dsl'] },
    { id: 'web-engineering', roles: ['web_engineer'], engines: [] }, { id: 'web-only', roles: [], engines: ['web'] },
  ]
  const dsl = changeExpertEngine(roster, 'dsl', catalog)
  assert.deepEqual(dsl.skill_ids, ['qa-method', 'browser-trial'])
  assert.deepEqual(dsl.members.filter(member => member.role.endsWith('_engineer')), [{ role: 'dsl_engineer', instructions: '工程分工' }])
  assert.deepEqual(dsl.members.filter(member => member.role === 'playtester'), [{ role: 'playtester', instructions: '记录重开结果' }])
  const web = changeExpertEngine(dsl, 'web', catalog)
  assert.deepEqual(web.members, roster.members)
  assert.deepEqual(web.skill_ids, dsl.skill_ids)
  const godot = changeExpertEngine(dsl, 'godot', catalog)
  assert.deepEqual(godot.skill_ids, ['qa-method'])
  assert.ok(!godot.members.some(member => ['playtester', 'dsl_engineer'].includes(member.role)))
})

test('renaming package skills preserves canvas references', () => {
  const updated = renamePluginSkill(plugin, 0, { ...skill, name: '更新后的检查技能' })
  assert.deepEqual(updated.canvas[0].skill_names, ['更新后的检查技能'])
  assert.deepEqual(plugin.canvas[0].skill_names, ['合成检查技能'])
})

test('trial engines respect enabled skills and the expert preset engine', () => {
  assert.deepEqual(trialEngines('skill', skill, ['web', 'godot']), ['web'])
  assert.deepEqual(trialEngines('skill', { ...skill, enabled: false }, ['web']), [])
  assert.deepEqual(trialEngines('expert', team, ['web', 'godot']), ['web'])
  assert.deepEqual(trialEngines('plugin', { ...plugin, skills: [skill, { ...skill, engines: ['godot'] }] }, ['web', 'godot']), ['web', 'godot'])
})

test('an installation of an old draft does not mark the current draft as installed', () => {
  const item = draft('skill', skill)
  item.installations.push({ id: 'fixture', name: '合成技能', revision: 1, digest: 'old-digest', library_version: 1, at: '', available: true, modified: false })
  assert.equal(draftSummary(item).installed, false)
  item.installations[0].digest = item.digest
  assert.equal(draftSummary(item).installed, true)
  item.installations[0].available = false
  assert.equal(draftSummary(item).installed, false)
})

const filters: DevelopmentFilters = { kind: 'all', query: '', status: 'all', sort: 'updated' }
const projects: DevelopmentSummary[] = [
  { ...draftSummary(draft('skill', skill)), id: 'fixture-old', name: '测试 Skill 10', updated_at: '2026-11-07T00:00:00Z', installed: true },
  { ...draftSummary(draft('skill', skill)), id: 'fixture-new', name: '测试 Skill 2', updated_at: '2026-11-09T00:00:00Z', generating: true },
  { ...draftSummary(draft('plugin', plugin)), id: 'fixture-plugin', name: '合成插件包', updated_at: '2026-11-08T00:00:00Z', trial_count: 2 },
]

test('project search composes type, normalized terms and status without mutating the source list', () => {
  const original = structuredClone(projects)
  assert.deepEqual(filterDevelopmentDrafts(projects, filters).map(item => item.id), ['fixture-new', 'fixture-plugin', 'fixture-old'])
  assert.deepEqual(filterDevelopmentDrafts(projects, { ...filters, kind: 'skill', query: ' 测试 ＳＫＩＬＬ ', status: 'installed' }).map(item => item.id), ['fixture-old'])
  assert.deepEqual(filterDevelopmentDrafts(projects, { ...filters, query: '技能 插件包', status: 'tested' }).map(item => item.id), ['fixture-plugin'])
  assert.equal(filterDevelopmentDrafts(projects, { ...filters, query: '无匹配的合成项目' }).length, 0)
  assert.equal(filterDevelopmentDrafts(projects, { ...filters, kind: 'expert' }).length, 0)
  assert.deepEqual(projects, original)
})

test('status filters reflect current receipts and name sorting is numeric', () => {
  assert.deepEqual(filterDevelopmentDrafts(projects, { ...filters, status: 'generating' }).map(item => item.id), ['fixture-new'])
  assert.deepEqual(filterDevelopmentDrafts(projects, { ...filters, status: 'uninstalled' }).map(item => item.id), ['fixture-new', 'fixture-plugin'])
  assert.deepEqual(filterDevelopmentDrafts(projects, { ...filters, kind: 'skill', sort: 'name' }).map(item => item.id), ['fixture-new', 'fixture-old'])
})

test('copied resources have unique bounded names and independent nested content', () => {
  const copy = copyDevelopmentArtifact(plugin, [plugin.name + ' · 副本', plugin.name + ' · 副本 2']) as DevelopmentPlugin
  assert.equal(copy.name, plugin.name + ' · 副本 3')
  assert.deepEqual(copy.canvas[0].skill_names, [skill.name])
  copy.skills[0].instructions = '副本专用的合成步骤'
  copy.canvas[0].skill_names.push('仅存在于合成副本')
  assert.equal(plugin.skills[0].instructions, '检查重开')
  assert.deepEqual(plugin.canvas[0].skill_names, [skill.name])
  const longCopy = copyDevelopmentArtifact({ ...skill, name: '🌙'.repeat(80) }, [])
  assert.equal(Array.from(longCopy.name).length, 80)
  assert.ok(longCopy.name.endsWith(' · 副本'))
  assert.equal(longCopy.name.isWellFormed(), true)
})

test('JSON whitespace and key order are not content edits but invalid and changed content are', () => {
  assert.equal(developmentHasChanges(skill, structuredClone(skill)), false)
  const reordered = Object.fromEntries(Object.entries(skill).reverse())
  assert.equal(developmentHasChanges(skill, skill, JSON.stringify(reordered, null, 4)), false)
  assert.equal(developmentHasChanges(skill, { ...skill, instructions: '新的合成步骤' }), true)
  assert.equal(developmentHasChanges(skill, skill, '{'), true)
  assert.equal(developmentHasChanges(skill, skill, 'null'), true)
  assert.deepEqual(parseDevelopmentJson(JSON.stringify(skill)), skill)
  for (const text of ['{', 'null', '[]', '1']) assert.throws(() => parseDevelopmentJson(text))
})

test('runtime refresh preserves an unsaved baseline on content conflicts and updates records', () => {
  const current = draft('skill', skill)
  const next = { ...structuredClone(current), version: 5, revision: 3, digest: 'another-synthetic-revision', artifact: { ...skill, name: '另一个窗口的合成更新' } }
  next.calls.push({ id: 'synthetic-call', prompt: '隔离合成更新', status: 'completed', model: 'synthetic-only', base_revision: 2, started_at: '', finished_at: '', error: '', prompt_tokens: 3, completion_tokens: 4, elapsed_ms: 10 })
  const refreshed = refreshDevelopmentDraft(current, next, true)
  assert.equal(refreshed.version, current.version, 'a stale save must still be rejected by the server')
  assert.equal(refreshed.digest, current.digest)
  assert.deepEqual(refreshed.artifact, current.artifact)
  assert.deepEqual(refreshed.calls, next.calls)
  assert.equal(current.calls.length, 0)
  assert.equal(refreshDevelopmentDraft(current, next, false), next)
})

test('refresh accepts metadata-only versions but ignores late responses for old versions or other projects', () => {
  const current = draft('skill', skill)
  const next = { ...current, version: current.version + 1 }
  assert.equal(refreshDevelopmentDraft(current, next, true), next)
  assert.equal(refreshDevelopmentDraft(current, { ...current, version: 1 }, false), current)
  assert.equal(refreshDevelopmentDraft(current, { ...next, id: 'another-synthetic-project' }, false), current)
})
