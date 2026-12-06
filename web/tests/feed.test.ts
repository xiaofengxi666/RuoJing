import assert from 'node:assert/strict'
import { test } from 'node:test'
import { reduceFeed, reduceRun, type FeedItem } from '../src/feed.ts'
import type { RuoEvent, Run } from '../src/types.ts'

const event = (type: string, task_id: string, data: Record<string, unknown>): RuoEvent => ({
  type, task_id, data, seq: 1, ts: '2026-10-10T10:00:00Z', project_id: 'p', run_id: 'r', agent: 'qa',
})

test('a running team receives the frozen decision evidence and its planned roles', () => {
  const run = { tasks: [], context: { captured_at: 'earlier' } } as unknown as Run
  const memories = [{ id: 'mem_jump', kind: 'decision', revision: 1, decision_links: [
    { relation: 'adopted', run_id: 'previous', task_id: 'cliff' }] }]
  const recalled = event('decisions.recalled', '', { project_memories: memories })
  const saved = reduceRun(run, recalled)
  assert.deepEqual(reduceRun(saved, recalled), saved)
  const planned = reduceRun(saved, event('plan.created', '', { tasks: [
    { id: 'cliff2', role: 'level_designer', decision_ids: ['mem_jump'] }] }))
  assert.equal(planned.context?.captured_at, 'earlier')
  assert.deepEqual(planned.context?.project_memories, memories)
  assert.deepEqual(planned.tasks[0].decision_ids, ['mem_jump'])
})

test('committed Wiki search sources survive event replay without double counting', () => {
  const run = { tasks: [] } as unknown as Run
  const search = { id: 'wiki_1', query: 'Player', platform: 'godot', version: '4.7', revision: 'a'.repeat(40),
    session_id: 'task:doc', task_id: 'doc', role: 'godot_engineer', ts: '2026-11-23T00:00:00Z', sources: [] }
  const ev = event('tool.completed', 'doc', { tool: 'search_game_wiki', ok: true, receipt: { game_wiki_search: search } })
  const updated = reduceRun(run, ev)
  assert.deepEqual(updated.game_wiki_searches, [search])
  assert.equal(reduceRun(updated, ev), updated)
})

test('producer advice replays once on a legacy run and leaves the QA verdict independent', () => {
  const run = { tasks: [{ id: 'qa', qa: { passed: false } }] } as unknown as Run
  const review = { id: 'check-1', task_id: 'build', status: 'advice', findings: [{ detail: '短跳距离不足' }] }
  const ev = event('producer.handoff_review', '', review)
  const updated = reduceRun(reduceRun(run, ev), ev)
  assert.deepEqual(updated.handoff_reviews, [review])
  assert.equal(updated.tasks, run.tasks)
  assert.match((reduceFeed([], ev, () => '实现')[0] as { text: string }).text, /实现.*1 条建议/)
  assert.deepEqual(reduceFeed([], event('producer.handoff_review', '', { ...review, status: 'unverified' }), () => ''), [])
})

test('fusion escalation appears in live plans and survives legacy events', () => {
  const run = { tasks: [], plan_summary: '' } as unknown as Run
  const policy = { enabled: true, lead_model: 'leader', executor_model: 'economy' }
  const escalations = [{ task_id: 'repair', reason: '验收发现严重问题', at: '2026-11-15T10:00:00Z' }]
  const updated = reduceRun(run, event('plan.created', '', { team_fusion: policy, fusion_escalations: escalations }))
  assert.deepEqual(updated.team_fusion, policy)
  assert.deepEqual(updated.fusion_escalations, escalations)
  const legacy = reduceRun(updated, event('plan.created', '', { summary: '继续修复' }))
  assert.deepEqual(legacy.team_fusion, policy)
  assert.deepEqual(legacy.fusion_escalations, escalations)
})

