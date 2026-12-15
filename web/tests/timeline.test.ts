import assert from 'node:assert/strict'
import { test } from 'node:test'
import { MAX_RECORDED_EVENTS, MAX_TIMELINE_EVENTS, timelineEvent } from '../src/playtest-recorder-utils.ts'
import { blockedRule, checkpoint, clockMatch, diagnose, durationOf, recordingMatch, suggestedValue, timelineDraft, validValue } from '../src/timeline.ts'
import type { RecordedPlayEvent } from '../src/types.ts'

const events: RecordedPlayEvent[] = [
  { t: 250, kind: 'key', code: 'Space', duration_ms: 1000, x: 0, y: 0, selector: '', state: { score: 1 } },
  { t: 400, kind: 'click', code: '', duration_ms: 100, x: 10, y: 10, selector: '' },
]
const point = (score = 1, at = 1500) => checkpoint({ at, state: { score }, rules: [], held: [], limited: false, samples: [
  { at: 300, state: { score: 1 } }, { at: 1250, index: 0, up: true, state: { score } },
] }, at)
const before = [point(), point(), point()]

test('duration includes overlapping holds and idle time after the last input', () => {
  assert.equal(durationOf(events, 900), 1500)
  assert.equal(durationOf(events, 3000), 3250)
  assert.throws(() => point(1, 1200))
})

test('a drift in either the prefix or the independent original disallows attribution', () => {
  const after = [point(), point(2), point()]
  assert.equal(diagnose({ before, after }).first?.at, 1250)
  assert.equal(diagnose({ before, after }, 'score').first?.index, 0)
  assert.equal(diagnose({ before, after }, 'absent').reliable, false)
  assert.equal(diagnose({ before: after, after }).reliable, false)
  assert.equal(diagnose({ before, after: [...after.slice(0, 2), point(3)] }).reliable, false)
  assert.deepEqual(recordingMatch(events, { before }), { seen: 1, matches: 1 })
  assert.equal(diagnose({ before: [{ ...point(), held: ['KeyW'] }, ...before.slice(1)] }).reliable, false)
})

test('full-length local timeline keeps both edges while baseline stays capped at 64', () => {
  assert.equal(MAX_RECORDED_EVENTS, 64)
  const steps = Array.from({ length: MAX_TIMELINE_EVENTS }, (_, i) => ({ ...events[0], state: { count: i }, t: i * 300 }))
  const samples = steps.flatMap(({ t, state }, index) => [
    { at: t, index, up: false, state }, { at: t + 80, index, up: true, state },
  ])
  const read = (n: number) => checkpoint({ at: 180000, rules: [], held: [], limited: false,
    state: { count: 511 }, samples: [...samples, ...Array(n).fill({ at: 179500, state: { count: 511 } })] }, 180000)
  const before = [read(310), read(310), read(310)]
  assert(diagnose({ before }).reliable)
  assert.deepEqual(recordingMatch(steps, { before }), { matches: 512, seen: 512 })
  assert.throws(() => read(312), /现场无效/)
})

test('check an idle gap against the original clock without sending recorded state to the game', () => {
  const clock = (rows: number[][], at = 1500) => checkpoint({ at, state: { score: 3 }, rules: [], held: [], limited: false,
    samples: rows.map(([at, score]) => ({ at, clock: true, state: { score } })) }, at)
  const marks = [250, 1000, 2000].map((at, index) => ({ at, state: { score: index + 1 } }))
  const before = [clock([[250, 1], [1000, 2]])]
  assert.deepEqual(clockMatch(marks, { before }), { matches: 2, seen: 2, drift: undefined })
  assert.deepEqual(clockMatch(marks, { before, after: [clock([[2000, 4]], 2400)] }), { matches: 2, seen: 3, drift: 2000 })
  assert.deepEqual(clockMatch(marks, { before: [clock([[250, 0]])] }), { matches: 0, seen: 2, drift: 250 })
  assert.equal(clockMatch([], { before }).seen, 0)
})

