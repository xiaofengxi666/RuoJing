import test from 'node:test'
import assert from 'node:assert/strict'
import { BUILD_CAPABILITIES, DSL_TARGETS } from '../../dsl/src/capabilities.ts'
import { exportTargets, verificationLabel } from '../src/toolchains.ts'

test('UI targets and persisted verification labels use the shared contract', () => {
  assert.deepEqual(exportTargets('dsl').map(([target]) => target), DSL_TARGETS.map(target => target.id))
  assert.ok(exportTargets('dsl').some(([target]) => target === 'unreal'))
  for (const [code, label] of Object.entries(BUILD_CAPABILITIES.verification)) assert.equal(verificationLabel(code), label)
  assert.equal(verificationLabel('future_status'), 'future_status')
})
