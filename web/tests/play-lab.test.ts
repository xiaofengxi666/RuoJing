import assert from 'node:assert/strict'
import { test } from 'node:test'
import { decisionText, hintTitle, labDraft, labOutcome } from '../src/play-lab.ts'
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

test('failed inputs and ordering suggestions are labelled separately from observed outcomes', () => {
  const hint = { id: 'pt_123456', kind: 'failed_check', source: 'regression', reason: '', device: 'desktop',
    seed: 0, source_revision: 'a'.repeat(64), steps: 2, check_path: 'score' } as const
  assert.match(hintTitle(hint), /回归断言 · 第 2 步 score/)
  assert.match(hintTitle({ ...hint, kind: 'previous_inputs' }), /旧版 aaaaaaaa · 输入复测/)
  const decision = { page: 2, strategy: 'one_step', candidates: 4, proposed: 3, applied: false,
    candidate_key: '1234', samples: 2, conflicts: 0, reason: '参考实测' } as const
  assert.match(decisionText(decision), /建议第 3 项，实际仍试第 1 项/)
  assert.match(decisionText({ ...decision, applied: true }), /改试第 3 项/)
})

test('unreliable runs never recommend a candidate as verified', () => {
  const draft = labDraft({ ...result, status: 'unstable', detail: '未通过' })
  assert.match(draft, /没有已复现的新路线/)
  assert.doesNotMatch(draft, /pt_best|pt_replay|ArrowRight/)
  assert.equal(labOutcome({ ...result.trials[0], problem: '输入受阻' }, 'score'), '未纳入 · 输入受阻')
})