test('background receipt and waiting do not mark a tool completed', () => {
  let feed = reduceFeed([], event('tool.started', 'asset', { call_id: 'c1', tool: 'generate_image' }), () => '')
  feed = reduceFeed(feed, event('job.background', 'asset', { job_id: 'j1', call_id: 'c1' }), () => '')
  feed = reduceFeed(feed, event('agent.waiting', 'asset', { job_ids: ['j1'] }), () => '')
  assert.equal(feed.find(item => item.kind === 'tool')?.done, false)
  feed = reduceFeed(feed, event('tool.completed', 'asset', { call_id: 'c1', ok: true, output: 'synthetic asset' }), () => '')
  feed = reduceFeed(feed, event('job.delivered', 'asset', { job_id: 'j1', ok: true }), () => '')
  assert.equal(feed.find(item => item.kind === 'tool')?.done, true)
  assert.equal(feed.filter(item => item.kind === 'tool').length, 1)
})

test('strategy observations survive task updates without becoming QA or acceptance playtests', () => {
  const pairs = [{ id: 'pair', comparable: true, revision: 'current', routes: [] }]
  const run = { tasks: [{ id: 'player', status: 'running' }] } as unknown as Run
  const updated = reduceRun(run, event('task.status', 'player', { strategy_comparisons: pairs }))
  const task = reduceRun(updated, event('task.status', 'player', { status: 'completed' })).tasks[0]
  assert.deepEqual(task.strategy_comparisons, pairs)
  assert.equal(task.playtests, undefined)
  assert.equal(task.qa, undefined)
})

test('peer review evidence survives live updates and hook audits stay quiet unless actionable', () => {
  const report = { passed: false, summary: '接口需修复', files: { 'src/input.js': 'revision' },
    issues: [{ severity: 'major', owner: 'web_engineer', path: 'src/input.js', detail: '导出名称与调用方不一致' }] }
  const run = { tasks: [{ id: 'review', status: 'running' }] } as unknown as Run
  const updated = reduceRun(run, event('task.status', 'review', { status: 'completed', peer_review_report: report }))
  assert.deepEqual(updated.tasks[0].peer_review_report, report)
  assert.deepEqual(reduceFeed([], event('harness.hook', 'review', { action: 'continue' }), () => ''), [])
  assert.equal(reduceFeed([], event('harness.hook', 'review', { action: 'block', message: '需要当前版本校验' }), () => '').length, 1)
  assert.equal(reduceFeed([], event('peer_review.report', 'review', report), () => '').length, 1)
})

test('run budget events update usage without feed noise and survive pause/resume replay', () => {
  const budget = { limit: 1000, used: 800, reserved: 0, remaining: 200, exhausted: false,
    blocked: true, required: 356, estimated_tokens: 0, unknown_requests: 0 }
  const usage = { prompt_tokens: 600, completion_tokens: 200 }
  const ev = event('run.budget', '', { ...budget, action: 'usage', usage })
  let run = reduceRun({ tasks: [], usage: {} } as unknown as Run, ev)
  assert.deepEqual(run.token_budget, budget)
  assert.deepEqual(reduceRun(run, ev).usage, usage)
  assert.deepEqual(reduceFeed([], ev, () => ''), [])
  const paused = event('run.budget', '', { ...budget, action: 'paused', message: '预算不足' })
  run = reduceRun(run, paused)
  assert.equal(run.pause_reason, 'run_token_budget')
  assert.equal(reduceFeed([], paused, () => '').length, 1)
  const increased = event('run.budget', '', { ...budget, limit: 2000, blocked: false, remaining: 1200,
    required: 0, action: 'increased', message: '已提高预算' })
  run = reduceRun(run, increased)
  assert.equal(run.pause_reason, null)
  assert.equal(run.token_budget?.limit, 2000)
  assert.deepEqual(run.usage, usage)
  run = reduceRun(run, event('run.status', '', { status: 'queued', pause_reason: null }))
  assert.equal(run.finished_at, null)
  assert.equal(run.status, 'queued')
})

