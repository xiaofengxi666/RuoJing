import assert from 'node:assert/strict'
import { test } from 'node:test'
import { refineMotion } from '../src/motion-refinement.ts'
import { demoInk, fitTrajectory, mapTrajectory } from '../src/trajectory.ts'

const parameter = { id: 'jump_speed', name: '起跳', min: 100, max: 800, step: 5, unit: 'px/s', value: 450 }
function sample(error: number, landingError = error) {
  return { error, landingError, path: [{ t: 0, x: 0, y: 0 }, { t: 1, x: error, y: landingError }] }
}

test('measure offset in the game on the tuning grid and verify every proposed improvement again', async () => {
  const initial = { jump_speed: 600 }
  const game = (v: Record<string, number>) => sample(Math.abs((v.jump_speed ?? parameter.value) - 635))
  const batches: number[][] = []
  const result = await refineMotion([parameter], initial, game({}), game(initial), async batch => {
    batches.push(batch.map(v => v.jump_speed ?? 450))
    return batch.map(game)
  })
  assert.deepEqual(result.best?.values, { jump_speed: 635 })
  assert.deepEqual(batches.at(-1), [450, 600, 635])
  assert.equal(result.best?.result.error, 0)
  assert(result.tested <= 6)
  assert.equal(initial.jump_speed, 600)
})

test('reject a worse landing, an unstable replay or a candidate worse than the original', async () => {
  const initial = { jump_speed: 600 }
  const failed = await refineMotion([parameter], initial, sample(120), sample(50, 0),
    async batch => batch.map(() => sample(1, 1)))
  assert(!failed.best)
  const noGain = await refineMotion([parameter], initial, sample(0), sample(50),
    async batch => batch.map(() => sample(1)))
  assert(!noGain.best)
  await assert.rejects(() => refineMotion([parameter], initial, sample(120), sample(50),
    async batch => batch.map(() => sample(1))), /复跑/)
  await assert.rejects(() => refineMotion([parameter], initial, sample(120), sample(50),
    async () => []), /缺少/)
})

test('cap trials, honor parameter limits, eliminate duplicate game runs and conserve inverted units', async () => {
  const params = ['vx', 'lift', 'gravity', 'ax'].map(id => ({ ...parameter, id }))
  const initial = { vx: 100, lift: 800, gravity: 600, ax: 300 }
  const seen = new Set()
  const result = await refineMotion(params, initial, sample(4), sample(1), async batch => {
    for (const values of batch) {
      const key = JSON.stringify(values)
      assert(!seen.has(key) && key !== JSON.stringify(initial))
      seen.add(key)
      for (const value of Object.values(values)) assert(value >= 100 && value <= 800 && value % 5 === 0)
    }
    return batch.map(() => sample(1))
  })
  assert.equal(result.tested, seen.size)
  assert(result.tested > 0 && result.tested <= 18)
  const fit = fitTrajectory({ mode: 'jump', points: demoInk('jump'), seconds: 1.2, scale: 1, focus: { x: 0, y: 0 } })
  const mapped = mapTrajectory(fit, [{ ...parameter, min: -800, max: 0, value: -450 }],
    { lift: 'jump_speed' }, true, { jump_speed: -635 })
  assert.equal(mapped.values.jump_speed, -635)
  assert.equal(mapped.overrides.lift, 635)
  assert.equal(mapped.original.lift, 450)
})
