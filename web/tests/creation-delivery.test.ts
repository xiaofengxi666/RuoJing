import assert from 'node:assert/strict'
import test from 'node:test'
import type { Run } from '../src/types.ts'
import { canUndo } from '../src/undo-run.ts'
import { canvasDeliveries, phaseUsage } from '../src/run-efficiency.ts'

test('canvas references show one delivered directory per session, using only the matching snapshot', () => {
  const graph = { revision: 'r1', nodes: [{ id: 'player', name: '玩家' }, { id: 'alarm', name: '低血量警报' }] }
  const completed = { model: 'fixture', purpose: 'task', role: 'web_engineer', tier: null, status: 'completed',
    prompt_tokens: 20, completion_tokens: 7, elapsed_ms: 300, retries: 0,
    canvas_input: { revision: 'r1', task_id: 'fix', mode: 'matched' as const, node_ids: ['player'], related_ids: ['alarm'], chars: 260 } }
  const calls = { 'task:fix': [completed, completed], failed: [{ ...completed, status: 'failed' }],
    other: [{ ...completed, canvas_input: { ...completed.canvas_input, revision: 'r2' } }] }
  assert.deepEqual(canvasDeliveries(graph, calls), [{ session: 'task:fix', role: 'web_engineer', taskId: 'fix',
    mode: 'matched', chars: 260, primary: ['玩家'], related: ['低血量警报'] }])
  assert.deepEqual(canvasDeliveries(undefined, calls), [])
  assert.deepEqual(canvasDeliveries(graph, undefined), [])
})

test('canvas impact uses the delivered field paths and criteria, not the current editor or later suggestions', () => {
  const graph = { revision: 'frozen', nodes: [
    { id: 'controls', name: '操作', data: { actions: [{ id: 'jump', label: '跳跃' }] } },
    { id: 'score', name: '计分' }, { id: 'stats', name: '状态', data: { items: [{ id: 'points', label: '积分' }] } },
  ] }
  const impact = { links: [{ source: 'controls/jump', target: 'score', reason: '输入' },
    { source: 'score', target: 'stats/points', reason: '增减' }],
    checks: [{ target: 'stats/points', check: '核对计分结果', criterion_id: 'points_added' }], truncated: true }
  const call = { model: 'fixture', purpose: 'task', role: 'qa', tier: null, status: 'completed',
    prompt_tokens: 20, completion_tokens: 7, elapsed_ms: 300, retries: 0,
    canvas_input: { revision: 'frozen', task_id: 'fix', mode: 'assigned' as const, node_ids: ['controls'], related_ids: ['score'], chars: 310, impact } }
  const [first] = canvasDeliveries(graph, { qa: [call, { ...call, canvas_input: { ...call.canvas_input, impact: undefined } }] })
  assert.deepEqual(first.impact, { links: [{ source: '操作 / 跳跃', target: '计分', reason: '输入' },
    { source: '计分', target: '状态 / 积分', reason: '增减' }],
    checks: [{ target: '状态 / 积分', check: '核对计分结果', criterion_id: 'points_added' }], truncated: true })
  assert.equal(call.canvas_input.impact.links[0].source, 'controls/jump')
})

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