test('review evidence and cost estimates survive live run updates', () => {
  const costs = { currencies: { CNY: { amount: 0.02, calls: 2 } }, unpriced_calls: 1, reasons: { price_missing: 1 } }
  const review = { id: 'review_1', run_id: 'r', task_id: 'qa', session_id: 'task:qa', source: 'qa' as const,
    reviewer_role: 'qa', decision: 'failed' as const, summary: '发现回归', findings: [], evidence_refs: [] }
  let run = reduceRun({ tasks: [{ id: 'qa', status: 'running' }] } as unknown as Run,
    event('task.status', 'qa', { status: 'incomplete', review_results: [review] }))
  run = reduceRun(run, event('run.cost', '', { cost_summary: costs }))
  assert.deepEqual(run.tasks[0].review_results, [review])
  assert.deepEqual(run.cost_summary, costs)
  assert.deepEqual(reduceFeed([], event('run.cost', '', { cost_summary: costs }), () => ''), [])
})

test('rate-limit pause survives status replay and clears on explicit resume', () => {
  const tasks = [{ id: 'done', status: 'completed' }, { id: 'waiting', status: 'pending' }]
  const pausedEvent = event('run.status', '', { status: 'interrupted', pause_reason: 'rate_limited', error: 'synthetic rate limit' })
  const run = { status: 'running', tasks, finished_at: null } as unknown as Run
  const paused = reduceRun(reduceRun(run, pausedEvent), pausedEvent)
  assert.equal(paused.status, 'interrupted')
  assert.equal(paused.pause_reason, 'rate_limited')
  assert.equal(paused.finished_at, null)
  assert.deepEqual(paused.tasks, tasks)
  const resumed = reduceRun(paused, event('run.status', '', { status: 'queued', pause_reason: null, error: '' }))
  assert.equal(resumed.pause_reason, null)
  assert.equal(resumed.error, '')
  assert.equal(resumed.status, 'queued')
  assert.deepEqual(resumed.tasks, tasks)
})

test('automatic route upgrades are visible and survive event replay', () => {
  const routing = { version: 1, strategy: 'team', reason: '验收未通过，升级修复', escalated: true, history: [] }
  const ev = event('run.routing', '', { routing })
  const run = reduceRun({ tasks: [] } as unknown as Run, ev)
  assert.deepEqual(reduceRun(run, ev).routing, routing)
  const feed = reduceFeed([], ev, () => '')
  assert.ok(feed[0].kind === 'status' && feed[0].text === routing.reason)
})

test('acceptance changes and final QA arrive live without losing the revised contract', () => {
  const run = { tasks: [] } as unknown as Run
  const acceptance = { goal: '保留移动，改善攻击', scope: 'increment', criteria: [] }
  const history = [{ contract: acceptance, steering_revision: 1 }]
  const changed = reduceRun(run, event('acceptance.updated', '', { acceptance, acceptance_history: history }))
  assert.equal(changed.acceptance?.goal, acceptance.goal)
  assert.equal(changed.acceptance_history?.length, 1)
  const planned = reduceRun(changed, event('plan.created', '', { tasks: [{ id: 'qa2' }], final_qa_id: 'qa2' }))
  assert.equal(planned.final_qa_id, 'qa2')
  assert.deepEqual(planned.acceptance, acceptance)
  const feed = reduceFeed([], event('acceptance.updated', '', { acceptance }), () => '')
  assert.ok(feed[0].kind === 'status' && feed[0].text.includes('验收清单'))
})

test('playtest evidence and experience verdict arrive without reloading the run', () => {
  const run = { tasks: [{ id: 'experience', status: 'running' }] } as Run
  const experience = { passed: false, summary: '重开无效', evidence: [], issues: [], suggestions: [], unverified: [] }
  const playtests = [{ id: 'pt_a', ok: false, screenshots: [{ url: '/files/p/runtime/frame.png' }] }]
  const updated = reduceRun(run, event('task.status', 'experience', { status: 'completed', experience, playtests }))
  assert.deepEqual(updated.tasks[0].experience, experience)
  assert.deepEqual(updated.tasks[0].playtests, playtests)
  const later = reduceRun(updated, event('task.status', 'experience', { result: '已有记录' }))
  assert.deepEqual(later.tasks[0].experience, experience)
})

