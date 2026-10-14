import { useCallback, useEffect, useRef, useState } from 'react'
import {
  ArrowRight,
  ArrowUp,
  ChevronDown,
  Code2,
  Gamepad2,
  History,
  LoaderCircle,
  PenLine,
  Sparkles,
  Square,
  User,
  Users,
  X,
} from 'lucide-react'
import { api, errMsg } from '../api'
import { useEvents, type Subscribe } from '../events'
import { byCreatedDesc, reduceFeed, reduceRun, RUN_STATUS_LABEL, type FeedItem } from '../feed'
import { roleName, useMeta } from '../meta'
import { ACTIVE_RUN_STATUSES, TERMINAL_RUN_STATUSES, type Project, type Run, type RunMode, type RuoEvent } from '../types'
import { fmtRelative, type Tab } from '../ui'
import TaskBoard from './TaskBoard'
import ActivityFeed from './ActivityFeed'
import RunContextDetails from './settings/RunContextDetails'
import TeamSelector from './TeamSelector'
import QualitySelector, { qualityLabel } from './QualitySelector'
import SteeringComposer from './SteeringComposer'
import AcceptanceDetails from './AcceptanceDetails'
import PlanReviewCard, { ReviewPlanToggle, useReviewPlanPreference } from './PlanReviewCard'
import type { CallResolution, GameQuality } from '../types'

type Props = {
  project: Project
  subscribe: Subscribe
  onOpenTab: (tab: Tab) => void
  /** 来自试玩页等处的待发送文字（例如运行错误修复请求），放入合适的输入框后清除。 */
  draft?: string
  onDraftConsumed?: () => void
}

const RUN_TONE: Record<string, string> = {
  queued: 'busy',
  planning: 'busy',
  awaiting_approval: 'warn',
  running: 'busy',
  completed: 'good',
  incomplete: 'warn',
  failed: 'bad',
  cancelled: 'warn',
  interrupted: 'warn',
}

