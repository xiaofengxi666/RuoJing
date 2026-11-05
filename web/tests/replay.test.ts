import assert from 'node:assert/strict'
import { test } from 'node:test'
import { advanceReplay, parseReplay, ReplayProjector, seekReplay, replayTime } from '../src/replay.ts'
import type { RuoEvent, Run } from '../src/types.ts'

const event = (seq: number, type: string, data: Record<string, unknown>, task_id: string | null = null, ms = seq * 1000): RuoEvent => ({
  seq, type, data, task_id, ts: new Date(Date.UTC(2026, 9, 23) + ms).toISOString(),
  project_id: 'p', run_id: 'r', agent: task_id ? 'designer' : null,
})
const log = (...events: RuoEvent[]) => events.map(e => JSON.stringify(e)).join('\n') + '\n'
const task = { id: 'a', role: 'designer', title: '任务 A', status: 'pending', depends_on: [] }
const recording = [event(1, 'run.status', { status: 'queued' }),
  event(2, 'plan.created', { summary: 'Plan one', tasks: [task] }),
  event(3, 'task.status', { status: 'running' }, 'a'),
  event(4, 'tool.started', { call_id: 'same', tool: 'write_file', arguments: '{"path":"a.txt"}' }, 'a'),
  event(5, 'tool.started', { call_id: 'same', tool: 'read_file', arguments: '{}' }, 'b'),
  event(6, 'tool.completed', { call_id: 'same', tool: 'read_file', ok: true, output: 'read B' }, 'b'),
  event(7, 'tool.completed', { call_id: 'same', tool: 'write_file', ok: true, output: 'written A' }, 'a'),
  event(8, 'task.status', { status: 'completed', result: 'final A', artifacts: ['asset1'], changes: [{ path: 'a.txt', edits: 1 }] }, 'a'),
  event(9, 'run.budget', { action: 'paused', used: 500, limit: 500, blocked: true }),
  event(10, 'run.status', { status: 'interrupted', pause_reason: 'run_token_budget' }),
  event(11, 'run.budget', { action: 'increased', used: 500, limit: 1000, blocked: false }),
  event(12, 'run.status', { status: 'running' }),
  event(13, 'run.status', { status: 'completed' })]

test('child progress and results appear only at their event cursor', () => {
  const child = { id: 'sub_fixture', title: '只读复核', status: 'running', result: '', usage: {} }
  const events = [event(1, 'plan.created', { tasks: [task] }),
    event(2, 'subagent.status', child, 'a'),
    event(3, 'subagent.status', { ...child, status: 'completed', result: '局部证据',
      steps: 2, usage: { prompt_tokens: 20, completion_tokens: 10 } }, 'a'),
    event(4, 'task.status', { status: 'completed' }, 'a')]
  const projector = new ReplayProjector(parseReplay(log(...events)))
  assert.equal(projector.at(1).tasks[0].subagents, undefined)
  assert.equal(projector.at(2).tasks[0].subagents?.[0].status, 'running')
  assert.equal(projector.at(3).tasks[0].subagents?.[0].result, '局部证据')
  assert.equal(projector.at(4).tasks[0].subagents?.[0].usage.completion_tokens, 10)
  assert.equal(projector.at(2).tasks[0].subagents?.[0].result, '')
})

test('replay starts empty and never seeds final run tasks, usage, approvals or results', () => {
  const finalRun = { id: 'r', project_id: 'p', prompt: 'original', created_at: recording[0].ts,
    status: 'completed', summary: 'future secret', tasks: [{ ...task, result: 'future secret' }],
    token_budget: { used: 999999 }, pending_calls: [{ tool: 'dangerous' }] } as unknown as Run
  const doc = parseReplay(log(...recording), finalRun)
  assert.equal('tasks' in doc.metadata, false)
  const projector = new ReplayProjector(doc)
  assert.deepEqual(projector.at(0).tasks, [])
  assert.equal(projector.at(0).status, null)
  assert.equal(projector.at(0).budget, null)
  assert.equal(projector.at(2).tasks[0].result, '')
  assert.equal(JSON.stringify(projector.at(2)).includes('future secret'), false)
  assert.equal(projector.at(8).tasks[0].result, 'final A')
  assert.equal(projector.at(2).tasks[0].result, '', 'rewinding removes future data')
  assert.equal(projector.at(13).status, 'completed')
  assert.equal(projector.at(0).status, null)
})

test('concurrent tools match task and call IDs and reverse seeking reconstructs pending calls', () => {
  const projector = new ReplayProjector(parseReplay(log(...recording)))
  const tools = projector.at(6).feed.filter(item => item.kind === 'tool')
  assert.equal(tools[0].done, false)
  assert.equal(tools[1].output, 'read B')
  assert.equal(projector.at(7).feed.find(item => item.kind === 'tool' && item.task_id === 'a')?.output, 'written A')
  const pending = projector.at(4).feed.find(item => item.kind === 'tool')
  assert.equal(pending?.done, false)
  assert.equal(pending?.output, undefined)
})

