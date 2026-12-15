import assert from 'node:assert/strict'
import { test } from 'node:test'
import { branchChoices, branchDemo, branchDraft, branchLock, differentFields, inputOnly } from '../src/playtest-branches.ts'
import { isChatDraft } from '../src/drafts.ts'
import type { BranchComparison, BranchRequest, BranchSample, RecordedPlayEvent } from '../src/types.ts'

const start: RecordedPlayEvent = { kind: 'click', code: '', t: 50, duration_ms: 100, x: 10, y: 15, selector: '#start', state: { score: 999 } }
const right: RecordedPlayEvent = { ...start, kind: 'key', code: 'ArrowRight', t: 500, duration_ms: 180, x: 0, y: 0, selector: '' }
const sample = (fields: BranchSample['fields'], text = ''): BranchSample => ({ fields, text, frame_url: null })
const request: BranchRequest = { events: [start, right, right].map(inputOnly), fork_index: 1, device: 'desktop', seed: 0,
  expected_revision: 'a'.repeat(64), replacement: { ...inputOnly(right), code: 'ArrowLeft' } }
const result: BranchComparison = { revision: request.expected_revision, seed: 0, first_difference: 1, status: 'changed', detail: '不同',
  original: { before: sample({}), steps: [sample({}), sample({ score: 1, ok: 0 }), sample({}, '通关成功')], report_url: '' },
  alternate: { before: sample({}), steps: [sample({}), sample({ score: 0, ok: false }), sample({}, '未通关')], report_url: '' } }

test('alternate inputs keep the original timing and never copy game-supplied observations', () => {
  const choices = branchChoices([start, right, right], 1)
  assert.deepEqual(choices.values().next().value, request.replacement)
  assert.equal(choices.has('按键 ArrowRight (180ms)'), false)
  assert.deepEqual(choices.get('点击 #start'), { ...inputOnly(start), t: 500, duration_ms: 180 })
  assert.equal([...choices.values()].some(item => 'state' in item), false)
  assert.equal([...branchChoices([start, { ...start, x: 40 }], 0).values()].some(item => item.kind === 'click'), false)
})

test('the lock uses the selected prefix and typed measurement, not the original recording', () => {
  assert.deepEqual(differentFields(result.original.steps[1], result.alternate.steps[1]), ['score', 'ok'])
  const lock = branchLock(request, result, 'alternate', 1, 'ok', '', '')
  assert.deepEqual(lock?.events, [inputOnly(start), request.replacement])
  assert.equal(lock?.expect?.value, false)
  assert.equal(lock?.seed, 0)
  assert.equal(branchLock(request, result, 'alternate', 1, 'score', '', '')?.expect?.value, 0)
  assert.equal(branchLock(request, result, 'original', 1, 'score', '', '')?.events[1].code, 'ArrowRight')
  assert.equal(branchLock(request, result, 'original', 2, '', ' 通关 ', '')?.expect?.value, '通关')
  assert.equal(branchLock(request, result, 'alternate', 2, '', '不存在', ''), null)
  assert.match(branchDraft(request, result, 1), /ArrowLeft.*\n.*score=1.*score=0/)
})

test('a large time-machine draft keeps both branch readings, the replacement and the evidence warning', () => {
  const events = Array.from({ length: 40 }, (_, index) => ({
    ...inputOnly(start), t: index * 200, selector: '#' + 's'.repeat(55) + index,
  }))
  const side = (score: number) => {
    const details = Object.fromEntries(Array.from({ length: 7 }, (_, n) => ['label' + n, '\u0001'.repeat(100) + score]))
    return { ...result.original, steps: [...Array(39).fill(sample({})), sample({ score, ...details })] }
  }
  const long = branchDraft({ ...request, events }, { ...result, original: side(2), alternate: side(5) }, 39)
  assert.ok(isChatDraft({ prompt: long, attachments: [] }))
  assert.match(long, /种子 0[\s\S]*〔省略〕[\s\S]*第 2 步换成 按键 ArrowLeft[\s\S]*score=2.*分支 score=5[\s\S]*交付验收/)
})

test('fusion takes only the reliable prefix, with the timing and viewport actually used for comparison', () => {
  const capture = { ...request, width: 825, height: 465, events: [start, right, right],
    replacement: { ...request.replacement, t: 0, duration_ms: 1, state: { score: 4 } } }
  assert.deepEqual(branchDemo(capture, result, 'alternate', 1),
    { events: [inputOnly(start), request.replacement], seed: 0, width: 825, height: 465 })
  assert.deepEqual(branchDemo(request, result, 'original', 2), { events: request.events, seed: 0, width: 1440, height: 900 })
  assert.equal(branchDemo({ ...capture, device: 'mobile' }, result, 'alternate', 1), null)
  assert.equal(branchDemo(request, result, 'alternate', 0), null)
  assert.equal(branchDemo(request, result, 'alternate', 3), null)
  assert.equal(capture.events[1].code, 'ArrowRight')
})

test('missing fields, pre-fork samples, drift and stale results are not lockable', () => {
  for (const invalid of [{ revision: 'b'.repeat(64) }, { seed: 1 }, { status: 'unverified' as const }]) {
    assert.equal(branchDemo(request, { ...result, ...invalid }, 'alternate', 1), null)
    assert.equal(branchLock(request, { ...result, ...invalid }, 'alternate', 1, 'score', '', ''), null)
  }
  assert.equal(branchLock(request, result, 'alternate', 1, 'constructor', '', ''), null)
  assert.equal(branchLock(request, result, 'original', 0, 'score', '', ''), null)
})

test('a directional lock compares against the measured fork value, never the previous input', () => {
  const moved = { ...result, alternate: { ...result.alternate, before: sample({ score: 3, ok: true }) } }
  const lock = branchLock(request, moved, 'alternate', 1, 'score', '', '', true)
  assert.deepEqual(lock?.expect, { area: 'progress', source: 'state', path: 'score', operator: 'less_than', value: 3 })
  assert.equal(branchLock(request, moved, 'alternate', 1, 'ok', '', '', true), null)
})
