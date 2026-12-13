/** Pure event-log playback. No API, model, tool or file mutation is reachable here. */
import { reduceFeed, RUN_STATUS_LABEL, TASK_STATUS_LABEL, type FeedItem } from './feed.ts'
import { decodeRuoEvent } from './ruo-events.ts'
import { applyExecutionPlan, readExecutionPlan } from './execution-plan.ts'
import { readReceiptVerdict } from './subagent-evidence.ts'
import type { ReplayMetadata, RuoEvent, RunStatus, Subagent, Task, TaskStatus } from './types.ts'

export const REPLAY_SPEEDS = [0.5, 1, 2, 4, 8, 16] as const
const object = (value: unknown): Record<string, unknown> =>
  value !== null && typeof value === 'object' && !Array.isArray(value) ? value as Record<string, unknown> : {}
const text = (value: unknown, fallback = '') => typeof value === 'string' ? value : fallback
const strings = (value: unknown): string[] => Array.isArray(value) ? value.filter((s): s is string => typeof s === 'string') : []
const number = (value: unknown): number => typeof value === 'number' && Number.isFinite(value) && value >= 0 ? value : 0
const has = (value: object, key: string) => Object.prototype.hasOwnProperty.call(value, key)
const taskStatus = (value: unknown): TaskStatus => typeof value === 'string' && has(TASK_STATUS_LABEL, value) ? value as TaskStatus : 'pending'

export type ReplayDocument = {
  metadata: ReplayMetadata
  events: RuoEvent[]
  offsets: number[]
  duration: number
  warnings: string[]
}
export type PlaybackPosition = { cursor: number; time: number }
export type ReplayBudget = { used: number; limit: number; reserved: number; estimated: number; blocked: boolean }
export type ReplayFrame = {
  cursor: number
  status: RunStatus | null
  error: string
  tasks: Task[]
  feed: FeedItem[]
  plan: string
  executionPlanRevision?: string | null
  budget: ReplayBudget | null
  modelCalls: number
}

export function replayTimestamp(value: string): number {
  // The server interprets ISO timestamps without an offset as UTC.
  const unzoned = /^\d{4}-\d{2}-\d{2}[T ]\d{2}:\d{2}(?::\d{2}(?:\.\d+)?)?$/
  return Date.parse(unzoned.test(value) ? value.replace(' ', 'T') + 'Z' : value)
}

export function parseEvent(line: string): RuoEvent | null {
  let raw: unknown
  try { raw = JSON.parse(line) } catch { return null }
  const event = decodeRuoEvent(raw)
  return event && event.seq > 0 && event.run_id && event.project_id && Number.isFinite(replayTimestamp(event.ts))
    ? event : null
}

/** Timestamps need not increase: durable sequence is authoritative after clock adjustments. */
export function parseReplay(jsonl: string, metadata?: ReplayMetadata): ReplayDocument {
  const lines = jsonl.replace(/^\uFEFF/, '').split(/\r?\n/)
  const events: RuoEvent[] = []
  const seen = new Map<number, string>()
  let identity: ReplayMetadata | undefined = metadata ? { id: metadata.id, project_id: metadata.project_id,
    prompt: metadata.prompt, created_at: metadata.created_at } : undefined
  let invalid = 0, duplicates = 0, reordered = false
  for (let i = 0; i < lines.length; i++) {
    if (!lines[i].trim()) continue
    const event = parseEvent(lines[i])
    if (!event) { invalid++; continue }
    identity ??= { id: event.run_id!, project_id: event.project_id }
    if (event.run_id !== identity.id || event.project_id !== identity.project_id) {
      throw new Error(`第 ${i + 1} 行属于另一运行；请导入单次运行的 events.jsonl。`)
    }
    const encoded = canonical(event)
    if (seen.has(event.seq)) {
      if (seen.get(event.seq) !== encoded) throw new Error(`事件序号 ${event.seq} 存在冲突，无法确定回放顺序。`)
      duplicates++
      continue
    }
    reordered ||= events.length > 0 && event.seq < events[events.length - 1].seq
    seen.set(event.seq, encoded)
    events.push(event)
  }
  if (!identity || (!events.length && invalid)) throw new Error('未找到有效的运行事件，请选择 UTF-8 格式的 events.jsonl。')
  events.sort((a, b) => a.seq - b.seq)
  const start = events.length ? replayTimestamp(events[0].ts) : 0
  const offsets: number[] = []
  let clockReversed = false
  for (const event of events) {
    const elapsed = replayTimestamp(event.ts) - start
    const previous = offsets.at(-1) ?? 0
    clockReversed ||= elapsed < previous
    offsets.push(Math.max(previous, elapsed))
  }
  const warnings: string[] = []
  if (invalid) warnings.push(`已跳过 ${invalid} 行损坏或格式不符的记录，回放可能不完整。`)
  if (duplicates) warnings.push(`已合并 ${duplicates} 条完全相同的重复事件。`)
  if (reordered) warnings.push('日志行存在乱序，已按事件序号排列。')
  if (clockReversed) warnings.push('记录时间曾回退，时间线按事件顺序对齐。')
  if (events.length && !(events[0].type === 'run.status' && events[0].data.status === 'queued')) {
    warnings.push('日志可能缺少开头，仅展示已记录的状态。')
  }
  return { metadata: identity, events, offsets, duration: offsets.at(-1) ?? 0, warnings }
}

