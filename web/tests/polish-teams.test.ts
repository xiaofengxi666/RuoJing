import assert from 'node:assert/strict'
import test from 'node:test'
import { polishTeamFor, polishTemplates } from '../src/polish-teams.ts'
import { healthPreset } from '../src/skill-packs.ts'
import type { EngineId, SkillPreset } from '../src/types.ts'

const options: SkillPreset[] = ['player-research', 'game-polish', 'art-direction', 'interface', 'effects-audio', 'performance']
  .map(id => ({ id, title: id, group: '测试', available: true, skills: [{ id, name: id, roles: ['qa'] }] }))

test('体检只给未解决且有适用方法的检查项推荐组合，不按报告自由文本推测', () => {
  for (const [id, preset] of [
    ['human', 'player-research'], ['play_desktop', 'game-polish'], ['play_mobile', 'game-polish'],
    ['visual_desktop', 'art-direction'], ['visual_mobile', 'art-direction'], ['baseline_retry', 'game-polish'],
    ['criterion_production_tuning', 'game-polish'], ['criterion_production_visual', 'art-direction'],
    ['criterion_production_touch_targets', 'interface'], ['criterion_production_audio', 'effects-audio'],
    ['criterion_production_performance', 'performance'],
    [`strategy_pt_${'a'.repeat(32)}`, 'game-polish'], [`rhythm_pt_${'a'.repeat(32)}`, 'player-research'],
    [`response_pt_${'a'.repeat(32)}`, 'effects-audio'], [`style_pt_${'a'.repeat(32)}`, 'art-direction'],
  ]) {
    for (const status of ['failed', 'unverified', 'stale'] as const) assert.equal(healthPreset({ id, status }, options)?.id, preset)
    for (const status of ['passed', 'not_applicable'] as const) assert.equal(healthPreset({ id, status }, options), undefined)
  }
  const human = { id: 'human', status: 'unverified' } as const
  assert.equal(healthPreset(human, []), undefined)
  assert.equal(healthPreset(human, [{ ...options[0], available: false }]), undefined)
  assert.equal(healthPreset(human, [{ ...options[0], skills: [] }]), undefined)
  for (const id of ['files', 'run', 'issue_1', 'criterion_player-research', 'toString']) {
    assert.equal(healthPreset({ id, status: 'failed' }, options), undefined)
  }
})

test('三支打磨团队在九种项目中保留分工，只有 Web 与 DSL 带体验官', () => {
  const engines: EngineId[] = ['web', 'dsl', 'godot', 'aot', 'wechat', 'android', 'cocos', 'unity', 'unreal']
  const original = structuredClone(polishTemplates)
  for (const engine of engines) {
    const engineer = engine === 'web' ? 'web_engineer' : engine === 'godot' ? 'godot_engineer' : engine === 'dsl' ? 'dsl_engineer' : 'engine_engineer'
    for (const [id, template] of Object.entries(polishTemplates)) {
      const team = polishTeamFor(id, engine, options)
      assert.ok(team)
      assert.equal(team.engine, engine)
      assert.equal(team.name, template.name)
      assert.equal('tag' in team, false)
      assert.deepEqual(team.skill_presets, template.skill_presets)
      assert.ok(team.skill_presets?.includes(id))
      const members = team.members.map(member => member.role)
      assert.deepEqual(members.filter(role => ['web_engineer', 'godot_engineer', 'dsl_engineer', 'engine_engineer'].includes(role)), [engineer])
      assert.equal(members.includes('playtester'), engine === 'web' || engine === 'dsl')
      assert.ok(members.includes('producer') && members.includes('qa') && new Set(members).size === members.length)
      assert.ok(team.members.every(member => member.instructions.trim()))
    }
  }
  assert.deepEqual(polishTemplates, original)
})

test('缺少组合或没有能接手的岗位时不提供团队创建入口', () => {
  assert.equal(polishTeamFor('constructor', 'godot', options), undefined)
  assert.equal(polishTeamFor('player-research', 'godot', options.filter(option => option.id !== 'interface')), undefined)
  assert.equal(polishTeamFor('game-polish', 'unity', [{ ...options[0], available: false }, options[1]]), undefined)
  const browserOnly = { ...options[4], skills: [{ id: 'test', name: '测试', roles: ['playtester'] }] }
  assert.equal(polishTeamFor('art-direction', 'unity', [options[2], browserOnly]), undefined)
  assert.equal(polishTeamFor('art-direction', 'dsl', [options[2], browserOnly])?.name, '美术总监')
})
