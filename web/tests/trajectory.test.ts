import assert from 'node:assert/strict'
import { test } from 'node:test'
import { demoInk, fitTrajectory, mapTrajectory, suggestedMapping, type Target } from '../src/trajectory.ts'

const jump: Target = { mode: 'jump', seconds: 1.2, scale: 1, points: demoInk('jump'), focus: { x: 560, y: 70 } }
const close = (a: number, b: number) => assert.ok(Math.abs(a - b) < 1e-6, a + ' ≠ ' + b)

test('recovers jump physics, independent of drawing speed and direction', () => {
  const { params, error, peak } = fitTrajectory(jump)
  close(params.vx!, 425)
  close(params.lift!, 600)
  close(params.gravity!, 1000)
  close(peak, 180)
  close(error, 0)
  const second = fitTrajectory({ ...jump, seconds: 2.4, scale: 2, points: jump.points.map(p => ({ ...p, t: p.t ** 3, x: -p.x })) })
  close(second.params.vx!, -425)
  close(second.params.gravity!, 500)
  close(second.landingError, 0)
})

test('nonuniform samples recover acceleration and fixed-target follow rate', () => {
  const drift = fitTrajectory({ ...jump, seconds: 1, mode: 'drift', points: demoInk('drift').filter((_, i) => i % 2 === 0 || i < 12) })
  close(drift.params.ax!, 700)
  close(drift.params.vx!, 160)
  const follow = fitTrajectory({ ...jump, seconds: 2, mode: 'follow', points: demoInk('follow') })
  close(follow.params.rate!, 1.6)
  close(follow.error, 0)
  assert.equal(follow.path.length, 121)
})

test('rounds to the game grid, reports residual, rejects duplicate ids, invalid units and degeneracy', () => {
  const p = { id: 'jump_speed', name: '起跳', unit: 'm/s', min: -750, max: 750, step: 100, value: -450 }
  const { values, overrides } = mapTrajectory(fitTrajectory(jump), [p], suggestedMapping([p]), true)
  assert.deepEqual(values, { jump_speed: -550 })
  assert(fitTrajectory(jump, overrides).landingError > 50)
  assert.throws(() => mapTrajectory(fitTrajectory(jump), [p], { lift: p.id, vx: p.id }, false), /一个游戏参数/)
  assert.throws(() => mapTrajectory(fitTrajectory(jump), [p], { gravity: p.id }, false), /超出/)
  assert.throws(() => fitTrajectory({ ...jump, points: jump.points.map(p => ({ ...p, x: 0 })) }))
  assert.throws(() => fitTrajectory({ ...jump, seconds: 0 }))
  assert.throws(() => fitTrajectory({ ...jump, points: jump.points.map(p => ({ ...p, y: 0 })) }))
})
