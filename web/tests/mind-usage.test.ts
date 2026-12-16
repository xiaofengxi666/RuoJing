import assert from 'node:assert/strict'
import test from 'node:test'
import { mindUsage, phaseUsage } from '../src/run-efficiency.ts'
import { goalDraft, goalSnapshot, retireGoalCopy, selectedLocks } from '../src/experience-goal.ts'
import type { ExperienceProgress, Run } from '../src/types.ts'

type Call = NonNullable<Run['session_model_calls']>[string][number]
const call = (tokens: number | null, turn?: Call['mind_turn']): Call => ({
  model: 'test', purpose: 'agent', role: 'agent', tier: null, status: 'completed', retries: 0,
  prompt_tokens: tokens, completion_tokens: 10, elapsed_ms: 150, mind_turn: turn,
})

test('only marked maker requests count toward handoff use, including the context of read requests', () => {
  const run = { session_model_calls: {
    maker: [call(1990, { phase: 'draft', step: 1 }),
      call(90, { phase: 'delivery', step: 2, before_first_edit: true, read_only: true, file_reads: 3,
        project_reads: 1, index: { files: 2, chars: 115 } }),
      call(690, { phase: 'delivery', step: 3, before_first_edit: true, read_only: false, file_reads: 1 }),
      call(190, { phase: 'delivery', step: 4, before_first_edit: false, read_only: true, file_reads: 2 })],
    critic: [call(9990)],
  } }
  const summary = mindUsage(run)!
  assert.equal(summary.percent, '30.0%')
  assert.deepEqual(summary.rows.map(x => x.tokens), [2000, 100, 200, 700])
  assert.equal(summary.indexed, 1)
  assert.equal(summary.maxFiles, 2)
  assert.equal(summary.reads, 4)
  assert.equal(summary.projects, 1)
  assert.equal(summary.failed, 0)
  assert.equal(phaseUsage(run)[0]!.requests, 5)
})

test('no cost inference from absent or partial telemetry', () => {
  assert.equal(mindUsage({}), null)
  assert.equal(mindUsage({ session_model_calls: { agent: [call(50)] } }), null)
  const end = { ...call(null, { phase: 'delivery', step: 1, read_only: true }), status: 'failed' }
  const summary = mindUsage({ session_model_calls: { agent: [end] } })!
  assert.equal(summary.percent, null)
  assert.equal(summary.failed, 1)
  assert.equal(summary.rows[0]!.unknown, 1)
  assert.equal(summary.rows[0]!.tokens, 10)
  assert.equal(mindUsage({ session_model_calls: { agent: [call(40, { phase: 'draft', step: 1 })] } })!.percent, null)
})

const lock = { id: 'a', name: '开始', device: 'desktop' as const, revision: 1, fingerprint: 'original' }
const progress: ExperienceProgress = {
  revision: 'version', snapshot: 'unique', options: [lock], status: 'pending', history: [], human: null, checks: [],
  goal: { id: 'question', question: '能顺利启动吗', locks: [lock], created_at: 'today', created_revision: 'version' },
}

test('goal editor keeps only unchanged locks and preserves creator text', () => {
  assert.deepEqual(goalSnapshot(progress), { expected_revision: 'version', expected_snapshot: 'unique' })
  assert.deepEqual(selectedLocks(progress), ['a'])
  assert.deepEqual(selectedLocks({ ...progress, options: [{ ...lock, revision: 2 }] }), [])
  assert.deepEqual(selectedLocks({ ...progress, options: [{ ...lock, fingerprint: 'replaced' }] }), [])
  assert.deepEqual(selectedLocks({ ...progress, options: [] }), [])
  const first = goalDraft(progress, '只改开场')!
  assert.match(first, /^只改开场\n跨版本体验目标「能顺利启动吗」/)
  assert.equal(goalDraft(progress, first), first)
  assert.equal(goalDraft({ ...progress, goal: null }, ''), null)
  assert.equal(goalDraft({ ...progress, status: 'stopped' }, ''), null)
  assert.equal(goalDraft(progress, '文'.repeat(1198)), null)
})

test('retire only an unchanged insertion for a stopped, archived or replaced goal', () => {
  const before = '先保留我的说明'
  const after = goalDraft(progress, before)!
  const copy = { id: progress.goal!.id, before, after }
  const replaced = { ...progress, goal: { ...progress.goal!, id: 'next', locks: [] } }
  assert.equal(retireGoalCopy(copy, progress, after), after)
  assert.equal(retireGoalCopy(copy, replaced, after), before)
  assert.equal(retireGoalCopy(copy, { ...progress, goal: null }, after), before)
  assert.equal(retireGoalCopy(copy, { ...progress, status: 'stopped' }, after), before)
  assert.equal(retireGoalCopy(copy, replaced, after + '改过'), after + '改过')
  assert.equal(retireGoalCopy(undefined, replaced, after), after)
  assert.doesNotMatch(goalDraft(replaced, before)!, /已关联的体验锁/)
})
