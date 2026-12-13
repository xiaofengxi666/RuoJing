import assert from 'node:assert/strict'
import test from 'node:test'
import { nextAssist } from '../../core/ruojing/skillpacks/ruojing_craft/skills/polish/adaptive-balance/assets/assist-step.js'

test('动态难度示例与逐局账本一致：退出不计胜负，变档冷却一局', () => {
  let state
  const trace = ['loss', 'loss', 'quit', 'loss', 'win', 'win', 'win', 'loss'].map(outcome => {
    state = nextAssist(state, { enabled: true, outcome })
    return [state.level, state.losses, state.wins, state.cooldown]
  })
  assert.deepEqual(trace, [[0, 1, 0, 0], [0, 2, 0, 0], [0, 2, 0, 0], [1, 0, 0, 1],
    [1, 0, 0, 0], [1, 0, 1, 0], [0, 0, 0, 1], [0, 0, 0, 0]])
})

test('辅助限一档，关闭与排位不沿用历史辅助', () => {
  let state
  for (let attempt = 0; attempt < 20; attempt++) state = nextAssist(state, { enabled: true, outcome: 'loss' })
  assert.equal(state.level, 1)
  const fixed = { level: 0, losses: 0, wins: 0, cooldown: 0 }
  assert.deepEqual(nextAssist(state, { enabled: false, outcome: 'loss' }), fixed)
  assert.deepEqual(nextAssist(state, { enabled: true, ranked: true, outcome: 'loss' }), fixed)
  assert.equal(state.level, 1)
})
