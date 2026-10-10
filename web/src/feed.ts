import { TERMINAL_RUN_STATUSES, TERMINAL_TASK_STATUSES, type Run, type RunStatus, type RuoEvent, type Task, type TaskStatus } from './types'

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  pending: '等待',
  running: '进行中',
  completed: '完成',
  incomplete: '未完成',
  failed: '失败',
  cancelled: '已取消',
  skipped: '跳过',
}

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  queued: '排队中',
  planning: '规划中',
  running: '执行中',
  completed: '已完成',
  incomplete: '未完成',
  failed: '失败',
  cancelled: '已取消',
}

export const byCreatedDesc = (a: Run, b: Run) => (a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : 0)

type Base = { id: string; ts: string; task_id: string | null; agent: string | null }

export type FeedItem =
  | (Base & { kind: 'text'; text: string; streaming: boolean })
  | (Base & {
      kind: 'tool'
      call_id: string
      tool: string
      arguments: unknown
      done: boolean
      ok?: boolean
      output?: string
    })
  | (Base & { kind: 'log'; level: string; message: string })
  | (Base & { kind: 'status'; text: string; tone: 'info' | 'ok' | 'warn' | 'bad' })

const MAX_FEED = 2000

function findLastIndex<T>(arr: T[], pred: (x: T) => boolean): number {
  for (let i = arr.length - 1; i >= 0; i--) if (pred(arr[i])) return i
  return -1
}

function replaceAt<T>(arr: T[], i: number, item: T): T[] {
  const next = arr.slice()
  next[i] = item
  return next
}

function push(feed: FeedItem[], item: FeedItem): FeedItem[] {
  const next = feed.length >= MAX_FEED ? feed.slice(feed.length - MAX_FEED + 1) : feed.slice()
  next.push(item)
  return next
}

/** Fold one event into the activity feed. Deltas are aggregated per task_id. */
export function reduceFeed(feed: FeedItem[], ev: RuoEvent, taskTitle: (id: string) => string): FeedItem[] {
  const base: Base = { id: String(ev.seq), ts: ev.ts, task_id: ev.task_id, agent: ev.agent }
  const d = ev.data ?? {}
  const isOpenStream = (x: FeedItem) => x.kind === 'text' && x.streaming && x.task_id === ev.task_id

  switch (ev.type) {
    case 'agent.delta': {
      const i = findLastIndex(feed, isOpenStream)
      if (i >= 0) {
        const it = feed[i] as Extract<FeedItem, { kind: 'text' }>
        return replaceAt(feed, i, { ...it, text: it.text + (d.text ?? '') })
      }
      return push(feed, { ...base, kind: 'text', text: d.text ?? '', streaming: true })
    }
    case 'agent.message': {
      const text: string = d.text ?? ''
      const i = findLastIndex(feed, isOpenStream)
      if (i >= 0) {
        const it = feed[i] as Extract<FeedItem, { kind: 'text' }>
        return replaceAt(feed, i, { ...it, text: text || it.text, streaming: false })
      }
      return text.trim() ? push(feed, { ...base, kind: 'text', text, streaming: false }) : feed
    }
    case 'tool.started': {
      // A tool call ends the current text stream for this task.
      const i = findLastIndex(feed, isOpenStream)
      const f = i >= 0 ? replaceAt(feed, i, { ...(feed[i] as Extract<FeedItem, { kind: 'text' }>), streaming: false }) : feed
      return push(f, {
        ...base,
        kind: 'tool',
        call_id: String(d.call_id ?? ev.seq),
        tool: d.tool ?? '?',
        arguments: d.arguments,
        done: false,
      })
    }
    case 'tool.completed': {
      const i = findLastIndex(feed, (x) => x.kind === 'tool' && x.call_id === String(d.call_id))
      if (i >= 0) {
        const it = feed[i] as Extract<FeedItem, { kind: 'tool' }>
        return replaceAt(feed, i, { ...it, done: true, ok: !!d.ok, output: d.output ?? '' })
      }
      return push(feed, {
        ...base,
        kind: 'tool',
        call_id: String(d.call_id ?? ev.seq),
        tool: d.tool ?? '?',
        arguments: undefined,
        done: true,
        ok: !!d.ok,
        output: d.output ?? '',
      })
    }
    case 'log':
      return push(feed, { ...base, kind: 'log', level: d.level ?? 'info', message: String(d.message ?? '') })
    case 'run.status': {
      const st = d.status as RunStatus
      const tone = st === 'failed' ? 'bad' : st === 'incomplete' ? 'warn' : st === 'completed' ? 'ok' : 'info'
      const text = `运行状态：${RUN_STATUS_LABEL[st] ?? st}` + (d.error ? ` — ${d.error}` : '')
      return push(feed, { ...base, kind: 'status', text, tone })
    }
    case 'plan.created': {
      const n = Array.isArray(d.tasks) ? d.tasks.length : 0
      return push(feed, {
        ...base,
        kind: 'status',
        text: `规划完成：共 ${n} 个任务` + (d.summary ? `。${d.summary}` : ''),
        tone: 'info',
      })
    }
    case 'task.status': {
      const st = d.status as TaskStatus
      const tone = st === 'failed' ? 'bad' : st === 'incomplete' ? 'warn' : st === 'completed' ? 'ok' : 'info'
      const title = ev.task_id ? taskTitle(ev.task_id) : ''
      const text = `任务「${title}」${TASK_STATUS_LABEL[st] ?? st}` + (d.error ? ` — ${d.error}` : '')
      return push(feed, { ...base, kind: 'status', text, tone })
    }
    case 'asset.created': {
      const a = d.asset
      return push(feed, {
        ...base,
        kind: 'status',
        text: `生成资产：${a?.name ?? ''}（${a?.kind ?? ''}）`,
        tone: 'ok',
      })
    }
    default:
      return feed
  }
}

/** Apply an event to the run snapshot (status, plan, task status). */
export function reduceRun(run: Run, ev: RuoEvent): Run {
  const d = ev.data ?? {}
  switch (ev.type) {
    case 'run.status': {
      const status = (d.status ?? run.status) as RunStatus
      return {
        ...run,
        status,
        error: d.error ?? run.error,
        finished_at: TERMINAL_RUN_STATUSES.includes(status) ? ev.ts : run.finished_at,
      }
    }
    case 'plan.created':
      return {
        ...run,
        plan_summary: d.summary ?? run.plan_summary,
        tasks: Array.isArray(d.tasks) ? (d.tasks as Task[]) : run.tasks,
      }
    case 'task.status': {
      if (!ev.task_id) return run
      return {
        ...run,
        tasks: run.tasks.map((t) => {
          if (t.id !== ev.task_id) return t
          const status = (d.status ?? t.status) as TaskStatus
          return {
            ...t,
            status,
            result: d.result ?? t.result,
            error: d.error ?? t.error,
            artifacts: d.artifacts ?? t.artifacts,
            termination_reason: d.termination_reason ?? t.termination_reason,
            engine_checks: d.engine_checks ?? t.engine_checks,
            qa: d.qa ?? t.qa,
            started_at: status === 'running' && !t.started_at ? ev.ts : t.started_at,
            finished_at: TERMINAL_TASK_STATUSES.includes(status) ? ev.ts : t.finished_at,
          }
        }),
      }
    }
    default:
      return run
  }
}