test('interrupted runs stop streams without marking the run finished; resume is visible', () => {
  let feed = reduceFeed([], event('agent.delta', 'task', { text: 'partial' }), () => '')
  feed = reduceFeed(feed, event('run.status', 'task', { status: 'interrupted' }), () => '')
  assert.ok(feed[0].kind === 'text' && !feed[0].streaming)
  assert.ok(feed[1].kind === 'status' && feed[1].text.includes('待恢复'))
  const run = { status: 'running', finished_at: null } as Run
  const interrupted = reduceRun(run, event('run.status', 'task', { status: 'interrupted' }))
  assert.equal(interrupted.finished_at, null)
  feed = reduceFeed(feed, event('agent.resumed', 'task', { step: 7 }), () => '')
  assert.ok(feed[2].kind === 'status' && feed[2].text.includes('第 7 步'))
  assert.equal(reduceRun(interrupted, event('run.status', 'task', { status: 'queued' })).status, 'queued')
})

test('steering receipt and scheduling update in place while delivery stays visible', () => {
  const run = { tasks: [], steering: [] } as unknown as Run
  const item = { id: 'one', seq: 1, text: '新增键盘操作', status: 'queued', tasks: [] }
  const received = reduceRun(run, event('run.steering', '', { items: [item] }))
  assert.equal(received.steering?.length, 1)
  const scheduled = reduceRun(received, event('run.steering', '', { items: [{ ...item, status: 'scheduled', tasks: ['fix'] }] }))
  assert.equal(scheduled.steering?.length, 1)
  assert.equal(scheduled.steering?.[0].status, 'scheduled')
  assert.equal(received.steering?.[0].status, 'queued')
  const feed = reduceFeed([], event('agent.steered', 'worker', { revision: 1 }), () => '')
  assert.ok(feed[0].kind === 'status' && feed[0].text.includes('补充要求'))
})

test('steering follow-up task links receive live task status updates', () => {
  const item = { id: 'one', seq: 1, text: '新增键盘操作', status: 'scheduled', tasks: ['fix'] }
  const run = { tasks: [], steering: [item] } as unknown as Run
  const planned = reduceRun(run, event('plan.created', '', { tasks: [{
    id: 'fix', title: '补充键盘操作', status: 'pending', role: 'web_engineer', instructions: '', depends_on: [],
    result: '', error: '', artifacts: [],
  }] }))
  assert.equal(planned.tasks[0].status, 'pending')
  const completed = reduceRun(planned, event('task.status', 'fix', { status: 'completed' }))
  assert.equal(completed.tasks[0].status, 'completed')
  assert.deepEqual(completed.steering?.[0].tasks, ['fix'])
})

test('tool results match the open call in the same task even when ids repeat', () => {
  let feed: FeedItem[] = []
  for (const task of ['first', 'second']) feed = reduceFeed(feed, event('tool.started', task, { call_id: 'same', tool: 'read_file' }), () => '')
  feed = reduceFeed(feed, event('tool.completed', 'first', { call_id: 'same', ok: true, output: 'first result' }), () => '')
  assert.equal(feed[0].kind === 'tool' && feed[0].output, 'first result')
  assert.equal(feed[1].kind === 'tool' && feed[1].done, false)
  feed = reduceFeed(feed, event('tool.started', 'first', { call_id: 'same', tool: 'read_file' }), () => '')
  feed = reduceFeed(feed, event('tool.completed', 'first', { call_id: 'same', ok: false, output: 'later result' }), () => '')
  assert.equal(feed[0].kind === 'tool' && feed[0].output, 'first result')
  assert.equal(feed[2].kind === 'tool' && feed[2].output, 'later result')
})

test('recovery and compaction events are visible and diagnostics survive updates', () => {
  let feed: FeedItem[] = []
  for (const [type, data] of [
    ['agent.retry', { delay_seconds: 2, attempt: 1, max_retries: 3 }],
    ['agent.compacted', { before_chars: 170000, after_chars: 80000 }],
    ['agent.recovery', { message: '换一种方法' }],
  ] as const) feed = reduceFeed(feed, event(type, 'task', data), () => '')
  assert.equal(feed.length, 3)
  assert.ok(feed.every(item => item.kind === 'status'))
  const diagnostics = { context_compactions: 1, model_retries: 2, peak_request_chars: 100000 }
  const run = { tasks: [{ id: 'task', status: 'running' }] } as Run
  const updated = reduceRun(run, event('task.status', 'task', { status: 'completed', steps: 8, diagnostics }))
  assert.equal(updated.tasks[0].steps, 8)
  assert.deepEqual(updated.tasks[0].diagnostics, diagnostics)
})