test('use real key holds and click down time without changing baseline payloads', () => {
  const [key, click] = events
  assert.equal(timelineEvent(key, 18).duration_ms, 18)
  assert.deepEqual(timelineEvent(key, 0, [1, 4]).order, [1, 4])
  assert.deepEqual(timelineEvent(click, 40, [2, 3]).order, [2, 3])
  assert.equal(timelineEvent(key, 0, [3, 3]).order, undefined)
  assert.equal(timelineEvent(key, 0, ['1', 2]).order, undefined)
  assert(!('order' in key))
  assert.equal(timelineEvent(key, 12345).duration_ms, 12345)
  assert.equal(timelineEvent(key, NaN).duration_ms, 1000)
  assert.deepEqual(timelineEvent(click, 80), { ...click, t: 320, duration_ms: 80 })
  assert.equal(timelineEvent(click, undefined).duration_ms, 0)
  assert.equal(timelineEvent(click, 900).t, 0)
  assert.equal(events[0].duration_ms, 1000)
  assert.equal(events[1].t, 400)
})

test('jump back before the failed predicate and do not blame an unchanged predicate', () => {
  const stop = { id: 'exit', label: '过关', passed: false, source: 'goal', at: 500, tests: [['抵达终点', true], ['已取印', false]] as [string, boolean][] }
  const cause = blockedRule(stop)!
  assert.equal(cause.at, 499)
  assert.deepEqual(cause.failed, ['已取印'])
  assert.equal(cause.mode, 'omit')
  assert(!blockedRule({ ...stop, passed: true }))
  assert(!blockedRule({ ...stop, id: undefined }))
  assert(!blockedRule({ ...stop, edit: 'any' }))
  assert.equal(blockedRule({ ...stop, at: 0, tests: [['已取印', false]] })!.mode, 'invert')
  const candidate = (evaluations: number, different: number) => ({ ...point(2), applied: { evaluations, different } })
  assert(!diagnose({ before, after: [point(), candidate(0, 0), point()] }).reliable)
  assert(!diagnose({ before, after: [point(), candidate(2, 0), point()] }).reliable)
  assert(diagnose({ before, after: [point(), candidate(2, 1), point()] }).reliable)
})

test('show transient changes even when the final states coincide, and rule out differences that came before the edit', () => {
  const original = point(1)
  const fork = { ...point(2), applied: { evaluations: 2, different: 1, firstChange: 1250 } }
  fork.samples[fork.samples.length - 1] = original.samples.at(-1)!
  const after = [original, fork, point(1)]
  const diagnosis = diagnose({ before, after })
  assert(diagnosis.reliable)
  assert.equal(diagnosis.first?.at, 1250)
  assert.deepEqual(diagnosis.changes, [{ key: 'score', original: '1', candidate: '2' }])
  assert.match(diagnosis.summary, /首次改变判定在 1250 ms/)
  fork.applied.firstChange++
  assert(!diagnose({ before, after }).reliable)
  assert.match(diagnose({ before, after }).summary, /判定改变之前/)
  assert.throws(() => checkpoint({ at: 100, held: [], limited: false, samples: [], rules: [], applied: fork.applied }, 100))
})

test('a long draft includes both copies, first divergence, recording status and a visible truncation notice', () => {
  const after = [point(1), point(9), point(1)]
  const pair = { before, after }
  const many = Array.from({length: 64}, (_, i) => ({ ...events[1], t: 1000 * i, selector: 'button'.repeat(31) }))
  const draft = timelineDraft(pair, diagnose(pair), many, { version: '示例版', checks: '1/2', approximate: true, edit: '省略印记' })
  assert(draft.length <= 8000)
  for (const text of ['示例版', '省略印记', '原版观测', '副本 B 观测', '首次观测差异', '"candidate":"9"', '1/2', '近似回放', '省略处', '63000 ms'])
    assert(draft.includes(text), text)
})

test('bounded numeric intervention respects ticks and excludes the original value', () => {
  const p = { id: 'jump', name: '起跳', unit: '', min: 0, max: 1, step: 0.1, value: 1 }
  assert.equal(suggestedValue(p), 0.9)
  for (const value of ['-1', '1', '0.91', '', 'Infinity', 'abc']) assert(!validValue(p, value))
  assert(validValue(p, '0.3'))
})
