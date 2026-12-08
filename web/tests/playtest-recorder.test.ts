import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildTextExpectation, formatRecordedEvent, summarizeStateDiff } from '../src/playtest-recorder-utils.ts'
import { checkpointChecks, checkpointStatus } from '../src/run-champion.ts'

test('recorder helpers summarize state diffs, format actions, and construct text assertions', () => {
  assert.equal(
    formatRecordedEvent({ kind: 'key', t: 10, code: 'KeyD', duration_ms: 180, x: 0, y: 0, selector: '' }),
    '按键 KeyD (180ms)',
  )
  assert.equal(
    formatRecordedEvent({ kind: 'click', t: 20, code: '', duration_ms: 100, x: 120, y: 80, selector: '#start' }),
    '点击 #start',
  )
  assert.equal(
    summarizeStateDiff({ phase: 'title', score: 0 }, { phase: 'playing', score: 0 }),
    'phase: "title" → "playing"',
  )
  assert.equal(
    summarizeStateDiff({ phase: 'playing', score: 0 }, { phase: 'playing', score: 15 }),
    'score: 0 → 15',
  )
  assert.equal(summarizeStateDiff(null, null), '')
  assert.equal(buildTextExpectation('   '), undefined)
  assert.deepEqual(buildTextExpectation('通关'), {
    area: 'progress', source: 'text', path: 'phase', operator: 'contains', value: '通关',
  })
})

test('champion checkpoint status maps promoted, critical regression, regression, and stale', () => {
  assert.equal(checkpointStatus({ promoted: true, regressed: false, critical_regression: false }), '刷新最佳')
  assert.equal(checkpointStatus({ promoted: false, regressed: true, critical_regression: true }), '触发回退退化')
  assert.equal(checkpointStatus({ promoted: false, regressed: true, critical_regression: false }), '质量退化')
  assert.equal(checkpointStatus({ promoted: false, regressed: false, critical_regression: false }), '未超越最佳')
  assert.equal(checkpointStatus({ promoted: false, regressed: false, critical_regression: false,
    metrics: { evaluated: false } }), '待补验收证据')
})

test('champion checks distinguish a missing replay from a confirmed failure', () => {
  assert.equal(checkpointChecks({ engine_ok: false, baselines_ok: false, coverage: {
    scope_hash: 'scope', contract_hash: 'contract', engine: { validate: 'passed', run: 'failed' },
    baselines: { restart: 'unverified' }, criteria: {},
  } }), '引擎失败 · 基线待验证')
})
