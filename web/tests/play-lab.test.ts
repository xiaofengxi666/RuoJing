import assert from 'node:assert/strict'
import { test } from 'node:test'
import { labDraft, labOutcome } from '../src/play-lab.ts'
import type { LabResult, LabTrial } from '../src/types.ts'

const trial = (id: string, phase: string): LabTrial => ({
  id, phase, actions: ['ArrowRight · 90ms'], report_url: '/report', frame_url: null,
  change: '替换输入', score: 0, new_states: 1, signals: [], problem: null,
})
const result: LabResult = {
  revision: 'a'.repeat(64), source_name: '起点', goal: 'win', status: 'confirmed', seed: 0, device: 'desktop',
  metric: 'score', budget: 5, best_index: 1, detail: '复现成功', suggestion: '检查反馈',
  trials: [trial('pt_source', 'lost'), trial('pt_best', 'won'), trial('pt_other', 'lost'), trial('pt_replay', 'won')],
}

test('draft references the selected candidate and its separate replay, not the last attempted route', () => {
  const draft = labDraft(result)
  assert.match(draft, /种子 0[\s\S]*pt_source[\s\S]*pt_best[\s\S]*ArrowRight[\s\S]*pt_replay/)
  assert.match(draft, /预演不计入交付/)
  assert.doesNotMatch(draft, /pt_other/)
  assert.equal(labOutcome(result.trials[0], 'score'), 'lost · score 0 · 新状态 1')
})

test('unreliable runs never recommend a candidate as verified', () => {
  const draft = labDraft({ ...result, status: 'unstable', detail: '未通过' })
  assert.match(draft, /没有已复现的新路线/)
  assert.doesNotMatch(draft, /pt_best|pt_replay|ArrowRight/)
  assert.equal(labOutcome({ ...result.trials[0], problem: '输入受阻' }, 'score'), '未纳入 · 输入受阻')
})
