import assert from 'node:assert/strict'
import { test } from 'node:test'
import { measureError, motionSteps } from '../src/motion-measure.ts'
import { routeSteps } from '../src/lesson-replay.ts'
import { demoInk } from '../src/trajectory.ts'

test('compare game positions at virtual ticks using relative origin, unit conversion and up direction', () => {
  const sample = { mode: 'jump' as const, seconds: 1, scale: 2, focus: { x: 0, y: 0 }, points: demoInk('jump') }
  const raw = Array.from({ length: 61 }, (_, i) => {
    const t = Math.ceil(i * 1000 / 60), u = t / 1000
    return { t, x: 812 + 1020 * u, y: 90 + 1440 * u * (1 - u) }
  })
  const result = measureError(sample, raw, true)
  assert(result.error < .1)
  assert(result.landingError === 0)
  assert(measureError(sample, raw, false).error > 100)
  assert.throws(() => measureError(sample, raw.slice(1), true))
  const actions = motionSteps({ axes: ['x', 'y'], key: 'Space', opening: 'Enter', hold: 180, yUp: false })
  assert.equal(actions.start, 500)
  assert.deepEqual(actions.events.map(e => e.t), [0, 500])
})

test('a pulse replay still samples after each beat at the shortest and longest durations', () => {
  for (const seconds of [5, 15, 60, 120]) for (let width = 4; width <= 10; width++) {
    const beat = Math.round(seconds * 1000 / width)
    const { events, checkpoints } = routeSteps('S'.repeat(width), beat)
    let end = 100
    for (let i = 0; i < width; i++) {
      const next = Math.ceil((end + beat) * 60 / 1000) * 1000 / 60
      assert(events[i + 1].t > end && events[i + 1].t < next)
      assert(checkpoints[i] > next && checkpoints[i] < next + beat)
      end = next
    }
  }
  assert.deepEqual(routeSteps('UW4Z', 0).events.map(e => e.code), ['ArrowUp', 'Space', 'Digit4', 'KeyZ'])
  assert.throws(() => routeSteps('L', 1000))
})
