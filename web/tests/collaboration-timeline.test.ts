import assert from 'node:assert/strict'
import { test } from 'node:test'
import { buildCollaborationTimeline } from '../src/collaboration-timeline.ts'
import type { FeedItem } from '../src/feed.ts'
import type { PlaytestEvidence, Run, Task } from '../src/types.ts'

const task = (id: string, overrides: Partial<Task> = {}): Task => ({
  id,
  role: 'web_engineer',
  title: `任务 ${id}`,
  instructions: '',
  depends_on: [],
  status: 'completed',
  result: '',
  error: '',
  artifacts: [],
  started_at: '2026-12-06T10:00:00Z',
  finished_at: '2026-12-06T10:01:00Z',
  ...overrides,
})

const evidence = (id: string, overrides: Partial<PlaytestEvidence> = {}): PlaytestEvidence => ({
  id,
  name: '首屏与主循环',
  device: 'desktop',
  ok: true,
  revision: 'abcdef1234567890',
  report_url: `/files/p1/runtime/playtests/${id}/report.json`,
  screenshots: [
    { file: '01-start.png', label: '开始界面', url: `/files/p1/runtime/playtests/${id}/01-start.png`, width: 1280, height: 720 },
  ],
  checks: [{ area: 'core', label: '启动无错', passed: true, actual: true }],
  errors: [],
  ...overrides,
})

const baseRun = (overrides: Partial<Run> = {}): Run => ({
  id: 'run_1',
  project_id: 'proj_1',
  prompt: '做一个星际躲避游戏',
  mode: 'team',
  role: null,
  status: 'running',
  plan_summary: '',
  tasks: [],
  summary: '',
  error: '',
  created_at: '2026-12-06T10:00:00Z',
  finished_at: null,
  usage: { prompt_tokens: 0, completion_tokens: 0 },
  ...overrides,
})

test('derives live member states including waiting background job, blocked dependencies, and active tool', () => {
  const run = baseRun({
    tasks: [
      task('t1', { role: 'artist', title: '角色原画', status: 'running', finished_at: null }),
      task('t2', { role: 'web_engineer', title: '核心逻辑', status: 'running', finished_at: null }),
      task('t3', { role: 'playtester', title: '实机试玩', status: 'pending', depends_on: ['t2'], started_at: null, finished_at: null }),
      task('t4', { role: 'qa', title: '独立复查', status: 'pending', depends_on: [], started_at: null, finished_at: null }),
      task('t_old', { role: 'web_engineer', title: '旧版实现', status: 'incomplete', superseded: true }),
    ],
  })
  const feed: FeedItem[] = [
    { id: '1', ts: '2026-12-06T10:00:05Z', task_id: 't1', agent: 'artist', kind: 'status', tone: 'info', text: '正在等待后台任务；有补充要求可以继续发送。' },
    { id: '2', ts: '2026-12-06T10:00:06Z', task_id: 't2', agent: 'web_engineer', kind: 'tool', call_id: 'c1', tool: 'write_file', arguments: {}, done: false },
  ]
  const data = buildCollaborationTimeline(run, feed)
  assert.deepEqual(data.members.map(m => [m.taskId, m.liveState, m.liveLabel, m.activeTool]), [
    ['t1', 'waiting_job', '等待后台任务', undefined],
    ['t2', 'working', '进行中', 'write_file'],
    ['t3', 'blocked_deps', '等待依赖', undefined],
    ['t4', 'queued', '就绪排队', undefined],
  ])
  assert.equal(data.hasContent, true)
})

test('merges directed notes with receipts, handoff reviews, and in-session model switches in chronological order', () => {
  const run = baseRun({
    tasks: [
      task('t1', { role: 'artist', title: '立绘规范' }),
      task('t2', {
        role: 'web_engineer',
        title: '核心实现',
        model_switches: [{ round: 1, from_model: 'fast', to_model: 'lead', mode: 'fusion', reason: 'max_steps', at: '2026-12-06T10:02:00Z' }],
      }),
    ],
    notes: [
      {
        seq: 1,
        task_id: 't1',
        role: 'artist',
        kind: 'interface',
        text: '角色精灵帧尺寸 64x64',
        ts: '2026-12-06T10:01:00Z',
        mentions: { task_ids: ['t2'], roles: ['web_engineer'] },
      },
    ],
    note_receipts: { '1': ['task:t2'] },
    handoff_reviews: [
      {
        id: 'hr1',
        task_id: 't2',
        started_at: '2026-12-06T10:03:00Z',
        finished_at: '2026-12-06T10:03:10Z',
        status: 'advice',
        findings: [{ detail: '精灵宽高未对齐', recommendation: '读取 sprite.json', affected_task_ids: ['t2'], evidence: [] }],
      },
    ],
    fusion_escalations: [{ task_id: 't2', reason: '步数用完', at: '2026-12-06T10:02:00Z', in_session: true }],
  })
  const data = buildCollaborationTimeline(run)
  assert.deepEqual(data.board.map(item => item.kind), ['note', 'model_switch', 'handoff'])
  const note = data.board[0]
  assert.equal(note.kind, 'note')
  assert.deepEqual(note.mentionTargets, ['@t2', '@web_engineer'])
  assert.deepEqual(note.deliveredTo, ['task:t2'])
})

test('deduplicates playtest screenshots across playtests and experience reports and tracks revision milestones', () => {
  const ev1 = evidence('pt_1', { revision: '11111111aaaaaaaa', ok: false, errors: ['按钮遮挡'] })
  const ev2 = evidence('pt_2', { revision: '11111111aaaaaaaa', device: 'mobile', name: '手机布局', ok: false })
  const ev3 = evidence('pt_3', { revision: '22222222bbbbbbbb', ok: true, visual_review: { observations: '修复后按钮完整可见\n第二行', issues: [], limitations: '' } })
  const run = baseRun({
    tasks: [
      task('t1', {
        role: 'playtester',
        title: '首轮试玩',
        superseded: true,
        playtests: [ev1, ev2],
        experience: { passed: false, summary: '', revision: ev1.revision, evidence: [ev1], issues: [], suggestions: [], unverified: [] },
      }),
      task('t2', {
        role: 'playtester',
        title: '修复后回归试玩',
        playtests: [ev3],
      }),
    ],
    staged_publication: { revision: '22222222bbbbbbbb', files: ['index.html', 'game.js'] },
  })
  const data = buildCollaborationTimeline(run)
  assert.equal(data.screenshots.length, 3)
  assert.deepEqual(
    data.screenshots.map(s => [s.evidenceId, s.milestoneIndex, s.revisionChanged, s.superseded, s.ok]),
    [
      ['pt_1', 1, true, true, false],
      ['pt_2', 1, false, true, false],
      ['pt_3', 2, true, false, true],
    ],
  )
  assert.equal(data.screenshots[2].visualSummary, '修复后按钮完整可见')
  assert.deepEqual(data.staging, { kind: 'workspace', active: false, published: true, fileCount: 2, revision: '22222222bbbbbbbb' })
})

test('stays empty when a single-task run has no notes, switches, screenshots, or staging metadata', () => {
  const run = baseRun({ tasks: [task('t1')] })
  const data = buildCollaborationTimeline(run)
  assert.equal(data.hasContent, false)
})
