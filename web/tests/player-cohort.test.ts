import assert from 'node:assert/strict'
import { test } from 'node:test'
import { cohortDraft, cohortSummary, memberForStep, stepObservation, stepSummary } from '../src/player-cohort.ts'
import type { CohortMember, CohortResult } from '../src/types.ts'

const reference: CohortMember = {
  id: 'pt_ref', role: 'reference', name: '原路参照', seed: 0, change: '重放', changed_step: null,
  outcome: 'won', phase: 'won', metric: null, score: null, actions: ['开始', '向右', '向下'], events: { 3: 'won' },
  problem: null, report_url: '/report', frame_url: '/frame',
}
const opened: CohortMember = { ...reference, id: 'pt_open', name: '探路型', role: 'explorer', change: '试新方向', changed_step: 2,
  outcome: 'open', phase: 'playing', events: { 2: 'idle' }, actions: ['开始', '向左', '向下'] }
const lost: CohortMember = { ...reference, id: 'pt_lost', name: '生疏型', role: 'novice', change: '提前转折', changed_step: 2,
  outcome: 'lost', phase: 'lost', events: { 2: 'lost' }, actions: ['开始', '向下'] }
const excluded: CohortMember = { ...opened, id: 'pt_bad', outcome: 'excluded', problem: '操作被阻止', actions: [], events: {} }
const members = [reference, excluded, opened, lost]

test('cohort focuses reached players, prefers failure and handles an empty curve', () => {
  assert.equal(memberForStep(members, 1), opened)
  assert.equal(memberForStep(members, 2), lost)
  assert.equal(memberForStep(members, 3), opened)
  assert.equal(memberForStep([reference, excluded], 0), excluded)
  assert.equal(memberForStep([reference], 0), reference)
  assert.equal(stepObservation(lost, 3), '未到达')
  assert.equal(stepObservation(lost, 2), '向下 · 失败')
  assert.equal(stepObservation(excluded, 2), '操作被阻止')
  assert.equal(stepObservation(opened, 2), '向左 · 未见变化')
})

test('summary and draft separate control, exclusions and unfinished observations', () => {
  const point = { step: 2, reached: 2, lost: 1, idle: 1, loop: 0, won: 0 }
  const result: CohortResult = { members, revision: 'current', route_id: 'pt_source', rounds: 1, device: 'desktop',
    curve: [point], hotspot: 2, source_name: '星格', advice: '检查第 2 步', warnings: ['跳过两种策略'] }
  assert.equal(cohortSummary(members), '有效策略 2 局 · 通关 0 · 失败 1 · 未结束 1 · 排除 1')
  assert.match(stepSummary(point), /第 2 步 · 到达 2 局 · 失败 1 · 未见变化 1/)
  const draft = cohortDraft(result)
  assert.match(draft, /world_focus="\*"[\s\S]*仅评估[\s\S]*pt_source[\s\S]*不代表真人[\s\S]*检查第 2 步/)
  assert.match(draft, /跳过两种策略[\s\S]*种子 0 · 原路参照 pt_ref[\s\S]*排除：操作被阻止[\s\S]*生疏型 pt_lost/)
})
