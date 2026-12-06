import { NOTE_KIND_LABEL, TASK_STATUS_LABEL, type FeedItem } from './feed.ts'
import type { PlaytestEvidence, Run, Task, TaskStatus, TeamNote, VisualFrame } from './types.ts'

export type MemberLiveState = 'working' | 'waiting_job' | 'waiting_user' | 'blocked_deps' | 'queued' | 'done' | 'attention'

export type CollaborationMember = {
  taskId: string
  role: string
  title: string
  status: TaskStatus
  liveState: MemberLiveState
  liveLabel: string
  activeTool?: string
  steps: number
  changedFiles: number
  subagentCount: number
  activeSubagents: number
  modelSwitches: NonNullable<Task['model_switches']>
}

export type CollaborationBoardEntry =
  | {
      kind: 'note'
      id: string
      ts: string
      seq: number
      noteKind: TeamNote['kind']
      noteKindLabel: string
      taskId: string
      role: string
      text: string
      mentionTargets: string[]
      deliveredTo: string[]
    }
  | {
      kind: 'handoff'
      id: string
      ts: string
      taskId: string
      role: string
      summary: string
      detail: string
      affectedTaskIds: string[]
    }
  | {
      kind: 'model_switch'
      id: string
      ts: string
      taskId: string
      role: string
      fromModel: string
      toModel: string
      mode: string
      reason: string
      inSession: boolean
    }

export type ScreenshotTimelinePoint = {
  evidenceId: string
  taskId: string
  taskTitle: string
  role: string
  superseded: boolean
  name: string
  device: 'desktop' | 'mobile'
  ok: boolean
  revision: string
  shortRevision: string
  milestoneIndex: number
  revisionChanged: boolean
  reportUrl: string
  passedChecks: number
  totalChecks: number
  errorCount: number
  visualSummary?: string
  frames: (VisualFrame & { label: string })[]
}

export type StagingSummary = {
  kind: 'godot' | 'workspace'
  active: boolean
  published: boolean
  fileCount: number
  revision?: string
}

export type CollaborationTimelineData = {
  members: CollaborationMember[]
  board: CollaborationBoardEntry[]
  screenshots: ScreenshotTimelinePoint[]
  staging: StagingSummary | null
  hasContent: boolean
}

function latestTaskFeed(feed: FeedItem[], taskId: string): { waitingJob: boolean; activeTool?: string } {
  let activeTool: string | undefined
  let waitingJob = false
  for (let i = feed.length - 1; i >= 0; i--) {
    const item = feed[i]
    if (item.task_id !== taskId || item.subagent_id) continue
    if (activeTool === undefined && item.kind === 'tool' && !item.done) {
      activeTool = item.tool
    }
    if (item.kind === 'status') {
      if (item.text.includes('正在等待后台任务')) waitingJob = true
      break
    }
    if (item.kind === 'text' || item.kind === 'tool') break
  }
  return { waitingJob, activeTool }
}

function deriveMemberState(
  task: Task,
  byId: Map<string, Task>,
  feed: FeedItem[],
): { liveState: MemberLiveState; liveLabel: string; activeTool?: string } {
  if (task.status === 'running') {
    const { waitingJob, activeTool } = latestTaskFeed(feed, task.id)
    if (waitingJob) return { liveState: 'waiting_job', liveLabel: '等待后台任务', activeTool }
    return { liveState: 'working', liveLabel: '进行中', activeTool }
  }
  if (task.status === 'waiting_for_user') return { liveState: 'waiting_user', liveLabel: '等待确认' }
  if (task.status === 'completed') return { liveState: 'done', liveLabel: '已完成' }
  if (task.status === 'pending') {
    const blocked = (task.depends_on ?? []).some(dep => {
      const upstream = byId.get(dep)
      return upstream && upstream.status !== 'completed' && upstream.status !== 'skipped'
    })
    return blocked
      ? { liveState: 'blocked_deps', liveLabel: '等待依赖' }
      : { liveState: 'queued', liveLabel: '就绪排队' }
  }
  return { liveState: 'attention', liveLabel: TASK_STATUS_LABEL[task.status] ?? task.status }
}

function collectEvidence(task: Task): PlaytestEvidence[] {
  const seen = new Set<string>()
  const out: PlaytestEvidence[] = []
  const push = (item: PlaytestEvidence) => {
    if (!item?.id || seen.has(item.id)) return
    seen.add(item.id)
    out.push(item)
  }
  for (const item of task.playtests ?? []) push(item)
  for (const item of task.experience?.evidence ?? []) push(item)
  return out
}

