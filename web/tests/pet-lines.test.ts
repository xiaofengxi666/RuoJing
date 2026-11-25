import assert from 'node:assert/strict'
import { test } from 'node:test'
import { petBusy, petReact, petRoute, type PetState } from '../src/pet-lines.ts'
import type { RuoEvent } from '../src/types.ts'

const event = (type: string, data: Record<string, unknown>, extra: Partial<RuoEvent> = {}): RuoEvent => ({
  type, data, seq: 1, ts: '2026-11-11T10:00:00Z', project_id: 'p', run_id: 'r1', task_id: null, agent: null, ...extra,
})

/** 依次喂入事件，返回最终状态和每个事件说出的话 */
const feed = (events: RuoEvent[], start: PetState = {}) => {
  let state = start
  const said: (string | null)[] = []
  for (const ev of events) {
    const next = petReact(state, ev)
    state = next.state
    said.push(next.cue?.text ?? null)
  }
  return { state, said }
}

const plan = (tasks: Record<string, unknown>[]) => event('plan.created', { summary: '', tasks })
const TASKS = [
  { id: 't1', title: '搭建主循环', role: 'web_engineer', status: 'pending' },
  { id: 't2', title: '验收', role: 'qa', status: 'pending' },
]

test('a run is narrated from planning to completion with task progress', () => {
  const { said, state } = feed([
    event('run.status', { status: 'planning' }),
    plan(TASKS),
    event('run.status', { status: 'running' }),
    event('task.status', { status: 'running' }, { task_id: 't1', agent: 'web_engineer' }),
    event('task.status', { status: 'completed' }, { task_id: 't1', agent: 'web_engineer' }),
    event('task.status', { status: 'running' }, { task_id: 't2', agent: 'qa' }),
    event('task.status', { status: 'completed' }, { task_id: 't2', agent: 'qa' }),
    event('run.status', { status: 'completed' }),
  ])
  assert.deepEqual(said, [
    '制作人正在拆解需求，稍等一下～',
    '规划完成，共 2 个任务，专家团开工啦～',
    null,
    null,
    '「搭建主循环」完成啦（1/2）',
    'QA 开始验收了，有点紧张……',
    '「验收」完成啦（2/2）',
    '制作完成！快去看看成果吧～',
  ])
  assert.equal(petBusy(state), false)
})

test('milestones pick a motion and bad news stays still', () => {
  const motion = (ev: RuoEvent) => petReact({}, ev).cue?.motion
  assert.equal(motion(event('run.status', { status: 'completed' })), 'lift')
  assert.equal(motion(event('run.status', { status: 'planning' })), 'breeze')
  assert.equal(motion(event('task.status', { status: 'completed' }, { task_id: 't1' })), 'tilt')
  assert.equal(motion(event('run.status', { status: 'failed' })), undefined)
})

test('only nodes that need the creator count as unread on the bell', () => {
  const alert = (ev: RuoEvent) => petReact({}, ev).cue?.alert === true
  for (const status of ['awaiting_approval', 'completed', 'incomplete', 'failed', 'interrupted']) {
    assert.equal(alert(event('run.status', { status })), true, status)
  }
  assert.equal(alert(event('run.status', { status: 'planning' })), false)
  assert.equal(alert(plan(TASKS)), false)
  assert.equal(alert(event('task.status', { status: 'completed' }, { task_id: 't1' })), false)
  assert.equal(alert(event('task.status', { status: 'failed' }, { task_id: 't1' })), false)
})

