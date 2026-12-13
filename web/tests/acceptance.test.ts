import assert from 'node:assert/strict'
import test from 'node:test'
import { changeMethod, ruleError, ruleSummary } from '../src/acceptance.ts'
import type { AcceptanceCriterion, RecordedBaselineExpect } from '../src/types.ts'

const base: AcceptanceCriterion = {
  id: 'collect', description: '收集道具', method: 'playtest', procedure: '检查分数', required: true, regression: false,
}
const expect: RecordedBaselineExpect = { area: 'progress', source: 'state', path: 'score', operator: 'equals', value: 1 }

test('changing verification method drops incompatible parameters but keeps the file across file checks', () => {
  const simple = changeMethod({ ...base, expect }, 'json_valid')
  assert.deepEqual(simple, { ...base, method: 'json_valid', path: '' })
  const keys = changeMethod({ ...simple, path: 'data/levels.json' }, 'json_keys')
  assert.ok(ruleError(keys))
  keys.keys = ['version', 'levels']
  assert.equal(ruleError(keys), '')
  assert.match(ruleSummary(keys), /levels.json.*version、levels/)
  const refs = changeMethod(keys, 'asset_refs_valid')
  assert.equal(refs.path, keys.path)
  assert.equal(refs.keys, undefined)
  assert.ok(ruleError(refs))
  refs.field = 'levels.*.image'
  assert.equal(ruleError(refs), '')
  assert.match(ruleSummary(refs), /levels\.\*\.image/)
  assert.deepEqual(changeMethod(refs, 'playtest'), base)
})

test('file rules reject empty fields, duplicate keys and external paths', () => {
  const check = { ...changeMethod(base, 'json_keys'), path: 'data.json', keys: ['version'] }
  assert.ok(ruleError({ ...check, keys: ['version', ' version '] }))
  for (const path of ['../test', '/tmp/test', 'C:/temp/file.json', 'http://example.invalid/data.json']) {
    assert.ok(ruleError({ ...check, path }))
  }
  for (const field of ['..', 'slots.*.**', 'a.'.repeat(12) + 'path']) {
    assert.ok(ruleError({ ...changeMethod(check, 'asset_refs_valid'), field }))
  }
})

test('frozen assertion preview preserves scalar types, and a change needs no value', () => {
  assert.equal(ruleSummary(base), '')
  const preview = (value: RecordedBaselineExpect['value']) => ruleSummary({ ...base, expect: { ...expect, value } })
  assert.notEqual(preview(1), preview('1'))
  assert.notEqual(preview(true), preview(1))
  assert.ok(ruleError({ ...base, expect: { ...expect, value: null } }))
  const changed = { ...base, expect: { ...expect, operator: 'changed' as const, value: null } }
  assert.equal(ruleError(changed), '')
  assert.match(ruleSummary(changed), /score 发生变化$/)
  for (const value of [-1, 33, 1.2, true]) assert.ok(ruleError({ ...base, expect: { ...expect, source: 'event', value } }))
  assert.equal(ruleError({ ...base, expect: { ...expect, source: 'event', value: 0 } }), '')
})