export function canonical(value: unknown): string {
  // Property order does not make otherwise identical JSON events conflict.
  if (Array.isArray(value)) return '[' + value.map(canonical).join(',') + ']'
  if (value !== null && typeof value === 'object') {
    return '{' + Object.keys(value).sort().map(key => JSON.stringify(key) + ':' + canonical(object(value)[key])).join(',') + '}'
  }
  return JSON.stringify(value)
}

export function seekReplay(doc: ReplayDocument, cursor: number): PlaybackPosition {
  const clamped = Math.min(doc.events.length, Math.max(0, Number.isFinite(cursor) ? Math.floor(cursor) : 0))
  return { cursor: clamped, time: clamped ? doc.offsets[clamped - 1] : 0 }
}

export function advanceReplay(doc: ReplayDocument, position: PlaybackPosition, elapsed: number, speed: number): PlaybackPosition {
  const time = Math.min(doc.duration, position.time + Math.max(0, elapsed) * (REPLAY_SPEEDS.includes(speed as 1) ? speed : 1))
  // Include all events at the same timestamp, preserving sequence order.
  let low = position.cursor, high = doc.events.length
  while (low < high) {
    const mid = Math.floor((low + high) / 2)
    if (doc.offsets[mid] <= time) low = mid + 1
    else high = mid
  }
  return { cursor: low, time }
}

export function replayTime(milliseconds: number): string {
  const seconds = Math.floor(milliseconds / 1000)
  const hours = Math.floor(seconds / 3600)
  return (hours ? `${hours}:` : '') + `${Math.floor(seconds / 60) % 60}`.padStart(2, '0') + ':' + `${seconds % 60}`.padStart(2, '0')
}

function replaySubagent(raw: unknown): Subagent {
  const d = object(raw), usage = object(d.usage), info = object(d.snapshot_info)
  return { id: text(d.id), parent_task_id: text(d.parent_task_id), session_id: text(d.session_id),
    context_mode: d.context_mode === 'snapshot' ? 'snapshot' : 'isolated',
    snapshot_info: d.context_mode === 'snapshot' && typeof info.message_count === 'number' && typeof info.truncated === 'boolean'
      ? { message_count: info.message_count, truncated: info.truncated } : undefined,
    receipt_verdict: readReceiptVerdict(d.receipt_verdict),
    title: text(d.title), instructions: text(d.instructions), role: text(d.role), status: taskStatus(d.status),
    result: text(d.result), termination_reason: text(d.termination_reason), steps: number(d.steps),
    usage: { prompt_tokens: number(usage.prompt_tokens), completion_tokens: number(usage.completion_tokens) },
    started_at: text(d.started_at) || null, finished_at: text(d.finished_at) || null }
}

function replayTask(raw: unknown, fallback?: Task): Task {
  const d = object(raw)
  return { id: text(d.id, fallback?.id), title: text(d.title, fallback?.title ?? text(d.id)),
    role: text(d.role, fallback?.role ?? 'unknown'), instructions: text(d.instructions, fallback?.instructions),
    depends_on: has(d, 'depends_on') ? strings(d.depends_on) : fallback?.depends_on ?? [],
    status: has(d, 'status') ? taskStatus(d.status) : fallback?.status ?? 'pending',
    result: text(d.result, fallback?.result), error: text(d.error, fallback?.error),
    artifacts: has(d, 'artifacts') ? strings(d.artifacts) : fallback?.artifacts ?? [],
    started_at: text(d.started_at, fallback?.started_at ?? '') || null,
    finished_at: text(d.finished_at, fallback?.finished_at ?? '') || null,
    superseded: typeof d.superseded === 'boolean' ? d.superseded : fallback?.superseded,
    execution_plan: readExecutionPlan(d.execution_plan) ?? fallback?.execution_plan,
    subagents: Array.isArray(d.subagents) ? d.subagents.map(replaySubagent).filter(child => child.id) : fallback?.subagents,
    changes: Array.isArray(d.changes) ? d.changes.map(item => {
      const c = object(item)
      return { path: text(c.path), deleted: c.deleted === true, edits: number(c.edits), size: number(c.size) }
    }).filter(c => c.path) : fallback?.changes,
  }
}

