import assert from 'node:assert/strict'
import { test } from 'node:test'
import { reduceFeed, reduceRun, type FeedItem } from '../src/feed.ts'
import { subagentContextText, subagentReceiptText } from '../src/subagent-evidence.ts'
import type { RuoEvent, Run, Subagent } from '../src/types.ts'

let sequence = 0
const event = (type: string, data: Record<string, unknown>): RuoEvent => ({
  type, data, seq: ++sequence, task_id: 'parent', agent: 'web_engineer',
  ts: '2026-11-05T00:00:00Z', project_id: 'fixture', run_id: 'run_fixture',
})
const child: Subagent = { id: 'sub_fixture', parent_task_id: 'parent', session_id: 'subagent:sub_fixture',
  role: 'web_engineer', title: '定位计分逻辑', instructions: '读取相关文件', status: 'running', result: '',
  termination_reason: '', steps: 0, usage: {}, started_at: null, finished_at: null }

test('child status replays under its parent without adding DAG tasks or completing the parent', () => {
  let run = { tasks: [{ id: 'parent', status: 'running', subagents: [] }] } as unknown as Run
  const start = event('subagent.status', child)
  run = reduceRun(reduceRun(run, start), start)
  assert.equal(run.tasks.length, 1)
  assert.equal(run.tasks[0].subagents?.length, 1)
  const completed = { ...child, status: 'completed', result: 'logic.js:7', steps: 2,
    usage: { prompt_tokens: 20, completion_tokens: 10 } }
  run = reduceRun(run, event('subagent.status', completed))
  assert.equal(run.tasks[0].status, 'running')
  assert.equal(run.tasks[0].subagents?.[0].result, 'logic.js:7')
  const feed = reduceFeed([], event('subagent.status', completed), () => '父任务')
  assert.ok(feed[0].kind === 'status' && feed[0].text === '子代理「定位计分逻辑」：完成')
})

test('interleaved parent and child text and identical tool IDs remain separate', () => {
  let feed: FeedItem[] = []
  const push = (type: string, data: Record<string, unknown>) => { feed = reduceFeed(feed, event(type, data), () => '') }
  push('agent.delta', { text: 'parent ' })
  push('agent.delta', { text: 'child ', subagent_id: child.id })
  push('agent.delta', { text: 'text' })
  push('agent.message', { text: 'child text', subagent_id: child.id })
  const texts = feed.filter(item => item.kind === 'text')
  assert.deepEqual(texts.map(item => item.text), ['parent text', 'child text'])
  assert.deepEqual(texts.map(item => item.streaming), [true, false])
  push('tool.started', { call_id: 'shared-id', tool: 'read_file' })
  push('tool.started', { call_id: 'shared-id', tool: 'read_file', subagent_id: child.id })
  push('tool.completed', { call_id: 'shared-id', tool: 'read_file', ok: true, output: 'parent result' })
  push('tool.progress', { call_id: 'shared-id', message: 'child is reading', subagent_id: child.id })
  push('subagent.status', { ...child, status: 'cancelled' })
  const tools = feed.filter(item => item.kind === 'tool')
  assert.equal(tools[0].output, 'parent result')
  assert.equal(tools[0].ok, true)
  assert.equal(tools[1].progress, 'child is reading')
  assert.equal(tools[1].done, true)
  assert.equal(tools[1].ok, false)
})

test('snapshot details distinguish missing, failed and unknown execution evidence from acceptance', () => {
  const verdict = { source: 'receipt_citations', requirement: 'cited_ids_in_execution_record', receipt_count: 2,
    cited: ['r1', 'r2', 'r9'], resolved: ['r1'], failed: [{ id: 'r2', reason: 'anchor mismatch' }], unknown: ['r9'],
    citation_resolved: false, summary: 'untrusted summary' }
  const snapshot = { ...child, context_mode: 'snapshot', snapshot_info: { message_count: 5, truncated: true }, receipt_verdict: verdict }
  const run = reduceRun({ tasks: [{ id: 'parent', status: 'running' }] } as unknown as Run, event('subagent.status', snapshot))
  const current = run.tasks[0].subagents![0]
  assert.equal(subagentContextText(child), '独立上下文')
  assert.equal(subagentContextText(current), '只读快照 · 5 条历史（已截短）')
  assert.match(subagentReceiptText(current.receipt_verdict), /回执匹配 1\/3.*r2.*r9.*不证明结论正确/)
  assert.equal(subagentReceiptText({ ...verdict, citation_resolved: true }), '')
  assert.equal(subagentReceiptText({ ...verdict, source: 'model' }), '')
  assert.equal(subagentReceiptText(child.receipt_verdict), '')
  assert.match(subagentReceiptText({ ...verdict, cited: [], resolved: [], failed: [], unknown: [] }), /未核实/)
})
