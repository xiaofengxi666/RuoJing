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

type Props = { project: Project; subscribe: Subscribe; onOpenTab: (tab: Tab) => void }

const RUN_TONE: Record<string, string> = {
  queued: 'busy',
  planning: 'busy',
  running: 'busy',
  completed: 'good',
  incomplete: 'warn',
  failed: 'bad',
  cancelled: 'warn',
}

export default function TeamPanel({ project, subscribe, onOpenTab }: Props) {
  const { roles } = useMeta()
  const input = useRef<HTMLTextAreaElement>(null)

  // Composer
  const [prompt, setPrompt] = useState('')
  const [mode, setMode] = useState<RunMode>('team')
  const [role, setRole] = useState('')
  const [teamId, setTeamId] = useState('')
  const [teamIssue, setTeamIssue] = useState(false)
  const [submitting, setSubmitting] = useState(false)
  const [error, setError] = useState<string | null>(null)

  // Runs
  const [runs, setRuns] = useState<Run[]>([])
  const [runId, setRunId] = useState<string | null>(null)
  const [run, setRun] = useState<Run | null>(null)
  const [feed, setFeed] = useState<FeedItem[]>([])
  const [taskFilter, setTaskFilter] = useState<string | null>(null)
  const [side, setSide] = useState<'runs' | 'roles'>('runs')

  const runIdRef = useRef<string | null>(null)
  const loadingRef = useRef(false)
  const bufferRef = useRef<RuoEvent[]>([])
  const seenRef = useRef(new Set<number>())
  const runRef = useRef<Run | null>(null)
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
    runIdRef.current = rid
    setRunId(rid)
    setTaskFilter(null)
    setFeed([])
    setRun(null)
    runRef.current = null
    seenRef.current = new Set()
    bufferRef.current = []
    if (!rid) return
    loadingRef.current = true
    try {
      const r = await api.run(rid)
      if (runIdRef.current !== rid) return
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
      setError(errMsg(e))
    } finally {
      if (runIdRef.current === rid) {
        loadingRef.current = false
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
    if (!text || submitting) return
    if (mode === 'expert' && !role) return
    if (mode === 'team' && teamId && teamIssue) return
    setSubmitting(true)
    setError(null)
    try {
      const r = await api.createRun(project.id, { prompt: text, mode, role: mode === 'expert' ? role : undefined, team_id: mode === 'team' && teamId ? teamId : undefined })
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
    if (!run) return
    try {
      await api.cancelRun(run.id)
    } catch (e) {
      setError(errMsg(e))
    }
  }

  const active = run ? ACTIVE_RUN_STATUSES.includes(run.status) : false
  const planning = run?.status === 'queued' || run?.status === 'planning'
  const busyRoles = new Set(run?.tasks.filter((t) => t.status === 'running').map((t) => t.role) ?? [])
  const done = run?.tasks.filter((t) => t.status === 'completed').length ?? 0
  const focusComposer = () => input.current?.focus()

  return (
    <div className="team-layout">
      <div className="team-main">
        {run ? (
          <>
            <section className="run-card">
              <div className="run-card-head">
                <span className="note-shot">{run.mode === 'team' ? '专家团' : roleName(roles, run.role)}</span>
                <strong>本次需求</strong>
                <span className={'status-chip ' + (RUN_TONE[run.status] ?? '')}>
                  <i />
                  {RUN_STATUS_LABEL[run.status] ?? run.status}
                </span>
                <span className="grow" />
                <small className="muted">{fmtRelative(run.created_at)}</small>
              </div>
              <p className="run-prompt">{run.prompt}</p>
              <RunContextDetails context={run.context}/>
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
              {run.error && <p className="job-error">{run.error}</p>}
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
              {runId ? (
                <LoaderCircle size={28} className="spin" />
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

        <form className="composer revise-composer" onSubmit={submit}>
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
            <span className="composer-hint">Ctrl + Enter 发送</span>
            <button className="send-button" aria-label="发送给专家团" disabled={!prompt.trim() || submitting || (mode === 'team' && !!teamId && teamIssue)}>
              {submitting ? <LoaderCircle className="spin" size={17} /> : <ArrowUp size={18} />}
            </button>
          </div>
        </form>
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
                <LoaderCircle size={15} className="spin" />
                {planning ? '制作人正在规划任务…' : `${busyRoles.size} 位专家工作中 · ${done} / ${run!.tasks.length} 完成`}
              </div>
              <button className="secondary full danger-hover" onClick={cancel}>
                <Square size={14} />
                取消运行
              </button>
              <p>已完成任务的产出会保留</p>
            </>
          ) : run?.status === 'completed' && project.preview_url ? (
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
              <p>在工程页运行或导出 Web 版本即可试玩</p>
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
