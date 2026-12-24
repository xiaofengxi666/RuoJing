import assert from 'node:assert/strict'
import { test } from 'node:test'
import { combat, defaultPlatforms, jump, preferredRule, resource, suggestedSource, checkValue, testRule, type Source } from '../src/world-rules.ts'

test('the arc changes which window catches the descending landing', () => {
  const settings = { lift: 450, gravity: 700, vx: 200 }
  const base = jump(settings, defaultPlatforms)
  const next = jump({ ...settings, lift: 500 }, defaultPlatforms)
  assert.deepEqual(base.landings.map(p => p.state), ['land', 'short'])
  assert.deepEqual(next.landings.map(p => p.state), ['over', 'land'])
  assert.equal(base.peak, 450 ** 2 / 1400)
  assert.ok(Math.abs(base.range - 257.14285714285717) < 1e-10)
  assert.equal(next.flight, 1000 / 700)
})

test('apex, descent, lower targets and exact edges use unrounded coordinates', () => {
  const goal = (distance: number, height: number) => ({ distance, width: 1, height })
  const arc = jump({ lift: 10, gravity: 10, vx: 10 }, [
    goal(10, 5), goal(10, 5.000001), goal(5, 3.75), goal(15, 3.75),
    goal(19, 0), goal(18.999999, 0), goal(20.000001, 0), goal(30, -15),
  ])
  assert.deepEqual(arc.landings.map(p => p.state), ['land', 'high', 'over', 'land', 'land', 'over', 'short', 'land'])
  assert.equal(arc.landings[1].x, null)
  assert.equal(arc.landings[7].time, 3)
  assert.throws(() => jump({ lift: 2, gravity: 0, vx: 1 }, []))
})

test('combat counts the first hit and handles immunity, instant kills, and decimal subtraction', () => {
  const plan = { hp: 100, power: 25, armor: 5, interval: 500, delay: 100 }
  assert.equal(combat(plan).time, 2100)
  assert.equal(combat(plan).hits, 5)
  assert.equal(combat({ ...plan, power: 105 }).time, 100)
  assert.equal(combat({ ...plan, power: 5 }).time, null)
  assert.equal(combat({ ...plan, hp: 0, power: 1 }).time, 0)
  assert.equal(combat({ ...plan, hp: 0.6, power: 0.3, armor: 0.1 }).hits, 3)
  assert.throws(() => combat({ ...plan, interval: 0 }))
})

test('only affordable actions are charged and exact zero cost is unbounded', () => {
  const result = resource({ stock: 0.3, cost: 0.1, uses: 4 })
  assert.deepEqual([result.completed, result.spent, result.deficit, result.balance], [3, 0.3, 0.1, 0])
  assert.equal(resource({ stock: 0, cost: 0, uses: 100 }).limit, null)
  assert.equal(resource({ stock: 11, cost: 3, uses: 4 }).balance, 2)
  assert.throws(() => resource({ stock: NaN, cost: 3, uses: 4 }))
  assert.throws(() => resource({ stock: 1, cost: -1, uses: 4 }))
  assert.throws(() => resource({ stock: 1, cost: 3, uses: 1.5 }))
  assert.throws(() => resource({ stock: 1, cost: 1e-18, uses: 3 }), /六位小数/)
  assert.throws(() => resource({ stock: 1e-18, cost: 0, uses: 3 }), /六位小数/)
})

test('honor parameter bounds and source comparison operand order, leave ambiguous matches manual', () => {
  const timer: Source = { slot: 'interval', factor: 1000, sites: [], symbol: 'attack_interval', value: 0.3,
    tuning: { id: 'attack_interval', value: 0.3, min: 0.1, max: 0.5, step: 0.1, name: '间隔', unit: 's' } }
  assert.equal(preferredRule([timer]), 'combat')
  assert.equal(checkValue('interval', 300, timer), 300)
  assert.throws(() => checkValue('interval', 310, timer))
  assert.throws(() => checkValue('interval', 600, timer))
  const fine: Source = { ...timer, factor: 1, tuning: { ...timer.tuning!, min: 999999, max: 1000000, step: 0.000001 } }
  assert.equal(checkValue('interval', 999999.000001, fine), 999999.000001)
  assert.equal(testRule({ operator: '<', limit: 0.2, reversed: true }, 0.3), true)
  assert.equal(testRule({ operator: '>=', limit: 500, reversed: false }, 450), false)
  const constant = { ...timer, tuning: null }
  assert.equal(suggestedSource([constant, constant], 'interval'), undefined)
  assert.equal(suggestedSource([constant, timer], 'interval'), timer)
})
