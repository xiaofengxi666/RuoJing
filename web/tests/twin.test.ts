import assert from 'node:assert/strict'
import { test } from 'node:test'
import { histogram, timingRows, timingSummary, twinFindings, twinsDraft } from '../src/twin.ts'
import type { RecordedPlayEvent } from '../src/types.ts'

const key: RecordedPlayEvent = { t: 100, kind: 'key', code: 'Space', x: 0, y: 0, duration_ms: 150,
  selector: '', state: { user: '私密', score: 99 } }
const click: RecordedPlayEvent = { ...key, kind: 'click', selector: '#start', code: '', x: 959, y: 639, t: 760 }
const viewport = { width: 960, height: 640 }
test('aggregate only button frequencies, binned clicks, repeats and durations', () => {
  const result = histogram([click, key, { ...key, t: 400 }], viewport)
  assert.deepEqual(result, { actions: { Space: 2, 'cell-95': 1 }, repeats: 1, holds: [0, 3, 0, 0, 0], gaps: [0, 2, 0, 0, 0],
    action_holds: { Space: [0, 2, 0, 0, 0], 'cell-95': [0, 1, 0, 0, 0] } })
  assert(!JSON.stringify(result).match(/私密|start|959|639|score|selector/))
})
test('differentiate held keys and taps and compare only simulations calibrated on these samples', () => {
  const habits = { ...histogram([{ ...key, duration_ms: 520 }, { ...click, duration_ms: 55 }], viewport)!, samples: 2 }
  const step = { action: 'Space', hold_ms: 500, gap_ms: 0, screen: 2, changed: false, novel: false, sound: false }
  const round = { steps: [step], profile: 'calibrated' as const, seed: 8, samples: 2,
    picture: '', outcome: 'unknown' as const, stop: 'budget' as const }
  const rows = timingRows(habits, [round, { ...round, profile: 'curious' }, { ...round, samples: 1 }])
  assert.deepEqual(rows, [
    { key: 'Space', count: 1, observed: '500 ms × 1', simulated: '500 ms × 1' },
    { key: 'cell-95', count: 1, observed: '80 ms × 1', simulated: '' },
  ])
  assert.deepEqual(timingRows({ ...habits, action_holds: {} }, [round]), [])
})

test('preserve every action in a full 512-step take and preview only grouped values', () => {
  const actions = Array.from({ length: 511 }, (_, i) => ({ ...key, t: 200 * i }))
  const data = histogram([...actions, { ...click, t: 103000 }], viewport)!
  assert.deepEqual(data.actions, { Space: 511, 'cell-95': 1 })
  assert.equal(data.repeats, 510)
  assert.equal(timingSummary(data.action_holds.Space), '150 ms × 511')
  assert.equal(timingSummary(data.gaps, 'gaps'), '0 ms × 510、700 ms × 1')
  assert(!JSON.stringify(data).match(/私密|start|959|639|score|selector/))
})

test('decline unsupported and incomplete calibration data', () => {
  for (const events of [[], Array(513).fill(key), [{ ...key, code: 'ControlLeft' }], [click]]) {
    assert.equal(histogram(events, {}), undefined)
  }
  for (const input of [{ ...key, t: NaN }, { ...key, duration_ms: -1 }, { ...click, x: -1 }, { ...click, y: 640 }]) {
    assert.equal(histogram([input], viewport), undefined)
  }
})

test('report repeated patterns only from simulated impressions, without disclosing pictures', () => {
  const quiet = { action: 'Space', hold_ms: 150, gap_ms: 0, screen: 2, changed: false, novel: false, sound: false }
  const round = { steps: [quiet, quiet, quiet], profile: 'calibrated' as const, seed: 8, samples: 1,
    picture: 'picture-never-included', outcome: 'lost' as const, stop: 'budget' as const }
  const changed = { ...round, steps: [{ ...quiet, changed: true, novel: true }], profile: 'curious' as const }
  assert.deepEqual(twinFindings([]), [])
  assert.deepEqual(twinFindings([changed]), [])
  const out = twinsDraft([round, changed])
  assert.match(out, /2 轮失败停在同类画面/)
  assert.match(out, /Space 有 3 次/)
  assert.match(out, /最长连续 3 步/)
  assert.match(out, /1 类变为 0 类/)
  assert.match(out, /策略不同/)
  assert(!out.includes('picture-never-included'))
})