test('context recovery distinguishes inference retries and summary fallback', () => {
  let feed: FeedItem[] = []
  for (const [type, data] of [
    ['agent.compacting', { phase: 'summary' }],
    ['agent.compacted', { before_chars: 30000, after_chars: 12000, summary_mode: 'llm' }],
    ['agent.retry', { kind: 'context_overflow', attempt: 2, max_retries: 3 }],
    ['agent.compacted', { before_chars: 12000, after_chars: 6000, summary_mode: 'fallback', summary_error: 'context_limit' }],
  ] as const) feed = reduceFeed(feed, event(type, 'task', data), () => '')
  assert.ok(feed[0].kind === 'status' && feed[0].text.includes('未完成事项'))
  assert.ok(feed[1].kind === 'status' && feed[1].text.includes('已生成进展摘要'))
  assert.ok(feed[2].kind === 'status' && feed[2].text.includes('上下文超限') && feed[2].text.includes('2/3'))
  assert.ok(feed[3].kind === 'status' && feed[3].text.includes('历史节选'))
})

test('cancelled tasks close pending streams and tool indicators without affecting another task', () => {
  let feed: FeedItem[] = []
  for (const task of ['first', 'second']) {
    feed = reduceFeed(feed, event('tool.started', task, { call_id: 'same', tool: 'engine_run' }), () => '')
    feed = reduceFeed(feed, event('agent.delta', task, { text: 'partial' }), () => '')
  }
  feed = reduceFeed(feed, event('task.status', 'first', { status: 'cancelled' }), id => id)
  assert.equal(feed[0].kind === 'tool' && feed[0].done, true)
  assert.equal(feed[1].kind === 'text' && feed[1].streaming, false)
  assert.equal(feed[2].kind === 'tool' && feed[2].done, false)
  assert.equal(feed[3].kind === 'text' && feed[3].streaming, true)
  feed = reduceFeed(feed, event('run.status', '', { status: 'cancelled' }), () => '')
  assert.ok(feed.every(item => item.kind !== 'tool' || item.done))
  assert.ok(feed.every(item => item.kind !== 'text' || !item.streaming))
})

test('remaining step reminders are visible in the task feed', () => {
  const feed = reduceFeed([], event('agent.budget', 'build', { message: '本阶段还剩 4 步。', remaining_steps: 4 }), () => '')
  assert.ok(feed[0].kind === 'status' && feed[0].text === '本阶段还剩 4 步。')
})

test('on-demand skill loads show in the feed and are recorded once per session', () => {
  const load = { skill_id: 'web-game', name: '网页小游戏', version: 1, role: 'web_engineer', task_id: 'build', session_id: 'task:build', ts: '2026-10-10T10:00:00Z' }
  const feed = reduceFeed([], event('skill.loaded', 'build', load), () => '')
  assert.ok(feed[0].kind === 'status' && feed[0].text === '加载技能：网页小游戏 · v1')
  const run = { tasks: [] } as unknown as Run
  const once = reduceRun(run, event('skill.loaded', 'build', load))
  const twice = reduceRun(once, event('skill.loaded', 'build', load))
  assert.deepEqual(twice.skill_loads, [load])
  const other = reduceRun(twice, event('skill.loaded', 'qa', { ...load, role: 'qa', task_id: 'qa', session_id: 'task:qa' }))
  assert.equal(other.skill_loads?.length, 2)
})

