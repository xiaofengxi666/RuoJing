import { TERMINAL_RUN_STATUSES, TERMINAL_TASK_STATUSES, type KnowledgeRead, type Run, type RunStatus, type RuoEvent, type SteeringInput, type TaskStatus, type TeamNote } from './types.ts'
import { applyExecutionPlan } from './execution-plan.ts'
import type { PlaytestReceipt } from './ruo-events.ts'

export const TASK_STATUS_LABEL: Record<TaskStatus, string> = {
  pending: '等待',
  running: '进行中',
  waiting_for_user: '待回答',
  completed: '完成',
  incomplete: '未完成',
  failed: '失败',
  cancelled: '已取消',
  skipped: '跳过',
}

export const RUN_STATUS_LABEL: Record<RunStatus, string> = {
  interrupted: '待恢复',
  queued: '排队中',
  planning: '规划中',
  awaiting_approval: '待确认计划',
  running: '执行中',
  completed: '已完成',
  incomplete: '未完成',
  failed: '失败',
  cancelled: '已取消',
}

export const NOTE_KIND_LABEL: Record<TeamNote['kind'], string> = { decision: '决定', interface: '约定', issue: '问题', handoff: '交接', rejected: '否定方案' }

export const byCreatedDesc = (a: Pick<Run, 'id' | 'created_at'>, b: Pick<Run, 'id' | 'created_at'>) =>
  a.created_at < b.created_at ? 1 : a.created_at > b.created_at ? -1 : a.id < b.id ? 1 : a.id > b.id ? -1 : 0

type Base = { id: string; ts: string; task_id: string | null; agent: string | null; subagent_id?: string }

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
      outputChars?: number
      outputTruncated?: boolean
      playtest?: PlaytestReceipt
      artifacts?: string[]
      progress?: string
      percent?: number
    })
  | (Base & { kind: 'log'; level: string; message: string })
  | (Base & { kind: 'status'; text: string; tone: 'info' | 'ok' | 'warn' | 'bad'; routine?: boolean })

export const MAX_FEED = 2000

function findLastIndex<T>(arr: T[], pred: (x: T) => boolean): number {
  for (let i = arr.length - 1; i >= 0; i--) if (pred(arr[i])) return i
  return -1
}

function replaceAt<T>(arr: T[], i: number, item: T): T[] {
  const next = arr.slice()
  next[i] = item
  return next
}

function pushRecent(feed: FeedItem[], item: FeedItem): FeedItem[] {
  const next = feed.length >= MAX_FEED ? feed.slice(feed.length - MAX_FEED + 1) : feed.slice()
  next.push(item)
  return next
}

function finishPending(feed: FeedItem[], taskId?: string | null, subagentId?: string): FeedItem[] {
  return feed.map(item => {
    if (taskId !== undefined && item.task_id !== taskId) return item
    if (subagentId !== undefined && item.subagent_id !== subagentId) return item
    if (item.kind === 'text' && item.streaming) return { ...item, streaming: false }
    if (item.kind === 'tool' && !item.done) return { ...item, done: true, ok: false, output: '任务已结束，未收到此工具的完成结果。' }
    return item
  })
}

