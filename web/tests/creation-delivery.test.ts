import assert from 'node:assert/strict'
import test from 'node:test'
import type { Run } from '../src/types.ts'
import { canUndo } from '../src/undo-run.ts'
import { phaseUsage } from '../src/run-efficiency.ts'

test('undo requires a decision for each conflict and at least one file to restore', () => {
  const clean = { path: 'notes', conflict: false }
  const edited = { path: 'player.gd', conflict: true }
  assert.equal(canUndo([clean], {}), true)
  assert.equal(canUndo([clean, edited], {}), false)
  assert.equal(canUndo([clean, edited], { 'player.gd': 'keep' }), true)
  assert.equal(canUndo([edited], { 'player.gd': 'keep' }), false)
  assert.equal(canUndo([edited], { 'player.gd': 'restore' }), true)
  assert.equal(canUndo([{ path: 'constructor', conflict: true }], {}), false)
})

test('phase usage retains unknown provider usage and separates verification from creation', () => {
  const calls: Run['session_model_calls'] = {
    plan: [{ model: 'fixture', purpose: 'routing', role: 'producer', tier: null, status: 'completed', prompt_tokens: 10, completion_tokens: 5, elapsed_ms: 100, retries: 0 }],
    game: [{ model: 'fixture', purpose: 'task', role: 'web_engineer', tier: null, status: 'completed', prompt_tokens: 20, completion_tokens: 7, elapsed_ms: 300, retries: 0 }],
    check: [{ model: 'fixture', purpose: 'task', role: 'qa', tier: null, status: 'failed', prompt_tokens: null, completion_tokens: null, elapsed_ms: 200, retries: 1 }],
  }
  assert.deepEqual(phaseUsage({ session_model_calls: calls }), [
    { phase: '规划', requests: 1, tokens: 15, unknown: 0, elapsedMs: 100 },
    { phase: '制作', requests: 1, tokens: 27, unknown: 0, elapsedMs: 300 },
    { phase: '试玩与验收', requests: 1, tokens: 0, unknown: 1, elapsedMs: 200 },
  ])
  assert.deepEqual(phaseUsage({}), [])
})
