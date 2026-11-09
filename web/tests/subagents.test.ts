import assert from 'node:assert/strict'
import { test } from 'node:test'
import { reduceFeed, reduceRun, type FeedItem } from '../src/feed.ts'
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