test('on-demand knowledge reads show in the feed and are recorded once per session and range', () => {
  const read = { knowledge_id: 'kn_1', title: '关卡数值', version: 2, role: 'web_engineer', task_id: 'build', session_id: 'task:build', ranges: [[0, 6000]], chars: 6000, ts: '2026-10-14T10:00:00Z' }
  const feed = reduceFeed([], event('knowledge.read', 'build', read), () => '')
  assert.ok(feed[0].kind === 'status' && feed[0].text === '查阅知识：关卡数值 · v2 · 6000 字')
  const run = { tasks: [] } as unknown as Run
  const once = reduceRun(run, event('knowledge.read', 'build', read))
  const twice = reduceRun(once, event('knowledge.read', 'build', read))
  assert.deepEqual(twice.knowledge_reads, [read])
  const next = reduceRun(twice, event('knowledge.read', 'build', { ...read, ranges: [[6000, 12000]] }))
  assert.equal(next.knowledge_reads?.length, 2)
})

test('a stream retry drops the unfinished text of its own task so the regenerated reply is not duplicated', () => {
  let feed = reduceFeed([], event('agent.delta', 'other', { text: '别的任务' }), () => '')
  feed = reduceFeed(feed, event('agent.delta', 'task', { text: '一半的回' }), () => '')
  feed = reduceFeed(feed, event('agent.retry', 'task', { kind: 'stream', reset: true, attempt: 1, max_retries: 2, delay_seconds: 2 }), () => '')
  assert.deepEqual(feed.map((item) => item.kind), ['text', 'status'])
  assert.ok(feed[0].kind === 'text' && feed[0].text === '别的任务')
  assert.ok(feed[1].kind === 'status' && feed[1].text.includes('重新生成（1/2）'))
  feed = reduceFeed(feed, event('agent.delta', 'task', { text: '完整回复' }), () => '')
  assert.ok(feed[2].kind === 'text' && feed[2].text === '完整回复')
})

test('steering read by an expert is marked received so edit/withdraw disable immediately', () => {
  const item = (id: string, seq: number) => ({ id, seq, text: id, created_at: '', status: 'queued' as const, tasks: [] })
  const run = { tasks: [], steering: [item('s1', 1), item('s2', 2)] } as unknown as Run
  const received = event('agent.steered', 't1', { ids: ['s1'], revision: 1, reader: 'task:t1' })
  const next = reduceRun(run, received)
  assert.deepEqual(next.steering?.map(entry => !!entry.received), [true, false])
  assert.deepEqual(next.steering?.[0].received_by, ['task:t1'])
  // 重复回放不产生新对象
  assert.equal(reduceRun(next, received), next)
})

test('directed team notes show mention targets and delivery notices in feed and update run state', () => {
  const noteEv = event('team.note', 'art', {
    seq: 1, task_id: 'art', role: 'artist', kind: 'interface', text: '主角尺寸 64x64', ts: '2026-12-06T10:00:00Z',
    mentions: { task_ids: ['build'], roles: ['web_engineer'] },
  })
  const deliveredEv = event('agent.note_delivered', 'build', { seqs: [1], count: 1, from_tasks: ['art'], reader: 'task:build' })
  let feed = reduceFeed([], noteEv, () => '')
  feed = reduceFeed(feed, deliveredEv, () => '')
  assert.equal(feed.length, 2)
  assert.ok(feed[0].kind === 'status' && feed[0].text.includes('→ @build、@web_engineer') && feed[0].text.includes('64x64'))
  assert.ok(feed[1].kind === 'status' && feed[1].text.includes('已收到 1 条并行同伴的定向团队笔记'))
  const run = { tasks: [{ id: 'build', status: 'running' }] } as unknown as Run
  const withNote = reduceRun(run, noteEv)
  assert.equal(withNote.notes?.length, 1)
  assert.equal(reduceRun(withNote, noteEv), withNote)
  const withReceipt = reduceRun(withNote, deliveredEv)
  assert.deepEqual(withReceipt.note_receipts, { '1': ['task:build'] })
  assert.equal(reduceRun(withReceipt, deliveredEv), withReceipt)
  const switched = reduceRun(withReceipt, event('task.status', 'build', {
    status: 'pending',
    model_switches: [{ round: 1, from_model: 'fast', to_model: 'lead', mode: 'fusion', reason: 'max_steps', at: '2026-12-06T10:01:00Z' }],
  }))
  assert.equal(switched.tasks[0].model_switches?.length, 1)
})
