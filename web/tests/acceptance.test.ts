import assert from 'node:assert/strict'
import test from 'node:test'
import { changeMethod, harnessVerification, matchesVerificationTarget, ruleError, ruleSummary } from '../src/acceptance.ts'
import type { AcceptanceCriterion, DeliveryStatus, RecordedBaselineExpect } from '../src/types.ts'

const base: AcceptanceCriterion = {
  id: 'collect', description: '收集道具', method: 'playtest', procedure: '检查分数', required: true, regression: false,
}
const expect: RecordedBaselineExpect = { area: 'progress', source: 'state', path: 'score', operator: 'equals', value: 1 }

const unfinished: DeliveryStatus = {
  state: 'failed', accepted: false, purpose: 'creation', current_revision: 'abc', checked_revision: 'abc',
  current_source_revision: 'abc', run_id: 'source', version_id: 'end', results: [], issues: [], reason: '缺少试玩证据',
  acceptance: { scope: 'game', goal: '制作一款收集游戏', criteria: [base],
    web_coverage: { devices: ['desktop', 'mobile'], areas: ['controls', 'progress'] } },
}

test('offer Harness verification only for the matching finished run and current unaccepted revision', () => {
  const run = { id: 'source', runtime: 'deepseek_harness', status: 'incomplete' } as const
  assert.ok(harnessVerification(run, unfinished))
  assert.ok(harnessVerification({ ...run, status: 'completed' }, { ...unfinished, state: 'incomplete' }))
  assert.equal(harnessVerification({ ...run, status: 'running' }, unfinished), false)
  assert.equal(harnessVerification({ ...run, runtime: 'native' }, unfinished), false)
  assert.equal(harnessVerification(run, null), false)
  assert.equal(harnessVerification(null, unfinished), false)
  const changes: Partial<DeliveryStatus>[] = [
    { run_id: 'other' }, { acceptance: null }, { state: 'stale' }, { state: 'checking' },
    { checked_revision: null }, { current_revision: 'edited' }, { accepted: true }, { purpose: 'verification' },
  ]
  for (const change of changes) assert.equal(harnessVerification(run, { ...unfinished, ...change }), false)
})

test('the open verification form remains tied to the original revision and source run', () => {
  const target = { revision: 'abc', source: 'source' }
  assert.ok(matchesVerificationTarget(target, unfinished))
  assert.equal(matchesVerificationTarget(target, null), false)
  assert.equal(matchesVerificationTarget(target, { ...unfinished, current_revision: 'edited' }), false)
  assert.equal(matchesVerificationTarget(target, { ...unfinished, run_id: 'replacement' }), false)
  assert.ok(matchesVerificationTarget({ ...target, source: null }, { ...unfinished, run_id: null }))
})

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
