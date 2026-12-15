import assert from 'node:assert/strict'
import { test } from 'node:test'
import { creativeChoice, creativeDraft } from '../src/creative-director.ts'
import type { CreativeDeck, CreativeIdea } from '../src/types.ts'

const idea: CreativeIdea = {
  id: 'rewind', title: '雾港回声', transfer: '共五站', controls: '失手后回溯',
  brief: { question: '是否能自行纠错？', features: ['记忆航线', '一次回溯'], keep_if: '换边通关', change_if: '盲猜重开' },
  cue: { kind: 'lost', detail: '第 3 步进入失败状态', step: 3,
    route: { source: 'preview', id: 'pt_original', name: '预演', device: 'desktop', seed: 0, report_url: '/report' } },
}
const deck: CreativeDeck = { revision: 'rev', fingerprint: 'hash', warnings: [], ideas: [idea] }

test('director actions never submit project code, course data or verdicts', () => {
  assert.deepEqual(creativeChoice(deck, idea), { expected_revision: 'rev', fingerprint: 'hash', idea_id: 'rewind' })
})

test('the draft separates observations from hypotheses and asks for a comparison, not a change', () => {
  const draft = creativeDraft(deck, idea)
  assert.match(draft, /不要直接改工程[\s\S]*pt_original[\s\S]*第 3 步[\s\S]*不是缺陷/)
  assert.match(draft, /记忆航线 × 一次回溯[\s\S]*换边通关[\s\S]*盲猜重开[\s\S]*对照步骤/)
  const hypothetical = creativeDraft(deck, { ...idea, cue: null })
  assert.match(hypothetical, /没有直接对应的本版试玩线索/)
  assert.doesNotMatch(hypothetical, /pt_original|第 3 步/)
})
