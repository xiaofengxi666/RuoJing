import { useCallback, useEffect, useMemo, useRef, useState } from 'react'
import { api, errMsg } from '../../api'
import { reduceFeed, RUN_STATUS_LABEL, type FeedItem } from '../../feed'
import { pendingQuestion, recoveryInputs } from '../../character-studio'
import type { CallResolution, Run } from '../../types'
import ActivityFeed from '../team/ActivityFeed'
import PermissionAudit from '../team/PermissionAudit'
import PlanReviewCard from '../team/PlanReviewCard'

export function useCharacterRun(id: string | null | undefined) {
  const [run, setRun] = useState<Run | null>(null), [error, setError] = useState('')
  const generation = useRef(0), request = useRef(0)
  const refresh = useCallback(async () => {
    if (!id) return
    const ticket = ++request.current, epoch = generation.current
    try { const value = await api.run(id); if (ticket === request.current && epoch === generation.current) { setRun(value); setError('') } }
    catch (e) { if (ticket === request.current && epoch === generation.current) setError(errMsg(e)) }
  }, [id])
  useEffect(() => {
    generation.current++; setRun(null); setError('')
    let disposed = false, timer: ReturnType<typeof setTimeout>
    const poll = async () => { await refresh(); if (!disposed && id) timer = setTimeout(poll, 1800) }
    void poll()
    return () => { disposed = true; generation.current++; clearTimeout(timer) }
  }, [id, refresh])
  const current = run?.id === id ? run : null
  const feed = useMemo(() => (current?.events ?? []).slice().sort((a, b) => a.seq - b.seq).reduce<FeedItem[]>((items, ev) => reduceFeed(items, ev, task => current?.tasks.find(t => t.id === task)?.title ?? task), []), [current])
  const liveTool = feed.slice().reverse().find(item => item.kind === 'tool' && !item.done)
  return { run: current, error, refresh, feed, progress: liveTool?.kind === 'tool' ? `${liveTool.tool} · ${liveTool.progress || '执行中'}${liveTool.percent !== undefined ? ` (${liveTool.percent}%)` : ''}` : current ? RUN_STATUS_LABEL[current.status] : '' }
}

