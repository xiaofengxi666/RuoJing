import assert from 'node:assert/strict'
import { test } from 'node:test'
import { canApprove, phaseStatus } from '../src/character-workflow.ts'
import type { CharacterPhase, CharacterStageSpec, CharacterVersion } from '../src/types.ts'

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
