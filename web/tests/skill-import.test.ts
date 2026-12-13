import assert from 'node:assert/strict'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import { importedSkill } from '../src/skill-import.ts'

test('real game skills retain their method body and yield a readable folded description', () => {
  for (const [path, phrase] of [
    ['genres/platformer', 'variable jump height'],
    ['disciplines/game-ai', 'steering behaviors'],
  ]) {
    const source = readFileSync(new URL('../../core/ruojing/skillpacks/awesome_gamedev/skills/' + path + '/SKILL.md', import.meta.url), 'utf8')
    const skill = importedSkill(source, 'SKILL.md')
    assert.ok(skill.description.includes(phrase))
    assert.equal(skill.name, path.split('/')[1])
    assert.equal(skill.instructions, source.split(/^---\s*$/m).slice(2).join('---').trim())
    if (path.endsWith('game-ai')) {
      assert.equal([...skill.description].length, 300)
      assert.ok(skill.description.endsWith('…'))
    }
  }
})

test('block lists, JSON exports and plain text imports preserve the declared scope', () => {
  const source = ['---', 'name: 2048', 'description: |-', '  触屏', '  重开', 'roles:', '  - qa', '  - qa',
    'engines: ["web", "dsl"]', 'enabled: false', 'parameters: [{"key":"view","label":"视角"}]',
    'capabilities:', '  - id: image', '    required: false', '---', '', '记录每一步。'].join('\r\n')
  const skill = importedSkill('\uFEFF' + source, 'SKILL.md')
  assert.deepEqual(skill, { name: '2048', description: '触屏\n重开', instructions: '记录每一步。', roles: ['qa'],
    engines: ['web', 'dsl'], enabled: false, activation: 'on_demand', parameters: [{ key: 'view', label: '视角' }],
    capabilities: [{ id: 'image', required: false, fallback: '' }] })
  assert.equal(importedSkill('原文\n---\n第二段', '玩法.txt').instructions, '原文\n---\n第二段')
  for (const header of ['roles: qa', 'roles: [qa, 1]', 'roles: [qa]\nroles: []', 'engines: {web: true}']) {
    assert.throws(() => importedSkill('---\n' + header + '\n---\n正文', 'SKILL.md'))
  }
})
