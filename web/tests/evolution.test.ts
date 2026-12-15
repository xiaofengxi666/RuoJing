import assert from 'node:assert/strict'
import { test } from 'node:test'
import { evaluationDraft, evolutionOutcome, recommendedTrial } from '../src/evolution.ts'
import type { EvolutionResult, EvolutionTrial } from '../src/types.ts'

const trial = (role: EvolutionTrial['role'], value: number): EvolutionTrial => ({
  id: `pt_${role}`, role, value, score: value, phase: 'playing', problem: null, report_url: '/report', frame_url: null,
})
const result: EvolutionResult = {
  revision: 'current', source_name: '星灯', goal: 'score', metric: 'score', status: 'confirmed', best_index: 1,
  parameter: { id: 'reward', name: '奖励', min: 0, max: 1, step: 1, value: 0 }, rationale: '测试奖励',
  trials: [trial('original', 0), trial('candidate', 1), trial('control_replay', 0), trial('replay', 1)],
  seed: 0, device: 'desktop', guard_name: null, actions: ['充能'], detail: '已复验',
}

test('only a current confirmed candidate, never the replay or a regression, can be adopted', () => {
  assert.equal(recommendedTrial(result, 'current')?.id, 'pt_candidate')
  assert.equal(recommendedTrial(result, 'new'), null)
  assert.equal(recommendedTrial({ ...result, best_index: 3 }, 'current'), null)
  for (const status of ['unstable', 'regression', 'not_found'] as const) {
    assert.equal(recommendedTrial({ ...result, status }, 'current'), null)
  }
})

test('the review draft names the tuning node and separates measured improvements from adoption', () => {
  assert.equal(evolutionOutcome(result.trials[0], result.metric), 'playing · score 0')
  assert.match(evaluationDraft(result), /world_focus="tuning:reward"[\s\S]*种子 0[\s\S]*pt_candidate[\s\S]*pt_replay[\s\S]*由我决定/)
  assert.doesNotMatch(evaluationDraft({ ...result, status: 'regression' }), /建议采用/)
})