export function buildCollaborationTimeline(run: Run, feed: FeedItem[] = []): CollaborationTimelineData {
  const activeTasks = (run.tasks ?? []).filter(task => !task.superseded)
  const byId = new Map((run.tasks ?? []).map(task => [task.id, task]))

  const members: CollaborationMember[] = activeTasks.map(task => {
    const { liveState, liveLabel, activeTool } = deriveMemberState(task, byId, feed)
    const subagents = task.subagents ?? []
    return {
      taskId: task.id,
      role: task.role,
      title: task.title,
      status: task.status,
      liveState,
      liveLabel,
      activeTool,
      steps: task.steps ?? 0,
      changedFiles: task.changes?.length ?? 0,
      subagentCount: subagents.length,
      activeSubagents: subagents.filter(item => item.status === 'running').length,
      modelSwitches: task.model_switches ?? [],
    }
  })

  const board: CollaborationBoardEntry[] = []
  const receipts = run.note_receipts ?? {}
  ;(run.notes ?? []).forEach((note, index) => {
    const seq = typeof note.seq === 'number' ? note.seq : index + 1
    const mentionTargets = [
      ...(note.mentions?.task_ids ?? []).map(id => `@${id}`),
      ...(note.mentions?.roles ?? []).map(role => `@${role}`),
    ]
    const deliveredTo = typeof note.seq === 'number' ? [...(receipts[String(note.seq)] ?? [])] : []
    board.push({
      kind: 'note',
      id: `note:${seq}:${note.task_id}:${index}`,
      ts: note.ts || '',
      seq,
      noteKind: note.kind,
      noteKindLabel: NOTE_KIND_LABEL[note.kind] ?? '笔记',
      taskId: note.task_id,
      role: note.role,
      text: note.text,
      mentionTargets,
      deliveredTo,
    })
  })

  for (const review of run.handoff_reviews ?? []) {
    if (!review.findings?.length) continue
    const first = review.findings[0]
    const affected = Array.from(new Set(review.findings.flatMap(item => item.affected_task_ids ?? [])))
    board.push({
      kind: 'handoff',
      id: `handoff:${review.id}`,
      ts: review.finished_at ?? review.started_at ?? '',
      taskId: review.task_id,
      role: 'producer',
      summary: `交接复核发现 ${review.findings.length} 条建议`,
      detail: first.detail + (first.recommendation ? `（建议：${first.recommendation}）` : ''),
      affectedTaskIds: affected,
    })
  }

  const switchedTaskIds = new Set<string>()
  for (const task of run.tasks ?? []) {
    for (const sw of task.model_switches ?? []) {
      switchedTaskIds.add(task.id)
      board.push({
        kind: 'model_switch',
        id: `switch:${task.id}:${sw.round}:${sw.to_model}`,
        ts: sw.at || '',
        taskId: task.id,
        role: task.role,
        fromModel: sw.from_model,
        toModel: sw.to_model,
        mode: sw.mode,
        reason: sw.reason,
        inSession: true,
      })
    }
  }
  for (const esc of run.fusion_escalations ?? []) {
    if (esc.in_session && switchedTaskIds.has(esc.task_id)) continue
    const task = byId.get(esc.task_id)
    board.push({
      kind: 'model_switch',
      id: `fusion:${esc.task_id}:${esc.at}`,
      ts: esc.at || '',
      taskId: esc.task_id,
      role: task?.role ?? 'producer',
      fromModel: run.team_fusion?.executor_model ?? '',
      toModel: run.team_fusion?.lead_model ?? '',
      mode: 'fusion',
      reason: esc.reason,
      inSession: !!esc.in_session,
    })
  }

  board.sort((a, b) => {
    if (a.ts && b.ts && a.ts !== b.ts) return a.ts < b.ts ? -1 : 1
    if (a.ts && !b.ts) return -1
    if (!a.ts && b.ts) return 1
    return 0
  })

  const screenshots: ScreenshotTimelinePoint[] = []
  const seenEvidence = new Set<string>()
  let lastRevision = ''
  let milestoneIndex = 0
  for (const task of run.tasks ?? []) {
    for (const ev of collectEvidence(task)) {
      if (seenEvidence.has(ev.id)) continue
      seenEvidence.add(ev.id)
      const frames = (ev.screenshots ?? []).filter(frame => typeof frame?.url === 'string' && frame.url.length > 0)
      if (!frames.length) continue
      const revision = ev.revision || ''
      const revisionChanged = milestoneIndex === 0 || (!!revision && revision !== lastRevision)
      if (revisionChanged) {
        milestoneIndex += 1
        lastRevision = revision
      }
      const visualSummary = ev.visual_review?.observations?.trim().split(/\r?\n/)[0]?.slice(0, 140)
      screenshots.push({
        evidenceId: ev.id,
        taskId: task.id,
        taskTitle: task.title,
        role: task.role,
        superseded: !!task.superseded,
        name: ev.name || '实机试玩',
        device: ev.device === 'mobile' ? 'mobile' : 'desktop',
        ok: !!ev.ok,
        revision,
        shortRevision: revision ? revision.slice(0, 8) : '',
        milestoneIndex,
        revisionChanged,
        reportUrl: ev.report_url,
        passedChecks: (ev.checks ?? []).filter(c => c.passed).length,
        totalChecks: (ev.checks ?? []).length,
        errorCount: (ev.errors ?? []).length,
        visualSummary: visualSummary || undefined,
        frames,
      })
    }
  }

  let staging: StagingSummary | null = null
  if (run.staged_publication) {
    staging = {
      kind: 'workspace',
      active: false,
      published: true,
      fileCount: run.staged_publication.files.length,
      revision: run.staged_publication.revision,
    }
  } else if (run.staged_candidate) {
    staging = { kind: 'workspace', active: true, published: false, fileCount: 0 }
  } else if (run.godot_publication) {
    staging = {
      kind: 'godot',
      active: false,
      published: true,
      fileCount: run.godot_publication.files.length,
      revision: run.godot_publication.revision,
    }
  }

  const hasContent = members.length > 1 || board.length > 0 || screenshots.length > 0 || staging !== null
  return { members, board, screenshots, staging, hasContent }
}