/** Fold one event into the activity feed. Deltas are aggregated per task_id. */
export function reduceFeed(feed: FeedItem[], ev: RuoEvent, taskTitle: (id: string) => string, push = pushRecent): FeedItem[] {
  const base: Base = { id: String(ev.seq), ts: ev.ts, task_id: ev.task_id, agent: ev.agent }
  const { type, data: d } = ev
  if (d.subagent_id) base.subagent_id = d.subagent_id
  const sameSession = (x: FeedItem) => x.task_id === ev.task_id && x.subagent_id === base.subagent_id
  const isOpenStream = (x: FeedItem) => x.kind === 'text' && x.streaming && sameSession(x)

  switch (type) {
    case 'subagent.status': {
      const status = d.status
      const settled = TERMINAL_TASK_STATUSES.includes(status)
      return push(settled ? finishPending(feed, ev.task_id, d.id) : feed, { ...base, subagent_id: d.id,
        kind: 'status', tone: status === 'completed' ? 'ok' : settled ? 'warn' : 'info',
        text: `子代理「${d.title}」：${TASK_STATUS_LABEL[status] ?? status}` })
    }
    case 'job.background':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: '任务已转到后台，专家可继续处理独立工作。' })
    case 'agent.waiting':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: '正在等待后台任务；有补充要求可以继续发送。' })
    case 'job.delivered':
      return push(feed, { ...base, kind: 'status', tone: d.ok ? 'info' : 'warn', text: d.ok ? '后台任务结果已交给专家继续处理。' : '后台任务未成功，已将结果交给专家处理。' })
    case 'run.routing':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: d.routing?.reason ?? '' })
    case 'acceptance.updated':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: '本次验收清单已保存，后续制作与修复按此检查。' })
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
    case 'tool.progress': {
      const msg = String(d.message ?? '').trim()
      if (!msg) return feed
      const pct = typeof d.percent === 'number' ? d.percent : undefined
      const i = findLastIndex(feed, (x) => x.kind === 'tool' && !x.done && sameSession(x) && (!d.call_id || x.call_id === String(d.call_id)))
      if (i >= 0) {
        const it = feed[i] as Extract<FeedItem, { kind: 'tool' }>
        return replaceAt(feed, i, { ...it, progress: msg, percent: pct })
      }
      return push(feed, { ...base, kind: 'status', tone: 'info', text: pct !== undefined ? `${msg} (${pct}%)` : msg })
    }
    case 'tool.completed': {
      const artifacts = Array.isArray(d.artifacts) ? d.artifacts.filter((value: unknown): value is string => typeof value === 'string') : []
      const report = d.tool === 'play_game' && d.ok && d.receipt?.playtest
      const result = { done: true, ok: !!d.ok, output: d.output ?? '', ...(artifacts.length ? { artifacts } : {}),
        ...(d.output_truncated === true && { outputTruncated: true, outputChars: d.output_chars }),
        ...(report && typeof report.id === 'string' && typeof report.revision === 'string'
          && typeof report.ok === 'boolean' && ['desktop', 'mobile'].includes(report.device) && { playtest: report }) }
      const i = findLastIndex(feed, (x) => x.kind === 'tool' && !x.done && sameSession(x) && x.call_id === String(d.call_id))
      if (i >= 0) {
        const it = feed[i] as Extract<FeedItem, { kind: 'tool' }>
        return replaceAt(feed, i, { ...it, ...result })
      }
      return push(feed, {
        ...base,
        kind: 'tool',
        call_id: String(d.call_id ?? ev.seq),
        tool: d.tool ?? '?',
        arguments: undefined,
        ...result,
      })
    }
    case 'agent.steered':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: `专家已收到第 ${d.revision} 条补充要求` })
    case 'log':
      return push(feed, { ...base, kind: 'log', level: d.level ?? 'info', message: String(d.message ?? '') })
    case 'agent.retry':
      if (d.kind === 'context_overflow') return push(feed, { ...base, kind: 'status', tone: 'warn', text: `上下文超限，已压缩历史并重新请求（${d.attempt}/${d.max_retries}）` })
      if (d.kind === 'stream') {
        // 输出中途断开会整段重新生成：丢弃未完成的流式文本，避免与重试结果重复。
        const i = d.reset ? findLastIndex(feed, isOpenStream) : -1
        const f = i >= 0 ? feed.filter((_, j) => j !== i) : feed
        return push(f, { ...base, kind: 'status', tone: 'warn', text: `模型输出中断，${d.delay_seconds ?? 0} 秒后重新生成（${d.attempt}/${d.max_retries}）` })
      }
      return push(feed, { ...base, kind: 'status', tone: 'warn', text: `模型请求暂时失败，${d.delay_seconds ?? 0} 秒后重试（${d.attempt}/${d.max_retries}）` })
    case 'agent.compacting':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: '正在整理任务进展与未完成事项，以便继续执行。' })
    case 'agent.compacted':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: `已整理执行历史（${d.before_chars} → ${d.after_chars} 字符），完整记录已保存，可继续回读。${d.summary_mode === 'llm' ? '已生成进展摘要。' : d.summary_mode === 'fallback' && d.summary_error !== 'disabled' ? '模型摘要未能生成，已使用历史节选继续。' : ''}` })
    case 'agent.budget':
    case 'agent.recovery':
      return push(feed, { ...base, kind: 'status', tone: 'warn', text: String(d.message ?? '') })
    case 'harness.hook':
      return d.action === 'continue' ? feed : push(feed, { ...base, kind: 'status', tone: 'warn', text: String(d.message ?? '') })
    case 'peer_review.report':
      return push(feed, { ...base, kind: 'status', tone: d.passed ? 'ok' : 'warn',
        text: `专家交叉复核${d.passed ? '通过' : '发现待修复问题'}：${String(d.summary ?? '')}` })
    case 'run.budget':
      return d.action === 'usage' ? feed : push(feed, { ...base, kind: 'status',
        tone: d.action === 'increased' ? 'info' : 'warn', text: String(d.message ?? '') })
    case 'agent.resumed':
      return push(finishPending(feed), { ...base, kind: 'status', tone: 'info', text: `已恢复执行，继续第 ${d.step} 步。` })
    case 'run.status': {
      const st = d.status
      const tone = st === 'failed' ? 'bad' : st === 'incomplete' ? 'warn' : st === 'completed' ? 'ok' : 'info'
      const text = `运行状态：${RUN_STATUS_LABEL[st] ?? st}` + (d.error ? ` — ${d.error}` : '')
      const routine = !d.error && (st === 'queued' || st === 'planning' || st === 'running' || st === 'completed')
      return push(TERMINAL_RUN_STATUSES.includes(st) ? finishPending(feed) : feed, { ...base, kind: 'status', text, tone, routine })
    }
    case 'plan.proposed':
      return push(feed, { ...base, kind: 'status', tone: 'warn', text: `制作人提交了第 ${d.round} 版计划（${Array.isArray(d.tasks) ? d.tasks.length : 0} 个任务），等待你确认。` })
    case 'producer.handoff_review':
      return d.status === 'advice' && d.findings?.length
        ? push(feed, { ...base, kind: 'status', tone: 'warn', text: `制作人在「${taskTitle(d.task_id)}」交接时提出了 ${d.findings.length} 条建议。` })
        : feed
    case 'plan.decided':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: d.action === 'approve' ? '你已批准计划，专家团开始制作。' : `你要求修改计划：${String(d.feedback ?? '')}` })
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
      const st = d.status
      const tone = st === 'failed' ? 'bad' : st === 'incomplete' ? 'warn' : st === 'completed' ? 'ok' : 'info'
      const title = ev.task_id ? taskTitle(ev.task_id) : ''
      const text = `任务「${title}」${TASK_STATUS_LABEL[st] ?? st}` + (d.error ? ` — ${d.error}` : '')
      const routine = !d.error && (st === 'pending' || st === 'running' || st === 'completed')
      return push(TERMINAL_TASK_STATUSES.includes(st) ? finishPending(feed, ev.task_id) : feed, { ...base, kind: 'status', text, tone, routine })
    }
    case 'skill.loaded':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: `加载技能：${String(d.name ?? d.skill_id ?? '')} · v${String(d.version ?? '')}` })
    case 'knowledge.read':
      return push(feed, { ...base, kind: 'status', tone: 'info', text: `查阅知识：${String(d.title ?? d.knowledge_id ?? '')} · v${String(d.version ?? '')} · ${String(d.chars ?? 0)} 字` })
    case 'team.note': {
      const label = NOTE_KIND_LABEL[d.kind] ?? '笔记'
      const mentions = d.mentions
      const targets = [...(mentions?.task_ids ?? []).map(id => `@${id}`), ...(mentions?.roles ?? []).map(role => `@${role}`)]
      const suffix = targets.length ? `（→ ${targets.join('、')}）` : ''
      return push(feed, { ...base, kind: 'status', text: `团队笔记·${label}${suffix}：${String(d.text ?? '')}`, tone: d.kind === 'issue' ? 'warn' : 'info' })
    }
    case 'agent.note_delivered': {
      const count = Number(d.count ?? 0)
      return push(feed, { ...base, kind: 'status', tone: 'info', text: `已收到 ${count} 条并行同伴的定向团队笔记` })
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
  const { type, data: d } = ev
  switch (type) {
    case 'task.execution_plan': {
      const tasks = applyExecutionPlan(run.tasks, ev.task_id, d.plan)
      return tasks === run.tasks ? run : { ...run, tasks, execution_plan_revision: d.project_revision }
    }
    case 'tool.completed': {
      const search = d.receipt?.game_wiki_search
      if (!d.ok || !['search_game_wiki', 'search_godot_wiki'].includes(d.tool ?? '') || !search?.id || !Array.isArray(search.sources)) return run
      const searches = run.game_wiki_searches ?? []
      return searches.some(item => item.id === search.id) ? run : { ...run, game_wiki_searches: [...searches, search] }
    }
    case 'mcp.app': {
      const { id, title, server, tool } = d
      if (![id, title, server, tool].every(value => typeof value === 'string')) return run
      return { ...run, mcp_apps: [...(run.mcp_apps ?? []).filter(app => app.id !== id), { id, title, server, tool }] }
    }
    case 'decisions.recalled':
      return run.context && Array.isArray(d.project_memories)
        ? { ...run, context: { ...run.context, project_memories: d.project_memories } } : run
    case 'subagent.status':
      return { ...run, tasks: run.tasks.map(task => {
        if (task.id !== ev.task_id) return task
        const children = task.subagents ?? []
        const child = d
        return { ...task, subagents: children.some(item => item.id === child.id)
          ? children.map(item => item.id === child.id ? child : item) : [...children, child] }
      }) }
    case 'run.routing':
      return { ...run, routing: d.routing }
    case 'producer.handoff_review': {
      const review = d
      if (!review.id || !Array.isArray(review.findings)) return run
      const reviews = run.handoff_reviews ?? []
      return { ...run, handoff_reviews: reviews.some(item => item.id === review.id)
        ? reviews.map(item => item.id === review.id ? review : item) : [...reviews, review] }
    }
    case 'acceptance.updated':
      return { ...run, acceptance: d.acceptance, acceptance_history: d.acceptance_history ?? [] }
    case 'run.steering':
      return { ...run, steering: Array.isArray(d.items) ? d.items : run.steering }
    case 'agent.steered': {
      // 专家读取后不能再编辑或撤回；后端只在读取时推送这条事件，这里同步标记，按钮立即变灰而不是等 409。
      const ids = new Set(Array.isArray(d.ids) ? d.ids.map(String) : [])
      const steering = run.steering ?? []
      const reader = typeof d.reader === 'string' && d.reader ? d.reader : null
      const needsUpdate = (item: SteeringInput) => ids.has(item.id)
        && (!item.received || !!reader && !item.received_by?.includes(reader))
      if (!steering.some(needsUpdate)) return run
      return { ...run, steering: steering.map(item => {
        if (!ids.has(item.id)) return item
        const receivedBy = reader && !item.received_by?.includes(reader)
          ? [...(item.received_by ?? []), reader]
          : item.received_by
        return { ...item, received: true, received_by: receivedBy }
      }) }
    }
    case 'skill.loaded': {
      const loads = run.skill_loads ?? []
      return loads.some(item => item.session_id === d.session_id && item.skill_id === d.skill_id) ? run : { ...run, skill_loads: [...loads, d] }
    }
    case 'knowledge.read': {
      // 同一会话重复读取同一段不会产生新事件；重连回放时按会话、知识与区间去重。
      const reads = run.knowledge_reads ?? []
      const same = (item: KnowledgeRead) => item.session_id === d.session_id && item.knowledge_id === d.knowledge_id && JSON.stringify(item.ranges) === JSON.stringify(d.ranges)
      return reads.some(same) ? run : { ...run, knowledge_reads: [...reads, d] }
    }
    case 'team.note': {
      if (typeof d.text !== 'string' || !d.text.trim()) return run
      const note = d
      const notes = run.notes ?? []
      const duplicate = typeof note.seq === 'number'
        ? notes.some(item => item.seq === note.seq)
        : notes.some(item => item.task_id === note.task_id && item.role === note.role && item.kind === note.kind && item.text === note.text)
      return duplicate ? run : { ...run, notes: [...notes, note] }
    }
    case 'permission.live':
      return { ...run, live_permissions: d.cards }
    case 'agent.note_delivered': {
      const seqs = Array.isArray(d.seqs) ? d.seqs.map(Number).filter(Number.isFinite) : []
      const reader = typeof d.reader === 'string' && d.reader ? d.reader : null
      if (!seqs.length || !reader) return run
      const current = run.note_receipts ?? {}
      let changed = false
      const next: Record<string, string[]> = { ...current }
      for (const seq of seqs) {
        const key = String(seq)
        const existing = next[key] ?? []
        if (!existing.includes(reader)) {
          next[key] = [...existing, reader]
          changed = true
        }
      }
      return changed ? { ...run, note_receipts: next } : run
    }
    case 'run.status': {
      const status = d.status ?? run.status
      return {
        ...run,
        status,
        phase: d.phase ?? run.phase,
        error: d.error ?? run.error,
        pause_reason: d.pause_reason === undefined ? run.pause_reason : d.pause_reason,
        finished_at: status === 'interrupted' || status === 'queued' ? null : TERMINAL_RUN_STATUSES.includes(status) ? ev.ts : run.finished_at,
      }
    }
    case 'run.phase':
      return { ...run, phase: d.phase ?? run.phase }
    case 'run.budget':
      if (d.stage_id && run.token_budget) {
        return { ...run, token_budget: { ...run.token_budget, stages: { ...run.token_budget.stages,
          [d.stage_id]: { ...run.token_budget.stages?.[d.stage_id], ...d } } } }
      }
      return { ...run, token_budget: { ...run.token_budget, limit: d.limit, used: d.used, reserved: d.reserved,
        remaining: d.remaining, exhausted: d.exhausted, blocked: d.blocked, required: d.required,
        ...(d.global_blocked === undefined ? {} : { global_blocked: d.global_blocked }),
        ...(d.stages === undefined ? {} : { stages: d.stages }),
        estimated_tokens: d.estimated_tokens, unknown_requests: d.unknown_requests },
        usage: d.usage ?? run.usage,
        pause_reason: d.action === 'paused' ? 'run_token_budget' : d.action === 'increased' ? null : run.pause_reason }
    case 'run.cost':
      return { ...run, cost_summary: d.cost_summary ?? run.cost_summary }
    case 'plan.proposed':
      return { ...run, plan_proposal: d }
    case 'plan.created':
      return {
        ...run,
        plan_proposal: null,
        tuning_contract: d.tuning_contract ?? run.tuning_contract,
        tuning_gate_id: d.tuning_gate_id ?? run.tuning_gate_id,
        final_qa_id: d.final_qa_id ?? run.final_qa_id,
        team_fusion: d.team_fusion ?? run.team_fusion,
        fusion_escalations: d.fusion_escalations ?? run.fusion_escalations,
        acceptance: d.acceptance ?? run.acceptance,
        plan_summary: d.summary ?? run.plan_summary,
        tasks: Array.isArray(d.tasks) ? d.tasks : run.tasks,
      }
    case 'task.status': {
      if (!ev.task_id) return run
      const tasks = run.tasks.map((t) => {
        if (t.id !== ev.task_id) return t
        const status = d.status ?? t.status
        return {
          ...t,
          status,
          waiting_calls: d.waiting_calls ?? (status === 'waiting_for_user' ? t.waiting_calls : undefined),
          result: d.result ?? t.result,
          error: d.error ?? t.error,
          artifacts: d.artifacts ?? t.artifacts,
          changes: d.changes ?? t.changes,
          termination_reason: d.termination_reason ?? t.termination_reason,
          steps: d.steps ?? t.steps,
          diagnostics: d.diagnostics ?? t.diagnostics,
          model_switches: d.model_switches ?? t.model_switches,
          engine_checks: d.engine_checks ?? t.engine_checks,
          qa: d.qa ?? t.qa,
          peer_review_report: d.peer_review_report ?? t.peer_review_report,
          review_results: d.review_results ?? t.review_results,
          experience: d.experience ?? t.experience,
          strategy_comparisons: d.strategy_comparisons ?? t.strategy_comparisons,
          playtests: d.playtests ?? t.playtests,
          started_at: status === 'running' && !t.started_at ? ev.ts : t.started_at,
          finished_at: TERMINAL_TASK_STATUSES.includes(status) ? ev.ts : t.finished_at,
        }
      })
      return {
        ...run,
        tasks,
        tuning_checks: d.tuning_checks ?? run.tuning_checks,
        pending_calls: d.pending_calls ?? run.pending_calls,
        review_results: tasks.flatMap(task => task.review_results ?? []),
        cost_summary: d.cost_summary ?? run.cost_summary,
      }
    }
    default:
      return run
  }
}
