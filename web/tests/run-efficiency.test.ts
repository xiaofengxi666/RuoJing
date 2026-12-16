import assert from 'node:assert/strict'
import test from 'node:test'
import { deliveryFindings, experimentDiff, experimentFields, mindUsage, phaseUsage, usageRecords } from '../src/run-efficiency.ts'
import type { Run } from '../src/types.ts'

const maker = { role: 'web_engineer', purpose: 'task', tier: null, model: 'creator', status: 'completed',
  prompt_tokens: 100, completion_tokens: 20, elapsed_ms: 1200, retries: 0 }
const review = { ...maker, purpose: 'review_playtest', model: 'vision', budget_phase: 'verify' }
const refused = { ...review, status: 'failed', error_code: 'build_budget', prompt_tokens: null, completion_tokens: null }

test('review purpose overrides maker, producer and QA roles, and records are distinct from paid requests', () => {
  const run = { session_model_calls: { game: [maker, review, refused, { ...review, role: 'qa' },
    { ...maker, role: 'producer', purpose: 'goal_review' }, { ...maker, budget_phase: 'repair' },
    { ...maker, purpose: 'player_observer' }, { ...maker, status: 'failed', completion_tokens: null }] } }
  assert.deepEqual(phaseUsage(run).map(row => [row.phase, row.requests, row.tokens, row.unknown]), [
    ['制作', 2, 220, 1], ['修复', 1, 120, 0], ['试玩与验收', 1, 120, 0], ['视觉评审', 3, 240, 1], ['目标验收', 1, 120, 0],
  ])
  assert.deepEqual(usageRecords(run), { roles: ['producer', 'qa', 'web_engineer'], replayed: 0, denied: 1, failed: 1, incomplete: 1, observer: 1 })
  assert.deepEqual(phaseUsage(run, 'qa'), [{ phase: '视觉评审', requests: 1, tokens: 120, unknown: 0, elapsedMs: 1200 }])
})

test('resumes use one complete receipt per request across all views, preserving records without IDs', () => {
  const turn = { ...maker, request_id: 'same', mind_turn: { phase: 'delivery' as const, step: 1, read_only: true } }
  const run = { session_model_calls: { before: [{ ...turn, prompt_tokens: null }, review], after: [turn, review, turn] } }
  assert.equal(usageRecords(run).replayed, 2)
  assert.equal(usageRecords(run).incomplete, 0)
  assert.equal(mindUsage(run)?.rows[0]?.requests, 1)
  assert.equal(mindUsage(run)?.percent, '100.0%')
  assert.deepEqual(phaseUsage(run).map(row => [row.requests, row.tokens]), [[1, 120], [2, 240]])
})

test('an original request beats the local wait of a replay, regardless of session order', () => {
  const receipt = { ...review, request_id: 'pair-1' }
  const replay = { ...receipt, budget_replay: true, elapsed_ms: 3 }
  for (const rows of [[receipt, replay], [replay, receipt]]) {
    const [visual] = phaseUsage({ session_model_calls: { game: rows } })
    assert.equal(visual.elapsedMs, 1200)
    assert.equal(visual.requests, 1)
  }
})

test('required failures are distinct from missing evidence, old revisions, optional checks and refusals', () => {
  const run = { tasks: [], status: 'incomplete', delivery_revision: 'new', session_model_calls: { a: [refused] },
    quality_results: [
      { id: 'old', revision: 'old', status: 'failed' }, { id: 'optional', status: 'failed', required: false, revision: 'new' },
      { id: 'play', revision: 'new', status: 'failed' }, { id: 'frames', revision: 'new', status: 'unverified' },
    ] } as unknown as Run
  const { notes, issues } = deliveryFindings(run)
  assert.deepEqual(issues.map(x => x.id), ['play', 'frames'])
  assert.match(notes.join(' '), /阶段预算拒绝.*实测未通过 · play.*缺少验证 · frames/)
  assert.deepEqual(deliveryFindings({ tasks: [], status: 'completed' } as unknown as Run).notes, [])
})

test('configuration comparison reports missing history and only uses recorded settings and actual evidence', () => {
  const earlier = { tasks: [], runtime_sha: 'same', runtime_settings: { api_key: 'private' } } as unknown as Run
  const current = { ...earlier, experiment_config: { version: 1, model: {}, limits: {}, switches: { web_game_mind: true }, execution: {}, active: {} },
    web_runtime_sha: 'scripts', session_model_calls: { a: [{ ...review, connection: 'private', reasoning_effort: 'high' }] } }
  const fields = experimentFields(current)
  assert.equal(fields['实际模型与推理档位'], 'vision / high')
  assert.equal(JSON.stringify(fields).includes('private'), false)
  assert.deepEqual(experimentDiff(current, current), [])
  assert.deepEqual(experimentDiff(current, earlier).map(x => [x.key, x.earlier]),
    [['Web 脚本与资源', '未记录'], ['功能开关 · web_game_mind', '未记录'], ['实际模型与推理档位', '未记录']])
})