type Snapshot = ReturnType<typeof useCharacterRun>
export default function CharacterAgentPanel({ snapshot, editable, changed }: { snapshot: Snapshot; editable: boolean; changed: () => void }) {
  const { run, error, refresh, feed } = snapshot
  const [text, setText] = useState(''), [busy, setBusy] = useState(false), [failure, setFailure] = useState('')
  const [selected, setSelected] = useState<CallResolution[]>([]), [total, setTotal] = useState(''), [stageTotals, setStageTotals] = useState<Record<string, string>>({})
  const submission = useRef<{ text: string; id: string } | null>(null), flight = useRef(false)
  if (!run) return <div className="cw-agent"><h3>阶段 Agent</h3><p className="cw-muted">{error || '本次尝试没有内置 Agent 运行。开始阶段制作后，指令、工具动态和授权会出现在这里。'}</p>{error && <button onClick={() => void refresh()}>重新读取任务</button>}</div>
  const active = ['queued', 'planning', 'running'].includes(run.status)
  const paused = run.status === 'interrupted'
  const recovery = recoveryInputs(run, selected, total, stageTotals)
  const resolve = (p: NonNullable<Run['pending_calls']>[number], decision: CallResolution['decision'], value?: string) => setSelected(rows => [...rows.filter(r => r.key !== p.key || r.session_id !== p.session_id), { session_id: p.session_id, key: p.key, decision, value }])
  async function act(action: () => Promise<unknown>) {
    if (flight.current) return
    flight.current = true; setBusy(true); setFailure('')
    try { await action(); await refresh(); changed() } catch (e) { setFailure(errMsg(e)) }
    finally { flight.current = false; setBusy(false) }
  }
  return <div className="cw-agent">
    <div className="cw-agent-heading"><h3>{run.role === 'artist' ? '美术 Agent' : '建模 Agent'}</h3><span>{RUN_STATUS_LABEL[run.status]}</span></div>
    <p className="cw-muted">阶段运行 · {run.id.slice(-12)}{run.usage && ` · ${(run.usage.prompt_tokens + run.usage.completion_tokens).toLocaleString()} Tokens`}</p>
    {run.tasks.map(t => <div className="cw-task-progress" key={t.id}><span>{t.title}</span><small>{t.status}</small></div>)}
    {(error || failure || run.error) && <p role="alert" className="cw-error">{failure || error || run.error}</p>}
    <ActivityFeed items={feed} tasks={run.tasks} taskFilter={null} active={active} onClearFilter={() => {}} />
    {!!run.steering?.length && <div className="cw-agent-messages">{run.steering.map(m => <p key={m.id}><small>你 · {m.status === 'queued' ? '等待接收' : '已接收'}</small>{m.text}</p>)}</div>}
    {active && editable && <form className="cw-agent-composer" onSubmit={e => { e.preventDefault(); const value = text.trim(); if (!value) return; if (submission.current?.text !== value) submission.current = { text: value, id: crypto.randomUUID() }; void act(async () => { await api.steerRun(run.id, value, submission.current!.id); submission.current = null; setText('') }) }}>
      <label>给当前 Agent 的指令<textarea aria-label="工作台 Agent 指令" rows={3} maxLength={4000} value={text} onChange={e => setText(e.target.value)} placeholder="例如：保留衣服纹理，将头部缩小一些，并检查侧面接缝" /></label><button className="cw-primary" disabled={busy || !text.trim()}>发送给 Agent</button></form>}
    {paused && editable && <section className="cw-recovery"><h3>处理授权 / 恢复制作</h3>
      {(run.pending_calls ?? []).map(p => { const ask = p.tool === 'ask_user' ? pendingQuestion(p.arguments) : null; const choice = selected.find(r => r.key === p.key && r.session_id === p.session_id); return <div className="cw-pending" key={p.session_id + p.key}>
        <strong>{ask ? 'Agent 需要你的决定' : p.tool}</strong><p>{ask?.question || p.message || '检查本次操作后选择处理方式。'}</p>
        {ask ? <><div className="cw-answer-options">{ask.options.map(o => <button key={o} disabled={busy} onClick={() => resolve(p, 'answer', o)}>{o}</button>)}</div><textarea aria-label="回复 Agent 提问" rows={2} maxLength={4000} value={choice?.decision === 'answer' ? choice.value ?? '' : ''} onChange={e => resolve(p, 'answer', e.target.value)} /></>
          : <><details><summary>查看本次调用参数</summary><pre>{p.arguments}</pre></details><select aria-label={`工作台处理 ${p.tool}`} value={choice?.decision ?? (p.resumable ? 'reconnect' : '')} disabled={busy} onChange={e => { if (e.target.value) resolve(p, e.target.value as CallResolution['decision']); else setSelected(s => s.filter(r => r.key !== p.key || r.session_id !== p.session_id)) }}>
            <option value="">请选择处理方式</option>{p.resumable && <option value="reconnect">接回已有任务</option>}<option value="retry">{p.reason === 'approval' ? '允许本次调用' : p.resumable ? '重新提交（可能再次计费）' : '确认未执行，重试'}</option>{p.run_grantable && <option value="allow_run">本次运行内允许 {p.tool}，不再询问</option>}<option value="skip">{p.reason === 'approval' ? '拒绝本次调用' : '跳过此次调用'}</option></select></>}
      </div> })}
      {recovery.global && <label>新的运行总预算（至少 {recovery.globalMinimum}）<input type="number" min={recovery.globalMinimum} max={100000000} value={total} onChange={e => setTotal(e.target.value)} /></label>}
      {Object.entries(recovery.stageMinimums).map(([id, min]) => <label key={id}>{run.tasks.find(t => t.id === id)?.title} · 新阶段预算（至少 {min}）<input type="number" min={min} max={100000000} value={stageTotals[id] ?? ''} onChange={e => setStageTotals(s => ({ ...s, [id]: e.target.value }))} /></label>)}
      {run.recovery_error && <p className="cw-error">{run.recovery_error}</p>}<button className="cw-primary" disabled={busy || !recovery.ready} onClick={() => void act(async () => { await api.resumeRun(run.id, recovery.resolutions, recovery.maxRunTokens, recovery.stageTokens); setSelected([]) })}>按以上选择恢复任务</button>
    </section>}
    {run.status === 'awaiting_approval' && run.plan_proposal && editable && <PlanReviewCard run={run} proposal={run.plan_proposal} cancelling={busy} onCancel={() => void act(() => api.cancelRun(run.id))} onDecided={() => { void refresh(); changed() }} />}
    {editable && (active || paused || run.status === 'awaiting_approval') && <button className="cw-stop-agent" disabled={busy} onClick={() => void act(() => api.cancelRun(run.id))}>停止当前任务</button>}
    {!active && !paused && run.summary && <p className="cw-muted">{run.summary}</p>}
    <PermissionAudit runId={run.id} status={run.status} />
  </div>
}