export default function TeamPanel({ project, subscribe, onOpenTab, draft, onDraftConsumed }: Props) {
  const { roles } = useMeta()
  const input = useRef<HTMLTextAreaElement>(null)
  const recoveryPanel = useRef<HTMLDivElement>(null)

  // Composer
  const [prompt, setPrompt] = useState('')
  const [mode, setMode] = useState<RunMode>('team')
  const [quality, setQuality] = useState<GameQuality>(project.quality ?? 'high')
  const [role, setRole] = useState('')
  const [teamId, setTeamId] = useState('')
  const [teamIssue, setTeamIssue] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [cancelling, setCancelling] = useState(false)
  const [resuming, setResuming] = useState(false)
  const [resolutions, setResolutions] = useState<CallResolution[]>([])
  const [error, setError] = useState<string | null>(null)
  const [reviewPlan, setReviewPlan] = useReviewPlanPreference()
  const [steerDraft, setSteerDraft] = useState('')

  // Runs
  const [runs, setRuns] = useState<Run[]>([])
  const [runId, setRunId] = useState<string | null>(null)
  const [run, setRun] = useState<Run | null>(null)
  const [detailLoading, setDetailLoading] = useState(false)
  const [feed, setFeed] = useState<FeedItem[]>([])
  const [taskFilter, setTaskFilter] = useState<string | null>(null)
  const [side, setSide] = useState<'runs' | 'roles'>('runs')
  const [runsLoaded, setRunsLoaded] = useState(false)

  const runIdRef = useRef<string | null>(null)
  const loadingRef = useRef(false)
  const bufferRef = useRef<RuoEvent[]>([])
  const seenRef = useRef(new Set<number>())
  const runRef = useRef<Run | null>(null)
  const selectionVersion = useRef(0)
  runRef.current = run

  useEffect(() => {
    if (!role && roles.length) setRole(roles[0].id)
  }, [roles, role])

  const loadRuns = useCallback(async () => {
    try {
      const list = (await api.runs(project.id)).sort(byCreatedDesc)
      setRuns(list)
      return list
    } catch (e) {
      setError(errMsg(e))
      return []
    }
  }, [project.id])

  useEffect(() => {
    loadRuns().then((list) => {
      if (!runIdRef.current && list.length) selectRun(list[0].id)
      setRunsLoaded(true)
    })
  }, [loadRuns])

  const taskTitle = (id: string) => runRef.current?.tasks.find((t) => t.id === id)?.title ?? id

  const applyEvent = (ev: RuoEvent) => {
    if (seenRef.current.has(ev.seq)) return
    seenRef.current.add(ev.seq)
    // Update the run snapshot first so task titles resolve for task.status lines.
    if (runRef.current) runRef.current = reduceRun(runRef.current, ev)
    setRun((r) => (r ? reduceRun(r, ev) : r))
    setFeed((f) => reduceFeed(f, ev, taskTitle))
  }

  const selectRun = async (rid: string | null) => {
    const version = ++selectionVersion.current
    runIdRef.current = rid
    setRunId(rid)
    setTaskFilter(null)
    setResolutions([])
    setFeed([])
    setRun(null)
    setError(null)
    setDetailLoading(!!rid)
    runRef.current = null
    seenRef.current = new Set()
    bufferRef.current = []
    if (!rid) return
    loadingRef.current = true
    try {
      const r = await api.run(rid)
      if (runIdRef.current !== rid || version !== selectionVersion.current) return
      const { events = [], ...rest } = r
      runRef.current = { ...rest, events: undefined }
      let f: FeedItem[] = []
      for (const ev of [...events].sort((a, b) => a.seq - b.seq)) {
        seenRef.current.add(ev.seq)
        f = reduceFeed(f, ev, taskTitle)
      }
      setRun(runRef.current)
      setFeed(f)
    } catch (e) {
      if (version === selectionVersion.current) setError(errMsg(e))
    } finally {
      if (runIdRef.current === rid && version === selectionVersion.current) {
        loadingRef.current = false
        setDetailLoading(false)
        const buffered = bufferRef.current
        bufferRef.current = []
        buffered.forEach(applyEvent)
      }
    }
  }

  const refreshRunDetail = async (rid: string) => {
    try {
      const { events: _ignored, ...rest } = await api.run(rid)
      void _ignored
      if (runIdRef.current === rid) setRun((r) => (r ? { ...r, ...rest } : r))
      setRuns((rs) => rs.map((x) => (x.id === rid ? { ...x, ...rest } : x)))
    } catch {
      /* ignore */
    }
  }

  useEvents(subscribe, (ev) => {
    if (ev.type === 'connection.restored') {
      loadRuns().then((list) => {
        const selected = runIdRef.current ?? list[0]?.id
        if (selected) selectRun(selected)
      })
      return
    }
    if (!ev.run_id) return
    if (ev.type === 'run.status') {
      if (runs.some((r) => r.id === ev.run_id)) {
        setRuns((rs) => rs.map((r) => (r.id === ev.run_id ? { ...r, status: ev.data.status ?? r.status } : r)))
      } else {
        loadRuns() // a run started elsewhere (or before the list loaded)
      }
      if (TERMINAL_RUN_STATUSES.includes(ev.data.status)) refreshRunDetail(ev.run_id)
    }
    if (ev.run_id !== runIdRef.current) return
    if (loadingRef.current) bufferRef.current.push(ev)
    else applyEvent(ev)
  })

  const submit = async (e?: React.FormEvent) => {
    e?.preventDefault()
    const text = prompt.trim()
    if (text.length < 2 || submitting) return
    if (mode === 'expert' && !role) return
    if (mode === 'team' && teamId && teamIssue) return
    setSubmitting(true)
    setError(null)
    try {
      const r = await api.createRun(project.id, { prompt: text, mode, quality: project.engine === 'web' ? quality : undefined, role: mode === 'expert' ? role : undefined, team_id: mode === 'team' && teamId ? teamId : undefined, review_plan: mode === 'team' && reviewPlan })
      setRuns((rs) => [r, ...rs.filter((x) => x.id !== r.id)])
      setPrompt('')
      await selectRun(r.id)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setSubmitting(false)
    }
  }

  const cancel = async () => {
    if (!run || cancelling) return
    setCancelling(true)
    try {
      await api.cancelRun(run.id)
      await refreshRunDetail(run.id)
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setCancelling(false)
    }
  }

  const active = run ? ACTIVE_RUN_STATUSES.includes(run.status) : false
  const resume = async () => {
    if (!run || resuming) return
    setResuming(true)
    setError(null)
    try {
      const restored = await api.resumeRun(run.id, resolutions)
      setResolutions([])
      if (runIdRef.current === restored.id) await selectRun(restored.id)
      await loadRuns()
    } catch (e) {
      setError(errMsg(e))
    } finally {
      setResuming(false)
    }
  }
  const planning = run?.status === 'queued' || run?.status === 'planning'
  const awaiting = run?.status === 'awaiting_approval' && !!run.plan_proposal

  // 外部传来的草稿：运行中（非待确认）放进补充要求，否则放进新任务输入框。
  useEffect(() => {
    if (!draft || !runsLoaded || detailLoading || (runId && !run)) return
    if (run && ACTIVE_RUN_STATUSES.includes(run.status)) {
      setSteerDraft(draft)
    } else {
      setPrompt(draft)
      setMode('team')
      window.setTimeout(() => input.current?.focus(), 0)
    }
    onDraftConsumed?.()
  }, [draft, runsLoaded, detailLoading, runId, run, onDraftConsumed])
  const busyRoles = new Set(run?.tasks.filter((t) => t.status === 'running').map((t) => t.role) ?? [])
  const done = run?.tasks.filter((t) => t.status === 'completed').length ?? 0
  const focusComposer = () => input.current?.focus()

  return (
    <div className="team-layout">
      <div className="team-main">
        {run ? (
          <>
            {awaiting && <PlanReviewCard key={run.id} run={run} proposal={run.plan_proposal!} initialFeedback={steerDraft}
              cancelling={cancelling} onCancel={cancel} onDecided={() => { setSteerDraft(''); void refreshRunDetail(run.id) }} />}
            <section className="run-card">
              <div className="run-card-head">
                <span className="note-shot">{run.mode === 'team' ? '专家团' : roleName(roles, run.role)}</span>
                {project.engine === 'web' && <span className="note-shot">制作质量：{run.quality ? qualityLabel(run.quality) : '未记录'}</span>}
                <strong>本次需求</strong>
                <span className={'status-chip ' + (RUN_TONE[run.status] ?? '')}>
                  <i />
                  {RUN_STATUS_LABEL[run.status] ?? run.status}
                </span>
                <span className="grow" />
                <small className="muted">{fmtRelative(run.created_at)}</small>
              </div>
              <p className="run-prompt">{run.prompt}</p>
              {!!run.steering?.length && <div className="run-block steering-history">
                <span className="section-eyebrow">运行中补充</span>
                {run.steering.map(item => <div key={item.id}>
                  <small>#{item.seq} · {item.status === 'queued' ? '已接收，等待安排' : '已安排后续任务'}</small>
                  <p>{item.text}</p>
                </div>)}
              </div>}
              <RunContextDetails context={run.context} loads={run.skill_loads}/>
              {run.plan_summary && (
                <div className="run-block">
                  <span className="section-eyebrow">制作人规划</span>
                  <p>{run.plan_summary}</p>
                </div>
              )}
              {run.summary && (
                <div className="run-block">
                  <span className="section-eyebrow">交付总结</span>
                  <p>{run.summary}</p>
                </div>
              )}
              <AcceptanceDetails contract={run.acceptance} history={run.acceptance_history}
                results={run.tasks.find(t => t.id === run.final_qa_id)?.qa?.acceptance_results}/>
              {run.error && <p className="job-error">{run.error}</p>}
              {run.status === 'interrupted' && (
                <div className="run-block recovery-panel" ref={recoveryPanel}>
                  <strong>继续本次运行</strong>
                  <p>{run.pending_calls?.length ? '已完成的步骤会保留。以下调用的执行结果未确认，请先检查文件或外部服务中的实际结果。' : '已完成的步骤会保留，继续执行原任务中尚未完成的部分。'}</p>
                  {(run.pending_calls ?? []).map((pending) => (
                    <div className="recovery-call" key={`${pending.session_id}:${pending.key}`}>
                      <strong>{pending.tool}</strong>
                      <pre>{pending.arguments}</pre>
                      <label>
                        处理方式
                        <select disabled={resuming} aria-label={`${pending.tool} ${pending.key} 处理方式`}
                          value={resolutions.find((item) => item.session_id === pending.session_id && item.key === pending.key)?.decision ?? ''}
                          onChange={(event) => setResolutions((items) => [
                            ...items.filter((item) => item.session_id !== pending.session_id || item.key !== pending.key),
                            ...(event.target.value ? [{ session_id: pending.session_id, key: pending.key, decision: event.target.value as CallResolution['decision'] }] : []),
                          ])}>
                          <option value="">请选择核对结果</option>
                          <option value="skip">不重试，继续检查</option>
                          <option value="retry">确认未执行，重试</option>
                        </select>
                      </label>
                    </div>
                  ))}
                  {run.recovery_error && <p className="job-error">{run.recovery_error}</p>}
                  <button className="primary" onClick={resume} disabled={resuming || cancelling || !!run.recovery_error || (run.pending_calls ?? []).some((pending) => !resolutions.some((item) => item.session_id === pending.session_id && item.key === pending.key))}>
                    {resuming ? '正在恢复…' : '从中断处继续'}
                  </button>
                  <button className="secondary" onClick={cancel} disabled={resuming || cancelling}>取消本次运行</button>
                </div>
              )}
            </section>
            <TaskBoard
              tasks={run.tasks}
              selected={taskFilter}
              onSelect={(id) => setTaskFilter((cur) => (cur === id ? null : id))}
              planning={planning}
            />
            <ActivityFeed
              items={feed}
              tasks={run.tasks}
              taskFilter={taskFilter}
              active={active}
              onClearFilter={() => setTaskFilter(null)}
            />
          </>
        ) : (
          <div className="viewport">
            <div className="empty-viewport">
              {detailLoading ? (
                <LoaderCircle size={28} className="spin" />
              ) : runId ? (
                <>
                  <h2>运行记录暂时无法加载</h2>
                  <button className="secondary" onClick={() => selectRun(runId)}>重新加载运行记录</button>
                </>
              ) : (
                <>
                  <div className="orbital">
                    <Users size={34} strokeWidth={1.6} />
                    <span />
                    <span />
                  </div>
                  <h2>让专家团，为你造一个游戏。</h2>
                  <p>在下方描述玩法、风格与目标平台。制作人会拆解任务，调度策划、原画、建模、程序与 QA 并行协作。</p>
                </>
              )}
            </div>
          </div>
        )}

        {error && (
          <div className="error-banner" role="alert">
            <span>{error}</span>
            <button className="icon-button" aria-label="关闭错误提示" onClick={() => setError(null)}>
              <X size={16} />
            </button>
          </div>
        )}

        {awaiting ? null : active && run ? <SteeringComposer key={run.id + (steerDraft ? ':draft' : '')} run={run} initialText={steerDraft} onSent={() => { setSteerDraft(''); void refreshRunDetail(run.id) }}/> : <form className="composer revise-composer" onSubmit={submit}>
          <textarea
            ref={input}
            aria-label="给专家团的需求"
            value={prompt}
            maxLength={8000}
            onChange={(e) => setPrompt(e.target.value)}
            placeholder={
              mode === 'team'
                ? run
                  ? '继续给专家团布置任务…（例如：把主角换成像素风小狐狸，再加一个 Boss 关）'
                  : '描述你想做的游戏…（例如：一个像素风横版平台跳跃游戏，主角是一只会二段跳的猫）'
                : '给这位专家布置任务…'
            }
            rows={2}
            onKeyDown={(e) => {
              if (e.key === 'Enter' && (e.ctrlKey || e.metaKey)) submit()
            }}
          />
          <div className="composer-bar">
            <label className="chip-select" title="协作方式">
              {mode === 'team' ? <Users size={14} /> : <User size={14} />}
              <select aria-label="协作方式" value={mode} onChange={(e) => setMode(e.target.value as RunMode)}>
                <option value="team">专家团协作</option>
                <option value="expert">单个专家</option>
              </select>
              <ChevronDown size={13} />
            </label>
            {mode === 'expert' && (
              <label className="chip-select" title="指定专家">
                <User size={14} />
                <select aria-label="指定专家" value={role} onChange={(e) => setRole(e.target.value)}>
                  {roles.map((r) => (
                    <option key={r.id} value={r.id} title={r.description}>
                      {r.name}
                      {r.title ? ` · ${r.title}` : ''}
                    </option>
                  ))}
                </select>
                <ChevronDown size={13} />
              </label>
            )}
            <span className="composer-spacer" />
            {mode === 'team' && <TeamSelector engine={project.engine} value={teamId} onChange={setTeamId} onInvalid={setTeamIssue} disabled={submitting}/>}
            {project.engine === 'web' && <QualitySelector value={quality} onChange={setQuality} disabled={submitting}/>}
            {mode === 'team' && <ReviewPlanToggle value={reviewPlan} onChange={setReviewPlan} disabled={submitting}/>}
            <span className="composer-hint">Ctrl + Enter 发送</span>
            <button className="send-button" aria-label="发送给专家团" disabled={prompt.trim().length < 2 || submitting || (mode === 'team' && !!teamId && teamIssue)}>
              {submitting ? <LoaderCircle className="spin" size={17} /> : <ArrowUp size={18} />}
            </button>
          </div>
        </form>}
      </div>

      <aside className="inspector">
        <div className="inspector-heading">
          <span>
            <Sparkles size={16} />
            制作面板
          </span>
          <span className="panel-indicator">{run ? (RUN_STATUS_LABEL[run.status] ?? run.status) : '空闲'}</span>
        </div>
        <div className="inspector-bottom">
          <div className="action-caption">下一步</div>
          {active ? (
            <>
              <div className="busy-label">
                {awaiting ? <PenLine size={15} /> : <LoaderCircle size={15} className="spin" />}
                {awaiting ? '计划已拟好，等待你确认' : planning ? '制作人正在规划任务…' : `${busyRoles.size} 位专家工作中 · ${done} / ${run!.tasks.length} 完成`}
              </div>
              <button className="secondary full danger-hover" onClick={cancel} disabled={cancelling}>
                <Square size={14} />
                {cancelling ? '正在取消…' : '取消运行'}
              </button>
              <p>已完成任务的产出会保留</p>
            </>
          ) : run?.status === 'interrupted' ? (
            <>
              <button className="primary full" onClick={() => recoveryPanel.current?.scrollIntoView({ block: 'center' })}>
                查看恢复选项 <ArrowRight size={15} />
              </button>
              <p>保留已有成果，核对后继续原任务</p>
            </>
          ) : run?.status === 'completed' && project.preview_url && !['asset', 'presentation'].includes(run.acceptance?.scope ?? '') ? (
            <>
              <button className="primary full" onClick={() => onOpenTab('play')}>
                <Gamepad2 size={16} />
                去试玩
                <ArrowRight size={15} />
              </button>
              <p>不满意？在左侧继续给专家团提修改意见</p>
            </>
          ) : run?.status === 'completed' ? (
            <>
              <button className="primary full" onClick={() => onOpenTab('workspace')}>
                <Code2 size={16} />
                打开工程
                <ArrowRight size={15} />
              </button>
              <p>{['asset', 'presentation'].includes(run.acceptance?.scope ?? '') ? '查看本轮成果及需要人工评审的项目' : '在工程页运行或导出 Web 版本即可试玩'}</p>
            </>
          ) : (
            <>
              <button className="primary full" onClick={focusComposer}>
                <PenLine size={16} />
                {run?.status === 'incomplete' ? '继续完善' : run ? '调整需求，重新开始' : '描述游戏创意'}
                <ArrowRight size={15} />
              </button>
              <p>{run?.status === 'incomplete' ? '查看未完成任务或验收问题，补充要求后继续制作' : '制作人拆解 · 专家并行 · QA 验收'}</p>
            </>
          )}
        </div>
        <div className="inspector-tabs">
          <button className={side === 'runs' ? 'active' : ''} aria-pressed={side === 'runs'} onClick={() => setSide('runs')}>
            运行记录
          </button>
          <button className={side === 'roles' ? 'active' : ''} aria-pressed={side === 'roles'} onClick={() => setSide('roles')}>
            专家团
          </button>
        </div>
        <div className="inspector-body">
          {side === 'runs' ? (
            <>
              {run && (
                <div className="brief-stats">
                  <div>
                    <span>任务</span>
                    <strong>
                      {done}
                      <small> / {run.tasks.length}</small>
                    </strong>
                  </div>
                  <div>
                    <span>输入 Tokens</span>
                    <strong>{compact(run.usage?.prompt_tokens)}</strong>
                  </div>
                  <div>
                    <span>输出 Tokens</span>
                    <strong>{compact(run.usage?.completion_tokens)}</strong>
                  </div>
                </div>
              )}
              {runs.length ? (
                <div className="version-list">
                  {runs.map((r) => (
                    <button
                      key={r.id}
                      className={'version-item' + (r.id === runId ? ' current-version' : '')}
                      aria-pressed={r.id === runId}
                      onClick={() => r.id !== runId && selectRun(r.id)}
                    >
                      <span className={'version-dot ' + (RUN_TONE[r.status] ?? '')} />
                      <span className="version-content">
                        <span className="label-row">
                          <strong>{r.mode === 'team' ? '专家团协作' : roleName(roles, r.role)}</strong>
                          <small>{fmtRelative(r.created_at)}</small>
                        </span>
                        <span className="version-prompt">{r.prompt}</span>
                        <small>{RUN_STATUS_LABEL[r.status] ?? r.status}</small>
                      </span>
                    </button>
                  ))}
                </div>
              ) : (
                <div className="panel-empty">
                  <History size={30} />
                  <p>
                    提交的每一次需求
                    <br />
                    都会记录在这里
                  </p>
                </div>
              )}
            </>
          ) : (
            <div className="role-list">
              {roles.map((r) => (
                <div key={r.id} className="role-row" style={{ ['--role' as string]: r.color }} title={r.tools.join(' · ')}>
                  <span className="role-avatar">{r.name.slice(0, 1)}</span>
                  <span>
                    <strong>
                      {r.name}
                      {busyRoles.has(r.id) && <em>工作中</em>}
                    </strong>
                    <small>{r.title}</small>
                    <p>{r.description}</p>
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </aside>
    </div>
  )
}

function compact(n: number | undefined): string {
  if (!n) return '—'
  return n >= 10000 ? `${(n / 1000).toFixed(1)}k` : n.toLocaleString()
}
