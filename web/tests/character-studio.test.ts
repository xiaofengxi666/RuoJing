import assert from 'node:assert/strict'
import { test } from 'node:test'
import { pendingQuestion, recoveryInputs } from '../src/character-studio.ts'
import type { Run, TokenBudget } from '../src/types.ts'

const run = { status: 'interrupted', pending_calls: [{ session_id: 'fixture', key: 'edit', tool: 'blender_rt_do', arguments: '{"code":"isolated fixture"}', reason: 'approval' }] } as Run

test('Blender execution requires an explicit approval selection before recovery', () => {
  assert.equal(recoveryInputs(run, [], '', {}).ready, false)
  assert.equal(recoveryInputs(run, [{ session_id: 'fixture', key: 'edit', decision: 'retry' }], '', {}).ready, true)
  assert.equal(recoveryInputs({ ...run, status: 'running' }, [{ session_id: 'fixture', key: 'edit', decision: 'retry' }], '', {}).ready, false)
})

test('unknown remote results reconnect only when the saved run says reconnection is supported', () => {
  const waiting = { ...run, pending_calls: [{ ...run.pending_calls![0], resumable: true, reason: 'uncertain' as const }] }
  const resumed = recoveryInputs(waiting, [], '', {})
  assert.equal(resumed.ready, true)
  assert.equal(resumed.resolutions[0].decision, 'reconnect')
  assert.equal(recoveryInputs(run, [], '', {}).resolutions.length, 0)
})

test('questions and token pauses stay pending until the required input is present', () => {
  assert.deepEqual(pendingQuestion('{"question":"Choose a size","options":["Small","Large"]}'), { question: 'Choose a size', options: ['Small', 'Large'] })
  const selected = [{ session_id: 'fixture', key: 'edit', decision: 'answer' as const, value: '' }]
  assert.equal(recoveryInputs(run, selected, '', {}).ready, false)
  const budget = { limit: 100, used: 90, required: 30, blocked: true, global_blocked: true, stages: {} } as TokenBudget
  const paused = { ...run, pending_calls: [], token_budget: budget }
  assert.equal(recoveryInputs(paused, [], '110', {}).ready, false)
  assert.equal(recoveryInputs(paused, [], '120', {}).ready, true)
})
