import { strict as assert } from 'node:assert'
import { readFileSync } from 'node:fs'
import { test } from 'node:test'
import type { GameTuningParameter, TuningGuide } from '../src/types.ts'
import { actionNames, checkTuning, unreachableReason, type TuningValues } from '../src/tuning-guide.ts'

function load(suffix: string) {
  const path = new URL('../../core/ruojing/tuning_guides/tpl_00000000' + suffix + '.json', import.meta.url)
  const data = JSON.parse(readFileSync(path, 'utf8'))
  const fields: GameTuningParameter[] = data.parameters
  const guide: TuningGuide = {
    axes: fields.map(p => p.id), presets: data.presets, choices: data.choices,
    weak_wins: data.rows.flatMap((row: { ending: string } | null, index: number) => row?.ending === 'won' ? [index] : []),
    routes: data.rows.map((row: { actions: string[] } | null) => row?.actions ?? []),
  }
  return { fields, guide }
}

function* combinations([first, ...rest]: GameTuningParameter[], values: TuningValues = {}): Generator<TuningValues> {
  if (!first) { yield values; return }
  for (let v = first.min; v <= first.max; v += first.step) {
    yield* combinations(rest, { ...values, [first.id]: v })
  }
}

for (const [suffix, unreachable] of [['1003', 15], ['100d', 52], ['100e', 1062]] as const) {
  test(suffix + ' · 所有参数组合、打乱滑杆顺序与单项修正', () => {
    const { fields, guide } = load(suffix)
    let count = 0, lost = 0
    for (const values of combinations(fields)) {
      const check = checkTuning([...fields].reverse(), guide, values)
      const index = guide.choices[count++]
      assert.equal(check.status, index ? 'won' : 'unreachable')
      assert.deepEqual(check.actions, guide.routes[index])
      if (index) {
        assert.ok(actionNames(check.actions).length)
        continue
      }
      lost++
      assert.ok(unreachableReason(values))
      assert.ok(check.fixes.length > 0, 'Every proven loss in the three bundled games has a single-slider fix')
      assert.equal(new Set(check.fixes.map(fix => fix.parameter.id)).size, check.fixes.length)
      for (const { parameter: p, value } of check.fixes) {
        assert.equal(checkTuning(fields, guide, { ...values, [p.id]: value }).status, 'won')
        for (let d = p.step; d < Math.abs(values[p.id] - value); d += p.step) {
          for (const sign of [-1, 1]) {
            assert.notEqual(checkTuning(fields, guide, { ...values, [p.id]: values[p.id] + sign * d }).status, 'won')
          }
        }
      }
    }
    assert.equal(lost, unreachable)
    assert.equal(count, guide.choices.length)
    for (const preset of guide.presets) assert.equal(checkTuning(fields, guide, preset.values).status, 'won')
  })
}

test('三组典型无解设置都能单项修正', () => {
  for (const [suffix, values, id, value] of [
    ['1003', { route_length: 4, lift_goal: 6 }, 'lift_goal', 4],
    ['100d', { surge: 1 }, 'shield_limit', 6],
    ['100e', { slide_limit: 3 }, 'slide_limit', 4],
  ] as const) {
    const { fields, guide } = load(suffix)
    const check = checkTuning(fields, guide, values)
    assert.equal(check.status, 'unreachable')
    assert.equal(check.fixes.find(f => f.parameter.id === id)?.value, value)
  }
})

test('风渠只有九组设置能在不开风机时获胜，提示不会将它们当成无解', () => {
  const { fields, guide } = load('100d')
  let count = 0
  for (const values of combinations(fields)) {
    const check = checkTuning(fields, guide, values)
    const noFansNeeded = values.surge === -1 && values.shield_limit === 8
    assert.equal(!!check.weakWin, noFansNeeded)
    if (check.weakWin) {
      assert.equal(check.status, 'won')
      count++
    }
  }
  assert.equal(count, 9)
})

test('规则、刻度或数据缺失时不宣称有解或无解', () => {
  const { fields, guide } = load('100e')
  assert.equal(checkTuning(fields, null, {}).status, 'unknown')
  assert.equal(checkTuning(fields, guide, { slide_limit: 1.3 }).status, 'unknown')
  assert.equal(checkTuning(fields.slice(1), guide, {}).status, 'unknown')
  assert.equal(checkTuning(fields, { ...guide, choices: [] }, {}).status, 'unknown')
})
