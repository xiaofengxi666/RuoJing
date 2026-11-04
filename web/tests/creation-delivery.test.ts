import assert from 'node:assert/strict'
import test from 'node:test'
import type { ProjectVersion, Run } from '../src/types.ts'
import { undoRunCandidate } from '../src/undo-run.ts'
import { phaseUsage } from '../src/run-efficiency.ts'

const version = (id: string, kind: string, revision: string, parent_id: string | null, at = '2026-11-02T10:00:00Z'): ProjectVersion => ({
  id, kind, revision, parent_id, created_at: at, project_id: 'fixture', run_id: 'run-fixture', run_status: 'completed',
  label: 'isolated test version', file_count: 1, size: 20, accepted: false, restored_from: null,
})

test('undo selects the matching run start and preserves subsequent external changes', () => {
  const start = version('before', 'run_start', 'old', null)
  start.run_id = null // Production run-start snapshots are linked by the run-end parent_id.
  const end = version('after', 'run_end', 'new', 'before')
  assert.equal(undoRunCandidate([start, end], 'new')?.id, 'before')
  assert.equal(undoRunCandidate([start, end], 'external-edit'), null)
  assert.equal(undoRunCandidate([start], 'old'), null)
  assert.equal(undoRunCandidate([end], 'new'), null)
})

test('restores and later snapshots cannot be silently undone as the last run', () => {
  const start = version('before', 'run_start', 'old', null)
  const end = version('after', 'run_end', 'new', 'before')
  const restored = version('restored', 'restore', 'old', 'after', '2026-11-02T10:01:00Z')
  assert.equal(undoRunCandidate([start, end, restored], 'old'), null)
  const unchanged = version('after', 'run_end', 'old', 'before')
  assert.equal(undoRunCandidate([start, unchanged], 'old'), null)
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