test('a message goes to the working run, else to plan review, else starts a new run', () => {
  const chats = { active_id: 'current', default_id: 'first' }
  const run = (id: string, status: string, conversation_id = 'current') => ({ id, status, conversation_id })
  const route = (active: Parameters<typeof petRoute>[0]) => petRoute(active, chats)
  assert.deepEqual(route([]), { kind: 'start' })
  // 等待恢复的运行收不了补充要求
  assert.deepEqual(route([run('a', 'interrupted')]), { kind: 'start' })
  assert.deepEqual(route([run('a', 'running')]), { kind: 'steer', runId: 'a' })
  assert.deepEqual(route([run('a', 'planning')]), { kind: 'steer', runId: 'a' })
  assert.deepEqual(route([run('a', 'queued')]), { kind: 'steer', runId: 'a' })
  // 排队中的排在前面（新的在前），仍交给正在制作的那个
  assert.deepEqual(route([run('b', 'queued'), run('a', 'running')]), { kind: 'steer', runId: 'a' })
  // 计划待确认时后端不收补充要求
  assert.deepEqual(route([run('a', 'awaiting_approval')]), { kind: 'review', runId: 'a' })
  assert.deepEqual(route([run('b', 'queued'), run('a', 'awaiting_approval')]), { kind: 'review', runId: 'a' })
  const legacy = { id: 'old', status: 'running' }
  assert.deepEqual(route([legacy, run('b', 'running', 'other'), run('a', 'awaiting_approval')]), { kind: 'review', runId: 'a' })
  assert.deepEqual(route([legacy, run('b', 'queued', 'other'), { ...run('v', 'running'), purpose: 'verification' }]), { kind: 'start' })
  assert.deepEqual(petRoute([legacy], { ...chats, active_id: 'first' }), { kind: 'steer', runId: 'old' })
})

test('process events and events without a run stay silent', () => {
  const { said, state } = feed([
    event('agent.delta', { text: '正在写代码' }),
    event('tool.started', { tool: 'write_file' }),
    event('project.updated', {}, { run_id: null }),
  ])
  assert.deepEqual(said, [null, null, null])
  assert.deepEqual(state, {})
})

test('a repeated run status is announced once', () => {
  const { said } = feed([event('run.status', { status: 'failed' }), event('run.status', { status: 'failed' })])
  assert.deepEqual(said, ['运行失败了……制作记录里有原因', null])
})

test('an approved plan is announced once, by the plan itself', () => {
  const { said, state } = feed([event('run.status', { status: 'awaiting_approval' }), plan(TASKS), event('run.status', { status: 'running' })])
  assert.deepEqual(said, ['计划拟好啦，等你确认～', '规划完成，共 2 个任务，专家团开工啦～', null])
  assert.equal(petBusy(state), true)
})

test('replans update the task list without announcing a new plan', () => {
  const { said } = feed([
    plan(TASKS),
    event('task.status', { status: 'completed' }, { task_id: 't1' }),
    plan([{ ...TASKS[0], status: 'completed' }, { ...TASKS[1], superseded: true }, { id: 't3', title: '补救', role: 'web_engineer', status: 'pending' }]),
    event('task.status', { status: 'completed' }, { task_id: 't3' }),
  ])
  assert.deepEqual(said.slice(2), ['计划有调整，专家团继续推进～', '「补救」完成啦（2/2）'])
})

test('tasks from a run joined midway fall back to generic lines', () => {
  const { said } = feed([
    event('task.status', { status: 'completed' }, { task_id: 'x', agent: 'web_engineer' }),
    event('task.status', { status: 'failed' }, { task_id: 'y', agent: 'web_engineer' }),
    event('task.status', { status: 'running' }, { task_id: 'z', agent: 'playtester' }),
  ])
  assert.deepEqual(said, ['又完成一个任务啦～', '有个任务没做成，专家团会想办法补救', '试玩员进场，开始试玩啦～'])
})

test('a queued run does not erase the titles of the run in progress', () => {
  const { said } = feed([
    plan(TASKS),
    event('run.status', { status: 'queued' }, { run_id: 'r2' }),
    event('task.status', { status: 'completed' }, { task_id: 't1' }),
  ])
  assert.equal(said[2], '「搭建主循环」完成啦（1/2）')
})

test('long task titles are shortened and old runs are forgotten', () => {
  const long = feed([
    plan([{ id: 't1', title: '实现带有二段跳与冲刺的角色控制器和关卡', role: 'web_engineer', status: 'pending' }]),
    event('task.status', { status: 'incomplete' }, { task_id: 't1' }),
  ])
  assert.equal(long.said[1], '「实现带有二段跳与冲刺的角色控制器…」还差一点，等会儿再补')
  const many = feed(['a', 'b', 'c', 'd', 'e', 'f'].map(run_id => event('run.status', { status: 'planning' }, { run_id })))
  assert.deepEqual(Object.keys(many.state), ['c', 'd', 'e', 'f'])
})
