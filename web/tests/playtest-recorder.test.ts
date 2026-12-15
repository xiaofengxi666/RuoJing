import assert from 'node:assert/strict'
import { test } from 'node:test'
import { baselineCapacity, buildTextExpectation, formatRecordedEvent, summarizeStateDiff } from '../src/playtest-recorder-utils.ts'
import { regressionConditions, regressionRepair } from '../src/playtest-regression.ts'
import { checkpointChecks, checkpointStatus } from '../src/run-champion.ts'

test('estimate the same 40-step and 60-second prefix as recorded_steps including waits', () => {
  const key = { kind: 'key' as const, t: 0, code: 'KeyD', duration_ms: 100, x: 0, y: 0, selector: '' }
  const route = (interval: number) => Array.from({ length: 64 }, (_, i) => ({ ...key, t: 500 + i * interval }))
  assert.equal(baselineCapacity([]), 0)
  assert.equal(baselineCapacity(route(380)), 40)
  assert.equal(baselineCapacity(route(381)), 20)
  const held = route(2500).map(input => ({ ...input, duration_ms: 5000 }))
  assert.equal(baselineCapacity(held), 22)
  assert.equal(baselineCapacity(held.map(input => ({ ...input, kind: 'click' }))), 40)
  const pauses = route(10000).map(input => ({ ...input, duration_ms: 2500 }))
  assert.equal(baselineCapacity(pauses), 14)
  const exact = [...held.slice(0, 22), { ...key, t: 55000, duration_ms: 1550 }]
  assert.equal(baselineCapacity(exact), 23)
  exact[22].duration_ms++
  assert.equal(baselineCapacity(exact), 22)
})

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

test('regression conditions retain report step numbers, operators and distinct sources', () => {
  const step = { action: 'key', label: '试玩' }
  const scenario = { name: '复验路线', device: 'desktop', steps: [
    { action: 'wait', label: '等待' },
    { ...step, expect: { path: 'x', operator: 'less_than', value: 0 } },
    { ...step, expect: { path: 'alive', operator: 'equals', value: false } },
    { ...step, expect: { path: 'hit', source: 'event', operator: 'equals', value: 2 } },
    { ...step, expect: buildTextExpectation('过关') },
    { ...step, expect: { path: 'life', operator: 'unchanged', value: null } },
  ] }
  assert.deepEqual(regressionConditions(scenario), [
    '第 2 步 · x < 0', '第 3 步 · alive = false', '第 4 步 · 事件 hit 的次数 = 2',
    '第 5 步 · 页面文字 包含 "过关"', '第 6 步 · life 保持不变',
  ])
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
