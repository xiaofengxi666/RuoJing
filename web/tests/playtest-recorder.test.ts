import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildTextExpectation, formatRecordedEvent, summarizeStateDiff } from '../src/playtest-recorder-utils.ts'
import { regressionRepair } from '../src/playtest-regression.ts'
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

test('playtest regression repair includes the failing input handler and its module caller', () => {
  const sha = 'a'.repeat(64)
  const source = { id: 'base_1', revision: 1, scenario: { name: 'WASD', device: 'desktop', steps: [] } }
  const info = {
    current_revision: sha,
    items: [source],
    report: {
      id: 'reg_1', revision: sha, completed_at: '2026-12-09T00:00:00Z',
      results: [{
        baseline_id: source.id, baseline_revision: 1, name: 'WASD', device: 'desktop' as const,
        status: 'failed' as const, detail: '右移断言失败', evidence: {
          id: 'pt_1', name: 'WASD', device: 'desktop' as const, ok: false, revision: sha,
          report_url: '/report', screenshots: [], checks: [{
            area: 'controls', label: 'right', passed: false, actual: 0,
            input_bindings: [{
              event: 'keydown', key: 'KeyD',
              registration: { path: 'src/input.js', line: 8, column: 3, symbol: 'bindInput', definition_line: 1 },
              callers: [{ path: 'src/main.js', line: 27, column: 1 }],
            }],
          }], errors: [],
        },
      }],
    },
  }

  const prompt = regressionRepair(info)
  assert.match(prompt, /src\/input\.js:1/)
  assert.match(prompt, /src\/main\.js:27/)
  assert.match(prompt, /keydown · KeyD/)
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
