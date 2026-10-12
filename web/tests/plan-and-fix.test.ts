import assert from 'node:assert/strict'
import { test } from 'node:test'
import { addIssue, fixRequest, issueSource, MAX_ISSUES } from '../src/preview-issues.ts'
import { reduceFeed, reduceRun } from '../src/feed.ts'
import type { RuoEvent, Run } from '../src/types.ts'

const PREVIEW = 'http://127.0.0.1:51234/p/secret-capability-key/index.html'

test('error sources drop the preview capability key', () => {
  assert.equal(issueSource('http://127.0.0.1:51234/p/secret-capability-key/src/main.js', PREVIEW), 'src/main.js')
  assert.equal(issueSource('http://127.0.0.1:51234/p/secret-capability-key/', PREVIEW), 'index.html')
  assert.equal(issueSource('https://cdn.example/lib.js', PREVIEW), 'https://cdn.example/lib.js')
  assert.equal(issueSource('', PREVIEW), '')
  assert.equal(issueSource('not a url', PREVIEW), 'not a url')
})

test('repeated errors are merged and the list is bounded', () => {
  let list = addIssue([], 'boom', 'src/a.js', 3)
  list = addIssue(list, 'boom', 'src/a.js', 3)
  list = addIssue(list, 'boom', 'src/a.js', 4)
  assert.deepEqual(list.map((i) => i.count), [2, 1])
  for (let i = 0; i < 50; i++) list = addIssue(list, `e${i}`, '', 0)
  assert.equal(list.length, MAX_ISSUES)
})

test('fix request lists locations and stays within the steering limit', () => {
  const text = fixRequest([{ message: 'player is undefined', source: 'src/main.js', line: 42, count: 3 }])
  assert.match(text, /1 个运行时错误/)
  assert.match(text, /player is undefined（src\/main\.js:42），出现 3 次/)
  assert.match(text, /read_runtime_errors/)
  assert.ok(!text.includes('secret'))
  const many = Array.from({ length: 20 }, (_, i) => ({ message: 'x'.repeat(390) + i, source: 'src/a.js', line: i, count: 1 }))
  const long = fixRequest(many)
  assert.ok(long.length <= 4000, String(long.length))
  assert.match(long, /另有 \d+ 个错误未列出/)
})

const event = (type: string, data: Record<string, unknown>): RuoEvent => ({
  type, data, task_id: null, seq: 1, ts: '2026-10-12T10:00:00Z', project_id: 'p', run_id: 'r', agent: null,
})

test('plan proposals arrive live and clear once the plan is adopted', () => {
  const run = { tasks: [], status: 'planning' } as unknown as Run
  const proposal = { round: 1, max_rounds: 4, summary: '躲避', tasks: [{ id: 'a' }], questions: [], history: [], acceptance: null }
  const waiting = reduceRun(reduceRun(run, event('plan.proposed', proposal)), event('run.status', { status: 'awaiting_approval' }))
  assert.equal(waiting.status, 'awaiting_approval')
  assert.equal(waiting.plan_proposal?.summary, '躲避')
  const adopted = reduceRun(waiting, event('plan.created', { tasks: [{ id: 'a' }], summary: '躲避' }))
  assert.equal(adopted.plan_proposal, null)
  const feed = reduceFeed([], event('plan.proposed', proposal), () => '')
  assert.match(feed[0].text, /第 1 版计划（1 个任务），等待你确认/)
  const revised = reduceFeed([], event('plan.decided', { action: 'revise', feedback: '改成手绘风' }), () => '')
  assert.match(revised[0].text, /改成手绘风/)
})
