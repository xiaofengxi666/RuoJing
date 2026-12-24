import test from 'node:test'
import assert from 'node:assert/strict'
import { metricExpectation, recordedMetrics } from '../src/recording-metrics.ts'

test('numeric feedback offers only present, readable measurements with explicit units', () => {
  const metrics = recordedMetrics({ phase: 'running', player: { jump_height: 60, speed: -8 },
    cooldownMs: 125, jumpDurationFrames: 20, score: 500, speed: false, vx: Infinity, 'a.b': { speed: 2 } })
  assert.deepEqual(metrics.map(m => [m.kind, m.path, m.value, m.suggested]), [
    ['手感', 'player.jump_height', 60, 3], ['手感', 'player.speed', -8, 0.4],
    ['节奏', 'cooldownMs', 125, 6.25], ['节奏', 'jumpDurationFrames', 20, 1],
  ])
  assert.deepEqual(metricExpectation(metrics[1], '0.25'), {
    area: 'feedback', source: 'state', path: 'player.speed', operator: 'equals', value: -8, tolerance: 0.25,
  })
})

test('no fabricated measurement or unusable default when a reading is zero or absent', () => {
  assert.deepEqual(recordedMetrics(null), [])
  assert.deepEqual(recordedMetrics({ elapsedMs: '10', stage: 1, speed: NaN }), [])
  const [zero] = recordedMetrics({ speed: 0 })
  assert.equal(zero.suggested, 0)
  assert.equal(metricExpectation(undefined, '1'), undefined)
  for (const bad of ['', '0', '-1', 'Infinity', 'bad']) assert.equal(metricExpectation(zero, bad), undefined)
  assert.equal(metricExpectation(zero, '0.01')?.value, 0)
})
