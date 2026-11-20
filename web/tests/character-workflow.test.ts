import assert from 'node:assert/strict'
import { test } from 'node:test'
import { assemblySettings, canApprove, phaseStatus, repairSelection } from '../src/character-workflow.ts'
import type { CharacterPhase, CharacterRepairPlan, CharacterStageSpec, CharacterVersion } from '../src/types.ts'

const spec: CharacterStageSpec = { id: 'candidates', title: '头身候选', short: '候选', role: 'modeler', description: '', requires: [], checks: ['检查轮廓', '检查细节'], slots: [
  { id: 'head', label: '头部', kind: 'model', select: true }, { id: 'body', label: '身体', kind: 'model', select: true },
] }
const phase: CharacterPhase = { id: 'candidates', approval: null, attempts: [{ id: 'fixture', request_id: 'fixture', run_id: 'run_fixture', status: 'review', run_status: 'completed', created_at: '', error: '', feedback: '', result: {
  outputs: [{ slot: 'head', asset_id: 'head_1', sha256: '' }, { slot: 'head', asset_id: 'head_2', sha256: '' }, { slot: 'body', asset_id: 'body_1', sha256: '' }],
  summary: 'Synthetic state fixture', limitations: [], evidence_urls: [], working_file: null,
} }] }

test('browsing candidates or checking only part of the checklist cannot approve', () => {
  assert.equal(canApprove(spec, phase, spec.checks, {}), false)
  assert.equal(canApprove(spec, phase, [spec.checks[0]], { head: 'head_1', body: 'body_1' }), false)
  assert.equal(canApprove(spec, phase, spec.checks, { head: 'body_1', body: 'head_1' }), false)
  assert.equal(canApprove(spec, phase, spec.checks, { head: 'head_2', body: 'body_1' }), true)
})

test('pending Agent outputs are not eligible for human approval', () => {
  for (const status of ['prepared', 'running', 'paused', 'blocked'] as const) {
    const pending = { ...phase, attempts: [{ ...phase.attempts[0], status }] }
    assert.equal(canApprove(spec, pending, spec.checks, { head: 'head_1', body: 'body_1' }), false)
  }
})

test('only the first unconfirmed phase is unlocked, even after refresh', () => {
  const reference: CharacterPhase = { id: 'references', attempts: [], approval: null }
  const version = { stages: [reference, phase] } as CharacterVersion
  assert.equal(phaseStatus(version, reference), 'ready')
  assert.equal(phaseStatus(version, phase), 'locked')
  reference.approval = { attempt_id: 'reference', at: '', checks: [], selections: {}, outputs: [] }
  assert.equal(phaseStatus(version, reference), 'approved')
  assert.equal(phaseStatus(version, phase), 'review')
})

test('both final delivery formats require inspection; the sixth stage of a VRM version is not final', () => {
  for (const id of ['animation', 'avatar'] as const) {
    const stage = { ...phase, id }
    assert.equal(canApprove(spec, stage, spec.checks, { head: 'head_1', body: 'body_1' }), false)
    assert.equal(canApprove(spec, stage, spec.checks, { head: 'head_1', body: 'body_1' }, false), true)
  }
})
test('reopening an assembly recovers the stored head ratio and offset without sharing draft state', () => {
  const saved = { head_fraction: .26, offset: [.12, -.025, 0] }
  const draft = assemblySettings(saved)
  assert.deepEqual(draft, { fraction: .26, offset: [.12, -.025, 0] })
  draft.offset[0] = -1
  assert.equal(saved.offset[0], .12)
  assert.deepEqual(assemblySettings({ head_fraction: NaN, offset: [] }), assemblySettings(undefined))
})

test('import repair needs one distinct valid clip for every missing standard name', () => {
  const plan: CharacterRepairPlan = { fixes: [{ id: 'clip_names', title: '动作名', detail: '' }], remaining: [], needs: ['idle', 'walk'], suggested: { walk: 1 }, clips: [
    { index: 0, name: 'Take 001', duration: 1, channels: 4 }, { index: 1, name: 'Walking', duration: 1, channels: 4 }, { index: 2, name: 'empty', duration: 0, channels: 0 },
  ] }
  assert.deepEqual(repairSelection(plan).options.map(clip => clip.index), [0, 1])
  assert.deepEqual(repairSelection(plan), { options: repairSelection(plan).options, clips: { walk: 1 }, ready: false })
  assert.equal(repairSelection(plan, { idle: 1 }).ready, false)
  assert.equal(repairSelection(plan, { idle: 2 }).ready, false)
  assert.deepEqual(repairSelection(plan, { idle: 0 }).clips, { idle: 0, walk: 1 })
  assert.equal(repairSelection(plan, { idle: 0 }).ready, true)
  assert.deepEqual(repairSelection(plan, { idle: 1, walk: 0 }).clips, { idle: 1, walk: 0 })
  // 只修单位时不需要选动作；没有任何可修复项时不能提交
  assert.equal(repairSelection({ ...plan, fixes: [{ id: 'units', title: '单位', detail: '' }], needs: [], suggested: {} }).ready, true)
  assert.equal(repairSelection({ ...plan, fixes: [] }, { idle: 0 }).ready, false)
})