function safeFeedEvent(event: RuoEvent): RuoEvent {
  const d = object(event.data)
  const data: Record<string, unknown> = Object.fromEntries(Object.entries(d).map(([key, value]) =>
    [key, value !== null && typeof value === 'object' && !['arguments', 'tasks'].includes(key) ? '' : value]))
  // Logs can be imported from disk; arbitrary JSON must never become React children.
  for (const key of ['text', 'tool', 'output', 'message', 'level', 'error', 'summary', 'status', 'kind', 'action']) {
    if (has(d, key)) data[key] = text(d[key])
  }
  data.routing = { reason: text(object('routing' in d ? d.routing : null).reason) }
  data.asset = { name: text(object('asset' in d ? d.asset : null).name), kind: text(object('asset' in d ? d.asset : null).kind) }
  return { ...event, data } as RuoEvent
}

export function fold(frame: ReplayFrame, event: RuoEvent): ReplayFrame {
  const { type, data: d } = event
  let next = { ...frame, cursor: frame.cursor + 1 }
  if (type === 'run.status' && typeof d.status === 'string' && has(RUN_STATUS_LABEL, d.status)) {
    next.status = d.status as RunStatus
    next.error = text(d.error)
  }
  if (type === 'plan.created') {
    next.plan = text(d.summary)
    if (Array.isArray(d.tasks)) {
      const seen = new Set<string>()
      next.tasks = d.tasks.map(t => replayTask(t)).filter(t => t.id && !seen.has(t.id) && !!seen.add(t.id))
    }
  }
  if (type === 'plan.proposed') next.plan = text(d.summary)
  if (type === 'task.execution_plan') {
    const tasks = applyExecutionPlan(next.tasks, event.task_id, d.plan)
    if (tasks !== next.tasks) {
      next.tasks = tasks
      next.executionPlanRevision = typeof d.project_revision === 'string' ? d.project_revision : null
    }
  }
  if (event.task_id && type === 'subagent.status' && typeof d.id === 'string') {
    const child = replaySubagent(d)
    next.tasks = next.tasks.map(task => {
      if (task.id !== event.task_id) return task
      const children = task.subagents ?? []
      return { ...task, subagents: children.some(item => item.id === child.id)
        ? children.map(item => item.id === child.id ? child : item) : [...children, child] }
    })
  }
  if (event.task_id && type === 'task.status') {
    const previous = next.tasks.find(t => t.id === event.task_id)
    const task = replayTask({ ...d, id: event.task_id, role: event.agent ?? previous?.role }, previous)
    task.started_at = task.status === 'running' ? task.started_at || event.ts : task.started_at
    task.finished_at = ['pending', 'running', 'waiting_for_user'].includes(task.status) ? null : event.ts
    next.tasks = previous ? next.tasks.map(t => t.id === task.id ? task : t) : [...next.tasks, task]
  }
  if (type === 'run.budget') next.budget = { used: number(d.used), limit: number(d.limit),
    reserved: number(d.reserved), estimated: number(d.estimated_tokens), blocked: d.blocked === true || d.action === 'paused' }
  if (type === 'agent.model_call') next.modelCalls++
  next = { ...next, feed: reduceFeed(frame.feed, safeFeedEvent(event), id => next.tasks.find(t => t.id === id)?.title ?? id) }
  if (type === 'file.changed' || type === 'agent.model_call') {
    next.feed = reduceFeed(next.feed, { ...event, type: 'log', data: { level: 'info', message:
      type === 'file.changed' ? `${d.deleted ? '删除' : '修改'}文件：${text(d.path)}` :
        `模型请求：${text(d.model)} · ${text(d.purpose)} · ${text(d.status)} · ${number(d.elapsed_ms)} ms` } }, () => '')
  }
  return next
}

export const emptyFrame: ReplayFrame = { cursor: 0, status: null, error: '', tasks: [], feed: [], plan: '', budget: null, modelCalls: 0 }

/** Bounded checkpoints make backward seeks deterministic without retaining every frame. */
export class ReplayProjector {
  private readonly doc: ReplayDocument
  private readonly empty = emptyFrame
  private checkpoints = new Map<number, ReplayFrame>()
  private last: ReplayFrame = this.empty

  constructor(doc: ReplayDocument) { this.doc = doc }

  at(cursor: number): ReplayFrame {
    const target = seekReplay(this.doc, cursor).cursor
    let frame = this.last.cursor <= target ? this.last : this.empty
    for (const [index, saved] of this.checkpoints) if (index <= target && index > frame.cursor) frame = saved
    while (frame.cursor < target) {
      frame = fold(frame, this.doc.events[frame.cursor])
      if (frame.cursor % 250 === 0) {
        this.checkpoints.set(frame.cursor, frame)
        if (this.checkpoints.size > 24) this.checkpoints.delete(this.checkpoints.keys().next().value!)
      }
    }
    this.last = frame
    return frame
  }
}