test('budget and task states are restored at each pause and increase boundary', () => {
  const projector = new ReplayProjector(parseReplay(log(...recording)))
  assert.equal(projector.at(9).budget?.blocked, true)
  assert.equal(projector.at(10).status, 'interrupted')
  assert.equal(projector.at(11).budget?.limit, 1000)
  assert.equal(projector.at(11).budget?.blocked, false)
  assert.equal(projector.at(8).budget, null)
  assert.equal(projector.at(8).tasks[0].changes?.[0].path, 'a.txt')
  assert.equal(projector.at(3).tasks[0].changes, undefined)
})

test('playback honors speed, equal timestamps, pauses represented by long gaps and end of log', () => {
  const doc = parseReplay(log(event(1, 'run.status', { status: 'queued' }, null, 0),
    event(2, 'log', { message: 'two' }, null, 1000), event(3, 'log', { message: 'three' }, null, 1000),
    event(4, 'run.status', { status: 'completed' }, null, 100000)))
  let position = advanceReplay(doc, seekReplay(doc, 0), 0, 1)
  assert.equal(position.cursor, 1)
  position = advanceReplay(doc, position, 500, 2)
  assert.equal(position.cursor, 3)
  assert.equal(position.time, 1000)
  assert.equal(advanceReplay(doc, position, 100, 0.5).cursor, 3)
  assert.deepEqual(advanceReplay(doc, position, 1e6, 16), { cursor: 4, time: 100000 })
  assert.equal(seekReplay(doc, 2).cursor, 2, 'step selects one of simultaneous events')
  assert.equal(seekReplay(doc, -10).cursor, 0)
  assert.equal(seekReplay(doc, Infinity).cursor, 0)
  assert.equal(seekReplay(doc, 100).cursor, 4)
  assert.equal(replayTime(3661000), '1:01:01')
})

test('logs handle BOM, CRLF, duplicate records, invalid lines, torn tails and clock reversal visibly', () => {
  const a = event(1, 'run.status', { status: 'queued' }, null, 3000)
  const b = event(2, 'run.status', { status: 'running' }, null, 1000)
  const doc = parseReplay('\uFEFF' + log(b, a, a).replaceAll('\n', '\r\n') + '{"seq":')
  assert.deepEqual(doc.events.map(e => e.seq), [1, 2])
  assert.deepEqual(doc.offsets, [0, 0])
  assert.equal(doc.warnings.length, 4)
  assert.equal(new ReplayProjector(doc).at(2).status, 'running')
  assert.throws(() => parseReplay(log(a, { ...a, data: { status: 'failed' } })), /冲突/)
  assert.throws(() => parseReplay(log(a, { ...b, run_id: 'foreign' })), /另一运行/)
  assert.throws(() => parseReplay(log(a), { id: 'foreign', project_id: 'p' }), /另一运行/)
  assert.throws(() => parseReplay('{broken'), /未找到有效/)
  assert.throws(() => parseReplay(''), /未找到有效/)
  assert.equal(parseReplay('', { id: 'r', project_id: 'p' }).events.length, 0)
})

test('unknown and malformed event payloads cannot inject markup, execute tools or crash the feed', () => {
  const doc = parseReplay(log(event(1, 'tool.started', { tool: { html: '<script>fail()</script>' }, arguments: '<script>fail()</script>' }),
    event(2, 'agent.message', { text: { toString: 'evil' } }),
    event(3, 'run.routing', {}), event(4, 'agent.steered', { revision: { toString: 'evil' } }),
    event(5, 'task.status', { status: '__proto__', title: {}, result: { unsafe: 1 } }, 'a'),
    event(6, 'plan.created', { tasks: [null, 1, task, task] }),
    event(7, 'future.event', { arbitrary: '<script>fail()</script>' })))
  const frame = new ReplayProjector(doc).at(7)
  assert.equal(frame.tasks.length, 1)
  assert.equal(frame.tasks[0].status, 'pending')
  assert.equal(frame.feed.filter(item => item.kind === 'tool')[0].arguments, '<script>fail()</script>')
  assert.equal(doc.events[6].type, 'future.event', 'unknown events remain inspectable')
})

test('long recordings use the full log and cached seeks equal independent replay', () => {
  const events = Array.from({ length: 1400 }, (_, i) => event(i + 1, 'agent.model_call', { model: 'mock', status: 'completed' }))
  const doc = parseReplay(log(...events))
  assert.equal(doc.events.length, 1400)
  const projector = new ReplayProjector(doc)
  for (const cursor of [1400, 1, 600, 1200, 250, 0, 1399]) {
    const frame = projector.at(cursor)
    assert.equal(frame.modelCalls, cursor)
    assert.deepEqual(frame, new ReplayProjector(doc).at(cursor))
  }
  assert.deepEqual(events, doc.events, 'projection never mutates source events')
})

test('incomplete logs can create a task from its first observed status without inventing earlier work', () => {
  const doc = parseReplay(log(event(100, 'task.status', { status: 'completed', result: 'known' }, 'missing-plan')))
  assert.match(doc.warnings[0], /缺少开头/)
  const projector = new ReplayProjector(doc)
  assert.deepEqual(projector.at(0).tasks, [])
  assert.equal(projector.at(1).tasks[0].id, 'missing-plan')
  assert.equal(projector.at(1).tasks[0].result, 'known')
})
